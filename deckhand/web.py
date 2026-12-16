# SPDX-License-Identifier: AGPL-3.0-or-later
"""The local web server: the app's page, its JSON API and the uffda browser callback.

Listens on localhost only and refuses requests that come from other web pages.
"""
import asyncio
import base64
import functools
import io
import json
import subprocess
import time
from pathlib import Path
from urllib.parse import parse_qs

from . import device, history, render, trust
from .builtins import catalog, strip_catalog
from .schema import IMAGE_OK
from .mcp import NAME_OK
from .uffda import Uffda

PAGE = Path(__file__).resolve().parent / "web" / "index.html"
ICONS = Path(__file__).resolve().parent / "icons"


@functools.lru_cache(maxsize=512)
def _png(kind, spec_json):
    spec = json.loads(spec_json)
    if kind.startswith("wide"):        # one quarter of a full-width strip
        n = int(kind[4:])
        img = render.wide_image(spec).crop((n * device.SEG_W, 0, (n + 1) * device.SEG_W, device.STRIP_H))
    else:
        img = render.key_image(spec) if kind == "key" else render.segment_image(spec)
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()


class Web:
    def __init__(self, app, port):
        self.app, self.port = app, port
        self.uffda = Uffda(app, port)
        # Capture once at startup, even if a later git pull changes the files on disk.
        try:
            self.tree = subprocess.check_output(
                ["git", "rev-parse", "HEAD:deckhand"], cwd=PAGE.parents[2],
                text=True, stderr=subprocess.DEVNULL, timeout=2).strip()
        except (OSError, subprocess.SubprocessError):
            self.tree = None

    # -------------------------------------------------------------- API
    def _screen_info(self, name, data):
        cmds = trust.commands(data)
        return {"name": name, "title": data.get("title") or name, "data": data, "versions": len(history.versions(name)),
                "commands": [{"where": w, "cmd": c} for w, c in cmds],
                "needs_approval": bool(cmds) and not trust.is_approved(name, data)}

    def state(self):
        app = self.app
        dev = lambda d, cur: {"name": d.label, "id": d.name, "hardware": d.hardware, "renamable": d.renamable,
                              "current": d.name == cur, "volume": d.volume, "muted": d.muted}
        return {
            "deck": {"connected": app.deck_connected, **app.deck_info, "others": app.other_decks,
                     "idle_watch": app.idle.available},
            "brightness": app.config.get("brightness", 60),
            "port": self.port,
            "current": app.shown_name(),
            "auto_shown": bool(app._auto_to) and app._auto_to == app.shown_name(),
            "screens": [self._screen_info(n, d) for n, d in app.screens],
            "deleted": history.deleted([n for n, _ in app.screens]),
            "actions": catalog(), "strips": strip_catalog(), "icons": render.ICONS, "icon_groups": render.ICON_GROUPS, "colors": render.COLORS,
            "images": app.images(),
            "settings": {k: app.config.get(k) for k in ("sleep_minutes", "sleep_on_lock", "auto_switch", "on_plug")},
            "asleep": app.asleep,
            "asks": [{"id": a["id"], "question": a["question"], "options": a["options"], "from": a["source"]}
                     for a in app.asks.values() if a["state"] == "waiting"],
            "approving": next((o["name"] for o in app.overlays if o["kind"] == "approve"), None),
            "uffda": self.uffda.summary(),
            "desktop": {"available": app.desktop.available, "desktops": [n for _, n in app.desktop.desktops],
                        "monitors": [{"name": d.label, "percent": d.percent} for d in app.desktop.displays],
                        "night_light": app.desktop.night_light, "awake": app.desktop.awake,
                        "power_mode": app.desktop.power_display()[0], "plasma_awake": app.desktop.plasma_awake,
                        "keeping_awake": app.desktop.keeping_awake,
                        "power_verified": app.desktop.power_verified, "window": app.desktop.window[0]},
            "outputs": [dev(d, app.audio.default_output) for d in app.audio.outputs],
            "inputs": [dev(d, app.audio.default_input) for d in app.audio.inputs],
            "apps": [{"name": a.label, "volume": a.volume} for a in app.audio.apps],
            "media": {"player": app.media.label, "playing": app.media.playing, "title": app.media.title},
            "recording": app.audio.recording,
            "herdr": app.agents.available, "agent_source": app.config.get("agents", "herdr"), "agents": app.agents.summary(),
            "ha": app.ha.summary(),
            "aio": app.aio.summary(),
        }

    def api(self, verb, path, body):
        app = self.app
        parts = [p for p in path.split("/") if p][1:]  # after "api"
        if verb == "GET" and parts == ["update-status"]:
            busy = (app.desktop.keeping_awake or app._running or app.overlays or app._held or self.uffda.lock.locked()
                    or (self.uffda.pending and self.uffda.pending[3] > time.monotonic())
                    or any(t["ends"] for t in app.timers.values())
                    or time.monotonic() - app._last_input < 30)
            return {"tree": self.tree, "busy": bool(busy), "connected": app.deck_connected}
        if verb == "GET" and parts == ["state"]:
            return self.state()
        if verb == "POST" and parts == ["render"]:
            data = body.get("screen") if isinstance(body.get("screen"), dict) else {}
            keys, segs, wide = app.faces(str(data.get("screen") or ""), data)
            return {"keys": [_png("key", json.dumps(f, sort_keys=True)) for f in keys],
                    "segments": [_png(f"wide{i}", json.dumps(wide, sort_keys=True)) if wide is not None
                                 else _png("seg", json.dumps(f, sort_keys=True)) for i, f in enumerate(segs)],
                    "problems": app.check(data)}
        if verb == "PUT" and len(parts) == 2 and parts[0] == "screens":
            data = body.get("screen")
            problems = app.check(data)
            if not NAME_OK.match(parts[1]) or not isinstance(data, dict) or data.get("screen") != parts[1]:
                problems.insert(0, "the name must be lowercase letters, digits, - or _ and match the file")
            if not problems:
                app.save_screen(parts[1], data, show=bool(body.get("show")))
            return {"saved": not problems, "problems": problems}
        if verb == "DELETE" and len(parts) == 2 and parts[0] == "screens":
            app.delete_screen(parts[1])
            return {"deleted": parts[1]}
        if verb == "POST" and parts == ["rename"]:
            new = str(body.get("to", ""))
            return {"renamed": bool(NAME_OK.match(new)) and app.rename_screen(str(body.get("name")), new)}
        if verb == "GET" and len(parts) == 2 and parts[0] == "history" and NAME_OK.match(parts[1]):
            return history.versions(parts[1])
        if verb == "POST" and parts == ["restore"]:
            name = str(body.get("name", ""))
            return {"restored": bool(NAME_OK.match(name)) and app.restore_screen(name, str(body.get("version")))}
        if verb == "POST" and parts == ["images"]:
            name = str(body.get("name", ""))
            if not IMAGE_OK.match(name):
                return {"saved": False, "problem": "the name must be lowercase letters, digits, - or _"}
            try:
                raw = base64.b64decode(str(body.get("data", "")).split(",")[-1], validate=True)
            except ValueError:
                return {"saved": False, "problem": "the picture did not arrive whole"}
            problem = app.save_image(name, raw)
            return {"saved": not problem, "problem": problem}
        if verb == "POST" and parts == ["answer"]:
            return {"ok": app.answer(str(body.get("ask")), body.get("answer"))}
        if verb == "POST" and parts == ["wake"]:
            app.wake()
            return {"ok": True}
        if verb == "POST" and len(parts) == 2 and parts[0] == "uffda" and parts[1] in (
                "login", "logout", "backup", "pause", "restore", "delete", "enable", "disable"):
            return self.uffda.action(parts[1])
        if verb == "POST" and parts == ["show"]:
            app.go_to(body.get("name"))
            app.redraw()
            return {"showing": body.get("name")}
        if verb == "POST" and parts == ["approve"]:
            name = body.get("name")
            data = dict(app.screens).get(name)
            return {"approved": bool(data and self._screen_info(name, data)["commands"] == body.get("commands")
                                     and app.approve_screen(name))}
        if verb == "POST" and parts == ["input"]:
            ev = body.get("event")
            sizes = {"key": 3, "push": 3, "turn": 3, "tap": 3, "swipe": 5}
            ok = (isinstance(ev, list) and ev and ev[0] in sizes and len(ev) == sizes[ev[0]]
                  and all(isinstance(v, (int, bool)) for v in ev[1:]))
            if ok:
                app.inject(ev)
            return {"ok": bool(ok)}
        if verb == "GET" and parts == ["ha", "entities"]:
            return app.ha.entities(limit=5000)
        if verb == "POST" and parts == ["ha"]:
            if body.get("forget"):
                app.ha.forget()
            else:
                app.ha.configure(str(body.get("url", "")), str(body.get("token", "")))
            return {"ok": True}
        if verb == "POST" and parts == ["audio", "rename"]:
            devices = app.audio.outputs if body.get("kind") == "output" else app.audio.inputs
            dev = next((d for d in devices if d.name == body.get("id")), None)

            async def rename():
                if not dev:
                    return {"ok": False, "error": "that device is gone"}
                try:
                    await app.audio.rename(dev, str(body.get("to", "")))
                except ValueError as e:
                    return {"ok": False, "error": str(e)}
                app._audio_changed()
                return {"ok": True}
            return rename()
        if verb == "GET" and parts == ["aio", "feeds"]:
            return app.aio.list()
        if verb == "POST" and parts == ["aio"]:
            if body.get("forget"):
                app.aio.forget()
            else:
                app.aio.configure(str(body.get("username", "")), str(body.get("key", "")))
            return {"ok": True}
        if verb == "POST" and parts == ["settings"]:
            if "brightness" in body:
                app.set_brightness(body["brightness"])
            if isinstance(body.get("order"), list):
                app.set_order(body["order"])
            if isinstance(body.get("sleep_minutes"), (int, float)) and 0 <= body["sleep_minutes"] <= 600:
                app.save_config(sleep_minutes=body["sleep_minutes"])
            plug = body.get("on_plug")
            if isinstance(plug, str) and (plug == "last" or plug in [n for n, _ in app.screens]):
                app.save_config(on_plug=plug)
            for flag in ("sleep_on_lock", "auto_switch"):
                if isinstance(body.get(flag), bool):
                    app.save_config(**{flag: body[flag]})
            return {"ok": True}
        return None

    # ------------------------------------------------------------- HTTP
    async def _client(self, reader, writer):
        async def reply(status, body=b"", ctype="application/json"):
            writer.write((f"HTTP/1.1 {status}\r\nContent-Type: {ctype}\r\nContent-Length: {len(body)}\r\n"
                          "Cache-Control: no-store\r\nX-Frame-Options: DENY\r\nReferrer-Policy: no-referrer\r\nConnection: close\r\n\r\n").encode() + body)
            await writer.drain()
        try:
            head = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), 10)
            lines = head.decode("latin-1").split("\r\n")
            verb, path = lines[0].split(" ")[:2]
            path, _, query = path.partition("?")
            headers = {k.strip().lower(): v.strip() for k, v in (l.split(":", 1) for l in lines[1:] if ":" in l)}
            origin = headers.get("origin")
            if origin and origin != "http://" + headers.get("host", ""):
                return await reply("403 Forbidden")
            host = headers.get("host", "").removesuffix(f":{self.port}")
            if host not in ("localhost", "deckhand.localhost", "127.0.0.1", "[::1]"):
                return await reply("403 Forbidden")
            length = int(headers.get("content-length", "0"))
            if length > 3_000_000:
                return await reply("413 Payload Too Large")
            raw = await asyncio.wait_for(reader.readexactly(length), 20) if length else b""

            if verb == "GET" and path in ("/", "/index.html"):
                return await reply("200 OK", PAGE.read_bytes(), "text/html; charset=utf-8")
            if verb == "GET" and path in ("/icons/deckhand.svg", "/icons/logo.svg", "/icons/uffda.svg"):
                return await reply("200 OK", (ICONS / path.rsplit("/", 1)[1]).read_bytes(), "image/svg+xml")
            if verb == "GET" and path in ("/icons/deckhand-32.png", "/icons/deckhand-256.png"):
                return await reply("200 OK", (ICONS / path.rsplit("/", 1)[1]).read_bytes(), "image/png")
            if verb == "GET" and path in ("/icons/uffda-light.svg", "/icons/uffda-dark.svg"):
                mark = PAGE.parents[2] / "logo" / "variants" / path.rsplit("/", 1)[1]
                return await reply("200 OK", mark.read_bytes(), "image/svg+xml")
            if verb == "GET" and path == "/uffda/callback":
                params = parse_qs(query)
                ok = await self.uffda.callback(params.get("state", [""])[0], params.get("code", [""])[0])
                title = "Deckhand is connected" if ok else "Sign-in didn’t finish"
                message = ("You’re signed in with uffda. Your enabled hub agents can now use this desktop. "
                           "You can close this tab or open Connections to set up backups." if ok else
                           "This link may have expired or already been used. Open Connections to check your sign-in and try again.")
                page = PAGE.with_name("signed-in.html").read_text(encoding="utf-8")
                page = page.replace("{{title}}", title).replace("{{message}}", message)
                return await reply("200 OK" if ok else "400 Bad Request", page.encode(), "text/html; charset=utf-8")
            if verb != "GET" and "application/json" not in headers.get("content-type", ""):
                return await reply("415 Unsupported Media Type")  # keeps plain web forms out
            body = json.loads(raw) if raw else {}
            if path.startswith("/api/"):
                out = self.api(verb, path, body if isinstance(body, dict) else {})
                if asyncio.iscoroutine(out):
                    out = await out
                if out is not None:
                    return await reply("200 OK", json.dumps(out).encode())
            await reply("404 Not Found")
        except (asyncio.TimeoutError, asyncio.IncompleteReadError, ValueError, ConnectionError):
            try:
                await reply("400 Bad Request")
            except ConnectionError:
                pass
        except Exception as e:  # a bug in one request must not stop the deck
            print("web error:", repr(e), flush=True)
            try:
                await reply("500 Internal Server Error")
            except ConnectionError:
                pass
        finally:
            writer.close()

    async def serve(self):
        server = await asyncio.start_server(self._client, ["127.0.0.1", "::1"], self.port)  # this computer only, both loopbacks
        async with server:
            cloud = asyncio.create_task(self.uffda.run())
            try:
                await server.serve_forever()
            finally:
                cloud.cancel()
