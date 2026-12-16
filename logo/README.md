# Deckhand logo

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="deckhand-logo.svg">
  <img src="deckhand-logo-light.svg" alt="Deckhand" height="64">
</picture>

The mark is a **D** built from the Stream Deck + itself: its stem is a column of three keys with the
top one lit, and its bowl is half a knob with the pointer cut out. It sits on a dark tile, in the
deck's own look: white on black for keys that are off, amber for the one that is on.

## Files

| File | Use it for |
| --- | --- |
| [`deckhand-mark.svg`](deckhand-mark.svg) | The mark on its own: app icon, avatars, favicons. 24 px and up. |
| [`deckhand-logo.svg`](deckhand-logo.svg) | Mark and name, for dark backgrounds. |
| [`deckhand-logo-light.svg`](deckhand-logo-light.svg) | Mark and name, for light backgrounds. |
| [`deckhand-tray.svg`](deckhand-tray.svg) | One-color mark for the system tray and other 16–22 px places. |
| [`deckhand-tray-off.svg`](deckhand-tray-off.svg) | The same mark at 45% opacity when disconnected or asleep. |
| [`png/`](png) | The mark at 16–1024 px, both lockups 1200 px wide, and `social-preview.png` (1280×640) for the repo's social preview. |
| [`variants/`](variants) | The uffda hub light and dark tiles, plus the alternate amber and initial-letter concepts. |
| [`alternate-hand/`](alternate-hand) | The other finished concept, a hand made of keys, kept for reference. `build.py` regenerates it. |

The app's own copies are in [`../deckhand/icons`](../deckhand/icons): `deckhand.svg` (the mark),
`logo.svg` (the dark lockup, used in the app's header) and the two tray icons.
The tray follows the [uffda hub desktop standard](https://uffdahub.com/developers/#tray).
The white SVGs switch to charcoal on light panels. Keep their transparent cutouts and
leave the launcher artwork in full color.

## uffda hub

The hub supplies the rounded corners. Use the full-bleed [navy tile](variants/uffda-light.svg) on light cards and the [cream tile](variants/uffda-dark.svg) on dark cards. Both keep the original Dial D and one amber key. These two variants are specific to uffda. The desktop uses the original mark.

## Colors

| | Hex | |
| --- | --- | --- |
| Tile | `#151515` | The background of the mark. |
| Key and name, on dark | `#e8e8e8` | |
| Name, on light | `#151515` | |
| Lit key | `#f5a524` | The only accent. Keep it to the one key. |

## Using it

- Below 24 px use the tray icon. The tiled mark still reads at 16 px, but its keys run together.
- Leave clear space around the logo at least as wide as one key (a quarter of the mark's height).
- The letters of "Deckhand" are drawn shapes, not a font: use the files as they are; don't retype the name.
- Don't recolor the mark, add outlines or shadows to it, or light more than one key.

All the files are plain SVG (rectangles and paths only, no fonts, filters or images), so they
scale cleanly and are safe to embed anywhere.

The logo files are covered by the same [license](../LICENSE) as the rest of Deckhand. Please don't use
the logo or the name for a different project in a way that suggests it is Deckhand.
