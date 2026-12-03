# Deckhand

Custom software for an Elgato Stream Deck + on Linux (KDE Plasma). ("Deckhand" is a working name.)

A background program owns the deck. Each screen is one JSON file in
`~/.config/deckhand/screens/`; every key and knob in it names what it does, so a screen works on
its own once written. Edit a file and the deck redraws within a second.

    python3 -m deckhand                  run in the foreground
    python3 -m deckhand --catalog        every action a screen can use
    python3 -m deckhand --check f.json   validate a screen file
    python3 -m deckhand approve          list screens waiting for approval
    python3 -m deckhand approve NAME     show a screen's commands and approve them
    python3 -m unittest discover -s tests

    systemctl --user status deckhand     the login service (copy deckhand.service to ~/.config/systemd/user/)
    journalctl --user -u deckhand -f     its log

## The app

http://localhost:7337 — **Deck** (edit keys, knobs and the strip on a drawing of the device, or use it
from the page; drag keys to swap, copy and paste, pictures on keys, screen settings when nothing is
selected, and a box to ask an agent for changes), **Screens** (order, approval, the raw file, earlier
versions with Restore, deleted screens), **Connections** (deck brightness and sleep, desktop, sound,
media, agents, Home Assistant).

## What a screen can do

- Keys: `do` on press, `hold` on a half-second hold, `"confirm": true` to need a one-second hold.
- Knobs: `turn`, `push`, `hold`, and on the strip above: `tap`, `swipe_up`, `swipe_down`.
- Any of those can be a list of steps run in order, with `wait` between them.
- `"strip": {"show": "clock" | "now_playing" | "text"}` uses the whole strip; a knob's own section
  still pops up for two seconds when it is turned.
- `"show_when"` makes the deck move to the screen by itself (an agent needs you, the microphone is
  in use, media is playing, a given app is in front, a Home Assistant state) and back afterwards.
- Actions: audio, media, desktop (virtual desktops, overview, lock, screenshot, Night Light,
  Do Not Disturb, monitor brightness), clock and timer, herdr agents, Home Assistant, `pick`, `run`,
  `open`. `--catalog` lists them all.

## Agents

Agents connect over MCP at `http://localhost:7337/mcp` (localhost only). They can read the catalog,
read, check, save and show screens, look through history and restore, list Home Assistant devices,
and ask you a question on the deck's keys (`deck_ask`). They cannot approve commands or press keys.

Screens that use `run`, `items_cmd`, `agent.prompt` or `ha.call` do nothing until approved, and need
approving again if any of those commands change. Approve in the app, or press a locked key on the
deck: its commands appear on the strip, and after you have stepped through all of them a held key approves.

Coding agents come from herdr by default. Set `"agents": "rex"` in `~/.config/deckhand/config.json` to
follow Rex instead (`rex.py`, written from Rex's docs and not yet tried against a real install).

Every change to a screen keeps the version before it in `~/.config/deckhand/history/`.

## Needs

Python 3, Pillow, PyGObject with Rsvg and cairo, dbus-python, `pactl`; KDE Plasma 6 for the desktop
actions. No drivers: the deck is read through `/dev/hidraw*`, which a logged-in user may open.

Layout: `device.py` (USB), `render.py` (drawing, icons), `schema.py` (screen format and checks),
`builtins.py` (actions), `audio.py` / `media.py` / `desktop.py` / `agents.py` / `rex.py` / `ha.py`
(what actions talk to), `trust.py` (approval), `history.py` (versions), `mcp.py` (agent tools),
`web.py` + `web/index.html` (local app and API), `app.py` (main loop).
