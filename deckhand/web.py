"""The local web server: the app's page, its JSON API, and the MCP endpoint for agents.

Listens on localhost only and refuses requests that come from other web pages.
"""
import asyncio
import base64
import functools
import io
import json
import re
from pathlib import Path

from . import device, render, trust
from .builtins import catalog
from .mcp import NAME_OK, Server as Mcp

PAGE = Path(__file__).resolve().parent / "web" / "index.html"


@functools.lru_cache(maxsize=512)
def _png(kind, spec_json):
    spec = json.loads(spec_json)
    img = render.key_image(spec) if kind == "key" else render.segment_image(spec)
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()


class Web:
    def __init__(self, app, port):
        self.app, self.port = app, port
        self.mcp = Mcp(app, port)

    # -------------------------------------------------------------- API
    def _screen_info(self, name, data):
        cmds = trust.commands(data)
        return {"name": name, "title": data.get("title") or name, "data": data,
                "commands": [{"where": w, "cmd": c} for w, c in cmds],
                "needs_approval": bool(cmds) and not trust.is_approved(name, data)}

    def state(self):
        app = self.app
        dev = lambda d, cur: {"name": d.label, "current": d.name == cur, "volume": d.volume, "muted": d.muted}
        return {
            "deck": {"connected": bool(app.deck), **app.deck_info},
            "brightness": app.config.get("brightness", 60),
            "port": self.port,
            "current": app.screens[app.page][0] if app.screens else None,
            "screens": [self._screen_info(n, d) for n, d in app.screens],
            "actions": catalog(), "icons": render.ICONS, "colors": render.COLORS,
            "outputs": [dev(d, app.audio.default_output) for d in app.audio.outputs],
            "inputs": [dev(d, app.audio.default_input) for d in app.audio.inputs],
            "apps": [{"name": a.label, "volume": a.volume} for a in app.audio.apps],
            "media": {"player": app.media.label, "playing": app.media.playing},
            "herdr": app.agents.available, "agents": app.agents.summary(),
            "ha": app.ha.summary(),
        }

    def api(self, verb, path, body):
        app = self.app
        parts = [p for p in path.split("/") if p][1:]  # after "api"
        if verb == "GET" and parts == ["state"]:
            return self.state()
        if verb == "POST" and parts == ["render"]:
            data = body.get("screen") if isinstance(body.get("screen"), dict) else {}
            keys, segs = app.faces(str(data.get("screen") or ""), data)
            return {"keys": [_png("key", json.dumps(f, sort_keys=True)) for f in keys],
                    "segments": [_png("seg", json.dumps(f, sort_keys=True)) for f in segs],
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
        if verb == "POST" and parts == ["show"]:
            app.go_to(body.get("name"))
            app.redraw()
            return {"showing": body.get("name")}
        if verb == "POST" and parts == ["approve"]:
            return {"approved": app.approve_screen(body.get("name"))}
        if verb == "POST" and parts == ["input"]:
            ev = body.get("event")
            ok = (isinstance(ev, list) and ev and ev[0] in ("key", "push", "turn", "tap", "swipe")
                  and all(isinstance(v, (int, bool)) for v in ev[1:]) and len(ev) <= 5)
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
        if verb == "POST" and parts == ["settings"]:
            if "brightness" in body:
                app.set_brightness(body["brightness"])
            if isinstance(body.get("order"), list):
                app.set_order(body["order"])
            return {"ok": True}
        return None

    # ------------------------------------------------------------- HTTP
    async def _client(self, reader, writer):
        async def reply(status, body=b"", ctype="application/json"):
            writer.write((f"HTTP/1.1 {status}\r\nContent-Type: {ctype}\r\nContent-Length: {len(body)}\r\n"
                          "Cache-Control: no-store\r\nConnection: close\r\n\r\n").encode() + body)
            await writer.drain()
        try:
            head = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), 10)
            lines = head.decode("latin-1").split("\r\n")
            verb, path = lines[0].split(" ")[:2]
            path = path.split("?")[0]
            headers = {k.strip().lower(): v.strip() for k, v in (l.split(":", 1) for l in lines[1:] if ":" in l)}
            origin = headers.get("origin")
            if origin and not re.match(r"^https?://(localhost|127\.0\.0\.1)(:\d+)?$", origin):
                return await reply("403 Forbidden")
            if headers.get("host", "").split(":")[0] not in ("localhost", "127.0.0.1"):
                return await reply("403 Forbidden")
            length = int(headers.get("content-length", "0"))
            if length > 1_000_000:
                return await reply("413 Payload Too Large")
            raw = await asyncio.wait_for(reader.readexactly(length), 10) if length else b""

            if verb == "GET" and path in ("/", "/index.html"):
                return await reply("200 OK", PAGE.read_bytes(), "text/html; charset=utf-8")
            if verb == "GET" and path == "/mcp":
                return await reply("405 Method Not Allowed")
            if verb != "GET" and "application/json" not in headers.get("content-type", ""):
                return await reply("415 Unsupported Media Type")  # keeps plain web forms out
            body = json.loads(raw) if raw else {}
            if path == "/mcp":
                if verb != "POST":
                    return await reply("405 Method Not Allowed")
                out = [r for r in (self.mcp.rpc(m) for m in body) if r] if isinstance(body, list) else self.mcp.rpc(body)
                return await reply("200 OK", json.dumps(out).encode()) if out else await reply("202 Accepted")
            if path.startswith("/api/"):
                out = self.api(verb, path, body if isinstance(body, dict) else {})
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
        server = await asyncio.start_server(self._client, "127.0.0.1", self.port)
        async with server:
            await server.serve_forever()
