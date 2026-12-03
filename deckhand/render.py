"""Draws key faces (120x120) and strip sections (200x100)."""
import functools
import glob

import cairo
import gi
from PIL import Image, ImageDraw, ImageFont

gi.require_version("Rsvg", "2.0")
from gi.repository import Rsvg  # noqa: E402

from .device import KEY_SIZE, SEG_W, STRIP_H  # noqa: E402

COLORS = {
    "amber": "#ffb224", "blue": "#6cb6ff", "orange": "#ff8a3d", "red": "#ff6b6b",
    "white": "#e8eaed", "dim": "#8d929a", "green": "#5bd08a",
}
INK = "#0e0f11"
BLACK = "#000000"

# Icons are single stroked paths on a 24x24 grid.
ICONS = {
    "mic": "M12 3a3 3 0 0 0-3 3v6a3 3 0 0 0 6 0V6a3 3 0 0 0-3-3zM5 11a7 7 0 0 0 14 0M12 18v3",
    "mic-off": "M12 3a3 3 0 0 0-3 3v6a3 3 0 0 0 6 0V6a3 3 0 0 0-3-3zM5 11a7 7 0 0 0 14 0M12 18v3M4 4l16 16",
    "speaker": "M4 9v6h4l5 4V5L8 9H4zM16 9a4 4 0 0 1 0 6M18.5 6.5a8 8 0 0 1 0 11",
    "speaker-off": "M4 9v6h4l5 4V5L8 9H4zM17 9l5 6M22 9l-5 6",
    "headphones": "M4 14v-2a8 8 0 0 1 16 0v2M4 14h3v6H5a1 1 0 0 1-1-1v-5zM20 14h-3v6h2a1 1 0 0 0 1-1v-5z",
    "soundbar": "M3 9h18v6H3zM7 12h.01M17 12h.01M10 12h4",
    "laptop": "M5 5h14v10H5zM2 19h20",
    "tv": "M3 5h18v12H3zM8 21h8",
    "previous": "M6 5v14M19 5l-10 7 10 7V5z",
    "play": "M7 4l13 8-13 8V4z",
    "pause": "M8 5v14M16 5v14",
    "next": "M18 5v14M5 5l10 7-10 7V5z",
    "pages": "M4 4h7v7H4zM13 4h7v7h-7zM4 13h7v7H4zM13 13h7v7h-7z",
    "home": "M3 11l9-8 9 8M5 10v10h14V10",
    "check": "M4 12l5 5L20 6",
    "x": "M6 6l12 12M18 6L6 18",
    "stop": "M6 6h12v12H6z",
    "terminal": "M4 5h16v14H4zM7 9l3 3-3 3M12 15h5",
    "camera": "M4 8h3l2-3h6l2 3h3v11H4zM12 17a3.5 3.5 0 1 0 0-7 3.5 3.5 0 0 0 0 7z",
    "moon": "M20 14A8 8 0 1 1 10 4a6 6 0 0 0 10 10z",
    "bell": "M6 16V11a6 6 0 0 1 12 0v5l2 2H4l2-2zM10 21h4",
    "lock": "M6 11h12v9H6zM8 11V8a4 4 0 0 1 8 0v3",
    "document": "M6 3h9l4 4v14H6zM9 12h6M12 9v6M9 18h6",
    "bulb": "M9 18h6M10 21h4M12 3a6 6 0 0 0-4 10.5c.7.7 1 1.5 1 2.5h6c0-1 .3-1.8 1-2.5A6 6 0 0 0 12 3z",
    "lamp": "M9 3h6l3 8H6l3-8zM12 11v9M8 20h8",
    "power": "M12 3v9M6.3 6.3a8 8 0 1 0 11.4 0",
    "arrow": "M5 12h14M13 6l6 6-6 6",
    "fan": "M12 12c0-5 1-8 3.5-8S18 8 12 12zM12 12c5 0 8 1 8 3.5S16 18 12 12zM12 12c0 5-1 8-3.5 8S6 16 12 12zM12 12c-5 0-8-1-8-3.5S8 6 12 12z",
    "music": "M9 18V5l11-2v13M9 18a3 3 0 1 1-6 0 3 3 0 0 1 6 0zM20 16a3 3 0 1 1-6 0 3 3 0 0 1 6 0z",
    "target": "M12 3v4M12 17v4M3 12h4M17 12h4M12 15a3 3 0 1 0 0-6 3 3 0 0 0 0 6z",
    "thermometer": "M10 14V5a2 2 0 0 1 4 0v9a4 4 0 1 1-4 0z",
    "question": "M9 9a3 3 0 1 1 4.5 2.6c-.9.6-1.5 1.2-1.5 2.4M12 18h.01",
}


def color(name, default="white"):
    if isinstance(name, str) and name.startswith("#"):
        return name
    return COLORS.get(name, COLORS[default])


@functools.lru_cache(maxsize=None)
def _font_path(weight):
    for pattern in (f"/usr/share/fonts/**/NotoSans-{weight}.ttf", "/usr/share/fonts/**/DejaVuSans-Bold.ttf",
                    "/usr/share/fonts/**/*.ttf"):
        found = sorted(glob.glob(pattern, recursive=True))
        if found:
            return found[0]
    raise RuntimeError("no TrueType font found")


@functools.lru_cache(maxsize=None)
def font(size, weight="SemiBold"):
    return ImageFont.truetype(_font_path(weight), size)


@functools.lru_cache(maxsize=256)
def icon(name, size, hexcolor):
    path = ICONS.get(name) or ICONS["question"]
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" width="{size}" height="{size}">'
           f'<path d="{path}" fill="none" stroke="{hexcolor}" stroke-width="1.8" '
           f'stroke-linecap="round" stroke-linejoin="round"/></svg>')
    handle = Rsvg.Handle.new_from_data(svg.encode())
    surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, size, size)
    rect = Rsvg.Rectangle()
    rect.x, rect.y, rect.width, rect.height = 0, 0, size, size
    handle.render_document(cairo.Context(surface), rect)
    return Image.frombuffer("RGBA", (size, size), bytes(surface.get_data()), "raw", "BGRa",
                            surface.get_stride(), 1)


def _fit(draw, text, fnt, width):
    """Shorten text with an ellipsis until it fits width."""
    if draw.textlength(text, font=fnt) <= width:
        return text
    while text and draw.textlength(text + "…", font=fnt) > width:
        text = text[:-1]
    return text.rstrip() + "…"


def _wrap(draw, text, fnt, width, max_lines=2):
    words, lines, line = text.split(), [], ""
    for w in words:
        trial = (line + " " + w).strip()
        if draw.textlength(trial, font=fnt) <= width or not line:
            line = trial
        else:
            lines.append(line)
            line = w
    if line:
        lines.append(line)
    if len(lines) > max_lines:
        lines = lines[:max_lines - 1] + [" ".join(lines[max_lines - 1:])]
    return [_fit(draw, l, fnt, width) for l in lines]


def key_image(spec):
    """spec: icon, label, sub, style, color.

    Two looks only: plain (white on black) for off or not selected, and solid (black on a
    color) for on or selected. "dim" is plain in grey, for things that are not available."""
    spec = spec or {}
    style = spec.get("style", "plain")
    accent = color(spec.get("color"), "white")
    if style == "solid":
        bg, fg = accent, INK
    elif style == "dim":
        bg, fg = BLACK, COLORS["dim"]
    else:
        bg, fg = BLACK, COLORS["white"]
    img = Image.new("RGB", (KEY_SIZE, KEY_SIZE), bg)
    d = ImageDraw.Draw(img)

    label, sub, name = spec.get("label") or "", spec.get("sub") or "", spec.get("icon")
    f_label, f_sub = font(17), font(13, "Medium")
    lines = _wrap(d, label, f_label, KEY_SIZE - 16) if label else []
    icon_size = 44 if name else 0
    if name and len(lines) > 1 and sub:   # a full key: shrink the icon so nothing touches the edge
        icon_size = 30
    height = icon_size + (6 if name and lines else 0) + 20 * len(lines) + (17 if sub else 0)
    y = (KEY_SIZE - height) // 2
    if name:
        img.paste(icon(name, icon_size, fg), ((KEY_SIZE - icon_size) // 2, y), icon(name, icon_size, fg))
        y += icon_size + 6
    for line in lines:
        d.text((KEY_SIZE // 2, y + 9), line, font=f_label, fill=fg, anchor="mm")
        y += 20
    if sub:
        d.text((KEY_SIZE // 2, y + 9), _fit(d, sub, f_sub, KEY_SIZE - 16), font=f_sub, fill=fg, anchor="mm")
    return img


def segment_image(spec):
    """spec: label, value, detail, level (0-1 or None), color."""
    spec = spec or {}
    accent = color(spec.get("color"), "dim")
    img = Image.new("RGB", (SEG_W, STRIP_H), BLACK)
    d = ImageDraw.Draw(img)
    pad, width = 14, SEG_W - 28
    d.text((pad, 8), _fit(d, (spec.get("label") or "").upper(), font(13, "Bold"), width),
           font=font(13, "Bold"), fill=accent)
    value = spec.get("value") or ""
    f_value = next((font(s) for s in (26, 22, 19) if d.textlength(value, font=font(s)) <= width), font(19))
    d.text((pad, 46), _fit(d, value, f_value, width), font=f_value, fill="#ffffff", anchor="lm")
    d.text((pad, 63), _fit(d, spec.get("detail") or "", font(14, "Regular"), width),
           font=font(14, "Regular"), fill="#a3a8b0")
    level = spec.get("level")
    if level is not None:
        d.rectangle((pad, 89, pad + width, 93), fill="#26282c")
        d.rectangle((pad, 89, pad + int(width * max(0.0, min(1.0, level))), 93), fill=accent)
    d.line((SEG_W - 1, 10, SEG_W - 1, STRIP_H - 10), fill="#26282c")
    return img
