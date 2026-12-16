# SPDX-License-Identifier: AGPL-3.0-or-later
"""Stream Deck + over raw hidraw. No drivers or libraries needed."""
import fcntl
import glob
import io
import os
import struct

HID_ID = "00000FD9:00000084"  # Elgato Stream Deck +
ELGATO = "00000FD9:"
KEYS = 8
KNOBS = 4
KEY_SIZE = 120
STRIP_W, STRIP_H = 800, 100
SEG_W = STRIP_W // KNOBS
PACKET = 1024
SYSFS = "/sys/class/hidraw"


def scan():
    """(path of a Stream Deck +, or None; names of other Elgato devices plugged in)."""
    found, others = None, []
    for d in sorted(glob.glob(SYSFS + "/hidraw*")):
        try:
            with open(d + "/device/uevent") as uevent:
                text = uevent.read()
        except OSError:
            continue
        if HID_ID in text and not found:
            found = "/dev/" + os.path.basename(d)
        elif ELGATO in text:
            name = next((l.split("=", 1)[1] for l in text.splitlines() if l.startswith("HID_NAME=")), "")
            name = name.replace("Elgato Systems GmbH", "").replace("Elgato", "").strip() or "Elgato device"
            if name not in others:
                others.append(name)
    return found, others


def find_path():
    return scan()[0]


def monitor(on_change):
    """Call on_change(action, device node) whenever a hidraw device comes or goes.

    Returns the udev monitor (its fileno() is what to wait on), or None when pyudev is missing,
    in which case the caller falls back to looking every few seconds."""
    try:
        import pyudev
    except ImportError:
        return None
    m = pyudev.Monitor.from_netlink(pyudev.Context())
    m.filter_by("hidraw")
    m.start()

    def drain():
        while True:
            dev = m.poll(timeout=0)
            if dev is None:
                return
            on_change(dev.action, dev.device_node)
    m.drain = drain
    return m


def _jpeg(img):
    buf = io.BytesIO()
    img.convert("RGB").save(buf, "JPEG", quality=92)
    return buf.getvalue()


class Deck:
    def __init__(self, path):
        self.path = path
        self.fd = os.open(path, os.O_RDWR | os.O_NONBLOCK)
        self._keys = [0] * KEYS
        self._pushes = [0] * KNOBS

    def close(self):
        try:
            os.close(self.fd)
        except OSError:
            pass

    def _feature_get(self, report_id, n=32):
        buf = bytearray(n)
        buf[0] = report_id
        fcntl.ioctl(self.fd, 0xC0004807 | (n << 16), buf)  # HIDIOCGFEATURE
        return bytes(buf)

    def _feature_set(self, data, n=32):
        buf = bytearray(data.ljust(n, b"\0"))
        fcntl.ioctl(self.fd, 0xC0004806 | (n << 16), buf)  # HIDIOCSFEATURE

    def serial(self):
        return self._feature_get(0x06)[2:].split(b"\0")[0].decode(errors="replace")

    def firmware(self):
        return self._feature_get(0x05)[6:].split(b"\0")[0].decode(errors="replace")

    def set_brightness(self, percent):
        self._feature_set(bytes([0x03, 0x08, max(0, min(100, int(percent)))]))

    def _write(self, data):
        # The fd is non-blocking for reads; retry the rare short EAGAIN on write.
        while True:
            try:
                os.write(self.fd, data)
                return
            except BlockingIOError:
                continue

    def set_key(self, index, img):
        """index 0-7, img 120x120."""
        data, page = _jpeg(img), 0
        while data:
            chunk, data = data[: PACKET - 8], data[PACKET - 8:]
            head = struct.pack("<BBBBHH", 2, 7, index, 0 if data else 1, len(chunk), page)
            self._write((head + chunk).ljust(PACKET, b"\0"))
            page += 1

    def set_strip(self, x, img):
        """Draw img on the touch strip with its left edge at x."""
        data, page = _jpeg(img), 0
        while data:
            chunk, data = data[: PACKET - 16], data[PACKET - 16:]
            head = struct.pack("<BBHHHHBHHB", 2, 0x0C, x, 0, img.width, img.height,
                               0 if data else 1, page, len(chunk), 0)
            self._write((head + chunk).ljust(PACKET, b"\0"))
            page += 1

    def read_events(self):
        """Drain pending input. Yields tuples:
        ("key", i, down) ("push", i, down) ("turn", i, delta)
        ("tap", x, y) ("hold", x, y) ("swipe", x0, y0, x1, y1)"""
        out = []
        while True:
            try:
                r = os.read(self.fd, 64)
            except BlockingIOError:
                break
            if not r:
                raise OSError("Stream Deck disconnected")
            if len(r) < 5 or r[0] != 1:
                continue
            kind = r[1]
            if kind == 0:
                now = list(r[4:4 + KEYS])
                for i, (a, b) in enumerate(zip(self._keys, now)):
                    if a != b:
                        out.append(("key", i, bool(b)))
                self._keys = now
            elif kind == 3 and r[4] == 0:
                now = list(r[5:5 + KNOBS])
                for i, (a, b) in enumerate(zip(self._pushes, now)):
                    if a != b:
                        out.append(("push", i, bool(b)))
                self._pushes = now
            elif kind == 3 and r[4] == 1:
                for i, d in enumerate(struct.unpack_from("<4b", r, 5)):
                    if d:
                        out.append(("turn", i, d))
            elif kind == 2:
                x, y = struct.unpack_from("<HH", r, 6)
                if r[4] == 1:
                    out.append(("tap", x, y))
                elif r[4] == 2:
                    out.append(("hold", x, y))
                elif r[4] == 3:
                    x1, y1 = struct.unpack_from("<HH", r, 10)
                    out.append(("swipe", x, y, x1, y1))
        return out
