# SPDX-License-Identifier: AGPL-3.0-or-later
"""Media players over MPRIS (D-Bus): play/pause, next, previous."""
PREFIX = "org.mpris.MediaPlayer2."
PATH = "/org/mpris/MediaPlayer2"
PLAYER = "org.mpris.MediaPlayer2.Player"
PROPS = "org.freedesktop.DBus.Properties"


class Media:
    def __init__(self):
        self.player = None      # bus name of the player we act on
        self.label = ""         # e.g. "Firefox"
        self.playing = False
        self.title = self.artist = ""
        try:
            import dbus
            self._dbus = dbus
            self._bus = dbus.SessionBus()
        except Exception:
            self._dbus = self._bus = None

    def _get(self, name, iface, prop):
        obj = self._bus.get_object(name, PATH)
        return obj.Get(iface, prop, dbus_interface=PROPS, timeout=1)

    def refresh(self):
        """Pick the playing player if there is one, else keep the last, else any."""
        if not self._bus:
            return
        try:
            names = [str(n) for n in self._bus.list_names() if str(n).startswith(PREFIX)]
        except Exception:
            return
        status = {}
        for n in names:
            try:
                status[n] = str(self._get(n, PLAYER, "PlaybackStatus"))
            except Exception:
                pass
        playing = [n for n, s in status.items() if s == "Playing"]
        if playing:
            self.player = self.player if self.player in playing else playing[0]
        elif self.player not in status:
            self.player = next(iter(status), None)
        self.playing = status.get(self.player) == "Playing"
        self.label = ""
        if self.player:
            try:
                self.label = str(self._get(self.player, "org.mpris.MediaPlayer2", "Identity"))
            except Exception:
                self.label = self.player[len(PREFIX):].split(".")[0].title()
        self.title = self.artist = ""
        if self.player:
            try:
                meta = self._get(self.player, PLAYER, "Metadata")
                self.title = str(meta.get("xesam:title", ""))
                self.artist = ", ".join(str(a) for a in meta.get("xesam:artist", []))
            except Exception:
                pass

    def call(self, method):
        """method: PlayPause, Next or Previous."""
        if not (self._bus and self.player):
            return
        try:
            obj = self._bus.get_object(self.player, PATH)
            getattr(obj, method)(dbus_interface=PLAYER, timeout=1)
        except Exception:
            pass
