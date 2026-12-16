# SPDX-License-Identifier: AGPL-3.0-or-later
"""Portable screens, pictures and preferences. Credentials and trust stay here."""
import base64
import io
import json
import tempfile

from PIL import Image

from . import app as local
from .schema import IMAGE_OK, check_screen

LIMIT = 8 * 1024 * 1024


class BackupError(ValueError):
    pass


def settings(app):
    return {key: app.config.get(key, default) for key, default in local.DEFAULTS.items()}


def stamp(app):
    images = [(p.name, p.stat().st_mtime_ns) for p in sorted(local.IMAGES_DIR.glob("*.png"))]
    return app._stamp, [name for name, _ in app.screens], settings(app), images


def snapshot(app):
    # A half-written or invalid hand-edited file must not disappear from a good backup.
    if len(app.screens) != len(app._stamp or []):
        raise BackupError("Fix unreadable screen files before backing up.")
    images = {}
    remaining = LIMIT
    for name in app.images():
        path = local.IMAGES_DIR / (name + ".png")
        if not IMAGE_OK.fullmatch(name) or path.is_symlink():
            raise BackupError("Check your picture filenames before backing up.")
        # Cap the total before encoding, including files growing during a read.
        maximum = (remaining // 4) * 3
        with path.open('rb') as stream:
            picture = stream.read(maximum + 1)
        if len(picture) > maximum:
            raise BackupError("Backup exceeds 8 MiB. Remove unused pictures and try again.")
        images[name] = base64.b64encode(picture).decode()
        remaining -= len(images[name])
    data = {"version": 1, "screens": [dict(d, screen=n) for n, d in app.screens],
            "images": images, "settings": settings(app)}
    raw = json.dumps(data, separators=(",", ":"), allow_nan=False).encode()
    if len(raw) > LIMIT:
        raise BackupError("Backup exceeds 8 MiB. Remove unused pictures and try again.")
    validate(data)
    return raw


def validate(data):
    if not isinstance(data, dict) or data.get("version") != 1 or not isinstance(data.get("screens"), list):
        raise BackupError("Unsupported backup format.")
    names = set()
    for screen in data["screens"]:
        name = screen.get("screen") if isinstance(screen, dict) else None
        if (not isinstance(name, str) or not IMAGE_OK.fullmatch(name) or name in names or check_screen(screen)):
            raise BackupError("Check for invalid or duplicate screens.")
        names.add(name)
    s = data.get("settings")
    if not (isinstance(s, dict) and s.keys() == local.DEFAULTS.keys()
            and type(s["brightness"]) is int and 5 <= s["brightness"] <= 100
            and type(s["sleep_minutes"]) in (int, float) and 0 <= s["sleep_minutes"] <= 600
            and all(type(s[k]) is bool for k in ("auto_switch", "sleep_on_lock"))
            and isinstance(s["on_plug"], str) and IMAGE_OK.fullmatch(s["on_plug"])):
        raise BackupError("Check the deck settings.")
    if not isinstance(data.get("images"), dict):
        raise BackupError("Invalid pictures.")
    images = {}
    for name, encoded in data["images"].items():
        if not IMAGE_OK.fullmatch(name):
            raise BackupError("Invalid picture name.")
        raw = base64.b64decode(encoded, validate=True)
        with Image.open(io.BytesIO(raw), formats=["PNG"]) as img:
            if max(img.size) > 360:
                raise BackupError("Picture too large.")
            img.load()
        images[name] = raw
    return images


def restore(app, data):
    """Preflight the entire backup, merge by name and keep local-only screens."""
    images = validate(data)
    names = [s["screen"] for s in data["screens"]]
    for name in names:
        files = app._files_for(name)
        if len(files) > 1 or (not files and (local.SCREENS_DIR / (name + ".json")).exists()):
            raise BackupError("Resolve the local filename conflict for " + name + " first.")
    # Keep an independent recovery copy for overwritten pictures and preferences too.
    before = snapshot(app)
    with tempfile.NamedTemporaryFile(dir=local.CONFIG_DIR, prefix="before-restore-", suffix=".json",
                                     delete=False) as f:
        f.write(before)
    for name, raw in images.items():
        if app.save_image(name, raw):
            raise BackupError("Could not restore a picture.")
    for screen in data["screens"]:
        app.save_screen(screen["screen"], screen, show=False, by="restore")
    app.save_config(**data["settings"])
    app.set_order(names + [n for n, _ in app.screens if n not in names])
    app.set_brightness(data["settings"]["brightness"])
