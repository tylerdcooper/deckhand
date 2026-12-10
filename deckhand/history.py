# SPDX-License-Identifier: AGPL-3.0-or-later
"""Earlier versions of each screen, so any change (by you or an agent) can be undone.

Every time a screen is replaced or deleted, the version it had is kept in
~/.config/deckhand/history/<screen>/. Each file is named <time in ms>-<who replaced it>.json.
"""
import json
import time
from pathlib import Path

DIR = Path.home() / ".config" / "deckhand" / "history"
KEEP = 30
QUIET = 600   # edits in the app within this many seconds count as one change


def _entries(name):
    out = []
    for f in sorted((DIR / name).glob("*.json"), reverse=True):
        stamp, _, by = f.stem.partition("-")
        if stamp.isdigit():
            out.append((int(stamp), by or "app", f))
    return out


def keep(name, text, by):
    """Store `text`, the version of screen `name` that is about to be replaced by `by`."""
    entries = _entries(name)
    if entries:
        stamp, last_by, f = entries[0]
        if by == "app" and last_by == "app" and time.time() - stamp / 1000 < QUIET:
            return          # still the same editing session: the older copy is the one to go back to
        try:
            if f.read_text() == text:
                return
        except OSError:
            pass
    (DIR / name).mkdir(parents=True, exist_ok=True)
    (DIR / name / f"{int(time.time() * 1000)}-{by}.json").write_text(text)
    for _, _, f in _entries(name)[KEEP:]:
        f.unlink(missing_ok=True)


def versions(name):
    """Newest first: [{"id", "when" (seconds), "by", "keys", "knobs"}]."""
    out = []
    for stamp, by, f in _entries(name):
        try:
            data = json.loads(f.read_text())
        except (OSError, json.JSONDecodeError):
            continue
        out.append({"id": f.stem, "when": stamp / 1000, "by": by,
                    "keys": len(data.get("keys") or {}), "knobs": len(data.get("knobs") or {})})
    return out


def read(name, version):
    for _, _, f in _entries(name):
        if f.stem == version:
            return json.loads(f.read_text())
    return None


def deleted(existing):
    """Screens that were deleted and can be brought back: [{"name", "when"}]."""
    out = []
    for d in sorted(DIR.glob("*")) if DIR.exists() else []:
        entries = _entries(d.name) if d.is_dir() else []
        if entries and d.name not in existing and entries[0][1] == "deleted":
            out.append({"name": d.name, "when": entries[0][0] / 1000, "id": entries[0][2].stem})
    return out
