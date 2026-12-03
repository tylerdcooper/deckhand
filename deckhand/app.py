"""The background program: owns the deck, draws the current screen, runs actions."""
import asyncio
import json
import re
import shlex
import shutil
import signal
import sys
import time
import urllib.parse
from pathlib import Path

from . import device, render, trust
from .agents import Agents
from .ha import HomeAssistant
from .audio import Audio
from .builtins import ACTIONS, catalog
from .media import Media

CONFIG_DIR = Path.home() / ".config" / "deckhand"
SCREENS_DIR = CONFIG_DIR / "screens"
BUNDLED = Path(__file__).resolve().parent.parent / "screens"
SWIPE_MIN = 60  # pixels along the strip before a drag counts as a swipe


def log(*args):
    print(time.strftime("%H:%M:%S"), *args, flush=True)


def check_screen(data):
    """Return a list of problems with a screen file's contents (empty = fine)."""
    errors = []
    if not isinstance(data, dict):
        return ["the file must hold one JSON object"]
    for group, count, fields in (("keys", device.KEYS, ("do",)), ("knobs", device.KNOBS, ("turn", "push", "tap"))):
        items = data.get(group, {})
        if not isinstance(items, dict):
            errors.append(f'"{group}" must be an object keyed by position')
            continue
        for pos, item in items.items():
            if pos not in [str(n) for n in range(1, count + 1)]:
                errors.append(f'{group} "{pos}": position must be 1 to {count}')
            if not isinstance(item, dict):
                errors.append(f'{group} "{pos}": must be an object')
                continue
            for f in fields:
                name = item.get(f)
                if name is None:
                    continue
                act = ACTIONS.get(name)
                if not act:
                    errors.append(f'{group} "{pos}": unknown action "{name}"')
                elif f == "turn" and not hasattr(act, "turn"):
                    errors.append(f'{group} "{pos}": "{name}" cannot be turned')
                elif f != "turn" and not hasattr(act, "press"):
                    errors.append(f'{group} "{pos}": "{name}" cannot be pressed')
                elif name == "run" and not (isinstance(item.get("cmd"), str) and item["cmd"].strip()):
                    errors.append(f'{group} "{pos}": "run" needs a "cmd"')
                elif name == "open" and not re.match(r"^https?://", str(item.get("url", ""))):
                    errors.append(f'{group} "{pos}": "open" needs a "url" starting with http:// or https://')
                elif name.startswith("ha.") and name != "ha.call" and not re.match(r"^[a-z_]+\.[a-z0-9_]+$", str(item.get("entity", ""))):
                    errors.append(f'{group} "{pos}": "{name}" needs an "entity" like light.office_desk')
                elif name == "ha.call" and not re.match(r"^[a-z_]+\.[a-z0-9_]+$", str(item.get("service", ""))):
                    errors.append(f'{group} "{pos}": "ha.call" needs a "service" like cover.open_cover')
                elif name == "agent.prompt" and not str(item.get("text", "")).strip():
                    errors.append(f'{group} "{pos}": "agent.prompt" needs "text"')
                elif name == "pick":
                    if not isinstance(item.get("id"), str):
                        errors.append(f'{group} "{pos}": "pick" needs an "id"')
                    if not (isinstance(item.get("items"), list) or isinstance(item.get("items_cmd"), str)):
                        errors.append(f'{group} "{pos}": "pick" needs "items" (a list) or "items_cmd"')
    return errors


class App:
    def __init__(self):
        self.audio = Audio()
        self.media = Media()
        self.agents = Agents()
        self.ha = HomeAssistant(self._ha_changed)
        self.trusted = True        # may the screen being shown run commands?
        self._approved = {}
        self._running = set()
        self._flash = {}
        self._feeds = {}
        self.deck = None
        self.deck_info = {}
        self.screens = []          # list of (name, data)
        self.page = 0
        self._cursors = {}
        self._drawn = {}
        self._stamp = None
        self._wake = asyncio.Event()
        self._audio_stale = True
        self._gone = False
        self.config = {"brightness": 60}

    # ------------------------------------------------- helpers for actions
    def cursor(self, name, n, current=None, values=None):
        """Index into a list an action is browsing; starts on `current` if given."""
        if name not in self._cursors and values and current in values:
            self._cursors[name] = values.index(current)
        i = self._cursors.get(name, 0)
        return max(0, min(n - 1, i)) if n else 0

    def move_cursor(self, name, step, n, wrap=False):
        if not n:
            return
        i = self.cursor(name, n) + step
        self._cursors[name] = i % n if wrap else max(0, min(n - 1, i))

    def go(self, step):
        if self.screens:
            self.page = (self.page + step) % len(self.screens)

    def go_to(self, name):
        for i, (n, _) in enumerate(self.screens):
            if name is None or n == name:
                self.page = i
                return

    def check(self, data):
        return check_screen(data)

    def redraw(self):
        self._wake.set()

    def save_config(self, **changes):
        self.config.update(changes)
        CONFIG_DIR.mkdir(parents=True, exist_ok=True)
        (CONFIG_DIR / "config.json").write_text(json.dumps(self.config, indent=2) + "\n")

    def set_brightness(self, percent):
        percent = max(5, min(100, int(percent)))
        self.save_config(brightness=percent)
        if self.deck:
            try:
                self.deck.set_brightness(percent)
            except OSError:
                pass

    def set_order(self, names):
        self.save_config(order=[str(n) for n in names])
        self.load_screens(force=True)
        self.redraw()

    def delete_screen(self, name):
        for f in SCREENS_DIR.glob("*.json"):
            try:
                if (json.loads(f.read_text()).get("screen") or f.stem) == name:
                    f.unlink()
            except (OSError, json.JSONDecodeError, AttributeError):
                pass
        self.load_screens(force=True)
        self.redraw()

    def approve_screen(self, name):
        for n, data in self.screens:
            if n == name:
                trust.approve(name, data)
                self._approved = trust.load()
                self.redraw()
                return True
        return False

    def faces(self, name, data):
        """Key faces and strip sections a screen would show right now (saved or not)."""
        data = data if isinstance(data, dict) else {}
        keys = data.get("keys") if isinstance(data.get("keys"), dict) else {}
        knobs = data.get("knobs") if isinstance(data.get("knobs"), dict) else {}
        was, self.trusted = self.trusted, trust.is_approved(name, data, self._approved)
        try:
            return ([self._key_face(keys.get(str(i + 1))) for i in range(device.KEYS)],
                    [self._segment(knobs.get(str(i + 1))) for i in range(device.KNOBS)])
        finally:
            self.trusted = was

    def inject(self, ev):
        """An input event from the app instead of the hardware."""
        async def job():
            await self.handle(tuple(ev))
            self.redraw()
        asyncio.create_task(job())

    def save_screen(self, name, data, show=True):
        SCREENS_DIR.mkdir(parents=True, exist_ok=True)
        (SCREENS_DIR / f"{name}.json").write_text(json.dumps(data, indent=2) + "\n")
        self.load_screens(force=True)
        if show:
            self.go_to(name)
        self.redraw()

    # ----------------------------------------------- pick, run and open
    @staticmethod
    def _items(raw):
        out = []
        for it in raw if isinstance(raw, list) else []:
            if isinstance(it, dict):
                value = next((it[k] for k in ("value", "number", "id", "name", "label") if k in it), None)
                if value is not None:
                    out.append({"value": str(value), "label": str(it.get("label", value)),
                                "detail": str(it.get("detail") or it.get("title") or "")})
            elif it not in (None, ""):
                out.append({"value": str(it), "label": str(it), "detail": ""})
        return out

    def items_for(self, p):
        if isinstance(p.get("items"), list):
            return self._items(p["items"])
        return self._feeds.get(p.get("items_cmd"), (0, []))[1]

    def _values(self):
        """What each pick knob on the current screen is set to, by id."""
        data = self.screens[self.page][1] if self.screens else {}
        out = {}
        for p in data.get("knobs", {}).values():
            if isinstance(p, dict) and p.get("turn") == "pick":
                items = self.items_for(p)
                if items:
                    out[str(p.get("id"))] = items[self.cursor("pick:" + str(p.get("id")), len(items))]["value"]
        return out

    def fill(self, text, quote):
        values = self._values()
        return re.sub(r"\{([A-Za-z0-9_-]+)\}",
                      lambda m: quote(values[m.group(1)]) if m.group(1) in values else m.group(0), str(text))

    def is_running(self, p):
        return id(p) in self._running

    def flash_for(self, p):
        text, until = self._flash.get(id(p), ("", 0))
        return text if time.monotonic() < until else ""

    async def _shell(self, cmd, timeout=60):
        proc = await asyncio.create_subprocess_exec(
            "bash", "-c", cmd, cwd=str(Path.home()), stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT)
        try:
            out, _ = await asyncio.wait_for(proc.communicate(), timeout)
        except asyncio.TimeoutError:
            proc.kill()
            return 124, "timed out"
        return proc.returncode, out.decode(errors="replace")

    def run_command(self, p):
        cmd = self.fill(p.get("cmd", ""), shlex.quote)

        async def job():
            self._running.add(id(p))
            self.redraw()
            code, out = await self._shell(cmd)
            log(f"run [{code}] {cmd}" + (f"\n{out.strip()[-800:]}" if out.strip() else ""))
            self._running.discard(id(p))
            self._flash[id(p)] = ("done" if code == 0 else "failed", time.monotonic() + 2.5)
            self.redraw()
        asyncio.create_task(job())

    def open_link(self, p):
        url = self.fill(p.get("url", ""), lambda v: urllib.parse.quote(v, safe=""))
        if re.match(r"^https?://", url):
            asyncio.create_task(asyncio.create_subprocess_exec(
                "xdg-open", url, stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL))

    def _refresh_feeds(self):
        """Re-run list commands for the pick knobs on the screen being shown."""
        data = self.screens[self.page][1] if self.screens else {}
        if not self.trusted:
            return
        for p in data.get("knobs", {}).values():
            cmd = p.get("items_cmd") if isinstance(p, dict) else None
            if not cmd:
                continue
            try:
                every = max(5, float(p.get("every", 60)))
            except (TypeError, ValueError):
                every = 60
            last = self._feeds.get(cmd, (None, []))[0]
            if last is not None and time.monotonic() - last < every:
                continue
            self._feeds[cmd] = (time.monotonic(), self._feeds.get(cmd, (0, []))[1])

            async def job(cmd=cmd):
                code, out = await self._shell(cmd, 30)
                try:
                    raw = json.loads(out)
                except json.JSONDecodeError:
                    raw = [l.strip() for l in out.splitlines() if l.strip()]
                if code == 0:
                    self._feeds[cmd] = (time.monotonic(), self._items(raw))
                else:
                    log(f"list command failed [{code}] {cmd}\n{out.strip()[-400:]}")
                self.redraw()
            asyncio.create_task(job())

    # ---------------------------------------------------------- screens
    def load_config(self):
        try:
            self.config.update(json.loads((CONFIG_DIR / "config.json").read_text()))
        except (OSError, json.JSONDecodeError):
            pass

    def load_screens(self, force=False):
        if not SCREENS_DIR.exists():
            SCREENS_DIR.mkdir(parents=True)
            for f in sorted(BUNDLED.glob("*.json")):
                shutil.copy(f, SCREENS_DIR / f.name)
            log("created", SCREENS_DIR)
        files = sorted(SCREENS_DIR.glob("*.json"))
        stamp = [(f.name, f.stat().st_mtime_ns) for f in files]
        if stamp == self._stamp and not force:
            return False
        self._stamp = stamp
        current = self.screens[self.page][0] if self.screens else None
        loaded = []
        for f in files:
            try:
                data = json.loads(f.read_text())
            except (OSError, json.JSONDecodeError) as e:
                log(f"{f.name}: not valid JSON ({e})")
                continue
            for problem in check_screen(data):
                log(f"{f.name}: {problem}")
            if isinstance(data, dict):
                loaded.append((data.get("screen") or f.stem, data))
        order = self.config.get("order") or ["home"]
        loaded.sort(key=lambda s: (order.index(s[0]) if s[0] in order else len(order), s[0]))
        self.screens = loaded
        self.page = 0
        self.go_to(current) if current in [n for n, _ in loaded] else None
        log("screens:", ", ".join(n for n, _ in loaded) or "none")
        return True

    # ---------------------------------------------------------- drawing
    def _key_face(self, item):
        if not item or not isinstance(item, dict):
            return {}
        name = item.get("do")
        act = ACTIONS.get(name)
        if name and not act:
            return {"icon": "question", "label": item.get("label") or name, "sub": "unknown action", "style": "dim"}
        face = dict(act.look(self, item)) if act and hasattr(act, "look") else {}
        for f in ("icon", "label", "sub"):
            if f in item:
                face[f] = item[f]
        for f in ("style", "color"):
            if f in item:
                face.setdefault(f, item[f])
        return face

    def _segment(self, item):
        if not item or not isinstance(item, dict):
            return {}
        act = ACTIONS.get(item.get("turn"))
        spec = dict(act.strip(self, item)) if act and hasattr(act, "strip") else {}
        spec["label"] = item.get("label") or (item.get("turn") or "").split(".")[-1].replace("_", " ")
        return spec

    def draw(self):
        if not self.deck:
            return
        name, data = self.screens[self.page] if self.screens else ("", {})
        self.trusted = trust.is_approved(name, data, self._approved)
        keys, knobs = data.get("keys", {}), data.get("knobs", {})
        for i in range(device.KEYS):
            face = self._key_face(keys.get(str(i + 1)))
            if self._drawn.get(("key", i)) != face:
                self.deck.set_key(i, render.key_image(face))
                self._drawn[("key", i)] = face
        for i in range(device.KNOBS):
            seg = self._segment(knobs.get(str(i + 1)))
            if self._drawn.get(("seg", i)) != seg:
                self.deck.set_strip(i * device.SEG_W, render.segment_image(seg))
                self._drawn[("seg", i)] = seg

    # ----------------------------------------------------------- input
    async def _fire(self, item, field, *args):
        act = ACTIONS.get((item or {}).get(field))
        method = "turn" if field == "turn" else "press"
        if act and hasattr(act, method):
            try:
                await getattr(act, method)(self, item, *args)
            except Exception as e:  # one bad action must not take the deck down
                log(f"{act.name} failed: {e!r}")

    async def handle(self, ev):
        name, data = self.screens[self.page] if self.screens else ("", {})
        self.trusted = trust.is_approved(name, data, self._approved)
        keys, knobs = data.get("keys", {}), data.get("knobs", {})
        kind = ev[0]
        if kind == "key" and ev[2]:
            await self._fire(keys.get(str(ev[1] + 1)), "do")
        elif kind == "push" and ev[2]:
            await self._fire(knobs.get(str(ev[1] + 1)), "push")
        elif kind == "turn":
            await self._fire(knobs.get(str(ev[1] + 1)), "turn", ev[2])
        elif kind == "tap":
            await self._fire(knobs.get(str(min(device.KNOBS - 1, ev[1] // device.SEG_W) + 1)), "tap")
        elif kind == "swipe" and abs(ev[3] - ev[1]) >= SWIPE_MIN:
            self.go(+1 if ev[3] < ev[1] else -1)

    # ------------------------------------------------------------ loops
    def _on_readable(self):
        try:
            self._events.extend(self.deck.read_events())
        except OSError:
            self._gone = True
        self._wake.set()

    def _ha_changed(self):
        self._wake.set()

    def _audio_changed(self):
        self._audio_stale = True
        self._wake.set()

    async def _tick(self):
        while True:
            await asyncio.sleep(1)
            self.media.refresh()
            self.load_screens()
            self._approved = trust.load()
            await self.agents.refresh()
            self._refresh_feeds()
            self._wake.set()

    async def _session(self):
        """Run from one plug-in of the deck until it goes away."""
        path = device.find_path()
        if not path:
            return False
        self.deck = device.Deck(path)
        self._events, self._gone, self._drawn = [], False, {}
        self.deck_info = {"serial": self.deck.serial(), "firmware": self.deck.firmware()}
        log(f"deck connected: {path} serial {self.deck_info['serial']} firmware {self.deck_info['firmware']}")
        self.deck.set_brightness(self.config.get("brightness", 60))
        loop = asyncio.get_running_loop()
        loop.add_reader(self.deck.fd, self._on_readable)
        try:
            self._audio_stale = True
            self._wake.set()
            while not self._gone:
                await self._wake.wait()
                self._wake.clear()
                events, self._events = self._events, []
                for ev in events:
                    await self.handle(ev)
                if self._audio_stale:
                    self._audio_stale = False
                    await self.audio.refresh()
                self.draw()
        except OSError as e:
            log(f"deck error: {e}")
        finally:
            loop.remove_reader(self.deck.fd)
            self.deck.close()
            self.deck = None
            log("deck disconnected")
        return True

    async def run(self):
        self.load_config()
        self.load_screens(force=True)
        self.media.refresh()
        self._approved = trust.load()
        await self.agents.refresh()
        tasks = [asyncio.create_task(self.audio.watch(self._audio_changed)), asyncio.create_task(self._tick()),
                 asyncio.create_task(self.ha.run())]
        port = self.config.get("port", 7337)
        if port:
            from .web import Web
            tasks.append(asyncio.create_task(Web(self, port).serve()))
            log(f"app at http://localhost:{port}  (agents: http://localhost:{port}/mcp)")
        waiting = False
        try:
            while True:
                try:
                    found = await self._session()
                except PermissionError:
                    log("no permission to open the deck; check udev access for this user")
                    found = False
                if not found and not waiting:
                    log("waiting for a Stream Deck + to be plugged in")
                waiting = not found
                await asyncio.sleep(2)
        finally:
            for t in tasks:
                t.cancel()


def approve_cli(args):
    """List screens waiting for approval, or approve one after showing its commands."""
    screens = {}
    for f in sorted(SCREENS_DIR.glob("*.json")):
        try:
            data = json.loads(f.read_text())
            screens[data.get("screen") or f.stem] = data
        except (OSError, json.JSONDecodeError):
            pass
    if not args:
        waiting = [n for n, d in screens.items() if not trust.is_approved(n, d)]
        print("Waiting for approval: " + (", ".join(waiting) if waiting else "nothing"))
        return
    name = args[0]
    if name not in screens:
        sys.exit(f'no screen named "{name}"')
    cmds = trust.commands(screens[name])
    if not cmds:
        print(f'"{name}" runs no commands, so it needs no approval.')
        return
    print(f'Screen "{name}" will be able to run these on this computer:\n')
    for where, cmd in cmds:
        print(f"  {where}:\n      {cmd}")
    if input("\nApprove? Type yes: ").strip().lower() != "yes":
        sys.exit("not approved")
    trust.approve(name, screens[name])
    print("approved")


def main():
    if "--catalog" in sys.argv:
        print(json.dumps(catalog(), indent=2))
        return
    if len(sys.argv) > 1 and sys.argv[1] == "approve":
        return approve_cli(sys.argv[2:])
    if "--check" in sys.argv:
        path = Path(sys.argv[sys.argv.index("--check") + 1])
        problems = check_screen(json.loads(path.read_text()))
        print("\n".join(problems) or "ok")
        sys.exit(1 if problems else 0)
    loop = asyncio.new_event_loop()
    task = loop.create_task(App().run())
    for sig in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(sig, task.cancel)
    try:
        loop.run_until_complete(task)
    except asyncio.CancelledError:
        log("stopped")
