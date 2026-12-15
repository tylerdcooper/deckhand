# SPDX-License-Identifier: AGPL-3.0-or-later
"""The MCP tools agents use to write screens (through uffda hub).

Agents can read, check, save and show screens; they cannot
approve commands or press keys.
"""
import asyncio
import json
from pathlib import Path

from . import history, render, trust
from .builtins import catalog, strip_catalog
from .schema import IMAGE_OK as NAME_OK

FORMAT = """A screen is one JSON object:
{
  "screen": "name",                 lowercase letters, digits, - and _
  "title": "Shown in lists",
  "keys":  { "1".."8": KEY },       1-4 top row left to right, 5-8 bottom row
  "knobs": { "1".."4": KNOB },      left to right; each knob owns the strip section above it
  "strip": { "show": STRIP, ... },  optional: one display across the whole strip instead of four sections
  "show_when": WHEN                 optional: the deck moves to this screen by itself, and back afterwards
}
KEY:  { "do": STEPS, "hold": STEPS, "confirm": true, "label": "...", "icon": ICON, "show": "icon" | "icon_label" | "icon_sub" (a big icon alone, or with just the label or just the second line; default shows all), "sub": "small second line",
        "color": COLOR, "style": "plain|solid|dim", "image": IMAGE, ...action params }
KNOB: { "label": "Strip heading", "turn": ACTION, "push": STEPS, "hold": STEPS, "tap": STEPS,
        "swipe_up": STEPS, "swipe_down": STEPS, ...action params }
STEPS is an action name (its params sit beside it on the key), or an object {"do": ACTION, ...params},
or a list of those run in order, e.g. "do": [{"do": "ha.off", "entity": "light.office"}, {"do": "wait",
"seconds": 1}, {"do": "desktop.lock"}]. "hold" runs when the key is held half a second instead of
pressed. "confirm": true makes the key need a one-second hold before "do" runs; use it for anything
that would be annoying to trigger by accident.
WHEN is an object; every condition in it must be true: "agent": "blocked"|"working"|"done" (any coding
agent in that state), "mic_in_use": true (an app is using the microphone, e.g. a call), "media": "playing",
"window": "part of the focused window's app name or title", "ha": {"entity": "...", "state": "..."},
"aio": {"feed": "...", "value": "..."} (an Adafruit IO feed's latest value).
Leave a position out to keep it blank. An action fills in icon, label and live state by itself,
so set label/icon only to override. Keys have two looks: plain (white on black) when off or not
selected, solid (black on a color) when on or selected; actions switch between them from live state.
Keep labels to one or two short words: a key is 120x120 pixels. With a full-width strip, a knob's own
section still appears for two seconds whenever that knob is turned.
A knob with "turn": "pick" and an "id" holds a choice; write {id} in a "cmd" or "url" on the same
screen to use it. Screens that use "run", "items_cmd", "agent.prompt" or "ha.call" do nothing until the
owner approves them, in the app or on the deck itself; say so when you save one.
Recent versions stay on this computer so the owner can undo edits."""

TOOLS = json.loads(Path(__file__).with_name("tools.json").read_text())


class Server:
    def __init__(self, app, port):
        self.app, self.port = app, port

    # ------------------------------------------------------------ tools
    def _approval(self, name, data):
        cmds = trust.commands(data)
        if not cmds or trust.is_approved(name, data):
            return None
        return {"needs_approval": True, "commands": [{"where": w, "cmd": c} for w, c in cmds],
                "how": "The owner approves it in the app (http://localhost:%d, Screens) or by pressing one of "
                       "its locked keys on the deck." % self.port}

    async def _wait(self, ask, seconds):
        try:
            seconds = max(0.0, min(15.0, float(seconds if seconds is not None else 15)))
        except (TypeError, ValueError):
            seconds = 15
        try:
            await asyncio.wait_for(ask["event"].wait(), seconds)
        except asyncio.TimeoutError:
            pass
        if ask["state"] == "waiting":
            return {"answered": False, "ask": ask["id"], "next": "still on the deck; call deckhand_deck_ask_result"}
        return {"answered": ask["state"] == "answered", "answer": ask["answer"], "state": ask["state"]}

    async def call(self, tool, args):
        app = self.app
        if tool == "deck_ask":
            options = args.get("options")
            if not (isinstance(args.get("question"), str) and args["question"].strip()):
                raise ValueError('"question" is needed')
            if not (isinstance(options, list) and 1 <= len(options) <= 7 and all(isinstance(o, str) and o.strip() for o in options)):
                raise ValueError('"options" must be 1 to 7 short answers')
            if len(set(options)) != len(options):
                raise ValueError("each option must be different")
            if not app.deck:
                raise ValueError("the Stream Deck is not plugged in, so nobody can answer there")
            if len([a for a in app.asks.values() if a["state"] == "waiting"]) >= 5:
                raise ValueError("five questions are already waiting on the deck; try again later")
            return await self._wait(app.ask(args["question"].strip()[:200], options, args.get("from")), args.get("wait"))
        if tool == "deck_ask_result":
            ask = app.asks.get(args.get("ask"))
            if not ask:
                raise ValueError("no such question; it may have expired")
            return await self._wait(ask, args.get("wait"))
        if tool == "deck_screen_history":
            name = str(args.get("name"))
            if not NAME_OK.fullmatch(name):
                raise ValueError("invalid screen name")
            return history.versions(name)
        if tool == "deck_restore_screen":
            if not (NAME_OK.fullmatch(str(args.get("name"))) and app.restore_screen(args["name"], str(args.get("version")))):
                raise ValueError("no such version")
            return {"restored": args["name"]}
        if tool == "deck_catalog":
            return {"format": FORMAT, "actions": catalog(), "strips": strip_catalog(), "icons": sorted(render.ICONS),
                    "colors": sorted(render.COLORS), "images": app.images(),
                    "desktops": [n for _, n in app.desktop.desktops],
                    "monitors": [d.label for d in app.desktop.displays],
                    "outputs": [{"name": d.label, "current": d.name == app.audio.default_output}
                                for d in app.audio.outputs],
                    "microphones": [{"name": d.label, "current": d.name == app.audio.default_input}
                                    for d in app.audio.inputs],
                    "agents": app.agents.summary(),
                    "home_assistant": {**{k: v for k, v in app.ha.summary().items() if k not in ("url", "error")},
                                       "next": "call deckhand_deck_home_assistant to list entities by area, domain or search"},
                    "adafruit_io": {**{k: v for k, v in app.aio.summary().items() if k not in ("username", "error")},
                                    "next": "call deckhand_deck_adafruit_io to list feeds"},
                    "screens": [n for n, _ in app.screens]}
        if tool == "deck_list_screens":
            current = app.shown_name()
            return [{"name": n, "title": d.get("title", n), "showing": n == current,
                     "shows_itself": bool(d.get("show_when")),
                     "needs_approval": bool(self._approval(n, d))} for n, d in app.screens]
        if tool == "deck_get_screen":
            for n, d in app.screens:
                if n == args.get("name"):
                    return d
            raise ValueError(f'no screen named "{args.get("name")}"')
        if tool == "deck_check_screen":
            return {"problems": app.check(args.get("screen"))}
        if tool == "deck_save_screen":
            data = args.get("screen")
            problems = app.check(data)
            name = data.get("screen") if isinstance(data, dict) else None
            if not (isinstance(name, str) and NAME_OK.fullmatch(name)):
                problems.insert(0, '"screen" must be a name of lowercase letters, digits, - or _')
            if problems:
                raise ValueError("not saved: " + "; ".join(problems))
            app.save_screen(name, data, show=args.get("show", True), by="agent")
            return {"saved": name, "showing": args.get("show", True), **(self._approval(name, data) or {})}
        if tool == "deck_home_assistant":
            if not app.ha.connected:
                raise ValueError("Home Assistant is not connected; the owner sets it up under Connections in the app")
            return app.ha.entities(args.get("area"), args.get("domain"), args.get("search"))
        if tool == "deck_adafruit_io":
            if not app.aio.feeds:
                raise ValueError("Adafruit IO is not connected; the owner sets it up under Connections in the app")
            return app.aio.list(args.get("search"))
        if tool == "deck_show_screen":
            if args.get("name") not in [n for n, _ in app.screens]:
                raise ValueError(f'no screen named "{args.get("name")}"')
            app.go_to(args["name"])
            app.redraw()
            return {"showing": args["name"]}
        raise ValueError(f"unknown tool {tool}")
