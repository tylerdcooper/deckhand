# SPDX-License-Identifier: AGPL-3.0-or-later
"""The background program: owns the deck, draws the current screen, runs actions."""
import asyncio
import io
import json
import re
import shlex
import shutil
import signal
import sys
import time
import urllib.parse
from pathlib import Path

from . import device, history, render, trust
from .agents import Agents
from .audio import Audio
from .builtins import ACTIONS, STRIPS, catalog
from .desktop import Desktop
from .aio import AdafruitIO
from .ha import HomeAssistant
from .idle import Idle
from .media import Media
from .schema import NEEDS_APPROVAL, PRESS_FIELDS, check_screen, controls, steps

CONFIG_DIR = Path.home() / ".config" / "deckhand"
SCREENS_DIR = CONFIG_DIR / "screens"
BUNDLED = Path(__file__).resolve().parent.parent / "screens"
IMAGES_DIR = CONFIG_DIR / "images"
SWIPE_MIN = 60    # pixels along the strip before a drag counts as a swipe between screens
FLICK_MIN = 25    # pixels up or down inside one section
HOLD = 0.5        # seconds a key is held before its "hold" steps run
CONFIRM = 0.9     # seconds a "confirm" key must be held
SHOW_KNOB = 2.0   # seconds a knob's own section shows over a full-width strip after it moves
ASK_LIFE = 900    # seconds a question waits on the deck
STATE_FILE = CONFIG_DIR / "state.json"
DEFAULTS = {"brightness": 60, "sleep_minutes": 15, "sleep_on_lock": True, "auto_switch": True,
            "on_plug": "last"}   # screen to show when the deck is plugged in: "last" or a screen name


def log(*args):
    print(time.strftime("%H:%M:%S"), *args, flush=True)



def split_warnings(text):
    """claude -p can put notices of its own (like "Warning: this sign-in ends ...") ahead of the
    agent's reply. Keep them apart, so the reply reads as the reply and the notice gets its own line."""
    reply, warnings = [], []
    for line in (text or "").strip().splitlines():
        (warnings if line.lstrip().lower().startswith("warning:") else reply).append(line)
    return "\n".join(reply).strip(), [w.strip() for w in warnings]

class App:
    def __init__(self):
        self.audio = Audio()
        self.media = Media()
        self.agents = Agents()          # replaced in run() when config says "agents": "rex"
        self.ha = HomeAssistant(self._ha_changed)
        self.aio = AdafruitIO(self._ha_changed)
        self.desktop = Desktop(self._ha_changed)
        self.idle = Idle(self._idle_changed)
        self.tray = None
        self.other_decks = []      # names of Elgato devices plugged in that are not a Stream Deck +
        self._plugged = asyncio.Event()
        self._saved_screen = None
        self.timers = {}
        self.overlays = []         # temporary screens (a question, an approval), first one showing
        self.asks = {}
        self.jobs = []             # requests typed into the app's "ask an agent" box
        self.asleep = None         # None, or why the deck is dark: "idle" or "lock"
        self._last_input = time.monotonic()
        self._held, self._hints, self._touched = {}, {}, {}
        self._auto_true, self._auto_from, self._auto_to = None, None, None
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
        self.config = dict(DEFAULTS)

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
            self._auto_from = self._auto_to = None   # you chose a screen: nothing to return to

    def go_to(self, name):
        for i, (n, _) in enumerate(self.screens):
            if name is None or n == name:
                self.page = i
                self._auto_from = self._auto_to = None
                return

    def current(self):
        """What the deck shows now: (name, screen, may it run commands?)."""
        if self.overlays:
            return "", self._overlay_screen(self.overlays[0]), True
        name, data = self.screens[self.page] if self.screens else ("", {})
        return name, data, trust.is_approved(name, data, self._approved)

    def shown_name(self):
        return self.screens[self.page][0] if self.screens else None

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
        if self.deck and not self.asleep:
            try:
                self.deck.set_brightness(percent)
            except OSError:
                pass

    def set_order(self, names):
        self.save_config(order=[str(n) for n in names])
        self.load_screens(force=True)
        self.redraw()

    def _files_for(self, name):
        out = []
        for f in sorted(SCREENS_DIR.glob("*.json")):
            try:
                if (json.loads(f.read_text()).get("screen") or f.stem) == name:
                    out.append(f)
            except (OSError, json.JSONDecodeError, AttributeError):
                pass
        return out

    def delete_screen(self, name):
        for f in self._files_for(name):
            history.keep(name, f.read_text(), "deleted")
            f.unlink()
        self.load_screens(force=True)
        self.redraw()

    def rename_screen(self, old, new):
        """Rename a screen, keeping its approval, its history, its place and keys that point at it."""
        names = [n for n, _ in self.screens]
        if old not in names or new in names:
            return False
        data = dict(dict(self.screens)[old], screen=new)
        for f in self._files_for(old):
            f.unlink()
        (SCREENS_DIR / f"{new}.json").write_text(json.dumps(data, indent=2) + "\n")
        trust.move(old, new)
        if (history.DIR / old).exists() and not (history.DIR / new).exists():
            (history.DIR / old).rename(history.DIR / new)
        self.config["order"] = [new if n == old else n for n in self.config.get("order") or names]
        self.save_config()
        for n, d in self.screens:
            if n == old:
                continue
            hit = False
            for group, _, item in controls(d):
                for field in PRESS_FIELDS[group]:
                    for action, p in steps(item, field):
                        if action == "deck.page" and p.get("screen") == old:
                            p["screen"], hit = new, True
            if hit:
                self._files_for(n)[0].write_text(json.dumps(d, indent=2) + "\n")
        was = self.shown_name() == old
        self.load_screens(force=True)
        if was:
            self.go_to(new)
        self.redraw()
        return True

    def restore_screen(self, name, version):
        data = history.read(name, version)
        if not isinstance(data, dict):
            return False
        data["screen"] = name
        self.save_screen(name, data, show=False, by="restore")
        return True

    # ------------------------------------------------------------ images
    def images(self):
        return sorted(f.stem for f in IMAGES_DIR.glob("*.png")) if IMAGES_DIR.exists() else []

    def save_image(self, name, raw):
        """Store an uploaded picture as a small PNG. Returns a problem, or None."""
        from PIL import Image
        try:
            img = Image.open(io.BytesIO(raw))
            img = img.convert("RGB")
        except Exception:
            return "that file is not a picture this can read"
        img.thumbnail((360, 360))
        IMAGES_DIR.mkdir(parents=True, exist_ok=True)
        img.save(IMAGES_DIR / f"{name}.png", "PNG")
        self._drawn = {}
        self.redraw()
        return None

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
                    [self._segment(knobs.get(str(i + 1))) for i in range(device.KNOBS)],
                    self._wide(data))
        finally:
            self.trusted = was

    def inject(self, ev):
        """An input event from the app instead of the hardware."""
        async def job():
            await self.handle(tuple(ev))
            self.redraw()
        asyncio.create_task(job())

    def save_screen(self, name, data, show=True, by="app"):
        """`by` says who is replacing the old version: app, agent or restore."""
        SCREENS_DIR.mkdir(parents=True, exist_ok=True)
        text = json.dumps(data, indent=2) + "\n"
        files = self._files_for(name)
        target = files[0] if files else SCREENS_DIR / f"{name}.json"
        if files and target.read_text() != text:
            history.keep(name, target.read_text(), by)
        target.write_text(text)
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
        data = self.current()[1]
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
        _, data, trusted = self.current()
        if not trusted:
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
    @staticmethod
    def port():
        try:
            return int(json.loads((CONFIG_DIR / "config.json").read_text()).get("port", 7337))
        except (OSError, json.JSONDecodeError, AttributeError, TypeError, ValueError):
            return 7337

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
        current = self.shown_name()
        auto = (self._auto_from, self._auto_to)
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
        self._auto_from, self._auto_to = auto
        log("screens:", ", ".join(n for n, _ in loaded) or "none")
        return True

    # ---------------------------------------------------------- drawing
    def _key_face(self, item, slot=None):
        if not item or not isinstance(item, dict):
            return {}
        face = {}
        found = steps(item, "do") + steps(item, "hold")
        for name, p in found:
            act = ACTIONS.get(name)
            if act and hasattr(act, "look"):
                face = dict(act.look(self, p))
                break
        else:
            if found and not ACTIONS.get(found[0][0]):
                return {"icon": "question", "label": item.get("label") or str(found[0][0]), "sub": "unknown action",
                        "style": "dim"}
        for f in ("icon", "label", "sub"):
            if f in item:
                face[f] = item[f]
        for f in ("style", "color"):
            if f in item:
                face.setdefault(f, item[f])
        if item.get("image"):
            face = {"image": str(IMAGES_DIR / f"{item['image']}.png"), "label": item.get("label") or "",
                    "style": face.get("style", "plain"), "color": face.get("color")}
        hint = self._hints.get(slot)
        if hint and time.monotonic() < hint[1]:
            face["sub"] = hint[0]
        show = item.get("show") or ("icon" if item.get("icon_only") is True else None)
        if show in ("icon", "icon_label", "icon_sub") and face.get("icon") and not face.get("image"):
            face["show"] = show
        return face

    def _segment(self, item):
        if not item or not isinstance(item, dict):
            return {}
        act = ACTIONS.get(item.get("turn"))
        spec = dict(act.strip(self, item)) if act and hasattr(act, "strip") else {}
        spec["label"] = item.get("label") or (item.get("turn") or "").split(".")[-1].replace("_", " ")
        return spec

    def _wide(self, data):
        """The full-width strip a screen asks for, or None when each knob has its own section."""
        strip = data.get("strip") if isinstance(data, dict) else None
        show = STRIPS.get(strip.get("show")) if isinstance(strip, dict) else None
        return dict(show(self, strip)) if show else None

    def draw(self):
        if not self.deck or self.asleep:
            return
        name, data, self.trusted = self.current()
        keys, knobs = data.get("keys", {}), data.get("knobs", {})
        for i in range(device.KEYS):
            face = self._key_face(keys.get(str(i + 1)), ("key", i))
            if self._drawn.get(("key", i)) != face:
                self.deck.set_key(i, render.key_image(face))
                self._drawn[("key", i)] = face
        wide = self._wide(data)
        if wide is not None:
            now = time.monotonic()
            over = {i: self._segment(knobs.get(str(i + 1))) for i, t in self._touched.items()
                    if now - t < SHOW_KNOB and isinstance(knobs.get(str(i + 1)), dict) and knobs[str(i + 1)].get("turn")
                    and knobs[str(i + 1)]["turn"] != "_overlay"}
            if self._drawn.get("strip") != (wide, over):
                self.deck.set_strip(0, render.strip_image(wide, over))
                self._drawn = {k: v for k, v in self._drawn.items() if not (isinstance(k, tuple) and k[0] == "seg")}
                self._drawn["strip"] = (wide, over)
            return
        self._drawn.pop("strip", None)
        for i in range(device.KNOBS):
            seg = self._segment(knobs.get(str(i + 1)))
            if self._drawn.get(("seg", i)) != seg:
                self.deck.set_strip(i * device.SEG_W, render.segment_image(seg))
                self._drawn[("seg", i)] = seg

    # ----------------------------------------------------------- input
    async def _fire(self, item, field, *args):
        """Run a control's steps for one field. A list of steps runs in the background, in order."""
        if not isinstance(item, dict):
            return
        if field == "turn":
            act = ACTIONS.get(item.get("turn"))
            if act and hasattr(act, "turn"):
                try:
                    await act.turn(self, item, *args)
                except Exception as e:  # one bad action must not take the deck down
                    log(f"{act.name} failed: {e!r}")
            return
        found = steps(item, field)
        if not self.trusted and any(name in NEEDS_APPROVAL for name, _ in found):
            return self.open_approval(self.shown_name())

        async def run():
            for name, p in found:
                act = ACTIONS.get(name)
                if act and hasattr(act, "press"):
                    try:
                        await act.press(self, p)
                    except Exception as e:
                        log(f"{name} failed: {e!r}")
                    self.redraw()
        if len(found) > 1:
            asyncio.create_task(run())
        else:
            await run()

    def _arm(self, slot, delay, item, field, confirm):
        """Start timing a held key. When `delay` passes with it still down, run `field`."""
        held = {"fired": False, "confirm": confirm, "item": item}

        def due():
            held["fired"] = True
            self._hints.pop(slot, None)

            async def job():
                self.trusted = self.current()[2]
                await self._fire(item, field)
                self.redraw()
            asyncio.create_task(job())
        held["timer"] = asyncio.get_running_loop().call_later(delay, due)
        self._held[slot] = held
        if confirm:
            self._hints[slot] = ("keep holding", time.monotonic() + delay)

    def _touch(self, knob):
        self._touched[knob] = time.monotonic()
        asyncio.get_running_loop().call_later(SHOW_KNOB + 0.1, self.redraw)

    async def handle(self, ev):
        kind = ev[0]
        self._last_input = time.monotonic()
        if self.asleep:                       # the first touch only wakes the deck
            if kind in ("turn", "tap") or (kind in ("key", "push") and ev[2]):
                self.wake()
            return
        name, data, self.trusted = self.current()
        keys, knobs = data.get("keys", {}), data.get("knobs", {})
        if kind in ("key", "push"):
            slot = (kind, ev[1])
            item = (keys if kind == "key" else knobs).get(str(ev[1] + 1))
            field = "do" if kind == "key" else "push"
            if kind == "push":
                self._touch(ev[1])
            if ev[2]:
                if not isinstance(item, dict):
                    return
                if item.get("confirm"):
                    self._arm(slot, CONFIRM, item, field, True)
                elif "hold" in item:
                    self._arm(slot, HOLD, item, "hold", False)
                else:
                    await self._fire(item, field)
            else:
                held = self._held.pop(slot, None)
                if held:
                    held["timer"].cancel()
                    if held["confirm"] and not held["fired"]:
                        self._hints[slot] = ("hold to confirm", time.monotonic() + 1.5)
                        asyncio.get_running_loop().call_later(1.6, self.redraw)
                    elif not held["fired"]:
                        await self._fire(held["item"], field)
        elif kind == "turn":
            self._touch(ev[1])
            await self._fire(knobs.get(str(ev[1] + 1)), "turn", ev[2])
        elif kind == "tap":
            await self._fire(knobs.get(str(min(device.KNOBS - 1, ev[1] // device.SEG_W) + 1)), "tap")
        elif kind == "swipe":
            dx, dy = ev[3] - ev[1], ev[4] - ev[2]
            if abs(dx) >= SWIPE_MIN and abs(dx) >= abs(dy):
                if not self.overlays:
                    self.go(+1 if dx < 0 else -1)
            elif abs(dy) >= FLICK_MIN:
                knob = knobs.get(str(min(device.KNOBS - 1, ev[1] // device.SEG_W) + 1))
                await self._fire(knob, "swipe_up" if dy < 0 else "swipe_down")

    # ------------------------------------------- questions and approval
    def _overlay_screen(self, o):
        if o["kind"] == "ask":
            waiting = [x for x in self.overlays if x["kind"] == "ask"]
            keys = {str(i + 1): {"do": "_overlay", "value": opt, "label": opt}
                    for i, opt in enumerate(o["options"])}
            keys["8"] = {"do": "_overlay", "dismiss": True, "icon": "x", "label": "Dismiss"}
            return {"keys": keys, "strip": {"show": "text", "title": o["source"] or "A question for you",
                                            "text": o["question"], "color": "amber",
                                            "detail": f"1 of {len(waiting)}" if len(waiting) > 1 else ""}}
        cmds, at = o["commands"], o["at"]
        ready = len(o["seen"]) == len(cmds)
        keys = {"1": ({"do": "_overlay", "act": "approve", "confirm": True, "icon": "check", "label": "Approve",
                       "sub": "hold", "style": "solid", "color": "green"} if ready else
                      {"icon": "lock", "label": "Approve", "sub": "read all first", "style": "dim"}),
                "8": {"do": "_overlay", "act": "cancel", "icon": "x", "label": "Cancel"}}
        if len(cmds) > 1:
            keys["5"] = {"do": "_overlay", "act": "back", "icon": "back", "label": "Previous"}
            keys["6"] = {"do": "_overlay", "act": "next", "icon": "arrow", "label": "Next"}
        knob = {"turn": "_overlay", "act": "scroll"}
        return {"keys": keys, "knobs": {str(n): knob for n in range(1, 5)},
                "strip": {"show": "text", "title": f"Approve \"{o['name']}\"? {cmds[at][0]}", "text": cmds[at][1],
                          "detail": f"{at + 1} of {len(cmds)}", "color": "orange"}}

    def open_approval(self, name):
        """Show a screen's commands on the deck itself, to approve with a held key."""
        data = dict(self.screens).get(name)
        cmds = trust.commands(data) if data else []
        if cmds and not any(o["kind"] == "approve" for o in self.overlays):
            self.overlays.insert(0, {"kind": "approve", "name": name, "commands": cmds, "at": 0, "seen": {0}})
            self.redraw()

    async def overlay_input(self, p, turned):
        if not self.overlays:
            return
        o = self.overlays[0]
        if o["kind"] == "ask":
            self.answer(o["id"], None if p.get("dismiss") else p.get("value"))
            return
        act, n = p.get("act"), len(o["commands"])
        if act in ("next", "back", "scroll"):
            step = (1 if turned > 0 else -1) if act == "scroll" else (1 if act == "next" else -1)
            o["at"] = max(0, min(n - 1, o["at"] + step))
            o["seen"].add(o["at"])
        elif act == "approve" and len(o["seen"]) == n:
            self.overlays.pop(0)
            self.approve_screen(o["name"])
            log(f'approved "{o["name"]}" on the deck')
        elif act == "cancel":
            self.overlays.pop(0)
        self.redraw()

    def ask(self, question, options, source=""):
        """Put a question on the deck. Returns the ask; its "event" is set once it is settled."""
        ask = {"id": f"q{int(time.time() * 1000)}{len(self.asks)}", "kind": "ask", "question": str(question),
               "options": [str(o) for o in options][:7], "source": str(source or "")[:40], "state": "waiting",
               "answer": None, "created": time.monotonic(), "event": asyncio.Event()}
        self.asks[ask["id"]] = ask
        self.overlays.append(ask)
        if self.asleep == "idle":
            self.wake()
        self.redraw()
        return ask

    def answer(self, ask_id, value, state=None):
        ask = self.asks.get(ask_id)
        if not ask or ask["state"] != "waiting":
            return False
        if value is not None and value not in ask["options"]:
            return False
        ask["answer"], ask["state"] = value, state or ("answered" if value is not None else "dismissed")
        ask["event"].set()
        self.overlays = [o for o in self.overlays if o is not ask]
        self.redraw()
        return True

    # --------------------------------------------------- asking an agent
    def ask_agent(self, text, to):
        """Send a request typed in the app to an agent: a herdr agent by title, or a new Claude."""
        job = {"id": len(self.jobs) + 1, "text": text, "to": to, "state": "running", "output": ""}
        self.jobs = (self.jobs + [job])[-5:]

        async def work():
            try:
                agent = None if to == "claude" else self.agents.find(to)
                if agent:
                    await self.agents.prompt(agent, text + "\n\n(Use the deckhand tools: deck_catalog first, "
                                                          "then deck_save_screen.)")
                    job.update(state="sent", output=f"Sent to {agent.title}. Watch it in herdr.")
                elif to != "claude" or not shutil.which("claude"):
                    job.update(state="failed", output="That agent is not running." if to != "claude"
                               else "The claude command was not found.")
                else:
                    prompt = ("You are changing what a Stream Deck + shows, using the deckhand MCP tools. Call "
                              "deck_catalog first, then make the change with deck_save_screen. Reply with one or "
                              "two plain sentences saying what you did.\n\nRequest: " + text)
                    proc = await asyncio.create_subprocess_exec(
                        "claude", "-p", prompt, "--allowedTools", "mcp__deckhand", cwd=str(Path.home()),
                        stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE,
                        stderr=asyncio.subprocess.PIPE)
                    try:
                        out, err = await asyncio.wait_for(proc.communicate(), 300)
                        reply, warnings = split_warnings(out.decode(errors="replace"))
                        errors, more = split_warnings(err.decode(errors="replace"))
                        warnings += more
                        if proc.returncode and errors:      # a failure explains itself on stderr
                            reply = (reply + "\n" + errors).strip()
                        job.update(state="done" if proc.returncode == 0 else "failed", output=reply[-2000:],
                                   warning=" ".join(dict.fromkeys(warnings))[:600])
                    except asyncio.TimeoutError:
                        proc.kill()
                        job.update(state="failed", output="No answer after five minutes.")
            except Exception as e:
                job.update(state="failed", output=repr(e))
        asyncio.create_task(work())
        return job

    # ----------------------------------- sleep, automatic screens, timers
    def wake(self):
        if self.asleep:
            log("deck awake")
        self.asleep = None
        self._last_input = time.monotonic()
        self._drawn = {}
        if self.deck:
            try:
                self.deck.set_brightness(self.config.get("brightness", 60))
            except OSError:
                pass
        self.redraw()

    def _sleep_check(self):
        try:
            minutes = float(self.config.get("sleep_minutes") or 0)
        except (TypeError, ValueError):
            minutes = 0
        self.idle.watch(minutes * 60)
        locked = self.desktop.locked and self.config.get("sleep_on_lock", True)
        # "Idle" means nobody has touched the deck *or* the computer for that long; when the
        # compositor cannot say, only the deck counts.
        away = self.idle.idle if self.idle.available else True
        idle = bool(minutes) and away and time.monotonic() - self._last_input > minutes * 60
        if self.asleep == "lock" and not locked:
            return self.wake()
        if self.asleep == "idle" and not away:
            return self.wake()                   # you came back to the computer
        if self.asleep or not self.deck:
            return
        why = "lock" if locked else "idle" if idle else None
        if why:
            self.asleep = why
            log("deck asleep:", "the computer is locked" if why == "lock" else f"nothing touched for {minutes:g} minutes")
            try:
                self.deck.set_brightness(0)
            except OSError:
                pass
            self._update_tray()

    def _idle_changed(self):
        self._sleep_check()
        self._wake.set()

    def when(self, rule):
        """Is a screen's "show_when" true right now? Every condition in it must hold."""
        checks = {
            "agent": lambda v: any(a.status == v for a in self.agents.list),
            "mic_in_use": lambda v: bool(self.audio.recording) == bool(v),
            "media": lambda v: self.media.playing,
            "window": lambda v: str(v).lower() in " ".join(self.desktop.window).lower(),
            "ha": lambda v: str((self.ha.get(v.get("entity")) or {}).get("state")) == str(v.get("state")),
            "aio": lambda v: str(self.aio.value(v.get("feed"))).strip().lower() == str(v.get("value")).strip().lower(),
        }
        try:
            return bool(rule) and all(checks[k](v) for k, v in rule.items())
        except (KeyError, AttributeError, TypeError):
            return False

    def _auto_check(self):
        """Move to a screen when its "show_when" becomes true, and back when it stops."""
        true = {n for n, d in self.screens if isinstance(d.get("show_when"), dict) and self.when(d["show_when"])}
        before, self._auto_true = self._auto_true, true
        if before is None or not self.config.get("auto_switch", True):
            return
        names = [n for n, _ in self.screens]
        new = [n for n in names if n in true - before]
        here = self.shown_name()
        if new and new[0] != here:
            came_from = self._auto_from if self._auto_to == here else here
            self.page = names.index(new[0])
            self._auto_from, self._auto_to = came_from, new[0]
        elif self._auto_to and self._auto_to == here and here not in true:
            back = self._auto_from
            self._auto_from = self._auto_to = None
            if back in names:
                self.page = names.index(back)

    def _timer_check(self):
        for name, t in self.timers.items():
            if t["ends"] and time.monotonic() >= t["ends"]:
                t["ends"], t["rang"] = None, time.monotonic()
                if self.asleep == "idle":
                    self.wake()
                asyncio.create_task(asyncio.create_subprocess_exec(
                    "notify-send", "-a", "Deckhand", "-i", "clock", "Timer finished", f"{t['minutes']} minutes are up.",
                    stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL))

    def _ask_check(self):
        now = time.monotonic()
        for ask in list(self.asks.values()):
            if ask["state"] == "waiting" and now - ask["created"] > ASK_LIFE:
                self.answer(ask["id"], None, "expired")
            elif ask["state"] != "waiting" and now - ask["created"] > ASK_LIFE * 2:
                del self.asks[ask["id"]]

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
            for step in (self.media.refresh, self.desktop.refresh, self.load_screens, self._reload_approvals,
                         self.agents.refresh, self._refresh_feeds, self._timer_check, self._ask_check,
                         self._auto_check, self._sleep_check, self._remember_screen):
                try:
                    out = step()
                    if asyncio.iscoroutine(out):
                        await out
                except Exception as e:      # one failing check must not stop the others
                    log(f"{step.__name__} failed: {e!r}")
            self._wake.set()

    def _remember_screen(self):
        """Keep the screen you chose (not one that showed itself) for the next plug-in or restart."""
        name = self.shown_name()
        if name and not self.overlays and not self._auto_to and name != self._saved_screen:
            self._saved_screen = name
            try:
                STATE_FILE.write_text(json.dumps({"screen": name}) + "\n")
            except OSError:
                pass

    def _plug_screen(self):
        want = self.config.get("on_plug") or "last"
        if want == "last":
            try:
                want = json.loads(STATE_FILE.read_text()).get("screen")
            except (OSError, json.JSONDecodeError, AttributeError):
                want = None
        if want in [n for n, _ in self.screens]:
            self.go_to(want)
        self._saved_screen = None          # written again on the next tick

    def _update_tray(self):
        if self.tray:
            self.tray.update(self.deck is not None, self.asleep, self.other_decks)

    def _device_changed(self, action, node):
        self._plugged.set()
        if action == "remove" and self.deck and node == self.deck.path:
            self._gone = True
            self._wake.set()

    def _reload_approvals(self):
        self._approved = trust.load()

    async def _session(self):
        """Run from one plug-in of the deck until it goes away."""
        path, self.other_decks = device.scan()
        if not path:
            self._update_tray()
            return False
        try:
            self.deck = device.Deck(path)
        except PermissionError:
            await asyncio.sleep(1)               # udev may still be granting access to the new device
            self.deck = device.Deck(path)
        self._events, self._gone, self._drawn, self.asleep = [], False, {}, None
        self._last_input = time.monotonic()
        self.deck_info = {"serial": self.deck.serial(), "firmware": self.deck.firmware()}
        log(f"deck connected: {path} serial {self.deck_info['serial']} firmware {self.deck_info['firmware']}")
        self.deck.set_brightness(self.config.get("brightness", 60))
        self.overlays = [o for o in self.overlays if o["kind"] != "approve"]
        self._plug_screen()
        self._update_tray()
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
            self.deck_info = {}
        finally:
            loop.remove_reader(self.deck.fd)
            self.deck.close()
            self.deck = None
            self.asleep = None
            log("deck disconnected")
            self._update_tray()
        return True

    async def run(self):
        self.load_config()
        if self.config.get("agents") == "rex":
            from . import rex
            self.agents = rex.Agents()
        self.load_screens(force=True)
        self.media.refresh()
        self.desktop.refresh()
        loop = asyncio.get_running_loop()
        from .tray import Tray
        self.tray = Tray(self, loop)
        self.desktop.start(loop, [self.tray.setup])
        self._approved = trust.load()
        await self.agents.refresh()
        tasks = [asyncio.create_task(self.audio.watch(self._audio_changed)), asyncio.create_task(self._tick()),
                 asyncio.create_task(self.ha.run()), asyncio.create_task(self.aio.run())]
        port = self.config.get("port", 7337)
        if port:
            from .web import Web
            tasks.append(asyncio.create_task(Web(self, port).serve()))
            log(f"app at http://localhost:{port}  (agents: http://localhost:{port}/mcp)")
        watcher = device.monitor(self._device_changed)
        if watcher:
            loop.add_reader(watcher.fileno(), watcher.drain)
        waiting, refused = False, False
        try:
            while True:
                self._plugged.clear()
                try:
                    found = await self._session()
                    refused = False
                except PermissionError:
                    if not refused:
                        log("no permission to open the deck: run ./install.sh --udev once")
                    found, refused = False, True
                    self.deck_info = {"problem": "permission"}
                if not found and not waiting:
                    others = f" (also plugged in, not supported: {', '.join(self.other_decks)})" if self.other_decks else ""
                    log("waiting for a Stream Deck + to be plugged in" + others)
                waiting = not found
                # udev says at once when a device comes; looking every 15 s covers anything missed
                try:
                    await asyncio.wait_for(self._plugged.wait(), 15 if watcher else 2)
                except asyncio.TimeoutError:
                    pass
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
    if len(sys.argv) > 1 and sys.argv[1] == "open":
        from .launch import open_app
        return open_app(App.port())
    loop = asyncio.new_event_loop()
    app = App()
    task = loop.create_task(app.run())
    app.stop = task.cancel
    for sig in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(sig, task.cancel)
    try:
        loop.run_until_complete(task)
    except asyncio.CancelledError:
        log("stopped")
