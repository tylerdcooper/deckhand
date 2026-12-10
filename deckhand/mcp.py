# SPDX-License-Identifier: AGPL-3.0-or-later
"""The MCP tools agents use to write screens (served by web.py at /mcp).

Agents can read, check, save and show screens; they cannot
approve commands or press keys.
"""
import asyncio
import json
import re

from . import history, render, trust
from .builtins import catalog, strip_catalog

NAME_OK = re.compile(r"^[a-z0-9][a-z0-9_-]{0,39}$")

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
Every saved version is kept, so the owner can undo any change you make."""

TOOLS = [
    {"name": "deck_catalog", "title": "Read the deck's vocabulary",
     "description": "Call this first. Returns the screen file format, every action with its parameters, "
                    "icon and color names, and the audio devices and screens that exist right now.",
     "inputSchema": {"type": "object", "properties": {}}, "annotations": {"readOnlyHint": True}},
    {"name": "deck_list_screens", "title": "List screens",
     "description": "Names and titles of saved screens, which one is showing, and which need approval.",
     "inputSchema": {"type": "object", "properties": {}}, "annotations": {"readOnlyHint": True}},
    {"name": "deck_get_screen", "title": "Read a screen",
     "description": "Return one saved screen's JSON, to edit and save back.",
     "inputSchema": {"type": "object", "properties": {"name": {"type": "string"}}, "required": ["name"]},
     "annotations": {"readOnlyHint": True}},
    {"name": "deck_check_screen", "title": "Check a screen",
     "description": "Validate a screen object without saving it. Returns a list of problems, empty if fine.",
     "inputSchema": {"type": "object", "properties": {"screen": {"type": "object"}}, "required": ["screen"]},
     "annotations": {"readOnlyHint": True}},
    {"name": "deck_save_screen", "title": "Save a screen",
     "description": "Validate and save a screen (creates or replaces the one with the same name) and, "
                    "unless show is false, put it on the deck. Refused if it has problems.",
     "inputSchema": {"type": "object", "properties": {"screen": {"type": "object"}, "show": {"type": "boolean"}},
                     "required": ["screen"]},
     "annotations": {"readOnlyHint": False, "idempotentHint": True}},
    {"name": "deck_home_assistant", "title": "List Home Assistant devices",
     "description": "Entities the deck can control through Home Assistant, with name, area and current state. "
                    "Filter by area (e.g. \"office\"), domain (light, switch, scene, media_player, climate...) "
                    "or a search word. Use the entity ids in ha.* actions.",
     "inputSchema": {"type": "object", "properties": {"area": {"type": "string"}, "domain": {"type": "string"},
                                                      "search": {"type": "string"}}},
     "annotations": {"readOnlyHint": True}},
    {"name": "deck_adafruit_io", "title": "List Adafruit IO feeds",
     "description": "The owner's Adafruit IO feeds, with name, group and latest value. Optionally filter by a "
                    "search word. Use the feed keys in aio.* actions.",
     "inputSchema": {"type": "object", "properties": {"search": {"type": "string"}}},
     "annotations": {"readOnlyHint": True}},
    {"name": "deck_ask", "title": "Ask the owner a question on the deck",
     "description": "Put a short question on the deck's strip with up to 7 answers on its keys, and wait for "
                    "the owner to press one. Use it when you need a decision and they may not be looking at "
                    "you. Returns the answer, or answered: false with an ask id if they have not pressed yet; "
                    "then call deck_ask_result. The question stays up for 15 minutes.",
     "inputSchema": {"type": "object", "properties": {
         "question": {"type": "string", "description": "one short sentence"},
         "options": {"type": "array", "items": {"type": "string"}, "minItems": 1, "maxItems": 7,
                     "description": "answers, one or two words each"},
         "from": {"type": "string", "description": "who is asking, shown above the question"},
         "wait": {"type": "number", "description": "seconds to wait for a press, default 20, at most 300"}},
         "required": ["question", "options"]},
     "annotations": {"readOnlyHint": False}},
    {"name": "deck_ask_result", "title": "Check on a question",
     "description": "Wait again for the answer to a question asked with deck_ask.",
     "inputSchema": {"type": "object", "properties": {"ask": {"type": "string"}, "wait": {"type": "number"}},
                     "required": ["ask"]},
     "annotations": {"readOnlyHint": True}},
    {"name": "deck_screen_history", "title": "List a screen's earlier versions",
     "description": "Earlier versions of a screen, newest first, each with who replaced it and when.",
     "inputSchema": {"type": "object", "properties": {"name": {"type": "string"}}, "required": ["name"]},
     "annotations": {"readOnlyHint": True}},
    {"name": "deck_restore_screen", "title": "Bring back an earlier version",
     "description": "Replace a screen with one of its earlier versions (ids from deck_screen_history). "
                    "The version being replaced is kept too.",
     "inputSchema": {"type": "object", "properties": {"name": {"type": "string"}, "version": {"type": "string"}},
                     "required": ["name", "version"]},
     "annotations": {"readOnlyHint": False}},
    {"name": "deck_show_screen", "title": "Show a screen",
     "description": "Switch the deck to a saved screen.",
     "inputSchema": {"type": "object", "properties": {"name": {"type": "string"}}, "required": ["name"]},
     "annotations": {"readOnlyHint": False, "idempotentHint": True}},
]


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
            seconds = max(0.0, min(300.0, float(seconds if seconds is not None else 20)))
        except (TypeError, ValueError):
            seconds = 20
        try:
            await asyncio.wait_for(ask["event"].wait(), seconds)
        except asyncio.TimeoutError:
            pass
        if ask["state"] == "waiting":
            return {"answered": False, "ask": ask["id"], "next": "still on the deck; call deck_ask_result"}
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
            return history.versions(str(args.get("name")))
        if tool == "deck_restore_screen":
            if not (NAME_OK.match(str(args.get("name"))) and app.restore_screen(args["name"], str(args.get("version")))):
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
                    "home_assistant": {**{k: v for k, v in app.ha.summary().items() if k != "url"},
                                       "next": "call deck_home_assistant to list entities by area, domain or search"},
                    "adafruit_io": {**{k: v for k, v in app.aio.summary().items() if k != "username"},
                                    "next": "call deck_adafruit_io to list feeds"},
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
            if not (isinstance(name, str) and NAME_OK.match(name)):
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

    # --------------------------------------------------------- JSON-RPC
    async def rpc(self, msg):
        method, mid = msg.get("method"), msg.get("id")
        if mid is None:
            return None  # a notification
        if method == "initialize":
            version = (msg.get("params") or {}).get("protocolVersion") or "2025-06-18"
            result = {"protocolVersion": version, "capabilities": {"tools": {}},
                      "serverInfo": {"name": "deckhand", "title": "Deckhand (Stream Deck +)", "version": "0.2.0"},
                      "instructions": "Controls what a Stream Deck + shows. Call deck_catalog first, write a "
                                      "screen as JSON, then deck_save_screen. Screens run on their own after that. "
                                      "deck_ask puts a question to the owner on the deck's keys."}
        elif method == "ping":
            result = {}
        elif method == "tools/list":
            result = {"tools": TOOLS}
        elif method == "tools/call":
            params = msg.get("params") or {}
            try:
                out = await self.call(params.get("name"), params.get("arguments") or {})
                result = {"content": [{"type": "text", "text": json.dumps(out, indent=1)}], "isError": False}
            except Exception as e:
                result = {"content": [{"type": "text", "text": str(e)}], "isError": True}
        else:
            return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32601, "message": f"unknown method {method}"}}
        return {"jsonrpc": "2.0", "id": mid, "result": result}
