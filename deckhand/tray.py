# SPDX-License-Identifier: AGPL-3.0-or-later
"""The system tray icon: shows whether a deck is plugged in; click to open the app.

Plasma's tray speaks the StatusNotifierItem protocol over D-Bus, with its menu described by
com.canonical.dbusmenu. Both are served here with dbus-python, on the D-Bus thread that
desktop.Desktop.start() runs (setup() is called there with that thread's bus).
"""
from functools import lru_cache
import os
from pathlib import Path

from .tray_theme import plasma_dark

ICONS = Path(__file__).resolve().parent / "icons"
SNI = "org.kde.StatusNotifierItem"
WATCHER = "org.kde.StatusNotifierWatcher"
MENU = "com.canonical.dbusmenu"
PROPS = "org.freedesktop.DBus.Properties"
OPEN, STATUS, SEP, QUIT = 1, 2, 3, 4


@lru_cache(maxsize=4)
def tray_pixmaps(dark, active):
    """Give Plasma actual pixels so icon theme lookup cannot substitute the launcher tile."""
    import dbus
    from .render import svg_image
    artwork = ICONS / ("deckhand-tray.svg" if active else "deckhand-tray-off.svg")
    svg = artwork.read_text(encoding="utf-8")
    if not dark:
        svg = svg.replace("#ffffff", "#22262a")
    images = dbus.Array([], signature="(iiay)")
    for size in (16, 22, 24, 32, 44, 48, 64):
        # StatusNotifierItem expects network-order ARGB, PIL returns straight RGBA.
        rgba = svg_image(svg, size).tobytes()
        argb = bytearray(len(rgba))
        for target, source in enumerate((3, 0, 1, 2)):
            argb[target::4] = rgba[source::4]
        images.append(dbus.Struct((size, size, dbus.ByteArray(bytes(argb))), signature="iiay"))
    return images


def status_text(connected, asleep, others):
    if connected:
        return {"idle": "Stream Deck + is asleep · touch it to wake",
                "lock": "Stream Deck + is asleep while the computer is locked"}.get(asleep, "Stream Deck + connected")
    if others:
        return f"{others[0]} plugged in · only the Stream Deck + works with Deckhand"
    return "No Stream Deck + plugged in"


class Tray:
    def __init__(self, app, loop):
        self.app, self.loop = app, loop
        self.state = (False, None, [])
        self._item = self._menu = None
        self._revision = 1
        self._dark = plasma_dark()

    # ------------------------------------------------- from the app's thread
    def update(self, connected, asleep, others):
        state = (bool(connected), asleep, list(others))
        if state == self.state:
            return
        self.state = state
        if self._item:
            from gi.repository import GLib
            GLib.idle_add(self._changed)

    # ------------------------------------------------- on the D-Bus thread
    def _changed(self):
        self._item.NewIcon()
        self._item.NewToolTip()
        self._revision += 1
        self._menu.LayoutUpdated(self._revision, 0)
        return False

    def _check_theme(self):
        dark = plasma_dark()
        if self._dark != dark:
            self._dark = dark
            self._item.NewIcon()
        return True

    def _sni_props(self):
        import dbus
        connected, asleep, others = self.state
        text = status_text(*self.state)
        return {
            "Category": "Hardware", "Id": "deckhand", "Title": "Deckhand", "Status": "Active",
            "IconName": "", "IconPixmap": tray_pixmaps(self._dark, connected and not asleep),
            "IconThemePath": "", "AttentionIconName": "", "OverlayIconName": "",
            "ToolTip": dbus.Struct(("", dbus.Array([], signature="(iiay)"), "Deckhand", text), signature="sa(iiay)ss"),
            "Menu": dbus.ObjectPath("/MenuBar"), "ItemIsMenu": False, "WindowId": dbus.Int32(0),
        }

    def _items(self):
        return [(OPEN, {"label": "Open Deckhand"}),
                (STATUS, {"label": status_text(*self.state), "enabled": False}),
                (SEP, {"type": "separator"}),
                (QUIT, {"label": "Quit Deckhand (until next login)"})]

    def _layout(self):
        import dbus
        node = lambda i, props, kids=(), v=0: dbus.Struct(
            (dbus.Int32(i), dbus.Dictionary(props, signature="sv"), dbus.Array(kids, signature="v")),
            signature="ia{sv}av", variant_level=v)
        return node(0, {"children-display": "submenu"}, [node(i, p, v=1) for i, p in self._items()])

    def _clicked(self, item):
        from . import launch
        if item == OPEN:
            launch.open_window(self.app.config.get("port", 7337))
        elif item == QUIT and getattr(self.app, "stop", None):
            self.loop.call_soon_threadsafe(self.app.stop)

    def setup(self, bus):
        import dbus
        import dbus.service
        tray = self
        name = f"org.kde.StatusNotifierItem-{os.getpid()}-1"

        class Item(dbus.service.Object):
            @dbus.service.method(PROPS, in_signature="ss", out_signature="v")
            def Get(self, iface, prop):
                return tray._sni_props()[prop] if iface == SNI else Menu.props()[prop]

            @dbus.service.method(PROPS, in_signature="s", out_signature="a{sv}")
            def GetAll(self, iface):
                return tray._sni_props() if iface == SNI else {}

            @dbus.service.method(SNI, in_signature="ii")
            def Activate(self, x, y):
                tray._clicked(OPEN)

            @dbus.service.method(SNI, in_signature="ii")
            def SecondaryActivate(self, x, y):
                tray._clicked(OPEN)

            @dbus.service.method(SNI, in_signature="ii")
            def ContextMenu(self, x, y):
                pass

            @dbus.service.method(SNI, in_signature="is")
            def Scroll(self, delta, orientation):
                pass

            @dbus.service.signal(SNI)
            def NewIcon(self):
                pass

            @dbus.service.signal(SNI)
            def NewToolTip(self):
                pass

        class Menu(dbus.service.Object):
            @staticmethod
            def props():
                return {"Version": dbus.UInt32(3), "TextDirection": "ltr", "Status": "normal",
                        "IconThemePath": dbus.Array([], signature="s")}

            @dbus.service.method(PROPS, in_signature="ss", out_signature="v")
            def Get(self, iface, prop):
                return Menu.props()[prop]

            @dbus.service.method(PROPS, in_signature="s", out_signature="a{sv}")
            def GetAll(self, iface):
                return Menu.props()

            @dbus.service.method(MENU, in_signature="iias", out_signature="u(ia{sv}av)")
            def GetLayout(self, parent, depth, names):
                return dbus.UInt32(tray._revision), tray._layout()

            @dbus.service.method(MENU, in_signature="aias", out_signature="a(ia{sv})")
            def GetGroupProperties(self, ids, names):
                return [dbus.Struct((dbus.Int32(i), dbus.Dictionary(p, signature="sv")), signature="ia{sv}")
                        for i, p in tray._items() if not ids or i in ids]

            @dbus.service.method(MENU, in_signature="is", out_signature="v")
            def GetProperty(self, item, prop):
                return dict(tray._items()).get(item, {}).get(prop, "")

            @dbus.service.method(MENU, in_signature="isvu")
            def Event(self, item, event, data, stamp):
                if event == "clicked":
                    tray._clicked(item)

            @dbus.service.method(MENU, in_signature="a(isvu)", out_signature="ai")
            def EventGroup(self, events):
                for item, event, _, _ in events:
                    if event == "clicked":
                        tray._clicked(item)
                return dbus.Array([], signature="i")

            @dbus.service.method(MENU, in_signature="i", out_signature="b")
            def AboutToShow(self, item):
                return False

            @dbus.service.method(MENU, in_signature="ai", out_signature="aiai")
            def AboutToShowGroup(self, ids):
                return dbus.Array([], signature="i"), dbus.Array([], signature="i")

            @dbus.service.signal(MENU, signature="ui")
            def LayoutUpdated(self, revision, parent):
                pass

        self._busname = dbus.service.BusName(name, bus)
        self._item, self._menu = Item(bus, "/StatusNotifierItem"), Menu(bus, "/MenuBar")

        def register(owner):
            if owner:   # the tray host (plasmashell) is up, or has restarted
                try:
                    bus.get_object(WATCHER, "/StatusNotifierWatcher").RegisterStatusNotifierItem(
                        name, dbus_interface=WATCHER, timeout=2)
                except dbus.DBusException as e:
                    print("tray:", repr(e), flush=True)
        bus.watch_name_owner(WATCHER, register)
        from gi.repository import GLib
        GLib.timeout_add_seconds(3, self._check_theme)
