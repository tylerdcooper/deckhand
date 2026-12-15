# SPDX-License-Identifier: AGPL-3.0-or-later
"""The KDE Plasma desktop: virtual desktops, monitor brightness, Night Light, Do Not Disturb,
keeping the computer awake, lock, screenshots, and which window is in front.

Everything goes over the session D-Bus. The focused window is the one thing Plasma will not
answer on request, so a tiny KWin script reports each focus change to a D-Bus name we own.
"""
import os
import subprocess
import tempfile
import threading

PROPS = "org.freedesktop.DBus.Properties"
VIEWS = {"overview": "Overview", "grid": "Grid View", "windows": "Expose", "desktop": "Show Desktop"}
SHOTS = {"region": "-r", "window": "-a", "monitor": "-m", "all": "-f"}
BUS_NAME = "io.github.deckhand.Desktop"
# Plasma's power daemon: what its "Manually block sleep and screen locking" switch asks for.
POLICY = ("org.kde.Solid.PowerManagement.PolicyAgent", "/org/kde/Solid/PowerManagement/PolicyAgent",
          "org.kde.Solid.PowerManagement.PolicyAgent")
INTERRUPT_SESSION, CHANGE_SCREEN_SETTINGS = 1, 4      # PolicyAgent inhibition types: sleep, screen dimming
AWAKE_REASON = "Blocking sleep and screen locking from the Stream Deck"
SCRIPT = """
function report(w) {
    callDBus("%s", "/", "%s", "Window", w ? String(w.resourceClass) : "", w ? String(w.caption) : "");
}
workspace.windowActivated.connect(report);
report(workspace.activeWindow);
""" % (BUS_NAME, BUS_NAME)


class Display:
    def __init__(self, path, label, value, top):
        self.path, self.label, self.value, self.top = path, label, value, max(1, top)

    @property
    def percent(self):
        return round(self.value / self.top * 100)


class Desktop:
    def __init__(self, on_change=lambda: None):
        self.on_change = on_change
        self.desktops, self.current = [], None      # [(id, name)], id
        self.displays = []
        self.night_light = False
        self.night_available = False
        self.dnd = False
        self.awake = False                          # we are blocking sleep and screen locking
        self.locked = False
        self.window = ("", "")                      # (app class, title) of the focused window
        self._dnd_cookie = None
        self._awake_cookies = None                  # (power daemon cookie, screen locker cookie)
        try:
            import dbus
            self._dbus, self._bus = dbus, dbus.SessionBus()
        except Exception:
            self._dbus = self._bus = None
        self.available = bool(self._bus)

    # ----------------------------------------------------------- plumbing
    def _obj(self, service, path):
        return self._bus.get_object(service, path)

    def _get(self, service, path, iface, prop=None):
        o = self._obj(service, path)
        if prop:
            return o.Get(iface, prop, dbus_interface=PROPS, timeout=1)
        return o.GetAll(iface, dbus_interface=PROPS, timeout=1)

    def refresh(self):
        """Re-read everything that is shown on keys. Cheap enough to do every second."""
        if not self._bus:
            return
        try:
            d = self._get("org.kde.KWin", "/VirtualDesktopManager", "org.kde.KWin.VirtualDesktopManager")
            self.desktops = [(str(i), str(n)) for _, i, n in d.get("desktops", [])]
            self.current = str(d.get("current", ""))
        except Exception:
            self.desktops = []
        try:
            n = self._get("org.kde.KWin", "/org/kde/KWin/NightLight", "org.kde.KWin.NightLight")
            self.night_available = bool(n.get("available"))
            self.night_light = bool(n.get("enabled")) and not bool(n.get("inhibited"))
        except Exception:
            self.night_available = False
        try:
            names = self._get("org.kde.ScreenBrightness", "/org/kde/ScreenBrightness", "org.kde.ScreenBrightness",
                              "DisplaysDBusNames")
            shown = []
            for name in names:
                path = f"/org/kde/ScreenBrightness/{name}"
                p = self._get("org.kde.ScreenBrightness", path, "org.kde.ScreenBrightness.Display")
                shown.append(Display(path, str(p.get("Label", name)), int(p.get("Brightness", 0)),
                                     int(p.get("MaxBrightness", 1))))
            self.displays = shown
        except Exception:
            self.displays = []
        try:
            self.locked = bool(self._obj("org.freedesktop.ScreenSaver", "/ScreenSaver").GetActive(
                dbus_interface="org.freedesktop.ScreenSaver", timeout=1))
        except Exception:
            pass

    # ------------------------------------------------------------ actions
    def go_desktop(self, which):
        """which: a number from 1, "next" or "previous"."""
        if not self.desktops:
            return
        ids = [i for i, _ in self.desktops]
        at = ids.index(self.current) if self.current in ids else 0
        if which == "next":
            at = (at + 1) % len(ids)
        elif which == "previous":
            at = (at - 1) % len(ids)
        else:
            try:
                at = int(which) - 1
            except (TypeError, ValueError):
                return
        if 0 <= at < len(ids):
            self._call(lambda: self._obj("org.kde.KWin", "/VirtualDesktopManager").Set(
                "org.kde.KWin.VirtualDesktopManager", "current", ids[at], dbus_interface=PROPS, timeout=1))
            self.current = ids[at]

    def desktop_number(self):
        ids = [i for i, _ in self.desktops]
        return ids.index(self.current) + 1 if self.current in ids else 0

    def view(self, which):
        name = VIEWS.get(which)
        if name:
            self._call(lambda: self._obj("org.kde.kglobalaccel", "/component/kwin").invokeShortcut(
                name, dbus_interface="org.kde.kglobalaccel.Component", timeout=1))

    def lock(self):
        self._call(lambda: self._obj("org.freedesktop.ScreenSaver", "/ScreenSaver").Lock(
            dbus_interface="org.freedesktop.ScreenSaver", timeout=1))

    def screenshot(self, mode):
        flag = SHOTS.get(mode, "-r")
        try:
            subprocess.Popen(["spectacle", "-b", "-c", flag], stdin=subprocess.DEVNULL,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except OSError:
            pass

    def toggle_night_light(self):
        """Switches Night Light itself on or off, as the control in System Settings does."""
        want = not self.night_light
        try:
            subprocess.run(["kwriteconfig6", "--file", "kwinrc", "--group", "NightColor", "--key", "Active",
                            "true" if want else "false"], timeout=3, check=False)
        except (OSError, subprocess.TimeoutExpired):
            return
        self._call(lambda: self._obj("org.kde.KWin", "/KWin").reconfigure(dbus_interface="org.kde.KWin", timeout=1))
        self.night_light = want

    def toggle_dnd(self):
        """Do Not Disturb lasts while this program holds it; quitting Deckhand lifts it."""
        notes = lambda: self._obj("org.freedesktop.Notifications", "/org/freedesktop/Notifications")
        if self._dnd_cookie is None:
            def start():
                self._dnd_cookie = notes().Inhibit("deckhand", "Do Not Disturb from the Stream Deck", {},
                                                   dbus_interface="org.freedesktop.Notifications", timeout=1)
            self._call(start)
        else:
            cookie, self._dnd_cookie = self._dnd_cookie, None
            self._call(lambda: notes().UnInhibit(cookie, dbus_interface="org.freedesktop.Notifications", timeout=1))
        self.dnd = self._dnd_cookie is not None

    def toggle_awake(self):
        """Blocks sleep and screen locking the way the switch in Plasma's power applet does: one
        inhibition with the power daemon (no sleep, no screen dimming or turning off) and one with
        the screen locker. Plasma lists it under that switch as Deckhand's. It lasts while this
        program holds it; quitting Deckhand lifts it."""
        if self._awake_cookies is None:
            def start():
                power = self._bus.get_object(*POLICY[:2]).AddInhibition(
                    self._dbus.UInt32(INTERRUPT_SESSION | CHANGE_SCREEN_SETTINGS), "deckhand", AWAKE_REASON,
                    dbus_interface=POLICY[2], timeout=2)
                try:
                    lock = self._screensaver().Inhibit("deckhand", AWAKE_REASON,
                                                       dbus_interface="org.freedesktop.ScreenSaver", timeout=2)
                except Exception:
                    self._release_power(power)
                    raise
                self._awake_cookies = (power, lock)
            self._call(start)
        else:
            (power, lock), self._awake_cookies = self._awake_cookies, None
            self._call(lambda: self._release_power(power))
            self._call(lambda: self._screensaver().UnInhibit(lock, dbus_interface="org.freedesktop.ScreenSaver",
                                                             timeout=2))
        self.awake = self._awake_cookies is not None

    def _release_power(self, cookie):
        self._bus.get_object(*POLICY[:2]).ReleaseInhibition(cookie, dbus_interface=POLICY[2], timeout=2)

    def _screensaver(self):
        return self._obj("org.freedesktop.ScreenSaver", "/ScreenSaver")

    def display(self, needle=None):
        if needle:
            return next((d for d in self.displays if str(needle).lower() in d.label.lower()), None)
        return self.displays[0] if self.displays else None

    def change_brightness(self, needle, delta_percent):
        """Without a name, every monitor moves together."""
        for d in ([self.display(needle)] if needle else self.displays):
            if not d:
                continue
            d.value = max(0, min(d.top, d.value + round(d.top * delta_percent / 100)))
            self._call(lambda d=d: self._obj("org.kde.ScreenBrightness", d.path).SetBrightness(
                self._dbus.Int32(d.value), self._dbus.UInt32(0),
                dbus_interface="org.kde.ScreenBrightness.Display", timeout=1))

    def _call(self, fn):
        if not self._bus:
            return
        try:
            fn()
        except Exception as e:
            print("desktop:", repr(e), flush=True)

    # ---------------------------------------------- the D-Bus listener thread
    def start(self, loop, setups=()):
        """Run a GLib main loop on its own thread for everything that listens on D-Bus: the
        focused-window reports, plus each of `setups` (called with the bus, on that thread).
        `loop` is the asyncio loop to hand results back to."""
        if not self._bus:
            return
        threading.Thread(target=self._listen, args=(loop, list(setups)), daemon=True).start()

    def _listen(self, loop, setups):
        try:
            import dbus.service
            from dbus.mainloop.glib import DBusGMainLoop
            from gi.repository import GLib
            dbus = self._dbus
            bus = dbus.SessionBus(mainloop=DBusGMainLoop(), private=True)
            owner = self

            class Receiver(dbus.service.Object):
                @dbus.service.method(BUS_NAME, in_signature="ss")
                def Window(self, app, title):
                    def apply():
                        if owner.window != (str(app), str(title)):
                            owner.window = (str(app), str(title))
                            owner.on_change()
                    loop.call_soon_threadsafe(apply)

            self._name = dbus.service.BusName(BUS_NAME, bus)
            self._receiver = Receiver(bus, "/")
            for setup in setups:
                try:
                    setup(bus)
                except Exception as e:
                    print("desktop:", getattr(setup, "__qualname__", setup), "failed:", repr(e), flush=True)
            # KWin may start after us (at login) or restart: load the script each time it appears.
            bus.watch_name_owner("org.kde.KWin", lambda name: name and GLib.timeout_add(500, self._load_script, bus))
            GLib.MainLoop().run()
        except Exception as e:
            print("desktop: window tracking is off:", repr(e), flush=True)

    def _load_script(self, bus):
        try:
            path = os.path.join(tempfile.gettempdir(), f"deckhand-focus-{os.getuid()}.js")
            with open(path, "w") as f:
                f.write(SCRIPT)
            scripting = bus.get_object("org.kde.KWin", "/Scripting")
            scripting.unloadScript("deckhand", dbus_interface="org.kde.kwin.Scripting", timeout=2)
            number = scripting.loadScript(path, "deckhand", dbus_interface="org.kde.kwin.Scripting", signature="ss",
                                          timeout=2)
            bus.get_object("org.kde.KWin", f"/Scripting/Script{int(number)}").run(
                dbus_interface="org.kde.kwin.Script", timeout=2)
            print("desktop: following the focused window", flush=True)
        except Exception as e:
            print("desktop: window tracking is off:", repr(e), flush=True)
        return False
