# Deckhand

Custom software for an Elgato Stream Deck + on Linux. ("Deckhand" is a working name.)

A background program owns the deck. Each screen is one JSON file in
`~/.config/deckhand/screens/`; every key and knob in it names what it does, so a
screen works on its own once written. Edit a file and the deck redraws within a second.

    python3 -m deckhand                  run in the foreground
    python3 -m deckhand --catalog        every action a screen can use
    python3 -m deckhand --check f.json   validate a screen file
    python3 -m deckhand approve          list screens waiting for approval
    python3 -m deckhand approve NAME     show a screen's commands and approve them

    systemctl --user status deckhand     the login service
    journalctl --user -u deckhand -f     its log

The app is at http://localhost:7337 (Deck editor, Screens with approval, Connections).

Agents connect over MCP at `http://localhost:7337/mcp` (localhost only). They can read
the catalog and read, check, save and show screens. They cannot approve commands.

Screens that use `run`, `items_cmd` or `agent.prompt` do nothing until approved, and
need approving again if any of those commands change.

Needs: Python 3, Pillow, PyGObject with Rsvg and cairo, dbus-python, `pactl`. No drivers.

Layout: `device.py` (USB), `render.py` (drawing, icons), `builtins.py` (actions),
`audio.py` / `media.py` / `agents.py` (what actions talk to), `trust.py` (approval),
`mcp.py` (agent tools), `web.py` + `web/index.html` (local app and API), `app.py` (main loop).
