# SPDX-License-Identifier: AGPL-3.0-or-later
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
    "sun": "M12 8a4 4 0 1 0 0 8 4 4 0 0 0 0-8zM12 2v2M12 20v2M2 12h2M20 12h2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4",
    "monitor": "M3 4h18v12H3zM8 20h8M12 16v4",
    "crop": "M6 2v16h16M2 6h16v16",
    "clock": "M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18zM12 7v5l3 2",
    "timer": "M12 6a8 8 0 1 0 0 16 8 8 0 0 0 0-16zM12 10v4M9 2h6",
    "bell-off": "M6 16V11a6 6 0 0 1 12 0v5l2 2H4l2-2zM10 21h4M4 4l16 16",
    "wifi": "M2 9a15 15 0 0 1 20 0M5 12.5a10 10 0 0 1 14 0M8.5 16a5 5 0 0 1 7 0M12 20h.01",
    "battery": "M3 8h15v8H3zM21 11v2M6 11v2",
    "plug": "M9 2v6M15 2v6M6 8h12v4a6 6 0 0 1-12 0V8zM12 18v4",
    "door": "M6 21V3h12v18M3 21h18M14 12h.01",
    "window": "M4 3h16v18H4zM4 12h16M12 3v18",
    "garage": "M3 10l9-6 9 6v10H3zM7 20v-7h10v7M7 16h10",
    "droplet": "M12 3l5.5 7a7 7 0 1 1-11 0L12 3z",
    "flame": "M12 3c1 3 5 5 5 10a5 5 0 0 1-10 0c0-2 1-3 2-4 0 2 1 3 2 3 0-3-1-5 1-9z",
    "snowflake": "M12 2v20M3.3 7l17.4 10M3.3 17L20.7 7M9 4l3 3 3-3M9 20l3-3 3 3",
    "star": "M12 3l2.7 5.8 6.3.8-4.6 4.4 1.2 6.2L12 17.2 6.4 20.2l1.2-6.2L3 9.6l6.3-.8L12 3z",
    "heart": "M12 20s-8-5-8-11a4.5 4.5 0 0 1 8-2.5A4.5 4.5 0 0 1 20 9c0 6-8 11-8 11z",
    "mail": "M3 5h18v14H3zM3 6l9 7 9-7",
    "chat": "M4 4h16v12H9l-5 4V4z",
    "phone": "M5 3h4l2 5-2.5 1.5a11 11 0 0 0 6 6L16 13l5 2v4a2 2 0 0 1-2 2A16 16 0 0 1 3 5a2 2 0 0 1 2-2z",
    "video": "M3 6h12v12H3zM15 10l6-3v10l-6-3",
    "video-off": "M3 6h12v12H3zM15 10l6-3v10l-6-3M2 3l20 18",
    "record": "M12 4a8 8 0 1 0 0 16 8 8 0 0 0 0-16zM12 9a3 3 0 1 0 0 6 3 3 0 0 0 0-6z",
    "branch": "M6 3v12M6 15a3 3 0 1 0 0 6 3 3 0 0 0 0-6zM18 3a3 3 0 1 0 0 6 3 3 0 0 0 0-6zM18 9a9 9 0 0 1-9 9",
    "merge": "M6 9v12M6 3a3 3 0 1 0 0 6 3 3 0 0 0 0-6zM18 15a3 3 0 1 0 0 6 3 3 0 0 0 0-6zM6 9a9 9 0 0 0 9 9",
    "code": "M8 7l-5 5 5 5M16 7l5 5-5 5M14 4l-4 16",
    "folder": "M3 6h6l2 2h10v11H3z",
    "trash": "M4 7h16M9 7V4h6v3M6 7l1 13h10l1-13M10 11v5M14 11v5",
    "refresh": "M20 11a8 8 0 0 0-14.5-4L4 9M4 4v5h5M4 13a8 8 0 0 0 14.5 4L20 15M20 20v-5h-5",
    "search": "M11 4a7 7 0 1 0 0 14 7 7 0 0 0 0-14zM16 16l5 5",
    "sliders": "M4 6h10M18 6h2M4 12h2M10 12h10M4 18h8M16 18h4M16 4v4M8 10v4M14 16v4",
    "plus": "M12 5v14M5 12h14",
    "minus": "M5 12h14",
    "up": "M12 19V5M6 11l6-6 6 6",
    "down": "M12 5v14M6 13l6 6 6-6",
    "back": "M19 12H5M11 6l-6 6 6 6",
    "eye": "M2 12s4-7 10-7 10 7 10 7-4 7-10 7S2 12 2 12zM12 9a3 3 0 1 0 0 6 3 3 0 0 0 0-6z",
    "coffee": "M4 8h13v6a5 5 0 0 1-5 5H9a5 5 0 0 1-5-5V8zM17 9h2a2 2 0 0 1 0 5h-2M8 2v3M12 2v3",
    "bed": "M3 18V6M3 14h18v4M21 14v-2a3 3 0 0 0-3-3h-7v5M7 12a1.5 1.5 0 1 0 0-3 1.5 1.5 0 0 0 0 3z",
    "sofa": "M5 11V8a2 2 0 0 1 2-2h10a2 2 0 0 1 2 2v3M3 11a2 2 0 0 1 4 0v4h10v-4a2 2 0 0 1 4 0v6H3v-6zM6 17v2M18 17v2",
    "shuffle": "M3 7h4l10 10h4M17 7h4M3 17h4l3-3M14 10l3-3M19 5l2 2-2 2M19 15l2 2-2 2",
    "repeat": "M4 11V9a3 3 0 0 1 3-3h13M17 3l3 3-3 3M20 13v2a3 3 0 0 1-3 3H4M7 21l-3-3 3-3",
    "robot": "M5 9h14v10H5zM12 9V5M12 5a1 1 0 1 0 0-2 1 1 0 0 0 0 2zM9 13v2M15 13v2M2 13v3M22 13v3",
    "user": "M12 12a4 4 0 1 0 0-8 4 4 0 0 0 0 8zM4 21a8 8 0 0 1 16 0",
    "calendar": "M4 5h16v15H4zM4 10h16M8 3v4M16 3v4",
    "cloud": "M7 18a4 4 0 0 1-.5-8 6 6 0 0 1 11.5-.5 4.3 4.3 0 0 1-.5 8.5H7z",
    "download": "M12 4v11M7 11l5 5 5-5M4 20h16",
    "upload": "M12 16V5M7 9l5-5 5 5M4 20h16",
    "link": "M10 14a4 4 0 0 0 6 0l3-3a4 4 0 0 0-6-6l-1 1M14 10a4 4 0 0 0-6 0l-3 3a4 4 0 0 0 6 6l1-1",
    "zap": "M13 2L4 14h7l-1 8 9-12h-7l1-8z",
    "keyboard": "M3 6h18v12H3zM7 10h.01M11 10h.01M15 10h.01M7 14h10",
    "globe": "M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18zM3 12h18M12 3c3 3 3 15 0 18M12 3c-3 3-3 15 0 18",
    "image": "M4 5h16v14H4zM4 16l5-5 4 4 3-3 4 4M15 10h.01",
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


@functools.lru_cache(maxsize=64)
def _picture(path, stamp):
    """An uploaded image, cropped square to fill a key. `stamp` only keeps the cache fresh."""
    img = Image.open(path).convert("RGB")
    side = min(img.size)
    left, top = (img.width - side) // 2, (img.height - side) // 2
    return img.crop((left, top, left + side, top + side)).resize((KEY_SIZE, KEY_SIZE), Image.LANCZOS)


def _picture_key(spec, accent, on):
    """A key filled by a picture. Text sits on a band along the bottom: black with white
    text when off, the color with black text when on."""
    import os
    try:
        img = _picture(spec["image"], os.stat(spec["image"]).st_mtime_ns).copy()
    except (OSError, ValueError):
        return None
    d = ImageDraw.Draw(img)
    text = spec.get("label") or ""
    if text:
        d.rectangle((0, KEY_SIZE - 30, KEY_SIZE, KEY_SIZE), fill=accent if on else BLACK)
        d.text((KEY_SIZE // 2, KEY_SIZE - 15), _fit(d, text, font(15), KEY_SIZE - 12), font=font(15),
               fill=INK if on else COLORS["white"], anchor="mm")
    elif on:
        d.rectangle((0, KEY_SIZE - 10, KEY_SIZE, KEY_SIZE), fill=accent)
    return img


def key_image(spec):
    """spec: icon, label, sub, style, color, image (a file path).

    Two looks only: plain (white on black) for off or not selected, and solid (black on a
    color) for on or selected. "dim" is plain in grey, for things that are not available."""
    spec = spec or {}
    style = spec.get("style", "plain")
    accent = color(spec.get("color"), "white")
    if spec.get("image"):
        pic = _picture_key(spec, accent, style == "solid")
        if pic:
            return pic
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


def wide_image(spec):
    """The whole strip as one picture. spec: title, text, detail, level, color."""
    spec = spec or {}
    accent = color(spec.get("color"), "dim")
    width = SEG_W * 4
    img = Image.new("RGB", (width, STRIP_H), BLACK)
    d = ImageDraw.Draw(img)
    pad, room = 20, width - 40
    detail = spec.get("detail") or ""
    f_small = font(14, "Regular")
    if detail:
        d.text((width - pad, 8), _fit(d, detail, f_small, room // 2), font=f_small, fill="#a3a8b0", anchor="ra")
    d.text((pad, 8), _fit(d, (spec.get("title") or "").upper(), font(13, "Bold"), room // 2),
           font=font(13, "Bold"), fill=accent)
    text = " ".join(str(spec.get("text") or "").split())
    one = next((s for s in (34, 28, 24) if d.textlength(text, font=font(s)) <= room), None)
    if one:
        d.text((pad, 56), text, font=font(one), fill="#ffffff", anchor="lm")
    else:
        for n, line in enumerate(_wrap(d, text, font(21), room)):
            d.text((pad, 44 + n * 26), line, font=font(21), fill="#ffffff", anchor="lm")
    level = spec.get("level")
    if level is not None:
        d.rectangle((pad, 91, pad + room, 94), fill="#26282c")
        d.rectangle((pad, 91, pad + int(room * max(0.0, min(1.0, level))), 94), fill=accent)
    return img


def strip_image(wide, sections):
    """A full-width picture with single sections laid over it. sections: {index: spec}."""
    img = wide_image(wide)
    for i, spec in sections.items():
        img.paste(segment_image(spec), (i * SEG_W, 0))
    return img


def hex_from_rgb(rgb):
    """A light's own color, lifted until black text reads on it."""
    r, g, b = (max(0, min(255, int(v))) for v in rgb[:3])
    top = max(r, g, b, 1)
    r, g, b = (v * 255 // top for v in (r, g, b))
    if 0.2126 * r + 0.7152 * g + 0.0722 * b < 110:      # deep blue or red: mix in white
        r, g, b = ((v + 255) // 2 for v in (r, g, b))
    return f"#{r:02x}{g:02x}{b:02x}"
