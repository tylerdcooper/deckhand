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

# Icons are single stroked paths on a 24x24 grid, sorted into groups for the picker.
from .icon_library import GROUPS as ICON_GROUPS, ICONS  # noqa: E402,F401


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
    return svg_image(svg, size)


def svg_image(svg, size):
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
    """spec: icon, label, sub, style, color, image (a file path), show ("all", or a big icon with "icon", "icon_label" or "icon_sub").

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

    show = spec.get("show") or ("icon" if spec.get("icon_only") else "all")
    if spec.get("icon") and show in ("icon", "icon_label", "icon_sub"):
        # A big icon, with nothing under it or with one line: the name or the details.
        line = (spec.get("label") if show == "icon_label" else spec.get("sub") if show == "icon_sub" else "") or ""
        size = 64 if line else 80
        f_line = font(17)
        height = size + (6 + 20 if line else 0)
        y = (KEY_SIZE - height) // 2
        mark = icon(spec["icon"], size, fg)
        img.paste(mark, ((KEY_SIZE - size) // 2, y), mark)
        if line:
            d.text((KEY_SIZE // 2, y + size + 6 + 10), _fit(d, line, f_line, KEY_SIZE - 12), font=f_line, fill=fg, anchor="mm")
        return img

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
    """spec: label, value, detail, optional icon, level (0-1 or None), color."""
    spec = spec or {}
    accent = color(spec.get("color"), "dim")
    img = Image.new("RGB", (SEG_W, STRIP_H), BLACK)
    d = ImageDraw.Draw(img)
    pad, width = 14, SEG_W - 28
    d.text((pad, 8), _fit(d, (spec.get("label") or "").upper(), font(13, "Bold"), width),
           font=font(13, "Bold"), fill=accent)
    value = spec.get("value") or ""
    left, room = pad, width
    if spec.get("icon"):
        mark = icon(spec["icon"], 29, accent)
        img.paste(mark, (pad, 30), mark)
        left, room = pad + 37, width - 37
    sizes = (22, 19) if spec.get("icon") else (26, 22, 19)
    f_value = next((font(s) for s in sizes if d.textlength(value, font=font(s)) <= room), font(19))
    d.text((left, 46), _fit(d, value, f_value, room), font=f_value, fill="#ffffff", anchor="lm")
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
