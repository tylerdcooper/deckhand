#!/bin/sh
# SPDX-License-Identifier: AGPL-3.0-or-later
# Remove what install.sh set up. Your screens, settings and history in ~/.config/deckhand stay.
set -u
units="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user"
data="${XDG_DATA_HOME:-$HOME/.local/share}"

systemctl --user disable --now deckhand-update.timer 2>/dev/null
systemctl --user stop deckhand-update.service 2>/dev/null
rm -f "$units/deckhand-update.timer" "$units/deckhand-update.service" "$HOME/.local/lib/deckhand/auto_update.py"
systemctl --user disable --now deckhand.service 2>/dev/null
rm -f "$units/deckhand.service" "$data/applications/deckhand.desktop" "$data/applications/chrome-deckhand.localhost__-Default.desktop" \
      "$data/icons/hicolor/scalable/apps/deckhand.svg" "$HOME/.local/bin/deckhand"
systemctl --user daemon-reload
if [ -e /etc/udev/rules.d/70-deckhand.rules ]; then
    echo "The deck access rule stays: remove it with  sudo rm /etc/udev/rules.d/70-deckhand.rules"
fi
echo "Deckhand is removed. Your screens and settings are still in ~/.config/deckhand."
