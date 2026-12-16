"""Resolve the Plasma panel palette, which can differ from the application theme."""
from configparser import ConfigParser, Error
from functools import lru_cache
import os
from pathlib import Path


@lru_cache(maxsize=12)
def _palette(path, modified):
    # Plasma replaces its config files on changes. Cache only until the next write.
    config = ConfigParser(interpolation=None, strict=False)
    try:
        config.read(path, encoding="utf-8")
    except (Error, UnicodeError):
        return {}
    return config


def _setting(path, section, key):
    try:
        config = _palette(path, path.stat().st_mtime_ns)
        return config[section][key].strip()
    except (OSError, KeyError):
        return ""


def plasma_dark(fallback=True):
    config = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home()/".config")
    theme = _setting(config/"plasmarc", "Theme", "name")
    palettes = []
    if theme and Path(theme).name == theme and theme not in (".", ".."):
        data = os.environ.get("XDG_DATA_HOME") or Path.home()/".local/share"
        dirs = (os.environ.get("XDG_DATA_DIRS") or "/usr/local/share:/usr/share").split(":")
        palettes = [Path(d)/"plasma"/"desktoptheme"/theme/"colors" for d in [data, *dirs] if d]
    for path in [*palettes, config/"kdeglobals"]:
        rgb = _setting(path, "Colors:Window", "BackgroundNormal").split(",")
        try:
            r, g, b = map(int, rgb[:3])
        except ValueError:
            continue
        return 299*r + 587*g + 114*b < 128000
    return fallback
