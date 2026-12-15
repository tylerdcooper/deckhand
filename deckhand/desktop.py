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
import time

PROPS = "org.freedesktop.DBus.Properties"
VIEWS = {"overview": "Overview", "grid": "Grid View", "windows": "Expose", "desktop": "Show Desktop"}
SHOTS = {"region": "-r", "window": "-a", "monitor": "-m", "all": "-f"}
BUS_NAME = "io.github.deckhand.Desktop"
# Plasma's power daemon: what its "Manually block sleep and screen locking" switch asks for.
POLICY = ("org.kde.Solid.PowerManagement.PolicyAgent", "/org/kde/Solid/PowerManagement/PolicyAgent",
          "org.kde.Solid.PowerManagement.PolicyAgent")
POWER = "org.freedesktop.PowerManagement"
INHIBITORS = ((POWER + ".Inhibit", "/org/freedesktop/PowerManagement/Inhibit"),
              ("org.freedesktop.ScreenSaver", "/ScreenSaver"))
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
        self.awake = self.plasma_awake = self.power_verified = self.power_ready = False
        self._blocks = {}
        self._requested_at = 0
        self._power_error = ""
        self.locked = False
        self.window = ("", "")                      # (app class, title) of the focused window
        self._dnd_cookie = None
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
        self._refresh_power()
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

    def _power_blocks(self):
        """Read PowerDevil's effective blocks. The battery widget owns its own pair."""
        try:
            active = self._get(*POLICY, "ActiveInhibitions")
        except Exception as e:
            if getattr(e, "get_dbus_name", lambda: "")() != "org.freedesktop.DBus.Error.UnknownProperty":
                raise
            # Plasma before ActiveInhibitions exposes just an app -> reason map.
            active = self._obj(*POLICY[:2]).ListInhibitions(dbus_interface=POLICY[2], timeout=1)
            return {str(who): {"sleep", "idle"} for who in active}
        blocks = {}
        for what, who, reason, mode, flags in active:
            if mode == "block":
                blocks.setdefault(str(who), set()).update(str(what).split(":"))
        return blocks

    def _refresh_power(self):
        try:
            blocks = self._power_blocks()
        except Exception:
            self.power_ready = False
            return
        self.power_ready = True
        self.plasma_awake = any(blocks.get(name, set()) & {"sleep", "idle"}
                                for name in ("plasmashell", "org.kde.plasmashell"))
        ours = blocks.get("deckhand", set())
        self.awake = bool(self._blocks or self.plasma_awake or ours)
        self.power_verified = {"sleep", "idle"} <= ours

    def power_display(self, *, key=False, push_sleep=False):
        if not self.power_ready:
            return "Unavailable", "Check Plasma", "moon", "dim"
        if self._power_error:
            return "Check power", self._power_error, "coffee" if self.awake else "moon", "red"
        if self.plasma_awake:
            return "Stay awake", "On in Plasma", "coffee", "amber"
        if self._blocks:
            # PowerDevil publishes new requests after a short grace period.
            if not self.power_verified:
                if time.monotonic() - self._requested_at > 9:
                    return "Unverified", "Check Plasma", "coffee", "red"
                return "Stay awake", "Checking Plasma…", "coffee", "amber"
            return "Stay awake", "Tap for auto" if key else "Turn left for auto", "coffee", "amber"
        if self.awake:
            return "Stay awake", "Waiting for Plasma", "coffee", "amber"
        detail = "Tap to stay awake" if key else "Press to sleep" if push_sleep else "Turn right to block"
        return "Auto sleep", detail, "moon", "blue"

    def _release_blocks(self):
        # Keep a failed release so another left turn can retry it. Only release
        # the two requests made by this connection, never another app's.
        for iface, (obj, cookie) in list(self._blocks.items()):
            try:
                obj.UnInhibit(cookie, dbus_interface=iface, timeout=2)
                del self._blocks[iface]
            except Exception as e:
                if getattr(e, "get_dbus_name", lambda: "")() in (
                        "org.freedesktop.DBus.Error.NameHasNoOwner", "org.freedesktop.DBus.Error.ServiceUnknown"):
                    # The original daemon exited, taking the old request with it.
                    del self._blocks[iface]
                    continue
                print("desktop: release failed:", repr(e), flush=True)
                self._power_error = "Turn left to retry"

    def set_awake(self, enabled):
        self._refresh_power()
        self._power_error = ""
        if not enabled:
            self._release_blocks()
        elif not self.power_ready:
            self._power_error = "Turn right to retry"
        elif not self.plasma_awake:
            if (len(self._blocks) == 2 and
                    (self.power_verified or time.monotonic() - self._requested_at <= 9)):
                return
            self._release_blocks()
            if self._blocks:
                return
            try:
                for iface, path in INHIBITORS:
                    obj = self._obj(iface, path)
                    cookie = obj.Inhibit("deckhand", AWAKE_REASON, dbus_interface=iface, timeout=2)
                    self._blocks[iface] = (obj, cookie)
                self._requested_at = time.monotonic()
                self.awake = True
            except Exception as e:
                print("desktop: block failed:", repr(e), flush=True)
                self._power_error = "Turn right to retry"
                self._release_blocks()
        self._refresh_power()

    def toggle_awake(self):
        self._refresh_power()
        self.set_awake(not self.awake)

    def sleep(self):
        """Suspend through Plasma only on an explicit press in verified automatic mode."""
        self._refresh_power()
        if not self.power_ready or self.awake or self._blocks or self._power_error:
            return
        try:
            power = self._obj(POWER, "/org/freedesktop/PowerManagement")
            if not power.CanSuspend(dbus_interface=POWER, timeout=1):
                self._power_error = "Sleep unavailable"
                return
            power.Suspend(dbus_interface=POWER, timeout=2)
        except Exception as e:
            print("desktop: sleep failed:", repr(e), flush=True)
            self._power_error = "Sleep failed"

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
