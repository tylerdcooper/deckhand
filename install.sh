#!/bin/sh
# SPDX-License-Identifier: AGPL-3.0-or-later
# Install Deckhand for this user: it starts with every login, sits in the system tray, picks up a
# Stream Deck + whenever it is plugged in, and appears in the app launcher as "Deckhand".
# Runs from this folder, so a `git pull` followed by `systemctl --user restart deckhand` updates it.
#
#   ./install.sh           install or update
#   ./install.sh --udev    also let logged-in users open the deck (asks for your password once;
#                          only needed if the app says it may not open the deck)
#   ./uninstall.sh         remove it again
set -eu

here=$(cd "$(dirname "$0")" && pwd)
units="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user"
apps="${XDG_DATA_HOME:-$HOME/.local/share}/applications"
icons="${XDG_DATA_HOME:-$HOME/.local/share}/icons/hicolor/scalable/apps"
bin="$HOME/.local/bin"

python3 - <<'EOF' || { echo "Deckhand needs: python3-pillow python3-gobject python3-dbus pulseaudio-utils (pactl)"; exit 1; }
import PIL, gi, dbus
gi.require_version("Rsvg", "2.0")
from gi.repository import Rsvg
EOF

mkdir -p "$units" "$apps" "$icons" "$bin"

# The background service: after the desktop session is up (it needs KWin, the tray and sound),
# and stopped with it at logout.
cat > "$units/deckhand.service" <<EOF
[Unit]
Description=Deckhand: Stream Deck + controller
PartOf=graphical-session.target
After=graphical-session.target pipewire.service pipewire-pulse.service

[Service]
WorkingDirectory=$here
ExecStart=/usr/bin/python3 -u -m deckhand
Restart=on-failure
RestartSec=3

[Install]
WantedBy=graphical-session.target
EOF

# The command line: `deckhand open`, `deckhand approve`, `deckhand --catalog` ...
cat > "$bin/deckhand" <<EOF
#!/bin/sh
cd "$here" && exec python3 -m deckhand "\$@"
EOF
chmod +x "$bin/deckhand"

cp "$here/deckhand/icons/deckhand.svg" "$icons/deckhand.svg"

# Named after the window's Wayland app id (see deckhand/launch.py) so the taskbar shows this icon.
rm -f "$apps/deckhand.desktop"
cat > "$apps/chrome-deckhand.localhost__-Default.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=Deckhand
GenericName=Stream Deck controller
Comment=Set up what your Stream Deck + shows and does
Exec=$bin/deckhand open
Icon=$icons/deckhand.svg
Terminal=false
Categories=Utility;Settings;HardwareSettings;
Keywords=stream;deck;elgato;keys;knobs;macro;
StartupWMClass=chrome-deckhand.localhost__-Default
EOF
command -v update-desktop-database >/dev/null && update-desktop-database -q "$apps" || true
command -v gtk-update-icon-cache >/dev/null && gtk-update-icon-cache -q -t "$(dirname "$(dirname "$icons")")" 2>/dev/null || true

if [ "${1:-}" = "--udev" ]; then
    # uaccess gives whoever is logged in at the screen read/write access to Elgato decks.
    echo 'SUBSYSTEM=="hidraw", ATTRS{idVendor}=="0fd9", TAG+="uaccess"' |
        sudo tee /etc/udev/rules.d/70-deckhand.rules >/dev/null
    sudo udevadm control --reload
    sudo udevadm trigger --subsystem-match=hidraw --action=change
    echo "Logged-in users may now open Elgato decks."
fi

systemctl --user daemon-reload
# Older installs were wanted by default.target; move it to the desktop session.
systemctl --user disable deckhand.service >/dev/null 2>&1 || true
systemctl --user enable deckhand.service
systemctl --user restart deckhand.service

echo "Deckhand is installed and running."
echo "  App:      Deckhand in the app launcher, the tray icon, or  deckhand open"
echo "  Log:      journalctl --user -u deckhand -f"
