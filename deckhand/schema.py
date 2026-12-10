# SPDX-License-Identifier: AGPL-3.0-or-later
"""The screen file format: reading a control's steps, and checking a whole screen.

A control names what it does in fields such as "do" or "push". Each field holds one step or a
list of steps. A step is either an action name (its parameters sit beside it on the control)
or an object with its own "do" and parameters.
"""
import re

from . import device
from .builtins import ACTIONS, STRIPS

# Fields that fire steps, per group. "turn" is separate: it takes one action name.
PRESS_FIELDS = {"keys": ("do", "hold"), "knobs": ("push", "hold", "tap", "swipe_up", "swipe_down")}
FIELD_WORDS = {"do": "", "hold": " hold", "push": " push", "tap": " tap", "swipe_up": " swipe up",
               "swipe_down": " swipe down"}
NEEDS_APPROVAL = ("run", "agent.prompt", "ha.call")
MAX_STEPS = 10
ENTITY = re.compile(r"^[a-z_]+\.[a-z0-9_]+$")
IMAGE_OK = re.compile(r"^[a-z0-9][a-z0-9_-]{0,39}$")
SHOW = ("all", "icon", "icon_label", "icon_sub")   # what a key shows; "all" is the default
WHEN_KEYS = ("agent", "mic_in_use", "media", "window", "ha", "aio")
FEED = re.compile(r"^[a-z0-9_-]+(\.[a-z0-9_-]+)?$")


def steps(item, field):
    """The steps a field holds, as (action name, parameters) pairs."""
    raw = item.get(field) if isinstance(item, dict) else None
    out = []
    for s in raw if isinstance(raw, list) else [raw]:
        if isinstance(s, str):
            out.append((s, item))
        elif isinstance(s, dict):
            out.append((s.get("do"), s))
    return out


def controls(data):
    """Every control on a screen as (group, position, item), in a steady order."""
    for group in ("keys", "knobs"):
        items = data.get(group) if isinstance(data, dict) else None
        for pos in sorted(items if isinstance(items, dict) else {}):
            if isinstance(items[pos], dict):
                yield group, pos, items[pos]


def _check_step(name, p):
    """Problems with one step, as text without its position."""
    if not isinstance(name, str):
        return 'each step needs a "do"'
    act = ACTIONS.get(name)
    if not act or name.startswith("_"):
        return f'unknown action "{name}"'
    if not hasattr(act, "press"):
        return f'"{name}" cannot be pressed'
    if name == "run" and not (isinstance(p.get("cmd"), str) and p["cmd"].strip()):
        return '"run" needs a "cmd"'
    if name == "open" and not re.match(r"^https?://", str(p.get("url", ""))):
        return '"open" needs a "url" starting with http:// or https://'
    if name.startswith("ha.") and name != "ha.call" and not ENTITY.match(str(p.get("entity", ""))):
        return f'"{name}" needs an "entity" like light.office_desk'
    if name == "ha.call" and not ENTITY.match(str(p.get("service", ""))):
        return '"ha.call" needs a "service" like cover.open_cover'
    if name.startswith("aio.") and not FEED.match(str(p.get("feed", ""))):
        return f'"{name}" needs a "feed" like temperature or kitchen.light'
    if name == "aio.send" and "value" not in p:
        return '"aio.send" needs a "value"'
    if name == "agent.prompt" and not str(p.get("text", "")).strip():
        return '"agent.prompt" needs "text"'
    return None


def _check_when(when):
    if not isinstance(when, dict) or not when:
        return ['"show_when" must be an object such as {"agent": "blocked"}']
    errors = [f'"show_when": unknown condition "{k}"' for k in when if k not in WHEN_KEYS]
    if "agent" in when and when["agent"] not in ("blocked", "working", "done"):
        errors.append('"show_when": "agent" must be blocked, working or done')
    if "media" in when and when["media"] != "playing":
        errors.append('"show_when": "media" must be "playing"')
    if "window" in when and not (isinstance(when["window"], str) and when["window"].strip()):
        errors.append('"show_when": "window" must be part of a window\'s app name or title')
    if "ha" in when and not (isinstance(when["ha"], dict) and ENTITY.match(str(when["ha"].get("entity", "")))
                             and "state" in when["ha"]):
        errors.append('"show_when": "ha" must be {"entity": "...", "state": "..."}')
    if "aio" in when and not (isinstance(when["aio"], dict) and FEED.match(str(when["aio"].get("feed", "")))
                              and "value" in when["aio"]):
        errors.append('"show_when": "aio" must be {"feed": "...", "value": "..."}')
    return errors


def check_screen(data):
    """Return a list of problems with a screen file's contents (empty = fine)."""
    errors = []
    if not isinstance(data, dict):
        return ["the file must hold one JSON object"]
    for group, count in (("keys", device.KEYS), ("knobs", device.KNOBS)):
        items = data.get(group, {})
        if not isinstance(items, dict):
            errors.append(f'"{group}" must be an object keyed by position')
            continue
        for pos, item in items.items():
            where = f'{group} "{pos}"'
            if pos not in [str(n) for n in range(1, count + 1)]:
                errors.append(f"{where}: position must be 1 to {count}")
            if not isinstance(item, dict):
                errors.append(f"{where}: must be an object")
                continue
            for field in PRESS_FIELDS[group]:
                if field not in item:
                    continue
                found = steps(item, field)
                if not found or len(found) != (len(item[field]) if isinstance(item[field], list) else 1):
                    errors.append(f'{where}: "{field}" must be an action name, a step object, or a list of them')
                if len(found) > MAX_STEPS:
                    errors.append(f'{where}: "{field}" has more than {MAX_STEPS} steps')
                for name, p in found:
                    problem = _check_step(name, p)
                    if problem:
                        errors.append(f"{where}: {problem}")
            turn = item.get("turn")
            if turn is not None:
                act = ACTIONS.get(turn) if isinstance(turn, str) else None
                if not act or turn.startswith("_"):
                    errors.append(f'{where}: unknown action "{turn}"')
                elif not hasattr(act, "turn"):
                    errors.append(f'{where}: "{turn}" cannot be turned')
                elif turn.startswith("aio.") and not FEED.match(str(item.get("feed", ""))):
                    errors.append(f'{where}: "{turn}" needs a "feed" like temperature')
                elif turn.startswith("ha.") and not ENTITY.match(str(item.get("entity", ""))):
                    errors.append(f'{where}: "{turn}" needs an "entity" like light.office_desk')
                elif turn == "pick":
                    if not isinstance(item.get("id"), str):
                        errors.append(f'{where}: "pick" needs an "id"')
                    if not (isinstance(item.get("items"), list) or isinstance(item.get("items_cmd"), str)):
                        errors.append(f'{where}: "pick" needs "items" (a list) or "items_cmd"')
            if "image" in item and not (isinstance(item["image"], str) and IMAGE_OK.match(item["image"])):
                errors.append(f'{where}: "image" must be the name of an uploaded image')
            if "confirm" in item and not isinstance(item["confirm"], bool):
                errors.append(f'{where}: "confirm" must be true or false')
            if "icon_only" in item and not isinstance(item["icon_only"], bool):
                errors.append(f'{where}: "icon_only" must be true or false')
            if "show" in item and item["show"] not in SHOW:
                errors.append(f'{where}: "show" must be one of: ' + ", ".join(SHOW))
    if "show_when" in data:
        errors += _check_when(data["show_when"])
    strip = data.get("strip")
    if strip is not None and not (isinstance(strip, dict) and strip.get("show") in STRIPS):
        errors.append('"strip" must be an object with "show" set to one of: ' + ", ".join(sorted(STRIPS)))
    return errors
