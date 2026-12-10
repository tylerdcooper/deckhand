# SPDX-License-Identifier: AGPL-3.0-or-later
"""Is anyone using this computer? Asked of the Wayland compositor (KWin) directly.

Plasma on Wayland will not tell other programs how long the keyboard and mouse have been idle
over D-Bus, but every compositor offers the ext-idle-notify-v1 protocol: ask to be told when
there has been no input for N milliseconds, and again when input resumes. This speaks just
enough of the Wayland wire format for that, with no libraries.
"""
import asyncio
import os
import socket
import struct

DISPLAY, REGISTRY, SYNC, SEAT, NOTIFIER, NOTE = 1, 2, 3, 4, 5, 6


def _string(text):
    raw = text.encode() + b"\0"
    return struct.pack("<I", len(raw)) + raw + b"\0" * (-len(raw) % 4)


def _message(obj, opcode, payload=b""):
    return struct.pack("<II", obj, (8 + len(payload)) << 16 | opcode) + payload


class Idle:
    """`idle` is True once there has been no keyboard, mouse or touch input for `seconds`."""

    def __init__(self, on_change=lambda: None):
        self.on_change = on_change
        self.idle = False
        self.available = False
        self._task = None
        self._seconds = None

    def watch(self, seconds):
        """(Re)start watching with a new idle time. 0 or None stops watching."""
        seconds = int(seconds or 0)
        if seconds == self._seconds and self._task and not self._task.done():
            return
        self._seconds = seconds
        if self._task:
            self._task.cancel()
        self.idle = False
        self._task = asyncio.create_task(self._run(seconds)) if seconds else None

    async def _run(self, seconds):
        while True:
            try:
                await self._session(seconds)
            except asyncio.CancelledError:
                raise
            except Exception as e:  # the compositor restarted, or does not offer the protocol
                if self.available:
                    print("idle: lost the compositor:", repr(e), flush=True)
                self.available = False
            self.idle = False
            await asyncio.sleep(10)

    async def _session(self, seconds):
        name = os.environ.get("WAYLAND_DISPLAY")
        if not name:
            raise OSError("no WAYLAND_DISPLAY")
        path = name if name.startswith("/") else os.path.join(os.environ.get("XDG_RUNTIME_DIR", ""), name)
        reader, writer = await asyncio.open_unix_connection(path)
        try:
            writer.write(_message(DISPLAY, 1, struct.pack("<I", REGISTRY)) + _message(DISPLAY, 0, struct.pack("<I", SYNC)))
            globals_ = {}
            while True:                                      # collect the globals until the sync comes back
                obj, op, body = await self._read(reader)
                if obj == REGISTRY and op == 0:
                    gname, = struct.unpack_from("<I", body)
                    n, = struct.unpack_from("<I", body, 4)
                    iface = body[8:8 + n - 1].decode()
                    version, = struct.unpack_from("<I", body, 8 + n + (-n % 4))
                    globals_[iface] = (gname, version)
                elif obj == SYNC:
                    break
                elif obj == DISPLAY and op == 0:
                    raise OSError("wayland error")
            if "ext_idle_notifier_v1" not in globals_ or "wl_seat" not in globals_:
                raise OSError("the compositor does not offer ext-idle-notify-v1")

            def bind(iface, new_id, version):
                return _message(REGISTRY, 0, struct.pack("<I", globals_[iface][0]) + _string(iface)
                                + struct.pack("<II", version, new_id))
            # Version 2 can ignore idle inhibitors (a playing video keeps the screen awake, but
            # nobody is touching anything): only real input counts here.
            v2 = globals_["ext_idle_notifier_v1"][1] >= 2
            writer.write(bind("wl_seat", SEAT, 1) + bind("ext_idle_notifier_v1", NOTIFIER, 2 if v2 else 1)
                         + _message(NOTIFIER, 2 if v2 else 1, struct.pack("<III", NOTE, seconds * 1000, SEAT)))
            await writer.drain()
            self.available = True
            while True:
                obj, op, _ = await self._read(reader)
                if obj == NOTE and op in (0, 1) and self.idle != (op == 0):
                    self.idle = op == 0
                    self.on_change()
                elif obj == DISPLAY and op == 0:
                    raise OSError("wayland error")
        finally:
            writer.close()

    @staticmethod
    async def _read(reader):
        head = await reader.readexactly(8)
        obj, word = struct.unpack("<II", head)
        return obj, word & 0xFFFF, await reader.readexactly((word >> 16) - 8)
