# SPDX-License-Identifier: AGPL-3.0-or-later
"""Built-in actions a screen file can name.

An action may implement any of:
  look(app, p)          -> key face fields (icon, label, sub, style, color) from live state
  strip(app, p)         -> strip section fields (value, detail, level, color) from live state
  async press(app, p)   -> a key press, knob push or strip tap
  async turn(app, p, d) -> a knob turn; d is signed clicks (bigger when spun fast)

`p` is the key's or knob's own JSON object, so extra fields there are the action's parameters.
"""

import asyncio
import time

from . import render

ACTIONS = {}
STRIPS = {}     # whole-strip displays a screen can name in "strip": {"show": ...}


def action(name, doc, params=None, use="key"):
    def register(cls):
        cls.name, cls.doc, cls.params, cls.use = name, doc, params or {}, use
        ACTIONS[name] = cls()
        return cls
    return register


def catalog():
    """What an agent reads to learn the vocabulary."""
    return [{"action": a.name, "use": a.use, "does": a.doc, "params": a.params,
             **({"domains": a.domains} if hasattr(a, "domains") else {})}
            for a in sorted(ACTIONS.values(), key=lambda a: a.name) if not a.name.startswith("_")]


def strip_catalog():
    return [{"show": name, "does": fn.__doc__} for name, fn in sorted(STRIPS.items())]


def wide(name):
    def register(fn):
        STRIPS[name] = fn
        return fn
    return register


def _step(p, default=2):
    try:
        return max(1, int(p.get("step", default)))
    except (TypeError, ValueError):
        return default


def _level_strip(dev, p, fallback):
    if not dev:
        return {"value": "None", "detail": fallback, "level": 0, "color": "dim"}
    if dev.muted:
        return {"value": "Muted", "detail": dev.label, "level": dev.volume / 100, "color": "red"}
    return {"value": f"{dev.volume}%", "detail": dev.label, "level": dev.volume / 100,
            "color": p.get("color", "amber")}


# ---------------------------------------------------------------- audio: output

@action("audio.volume", "Turn: volume of the current output. Shows level and device name.",
        {"step": "percent per click, default 2", "color": "bar color"}, use="knob turn")
class Volume:
    def strip(self, app, p):
        return _level_strip(app.audio.output(), p, "No output")

    async def turn(self, app, p, d):
        await app.audio.change_output_volume(d * _step(p))


@action("audio.mute", "Mute or unmute the current output.", use="key, knob push")
class Mute:
    def look(self, app, p):
        dev = app.audio.output()
        if dev and dev.muted:
            return {"icon": "speaker-off", "label": "Muted", "style": "solid", "color": "red"}
        return {"icon": "speaker", "label": "Sound on"}

    async def press(self, app, p):
        await app.audio.toggle_output_mute()


@action("audio.output", "Switch sound to one output. The key lights up while it is the current one.",
        {"device": "part of the output's name, e.g. \"JBL\"", "color": "color when current"}, use="key")
class Output:
    def look(self, app, p):
        dev = app.audio.output(p.get("device"))
        if not dev:
            return {"icon": "speaker", "label": p.get("device") or "Output", "sub": "not found", "style": "dim"}
        face = {"icon": "speaker", "label": dev.label, "sub": f"{dev.volume}%"}
        if dev.name == app.audio.default_output:
            face.update(style="solid", color=p.get("color", "amber"))
        return face

    async def press(self, app, p):
        dev = app.audio.output(p.get("device"))
        if dev:
            await app.audio.use_output(dev)


@action("audio.browse_outputs", "Turn: step through outputs without switching. Pair with audio.use_output.",
        use="knob turn")
class BrowseOutputs:
    def strip(self, app, p):
        devs = app.audio.outputs
        if not devs:
            return {"value": "None", "detail": "No outputs", "color": "dim"}
        dev = devs[app.cursor("outputs", len(devs), app.audio.default_output, [d.name for d in devs])]
        current = dev.name == app.audio.default_output
        return {"value": dev.label, "detail": "in use" if current else "push to use",
                "color": p.get("color", "amber") if current else "white"}

    async def turn(self, app, p, d):
        app.move_cursor("outputs", 1 if d > 0 else -1, len(app.audio.outputs))


@action("audio.use_output", "Switch sound to the output chosen with audio.browse_outputs.", use="knob push")
class UseOutput:
    async def press(self, app, p):
        devs = app.audio.outputs
        if devs:
            await app.audio.use_output(devs[app.cursor("outputs", len(devs))])


# ----------------------------------------------------------------- audio: input

@action("audio.mic_gain", "Turn: input level of the current microphone.",
        {"step": "percent per click, default 2", "color": "bar color"}, use="knob turn")
class MicGain:
    def strip(self, app, p):
        return _level_strip(app.audio.input(), {"color": p.get("color", "blue")}, "No microphone")

    async def turn(self, app, p, d):
        await app.audio.change_input_volume(d * _step(p))


@action("audio.mic_mute", "Mute or unmute the current microphone. Red while muted.", use="key, knob push")
class MicMute:
    def look(self, app, p):
        dev = app.audio.input()
        if not dev:
            return {"icon": "mic-off", "label": "No mic", "style": "dim"}
        if dev.muted:
            return {"icon": "mic-off", "label": "Muted", "sub": "tap to unmute", "style": "solid", "color": "red"}
        return {"icon": "mic", "label": "Mic live", "sub": "tap to mute"}

    async def press(self, app, p):
        await app.audio.toggle_input_mute()


@action("audio.input", "Switch to one microphone. The key lights up while it is the current one.",
        {"device": "part of the microphone's name", "color": "color when current"}, use="key")
class Input:
    def look(self, app, p):
        dev = app.audio.input(p.get("device"))
        if not dev:
            return {"icon": "mic", "label": p.get("device") or "Input", "sub": "not found", "style": "dim"}
        face = {"icon": "mic", "label": dev.label}
        if dev.name == app.audio.default_input:
            face.update(style="solid", color=p.get("color", "blue"))
        return face

    async def press(self, app, p):
        dev = app.audio.input(p.get("device"))
        if dev:
            await app.audio.use_input(dev)


@action("audio.next_input", "Switch to the next microphone. Shows the current microphone.", use="key, knob push")
class NextInput:
    def look(self, app, p):
        current = app.audio.input()
        return {"icon": "mic", "label": "Input", "sub": current.label if current else "No mic",
                "style": "plain" if app.audio.inputs else "dim"}

    async def press(self, app, p):
        devices = app.audio.inputs
        if devices:
            current = next((i for i, dev in enumerate(devices) if dev.name == app.audio.default_input), -1)
            await app.audio.use_input(devices[(current + 1) % len(devices)])


@action("audio.browse_inputs", "Turn: step through microphones without switching. Pair with audio.use_input.",
        use="knob turn")
class BrowseInputs:
    def strip(self, app, p):
        devs = app.audio.inputs
        if not devs:
            return {"value": "None", "detail": "No microphones", "color": "dim"}
        dev = devs[app.cursor("inputs", len(devs), app.audio.default_input, [d.name for d in devs])]
        current = dev.name == app.audio.default_input
        return {"value": dev.label, "detail": "in use" if current else "push to use",
                "color": p.get("color", "blue") if current else "white"}

    async def turn(self, app, p, d):
        app.move_cursor("inputs", 1 if d > 0 else -1, len(app.audio.inputs))


@action("audio.use_input", "Switch to the microphone chosen with audio.browse_inputs.", use="knob push")
class UseInput:
    async def press(self, app, p):
        devs = app.audio.inputs
        if devs:
            await app.audio.use_input(devs[app.cursor("inputs", len(devs))])


# ------------------------------------------------------------------ audio: apps

@action("audio.app_volume", "Turn: volume of one app that is playing sound. Pair with audio.next_app.",
        {"step": "percent per click, default 2"}, use="knob turn")
class AppVolume:
    def strip(self, app, p):
        apps = app.audio.apps
        if not apps:
            return {"value": "Quiet", "detail": "Nothing playing", "level": 0, "color": "dim"}
        i = app.cursor("apps", len(apps))
        a = apps[i]
        return {"value": f"{a.label} {a.volume}%", "detail": f"{i + 1} of {len(apps)} playing",
                "level": a.volume / 100, "color": p.get("color", "white")}

    async def turn(self, app, p, d):
        apps = app.audio.apps
        if apps:
            await app.audio.change_app_volume(apps[app.cursor("apps", len(apps))], d * _step(p))


@action("audio.next_app", "Move audio.app_volume to the next app playing sound.", use="knob push")
class NextApp:
    async def press(self, app, p):
        app.move_cursor("apps", 1, len(app.audio.apps), wrap=True)


# ------------------------------------------------------------------------ media

@action("media.play_pause", "Play or pause the active media player.", use="key, knob push")
class PlayPause:
    def look(self, app, p):
        m = app.media
        if not m.player:
            return {"icon": "play", "label": "Play", "sub": "no player", "style": "dim"}
        return {"icon": "pause" if m.playing else "play", "label": "Pause" if m.playing else "Play",
                "sub": m.label}

    async def press(self, app, p):
        app.media.call("PlayPause")
        app.media.playing = not app.media.playing


@action("media.next", "Skip to the next track.", use="key")
class Next:
    def look(self, app, p):
        return {"icon": "next", "label": "Next", "style": "plain" if app.media.player else "dim"}

    async def press(self, app, p):
        app.media.call("Next")


@action("media.previous", "Go back to the previous track.", use="key")
class Previous:
    def look(self, app, p):
        return {"icon": "previous", "label": "Previous", "style": "plain" if app.media.player else "dim"}

    async def press(self, app, p):
        app.media.call("Previous")


# ------------------------------------------------------------------------- deck

@action("deck.next_page", "Show the next screen.", use="key, knob push")
class NextPage:
    def look(self, app, p):
        return {"icon": "pages", "label": "Pages"}

    async def press(self, app, p):
        app.go(+1)


@action("deck.page", "Show one screen by name.", {"screen": "the screen's name"}, use="key, knob push")
class Page:
    def look(self, app, p):
        return {"icon": "arrow", "label": p.get("screen") or "Page"}

    async def press(self, app, p):
        app.go_to(p.get("screen"))


@action("deck.home", "Show the first screen.", use="key, knob push")
class Home:
    def look(self, app, p):
        return {"icon": "home", "label": "Home"}

    async def press(self, app, p):
        app.go_to(None)


# ------------------------------------------------------------- pick, run, open

@action("pick", "Turn: choose one item from a list. The choice fills {id} in run and open on the same screen.",
        {"id": "name used as {id} elsewhere on the screen",
         "items": "list of strings, or of objects with label, value and detail",
         "items_cmd": "instead of items: a command printing one item per line or a JSON list (needs approval)",
         "every": "seconds between re-runs of items_cmd, default 60"}, use="knob turn")
class Pick:
    def strip(self, app, p):
        items = app.items_for(p)
        if not items:
            waiting = p.get("items_cmd") and not app.trusted
            return {"value": "Locked" if waiting else "Empty", "color": "orange" if waiting else "dim",
                    "detail": "needs approval" if waiting else "no items"}
        i = app.cursor("pick:" + str(p.get("id")), len(items))
        it = items[i]
        return {"value": it["label"], "detail": it.get("detail") or f"{i + 1} of {len(items)}",
                "level": (i + 1) / len(items), "color": p.get("color", "blue")}

    async def turn(self, app, p, d):
        app.move_cursor("pick:" + str(p.get("id")), 1 if d > 0 else -1, len(app.items_for(p)))


@action("run", "Run a shell command on this computer. The screen needs the owner's approval first.",
        {"cmd": "the command; {id} is replaced by that knob's choice, safely quoted"}, use="key, knob push")
class Run:
    def look(self, app, p):
        if not app.trusted:
            return {"icon": "lock", "sub": "needs approval", "style": "solid", "color": "orange"}
        flash = app.flash_for(p)
        if flash:
            return {"icon": "check" if flash == "done" else "x", "sub": flash, "style": "solid",
                    "color": "green" if flash == "done" else "red"}
        if app.is_running(p):
            return {"icon": "terminal", "sub": "running", "style": "solid", "color": "blue"}
        return {"icon": "terminal"}

    async def press(self, app, p):
        if app.trusted and not app.is_running(p):
            app.run_command(p)


@action("open", "Open a web link in the browser.",
        {"url": "an http or https address; {id} is replaced by that knob's choice"}, use="key, knob push")
class Open:
    def look(self, app, p):
        return {"icon": "arrow"}

    async def press(self, app, p):
        app.open_link(p)


# ----------------------------------------------------------------------- agents

_AGENT_LOOK = {
    "blocked": {"sub": "needs you", "style": "solid", "color": "orange"},
    "working": {"sub": "working", "style": "solid", "color": "blue"},
    "done": {"sub": "done", "style": "solid", "color": "white"},
    "idle": {"sub": "idle"},
}
_AGENT_PARAMS = {"agent": "part of the agent's title", "seat": "or its position in the list, 1 = first"}


@action("agent.seat", "Show one coding agent's state (working, needs you, done, idle). Press to jump to it.",
        _AGENT_PARAMS, use="key")
class AgentSeat:
    def look(self, app, p):
        a = app.agents.find(p.get("agent"), p.get("seat"))
        if not a:
            return {"label": "Open seat", "style": "dim"}
        return {"icon": "terminal", "label": a.title, **_AGENT_LOOK.get(a.status, {"sub": a.status})}

    async def press(self, app, p):
        a = app.agents.find(p.get("agent"), p.get("seat"))
        if a:
            await app.agents.focus(a)


@action("agent.prompt", "Send a prompt to a coding agent. The screen needs the owner's approval first.",
        {**_AGENT_PARAMS, "text": "the prompt; {id} is replaced by that knob's choice"}, use="key, knob push")
class AgentPrompt:
    def look(self, app, p):
        if not app.trusted:
            return {"icon": "lock", "sub": "needs approval", "style": "solid", "color": "orange"}
        return {"icon": "arrow"}

    async def press(self, app, p):
        a = app.agents.find(p.get("agent"), p.get("seat"))
        if a and app.trusted:
            await app.agents.prompt(a, app.fill(p.get("text", ""), str))


# --------------------------------------------------------------- Home Assistant

_ENTITY = {"entity": "the Home Assistant entity id, e.g. light.office_desk"}
_HA_ICON = {"light": "bulb", "switch": "power", "fan": "fan", "media_player": "music", "scene": "target",
            "script": "play", "automation": "play", "button": "play", "climate": "thermometer",
            "input_boolean": "power", "cover": "pages", "lock": "lock"}
_HA_ON = ("on", "playing", "open", "unlocked", "heat", "cool", "heat_cool", "auto", "home")


def _domain(p):
    return str(p.get("entity") or "").split(".")[0]


def _ha_missing(app, p):
    """A key face explaining why an entity can't be shown, or None if it can."""
    if not app.ha.configured:
        return {"icon": "question", "label": p.get("label") or "Home Assistant", "sub": "not connected", "style": "dim"}
    if not app.ha.connected:
        return {"icon": _HA_ICON.get(_domain(p), "question"), "sub": "offline", "style": "dim"}
    if not app.ha.get(p.get("entity")):
        return {"icon": "question", "label": p.get("entity") or "No entity", "sub": "not found", "style": "dim"}
    return None


def _ha_strip_missing(app, p):
    if not app.ha.configured:
        return {"value": "Not set up", "detail": "Home Assistant", "color": "dim"}
    if not app.ha.connected:
        return {"value": "Offline", "detail": "Home Assistant", "color": "dim"}
    if not app.ha.get(p.get("entity")):
        return {"value": "Not found", "detail": str(p.get("entity") or "no entity"), "color": "dim"}
    return None


def _brightness(state):
    b = state["attributes"].get("brightness")
    return round(b / 255 * 100) if state["state"] == "on" and b is not None else (100 if state["state"] == "on" else 0)


# ------------------------------------------------------------------ Adafruit IO

_FEED = {"feed": "the Adafruit IO feed key, e.g. temperature, or kitchen.light for a feed in a group"}


def _aio_missing(app, p):
    """A key face explaining why a feed can't be shown, or None if it can."""
    if not app.aio.configured:
        return {"icon": "cloud", "label": p.get("label") or "Adafruit IO", "sub": "not connected", "style": "dim"}
    if not app.aio.get(p.get("feed")):
        return {"icon": "question", "label": p.get("feed") or "No feed",
                "sub": "not found" if app.aio.feeds else "offline", "style": "dim"}
    return None


def _aio_strip_missing(app, p):
    if not app.aio.configured:
        return {"value": "Not set up", "detail": "Adafruit IO", "color": "dim"}
    if not app.aio.get(p.get("feed")):
        return {"value": "Not found" if app.aio.feeds else "Offline", "detail": str(p.get("feed") or "no feed"),
                "color": "dim"}
    return None


def _aio_number(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _shown(v, unit=""):
    n = _aio_number(v)
    text = f"{n:g}" if n is not None and abs(n) < 1e6 else str(v if v is not None else "–")
    return (text[:10] + unit) if unit and n is not None else text[:12]


@action("aio.toggle", "Adafruit IO: switch a feed between two values, e.g. ON and OFF. Lit while it is on.",
        {**_FEED, "on": 'the "on" value, default ON', "off": 'the "off" value, default OFF', "color": "color while on"},
        use="key, knob push")
class AioToggle:
    @staticmethod
    def _is_on(app, p):
        return str(app.aio.value(p.get("feed"))).strip().lower() == str(p.get("on", "ON")).strip().lower()

    def look(self, app, p):
        missing = _aio_missing(app, p)
        if missing:
            return missing
        on = self._is_on(app, p)
        face = {"icon": "power", "label": app.aio.name(p["feed"]), "sub": str(app.aio.value(p["feed"]) or "")[:12]}
        if on:
            face.update(style="solid", color=p.get("color", "amber"))
        return face

    async def press(self, app, p):
        if app.aio.get(p.get("feed")):
            app.aio.send(p["feed"], p.get("off", "OFF") if self._is_on(app, p) else p.get("on", "ON"))


@action("aio.send", "Adafruit IO: send one value to a feed, e.g. to trigger something listening to it.",
        {**_FEED, "value": "the value to send"}, use="key, knob push")
class AioSend:
    def look(self, app, p):
        return _aio_missing(app, p) or {"icon": p.get("icon", "upload"), "label": app.aio.name(p["feed"]),
                                        "sub": str(p.get("value", ""))[:12]}

    async def press(self, app, p):
        app.aio.send(p.get("feed"), p.get("value", ""))


@action("aio.value", "Adafruit IO: show a feed's latest value, such as a sensor reading. Live.",
        {**_FEED, "unit": "text after the number, e.g. °F; default the feed's own unit"}, use="key, knob turn")
class AioValue:
    def look(self, app, p):
        missing = _aio_missing(app, p)
        if missing:
            return missing
        f = app.aio.get(p["feed"])
        return {"icon": p.get("icon", "cloud"), "label": _shown(f["value"], p.get("unit", f["unit"])),
                "sub": app.aio.name(p["feed"])}

    def strip(self, app, p):
        missing = _aio_strip_missing(app, p)
        if missing:
            return missing
        f = app.aio.get(p["feed"])
        return {"value": _shown(f["value"], p.get("unit", f["unit"])), "detail": f["name"], "color": p.get("color", "white")}

    async def turn(self, app, p, d):
        pass

    async def press(self, app, p):
        pass          # a reading: pressing it does nothing


@action("aio.number", "Adafruit IO: turn to change a number feed, e.g. a slider or setpoint.",
        {**_FEED, "step": "amount per click, default 1", "min": "lowest value, default 0", "max": "highest value, default 100",
         "color": "bar color"}, use="knob turn")
class AioNumber:
    @staticmethod
    def _range(p):
        lo, hi = _aio_number(p.get("min", 0)), _aio_number(p.get("max", 100))
        return (0.0 if lo is None else lo), (100.0 if hi is None else hi)

    def strip(self, app, p):
        missing = _aio_strip_missing(app, p)
        if missing:
            return missing
        f = app.aio.get(p["feed"])
        v, (lo, hi) = _aio_number(f["value"]), self._range(p)
        if v is None:
            return {"value": _shown(f["value"]), "detail": f["name"], "color": "dim"}
        return {"value": _shown(v, f["unit"]), "detail": f["name"], "level": max(0, min(1, (v - lo) / max(1e-9, hi - lo))),
                "color": p.get("color", "amber")}

    async def turn(self, app, p, d):
        f = app.aio.get(p.get("feed"))
        if not f:
            return
        lo, hi = self._range(p)
        step = _aio_number(p.get("step", 1)) or 1
        v = _aio_number(f["value"])
        v = max(lo, min(hi, (lo if v is None else v) + d * step))
        app.aio.send(p["feed"], f"{v:g}", wait=0.4)


@action("ha.toggle", "Home Assistant: turn a light, switch, fan or similar on or off. Lit while it is on.",
        {**_ENTITY, "color": "color while on; default is the light's own color, or amber"}, use="key, knob push")
class HaToggle:
    domains = ["light", "switch", "fan", "input_boolean", "cover", "media_player", "climate"]

    def look(self, app, p):
        missing = _ha_missing(app, p)
        if missing:
            return missing
        s = app.ha.get(p["entity"])
        face = {"icon": _HA_ICON.get(_domain(p), "power"), "label": app.ha.name(p["entity"]), "sub": s["state"]}
        if s["state"] in _HA_ON:
            a = s["attributes"]
            own = (render.hex_from_rgb(a["rgb_color"]) if _domain(p) == "light" and a.get("rgb_color")
                   and a.get("color_mode") in ("hs", "rgb", "xy", "rgbw", "rgbww") else None)
            face.update(style="solid", color=p.get("color") or own or "amber")   # a colored light shows its color
            if _domain(p) == "light" and a.get("brightness") is not None:
                face["sub"] = f"on · {_brightness(s)}%"
        return face

    async def press(self, app, p):
        s = app.ha.get(p.get("entity"))
        if s:
            app.ha.call("homeassistant.toggle", p["entity"])
            app.ha.patch(p["entity"], "off" if s["state"] in _HA_ON else "on")


@action("ha.on", "Home Assistant: turn something on.", _ENTITY, use="key, knob push")
class HaOn:
    domains = HaToggle.domains

    def look(self, app, p):
        return _ha_missing(app, p) or {"icon": _HA_ICON.get(_domain(p), "power"), "label": app.ha.name(p["entity"]), "sub": "on"}

    async def press(self, app, p):
        app.ha.call("homeassistant.turn_on", p.get("entity"))
        app.ha.patch(p.get("entity"), "on")


@action("ha.off", "Home Assistant: turn something off. Works on a group or area light to switch everything off.",
        _ENTITY, use="key, knob push")
class HaOff:
    domains = HaToggle.domains

    def look(self, app, p):
        return _ha_missing(app, p) or {"icon": "power", "label": app.ha.name(p["entity"]), "sub": "off"}

    async def press(self, app, p):
        app.ha.call("homeassistant.turn_off", p.get("entity"))
        app.ha.patch(p.get("entity"), "off")


@action("ha.scene", "Home Assistant: activate a scene, or run a script, automation or button.",
        {"entity": "a scene, script, automation or button entity id"}, use="key, knob push")
class HaScene:
    domains = ["scene", "script", "automation", "button", "input_button"]
    _service = {"scene": "scene.turn_on", "script": "script.turn_on", "automation": "automation.trigger",
                "button": "button.press", "input_button": "input_button.press"}

    def look(self, app, p):
        return _ha_missing(app, p) or {"icon": _HA_ICON.get(_domain(p), "target"), "label": app.ha.name(p["entity"])}

    async def press(self, app, p):
        service = self._service.get(_domain(p))
        if service:
            app.ha.call(service, p["entity"])


@action("ha.play_pause", "Home Assistant: play or pause a media player. Lit while playing.",
        {"entity": "a media_player entity id", "color": "color while playing, default blue"}, use="key, knob push")
class HaPlayPause:
    domains = ["media_player"]

    def look(self, app, p):
        missing = _ha_missing(app, p)
        if missing:
            return missing
        s = app.ha.get(p["entity"])
        playing = s["state"] == "playing"
        face = {"icon": "pause" if playing else "play", "label": app.ha.name(p["entity"]),
                "sub": s["attributes"].get("media_title") or s["state"]}
        if playing:
            face.update(style="solid", color=p.get("color", "blue"))
        return face

    async def press(self, app, p):
        s = app.ha.get(p.get("entity"))
        if s:
            app.ha.call("media_player.media_play_pause", p["entity"])
            app.ha.patch(p["entity"], "paused" if s["state"] == "playing" else "playing")


@action("ha.mute", "Home Assistant: mute or unmute a media player.", {"entity": "a media_player entity id"},
        use="key, knob push")
class HaMute:
    domains = ["media_player"]

    def look(self, app, p):
        missing = _ha_missing(app, p)
        if missing:
            return missing
        muted = bool(app.ha.get(p["entity"])["attributes"].get("is_volume_muted"))
        face = {"icon": "speaker-off" if muted else "speaker", "label": app.ha.name(p["entity"]),
                "sub": "muted" if muted else "sound on"}
        if muted:
            face.update(style="solid", color="red")
        return face

    async def press(self, app, p):
        s = app.ha.get(p.get("entity"))
        if s:
            muted = not s["attributes"].get("is_volume_muted")
            app.ha.call("media_player.volume_mute", p["entity"], is_volume_muted=muted)
            app.ha.patch(p["entity"], is_volume_muted=muted)


@action("ha.call", "Home Assistant: call any service. The screen needs the owner's approval first.",
        {"service": "domain.service, e.g. cover.open_cover", "entity": "optional entity id to act on",
         "data": "optional object of service data"}, use="key, knob push")
class HaCall:
    def look(self, app, p):
        if not app.trusted:
            return {"icon": "lock", "sub": "needs approval", "style": "solid", "color": "orange"}
        return {"icon": "arrow", "label": str(p.get("service") or "Service").split(".")[-1].replace("_", " ")}

    async def press(self, app, p):
        if app.trusted:
            data = p.get("data") if isinstance(p.get("data"), dict) else {}
            app.ha.call(str(p.get("service") or ""), p.get("entity"), **data)


@action("ha.brightness", "Home Assistant: turn to dim or brighten a light or light group.",
        {"entity": "a light entity id", "step": "percent per click, default 5", "color": "bar color"}, use="knob turn")
class HaBrightness:
    domains = ["light"]

    def strip(self, app, p):
        missing = _ha_strip_missing(app, p)
        if missing:
            return missing
        s = app.ha.get(p["entity"])
        pct = _brightness(s)
        if s["state"] != "on":
            return {"value": "Off", "detail": app.ha.name(p["entity"]), "level": 0, "color": "dim"}
        return {"value": f"{pct}%", "detail": app.ha.name(p["entity"]), "level": pct / 100, "color": p.get("color", "amber")}

    async def turn(self, app, p, d):
        s = app.ha.get(p.get("entity"))
        if not s:
            return
        pct = max(0, min(100, _brightness(s) + d * _step(p, 5)))
        if pct <= 0:
            app.ha.call("light.turn_off", p["entity"])
            app.ha.patch(p["entity"], "off")
        else:
            app.ha.call("light.turn_on", p["entity"], brightness_pct=pct)
            app.ha.patch(p["entity"], "on", brightness=round(pct * 255 / 100))


@action("ha.color_temp", "Home Assistant: turn to make a light warmer or cooler white.",
        {"entity": "a light entity id", "step": "kelvin per click, default 100"}, use="knob turn")
class HaColorTemp:
    domains = ["light"]

    def strip(self, app, p):
        missing = _ha_strip_missing(app, p)
        if missing:
            return missing
        a = app.ha.get(p["entity"])["attributes"]
        k, lo, hi = a.get("color_temp_kelvin"), a.get("min_color_temp_kelvin", 2000), a.get("max_color_temp_kelvin", 6500)
        if not k:
            return {"value": "No white", "detail": app.ha.name(p["entity"]), "color": "dim"}
        word = "warm white" if k < 3300 else "neutral white" if k < 4500 else "cool white"
        return {"value": f"{k} K", "detail": word, "level": (k - lo) / max(1, hi - lo), "color": "orange" if k < 3300 else "white"}

    async def turn(self, app, p, d):
        s = app.ha.get(p.get("entity"))
        if not s:
            return
        a = s["attributes"]
        lo, hi = a.get("min_color_temp_kelvin", 2000), a.get("max_color_temp_kelvin", 6500)
        k = max(lo, min(hi, (a.get("color_temp_kelvin") or 3000) + d * _step(p, 100)))
        app.ha.call("light.turn_on", p["entity"], color_temp_kelvin=k)
        app.ha.patch(p["entity"], "on", color_temp_kelvin=k)


@action("ha.volume", "Home Assistant: turn to change a media player's volume.",
        {"entity": "a media_player entity id", "step": "percent per click, default 2", "color": "bar color"},
        use="knob turn")
class HaVolume:
    domains = ["media_player"]

    def strip(self, app, p):
        missing = _ha_strip_missing(app, p)
        if missing:
            return missing
        s = app.ha.get(p["entity"])
        a = s["attributes"]
        level = a.get("volume_level")
        if level is None:
            return {"value": s["state"].capitalize(), "detail": app.ha.name(p["entity"]), "level": 0, "color": "dim"}
        if a.get("is_volume_muted"):
            return {"value": "Muted", "detail": app.ha.name(p["entity"]), "level": level, "color": "red"}
        return {"value": f"{round(level * 100)}%", "detail": a.get("media_title") or app.ha.name(p["entity"]),
                "level": level, "color": p.get("color", "blue")}

    async def turn(self, app, p, d):
        s = app.ha.get(p.get("entity"))
        if s:
            level = max(0.0, min(1.0, (s["attributes"].get("volume_level") or 0) + d * _step(p) / 100))
            app.ha.call("media_player.volume_set", p["entity"], volume_level=round(level, 2))
            app.ha.patch(p["entity"], volume_level=level)


@action("ha.temperature", "Home Assistant: turn to change a thermostat's target temperature.",
        {"entity": "a climate entity id", "step": "degrees per click, default 0.5"}, use="knob turn")
class HaTemperature:
    domains = ["climate"]

    def strip(self, app, p):
        missing = _ha_strip_missing(app, p)
        if missing:
            return missing
        s = app.ha.get(p["entity"])
        a = s["attributes"]
        target, now = a.get("temperature"), a.get("current_temperature")
        lo, hi = a.get("min_temp", 7), a.get("max_temp", 35)
        if target is None:
            return {"value": s["state"].capitalize(), "detail": app.ha.name(p["entity"]), "color": "dim"}
        return {"value": f"{target:g}°", "detail": f"now {now:g}°" if now is not None else app.ha.name(p["entity"]),
                "level": (target - lo) / max(1, hi - lo), "color": "orange" if s["state"] == "heat" else "blue"}

    async def turn(self, app, p, d):
        s = app.ha.get(p.get("entity"))
        if not s or s["attributes"].get("temperature") is None:
            return
        a = s["attributes"]
        try:
            step = max(0.1, float(p.get("step", 0.5)))
        except (TypeError, ValueError):
            step = 0.5
        t = max(a.get("min_temp", 7), min(a.get("max_temp", 35), a["temperature"] + d * step))
        app.ha.call("climate.set_temperature", p["entity"], temperature=round(t, 1))
        app.ha.patch(p["entity"], temperature=round(t, 1))


@action("ha.number", "Home Assistant: turn to change a number or input_number.",
        {"entity": "a number or input_number entity id", "step": "amount per click, default the entity's own step"},
        use="knob turn")
class HaNumber:
    domains = ["number", "input_number"]

    def strip(self, app, p):
        missing = _ha_strip_missing(app, p)
        if missing:
            return missing
        s = app.ha.get(p["entity"])
        a = s["attributes"]
        try:
            v = float(s["state"])
        except (TypeError, ValueError):
            return {"value": str(s["state"]), "detail": app.ha.name(p["entity"]), "color": "dim"}
        lo, hi = a.get("min", 0), a.get("max", 100)
        return {"value": f"{v:g}{a.get('unit_of_measurement') or ''}", "detail": app.ha.name(p["entity"]),
                "level": (v - lo) / max(1e-9, hi - lo), "color": p.get("color", "white")}

    async def turn(self, app, p, d):
        s = app.ha.get(p.get("entity"))
        if not s:
            return
        a = s["attributes"]
        try:
            v, step = float(s["state"]), float(p.get("step") or a.get("step") or 1)
        except (TypeError, ValueError):
            return
        v = max(a.get("min", 0), min(a.get("max", 100), v + d * step))
        app.ha.call(f"{_domain(p)}.set_value", p["entity"], value=v)
        app.ha.patch(p["entity"], f"{v:g}")


# ------------------------------------------------------------- steps and time

@action("wait", "Pause between steps in a list of steps.", {"seconds": "how long, default 0.5, at most 10"},
        use="key, knob push")
class Wait:
    async def press(self, app, p):
        try:
            await asyncio.sleep(max(0.0, min(10.0, float(p.get("seconds", 0.5)))))
        except (TypeError, ValueError):
            pass


def _clock(p):
    now = time.localtime()
    hour12 = str(p.get("hours", 24)) == "12"
    return (time.strftime("%-I:%M %p" if hour12 else "%H:%M", now), time.strftime("%a %-d %b", now))


@action("clock", "Show the time and date on the strip.", {"hours": "12 or 24, default 24"}, use="knob turn")
class Clock:
    def strip(self, app, p):
        value, date = _clock(p)
        return {"value": value, "detail": date, "color": p.get("color", "white")}

    async def turn(self, app, p, d):
        pass


def _mmss(seconds):
    seconds = max(0, int(seconds + 0.999))
    return f"{seconds // 60}:{seconds % 60:02d}"


@action("timer", "A countdown. Turn to set the minutes, push (or press) to start and stop. "
                 "Use it for both turn and push on one knob.",
        {"id": "name, so several timers stay apart; default \"timer\"", "minutes": "starting length, default 5"},
        use="knob turn, knob push, key")
class Timer:
    def _state(self, app, p):
        try:
            minutes = max(1, min(180, int(p.get("minutes", 5))))
        except (TypeError, ValueError):
            minutes = 5
        return app.timers.setdefault(str(p.get("id") or "timer"), {"minutes": minutes, "ends": None, "rang": 0})

    def strip(self, app, p):
        t = self._state(app, p)
        if t["ends"]:
            left = t["ends"] - time.monotonic()
            return {"value": _mmss(left), "detail": "push to stop", "level": left / (t["minutes"] * 60),
                    "color": p.get("color", "amber")}
        if time.monotonic() - t["rang"] < 15:
            return {"value": "Time is up", "detail": f"{t['minutes']} min", "level": 0, "color": "orange"}
        return {"value": f"{t['minutes']} min", "detail": "push to start", "level": 1, "color": "dim"}

    def look(self, app, p):
        t = self._state(app, p)
        if t["ends"]:
            return {"icon": "timer", "label": _mmss(t["ends"] - time.monotonic()), "style": "solid",
                    "color": p.get("color", "amber")}
        if time.monotonic() - t["rang"] < 15:
            return {"icon": "timer", "label": "Time is up", "style": "solid", "color": "orange"}
        return {"icon": "timer", "label": f"{t['minutes']} min"}

    async def turn(self, app, p, d):
        t = self._state(app, p)
        if not t["ends"]:
            t["minutes"] = max(1, min(180, t["minutes"] + d))

    async def press(self, app, p):
        t = self._state(app, p)
        t["ends"], t["rang"] = (None if t["ends"] else time.monotonic() + t["minutes"] * 60), 0


@action("media.track", "Show what is playing (title and artist). Turn to skip forward or back.",
        use="knob turn")
class Track:
    _last = 0

    def strip(self, app, p):
        m = app.media
        if not m.player:
            return {"value": "Nothing playing", "detail": "no player", "color": "dim"}
        return {"value": m.title or m.label, "detail": m.artist or m.label,
                "color": p.get("color", "blue") if m.playing else "dim"}

    async def turn(self, app, p, d):
        if time.monotonic() - Track._last > 0.6:     # one skip per flick, however far the knob spins
            Track._last = time.monotonic()
            app.media.call("Next" if d > 0 else "Previous")


@wide("clock")
def _wide_clock(app, spec):
    """The time and date across the whole strip. Optional "hours": 12."""
    value, date = _clock(spec)
    return {"title": spec.get("title") or date, "text": value, "color": spec.get("color", "white")}


@wide("now_playing")
def _wide_playing(app, spec):
    """What is playing, across the whole strip: title, artist and player."""
    m = app.media
    if not m.player:
        return {"title": "Now playing", "text": "Nothing playing", "color": "dim"}
    return {"title": m.label + ("" if m.playing else " · paused"), "text": m.title or m.label,
            "detail": m.artist, "color": spec.get("color", "blue") if m.playing else "dim"}


@wide("text")
def _wide_text(app, spec):
    """Your own words across the whole strip: "title" (small) and "text" (large)."""
    return {"title": spec.get("title") or "", "text": spec.get("text") or "", "detail": spec.get("detail") or "",
            "color": spec.get("color", "white")}


# ---------------------------------------------------------------------- desktop

@action("desktop.switch", "Go to a virtual desktop. Lit while you are on it.",
        {"desktop": "a number from 1, or \"next\" or \"previous\""}, use="key, knob push")
class DesktopSwitch:
    def look(self, app, p):
        which = p.get("desktop", "next")
        if which in ("next", "previous"):
            return {"icon": "arrow" if which == "next" else "back", "label": "Next desk" if which == "next" else "Last desk",
                    "sub": f"on {app.desktop.desktop_number()} of {len(app.desktop.desktops)}" if app.desktop.desktops else ""}
        try:
            n = int(which)
        except (TypeError, ValueError):
            n = 0
        if not 1 <= n <= len(app.desktop.desktops):
            return {"icon": "monitor", "label": f"Desktop {which}", "sub": "not found", "style": "dim"}
        face = {"icon": "monitor", "label": app.desktop.desktops[n - 1][1]}
        if app.desktop.desktop_number() == n:
            face.update(style="solid", color=p.get("color", "blue"))
        return face

    async def press(self, app, p):
        app.desktop.go_desktop(p.get("desktop", "next"))


@action("desktop.view", "Show all windows, all desktops, or the bare desktop.",
        {"view": "overview (default), grid, windows or desktop"}, use="key, knob push")
class DesktopView:
    def look(self, app, p):
        view = p.get("view", "overview")
        return {"icon": "pages" if view in ("overview", "grid") else "eye",
                "label": {"overview": "Overview", "grid": "All desks", "windows": "Windows", "desktop": "Desktop"}.get(view, view)}

    async def press(self, app, p):
        app.desktop.view(p.get("view", "overview"))


@action("desktop.lock", "Lock the screen.", use="key, knob push")
class DesktopLock:
    def look(self, app, p):
        return {"icon": "lock", "label": "Lock"}

    async def press(self, app, p):
        app.desktop.lock()


@action("desktop.screenshot", "Take a screenshot. It is saved and copied to the clipboard.",
        {"of": "region (default, you drag a box), window, monitor or all"}, use="key, knob push")
class DesktopScreenshot:
    def look(self, app, p):
        return {"icon": "crop", "label": "Screenshot", "sub": p.get("of", "region")}

    async def press(self, app, p):
        app.desktop.screenshot(p.get("of", "region"))


@action("desktop.night_light", "Turn Night Light (warmer screen colors) on or off. Lit while on.",
        use="key, knob push")
class DesktopNightLight:
    def look(self, app, p):
        if not app.desktop.night_available:
            return {"icon": "moon", "label": "Night Light", "sub": "not available", "style": "dim"}
        if app.desktop.night_light:
            return {"icon": "moon", "label": "Night Light", "sub": "on", "style": "solid", "color": p.get("color", "amber")}
        return {"icon": "moon", "label": "Night Light", "sub": "off"}

    async def press(self, app, p):
        app.desktop.toggle_night_light()


@action("desktop.dnd", "Turn Do Not Disturb on or off (hides notification pop-ups). Lit while on.",
        use="key, knob push")
class DesktopDnd:
    def look(self, app, p):
        if app.desktop.dnd:
            return {"icon": "bell-off", "label": "Do Not Disturb", "sub": "on", "style": "solid", "color": p.get("color", "red")}
        return {"icon": "bell", "label": "Notifications", "sub": "on"}

    async def press(self, app, p):
        app.desktop.toggle_dnd()


@action("desktop.keep_awake", "Turn either way or tap to keep the computer and screen awake. "
        "Pauses automatic locking until turned off or unplugged.", use="key, knob turn, knob push")
class DesktopKeepAwake:
    def look(self, app, p):
        label, detail, icon, color = app.desktop.power_display(key=True)
        return {"icon": icon, "label": label, "sub": detail, "color": color,
                "style": "solid" if color in ("amber", "red") else "dim" if color == "dim" else "plain"}

    def strip(self, app, p):
        value, detail, icon, color = app.desktop.power_display(push_sleep=p.get("push") == "desktop.sleep")
        return {"value": value, "detail": detail, "icon": icon, "color": color}

    async def turn(self, app, p, d):
        if d and app.deck_connected:
            app.desktop.toggle_awake()

    async def press(self, app, p):
        if app.deck_connected:
            app.desktop.toggle_awake()


@action("desktop.sleep", "Suspend the computer only when Stay awake is off and Plasma confirms the state.",
        use="key, knob push")
class DesktopSleep:
    def look(self, app, p):
        blocked = not app.deck_connected or app.desktop.awake or not app.desktop.power_ready
        return {"icon": "moon", "label": "Sleep", "style": "dim" if blocked else "plain"}

    async def press(self, app, p):
        if app.deck_connected:
            app.desktop.sleep()


@action("desktop.brightness", "Turn: brightness of your monitors.",
        {"display": "part of one monitor's name; leave out to move all together",
         "step": "percent per click, default 5", "color": "bar color"}, use="knob turn")
class DesktopBrightness:
    def strip(self, app, p):
        d = app.desktop.display(p.get("display"))
        if not d:
            return {"value": "None", "detail": "no monitor with brightness", "level": 0, "color": "dim"}
        return {"value": f"{d.percent}%", "detail": d.label if p.get("display") or len(app.desktop.displays) == 1
                else f"{len(app.desktop.displays)} monitors", "level": d.percent / 100, "color": p.get("color", "white")}

    async def turn(self, app, p, d):
        app.desktop.change_brightness(p.get("display"), d * _step(p, 5))


# --------------------------------------------- questions and approval on the deck
# Internal: these are used by screens the program builds itself, never by saved screens.

@action("_overlay", "A key or knob on a temporary screen.", use="internal")
class Overlay:
    async def press(self, app, p):
        await app.overlay_input(p, 0)

    async def turn(self, app, p, d):
        await app.overlay_input(p, d)

    def strip(self, app, p):
        return {}
