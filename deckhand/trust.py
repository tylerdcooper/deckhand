# SPDX-License-Identifier: AGPL-3.0-or-later
"""Which screens may run commands. A screen is approved for one exact set of commands;
if any command changes, it needs approving again."""
import hashlib
import json
from pathlib import Path

from .schema import FIELD_WORDS, PRESS_FIELDS, controls, steps

STORE = Path.home() / ".config" / "deckhand" / "approved.json"


def commands(data):
    """Every command a screen could run, as (where, command) pairs."""
    found = []
    for group, pos, item in controls(data):
        word = "Key" if group == "keys" else "Knob"
        for field in PRESS_FIELDS[group]:
            for n, (name, p) in enumerate(steps(item, field)):
                at = f"{word} {pos}{FIELD_WORDS[field]}" + (f" step {n + 1}" if isinstance(item.get(field), list) else "")
                if name == "run":
                    found.append((at, str(p.get("cmd", ""))))
                elif name == "ha.call":
                    found.append((f"{at} Home Assistant service",
                                  f"{p.get('service', '')} on {p.get('entity') or 'no entity'}"
                                  + (f" with {json.dumps(p['data'])}" if p.get("data") else "")))
                elif name == "agent.prompt":
                    found.append((f"{at} prompt to an agent", str(p.get("text", ""))))
        if item.get("items_cmd"):
            found.append((f"{word} {pos} list, every {item.get('every', 60)}s", str(item["items_cmd"])))
    return found


def fingerprint(data):
    return hashlib.sha256(json.dumps(commands(data)).encode()).hexdigest()


def load():
    try:
        return json.loads(STORE.read_text())
    except (OSError, json.JSONDecodeError):
        return {}


def is_approved(name, data, store=None):
    if not commands(data):
        return True
    return (load() if store is None else store).get(name) == fingerprint(data)


def approve(name, data):
    store = load()
    store[name] = fingerprint(data)
    STORE.parent.mkdir(parents=True, exist_ok=True)
    STORE.write_text(json.dumps(store, indent=2))


def move(old, new):
    """Carry an approval over when a screen is renamed."""
    store = load()
    if old in store:
        store[new] = store.pop(old)
        STORE.write_text(json.dumps(store, indent=2))
