"""Which screens may run commands. A screen is approved for one exact set of commands;
if any command changes, it needs approving again."""
import hashlib
import json
from pathlib import Path

STORE = Path.home() / ".config" / "deckhand" / "approved.json"


def commands(data):
    """Every command a screen could run, as (where, command) pairs."""
    found = []
    for group, word in (("keys", "Key"), ("knobs", "Knob")):
        items = data.get(group, {}) if isinstance(data, dict) else {}
        for pos in sorted(items if isinstance(items, dict) else {}):
            item = items[pos]
            if not isinstance(item, dict):
                continue
            for field in ("do", "push", "tap"):
                if item.get(field) == "run":
                    found.append((f"{word} {pos}" + ("" if field == "do" else f" {field}"), str(item.get("cmd", ""))))
                elif item.get(field) == "ha.call":
                    found.append((f"{word} {pos} Home Assistant service",
                                  f"{item.get('service', '')} on {item.get('entity') or 'no entity'}"
                                  + (f" with {json.dumps(item['data'])}" if item.get("data") else "")))
                elif item.get(field) == "agent.prompt":
                    found.append((f"{word} {pos} prompt to an agent", str(item.get("text", ""))))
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
