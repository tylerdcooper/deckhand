"""The MCP tools agents use to write screens (served by web.py at /mcp).

Agents can read, check, save and show screens; they cannot
approve commands or press keys.
"""
import json
import re

from . import render, trust
from .builtins import catalog

NAME_OK = re.compile(r"^[a-z0-9][a-z0-9_-]{0,39}$")

FORMAT = """A screen is one JSON object:
{
  "screen": "name",                 lowercase letters, digits, - and _
  "title": "Shown in lists",
  "keys":  { "1".."8": KEY },       1-4 top row left to right, 5-8 bottom row
  "knobs": { "1".."4": KNOB }       left to right; each knob owns the strip section above it
}
KEY:  { "do": ACTION, "label": "...", "icon": ICON, "sub": "small second line",
        "color": COLOR, "style": "plain|solid|dim", ...action params }
KNOB: { "label": "Strip heading", "turn": ACTION, "push": ACTION, "tap": ACTION, ...action params }
Leave a position out to keep it blank. An action fills in icon, label and live state by itself,
so set label/icon only to override. Keys have two looks: plain (white on black) when off or not
selected, solid (black on a color) when on or selected; actions switch between them from live state. Keep labels to one or two short words: a key is 120x120 pixels.
A knob with "turn": "pick" and an "id" holds a choice; write {id} in a "cmd" or "url" on the same
screen to use it. Screens that use "run", "items_cmd", "agent.prompt" or "ha.call" do nothing until the owner approves them
on their computer; say so when you save one."""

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
                "how": f"The owner must run:  python3 -m deckhand approve {name}"}

    def call(self, tool, args):
        app = self.app
        if tool == "deck_catalog":
            return {"format": FORMAT, "actions": catalog(), "icons": sorted(render.ICONS),
                    "colors": sorted(render.COLORS),
                    "outputs": [{"name": d.label, "current": d.name == app.audio.default_output}
                                for d in app.audio.outputs],
                    "microphones": [{"name": d.label, "current": d.name == app.audio.default_input}
                                    for d in app.audio.inputs],
                    "agents": app.agents.summary(),
                    "home_assistant": {**{k: v for k, v in app.ha.summary().items() if k != "url"},
                                       "next": "call deck_home_assistant to list entities by area, domain or search"},
                    "screens": [n for n, _ in app.screens]}
        if tool == "deck_list_screens":
            current = app.screens[app.page][0] if app.screens else None
            return [{"name": n, "title": d.get("title", n), "showing": n == current,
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
            app.save_screen(name, data, show=args.get("show", True))
            return {"saved": name, "showing": args.get("show", True), **(self._approval(name, data) or {})}
        if tool == "deck_home_assistant":
            if not app.ha.connected:
                raise ValueError("Home Assistant is not connected; the owner sets it up under Connections in the app")
            return app.ha.entities(args.get("area"), args.get("domain"), args.get("search"))
        if tool == "deck_show_screen":
            if args.get("name") not in [n for n, _ in app.screens]:
                raise ValueError(f'no screen named "{args.get("name")}"')
            app.go_to(args["name"])
            app.redraw()
            return {"showing": args["name"]}
        raise ValueError(f"unknown tool {tool}")

    # --------------------------------------------------------- JSON-RPC
    def rpc(self, msg):
        method, mid = msg.get("method"), msg.get("id")
        if mid is None:
            return None  # a notification
        if method == "initialize":
            version = (msg.get("params") or {}).get("protocolVersion") or "2025-06-18"
            result = {"protocolVersion": version, "capabilities": {"tools": {}},
                      "serverInfo": {"name": "deckhand", "title": "Deckhand (Stream Deck +)", "version": "0.1.0"},
                      "instructions": "Controls what a Stream Deck + shows. Call deck_catalog first, write a "
                                      "screen as JSON, then deck_save_screen. Screens run on their own after that."}
        elif method == "ping":
            result = {}
        elif method == "tools/list":
            result = {"tools": TOOLS}
        elif method == "tools/call":
            params = msg.get("params") or {}
            try:
                out = self.call(params.get("name"), params.get("arguments") or {})
                result = {"content": [{"type": "text", "text": json.dumps(out, indent=1)}], "isError": False}
            except Exception as e:
                result = {"content": [{"type": "text", "text": str(e)}], "isError": True}
        else:
            return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32601, "message": f"unknown method {method}"}}
        return {"jsonrpc": "2.0", "id": mid, "result": result}
