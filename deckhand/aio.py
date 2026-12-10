# SPDX-License-Identifier: AGPL-3.0-or-later
"""Adafruit IO: live feed values, and sending new ones.

The feed list (with each feed's latest value) comes from the REST API; after that, values arrive
and are sent over Adafruit IO's MQTT service, so keys change the moment a feed does. The MQTT client
is written by hand (just CONNECT, SUBSCRIBE, PUBLISH at QoS 0 and PING) so nothing extra is needed.

The username and key are kept in ~/.config/deckhand/aio.json (readable only by you) and are only
ever sent to io.adafruit.com.
"""
import asyncio
import json
import os
import ssl
import struct
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

STORE = Path.home() / ".config" / "deckhand" / "aio.json"
HOST, PORT = "io.adafruit.com", 8883
API = "https://io.adafruit.com/api/v2"
KEEPALIVE = 60
REFRESH = 300            # seconds between re-reading the feed list (new feeds, renames)


class Rejected(Exception):
    pass


def _string(text):
    raw = text.encode()
    return struct.pack(">H", len(raw)) + raw


def _packet(kind, body):
    n, length = len(body), b""
    while True:                                   # MQTT's variable-length "remaining length"
        byte, n = n % 128, n // 128
        length += bytes([byte | (0x80 if n else 0)])
        if not n:
            return bytes([kind]) + length + body


class AdafruitIO:
    def __init__(self, on_change=lambda: None):
        self.on_change = on_change
        self.username, self._key = "", ""
        self.connected, self.error = False, ""
        self.feeds = {}            # feed key -> {"name", "value", "unit", "group"}
        self._writer = None
        self._changed = asyncio.Event()
        self._rejected = False
        self._pending = {}         # feed key -> (value, task): knob turns waiting to be sent
        self._packet_id = 0
        self.load()

    # ----------------------------------------------------------- settings
    @property
    def configured(self):
        return bool(self.username and self._key)

    def load(self):
        try:
            d = json.loads(STORE.read_text())
            self.username, self._key = d.get("username", ""), d.get("key", "")
        except (OSError, json.JSONDecodeError, AttributeError):
            pass

    def configure(self, username, key):
        self.username, self._key = (username or "").strip(), (key or "").strip()
        STORE.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(STORE, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            json.dump({"username": self.username, "key": self._key}, f)
        os.chmod(STORE, 0o600)
        self._restart()

    def forget(self):
        self.username = self._key = ""
        self.feeds = {}
        try:
            STORE.unlink()
        except OSError:
            pass
        self._restart()

    def _restart(self):
        self._rejected, self.error = False, ""
        if self._writer:
            self._writer.close()
        self._changed.set()

    # ------------------------------------------------------------ reading
    def get(self, feed):
        return self.feeds.get(str(feed or ""))

    def value(self, feed):
        return (self.get(feed) or {}).get("value")

    def name(self, feed):
        return (self.get(feed) or {}).get("name") or str(feed or "")

    def list(self, search=None, limit=500):
        out = []
        for key in sorted(self.feeds):
            f = self.feeds[key]
            if search and search.lower() not in (key + " " + f["name"] + " " + f["group"]).lower():
                continue
            out.append({"feed": key, "name": f["name"], "group": f["group"], "value": f["value"], "unit": f["unit"]})
            if len(out) >= limit:
                break
        return out

    def summary(self):
        return {"configured": self.configured, "connected": self.connected, "error": self.error,
                "username": self.username, "feeds": len(self.feeds)}

    # ------------------------------------------------------------- acting
    def send(self, feed, value, wait=0.0):
        """Send a value to a feed. With `wait`, only the last value sent within that many seconds
        goes out: a knob being turned sends once it stops, which keeps within Adafruit IO's rate limit."""
        feed, value = str(feed or ""), str(value)
        if feed not in self.feeds:
            return
        self.feeds[feed]["value"] = value          # show it at once; the feed echoes it back
        old = self._pending.pop(feed, None)
        if old:
            old[1].cancel()

        async def later():
            if wait:
                await asyncio.sleep(wait)
            self._pending.pop(feed, None)
            await self._publish(f"{self.username}/feeds/{feed}", value)
        self._pending[feed] = (value, asyncio.create_task(later()))

    async def _publish(self, topic, payload):
        if not (self._writer and self.connected):
            return
        try:
            self._writer.write(_packet(0x30, _string(topic) + payload.encode()))
            await self._writer.drain()
        except OSError:
            pass

    # -------------------------------------------------------------- REST
    def _fetch_feeds(self):
        req = urllib.request.Request(f"{API}/{urllib.parse.quote(self.username)}/feeds",
                                     headers={"X-AIO-Key": self._key, "Accept": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=15) as r:
                data = json.load(r)
        except urllib.error.HTTPError as e:
            if e.code in (401, 403, 404):
                raise Rejected("Adafruit IO did not accept that username and key")
            raise OSError(f"Adafruit IO answered {e.code}")
        feeds = {}
        for f in data if isinstance(data, list) else []:
            if isinstance(f, dict) and f.get("key"):
                group = (f.get("group") or {}).get("name", "") if isinstance(f.get("group"), dict) else ""
                feeds[f["key"]] = {"name": f.get("name") or f["key"], "value": f.get("last_value"),
                                   "unit": f.get("unit_symbol") or "", "group": group}
        return feeds

    # -------------------------------------------------------------- MQTT
    async def _session(self):
        self.feeds = await asyncio.to_thread(self._fetch_feeds)
        self.on_change()
        reader, writer = await asyncio.wait_for(
            asyncio.open_connection(HOST, PORT, ssl=ssl.create_default_context()), 15)
        self._writer = writer
        try:
            client = f"deckhand-{os.getpid()}-{int(time.time()) % 100000}"
            writer.write(_packet(0x10, _string("MQTT") + bytes([4, 0xC2]) + struct.pack(">H", KEEPALIVE)
                                 + _string(client) + _string(self.username) + _string(self._key)))
            await writer.drain()
            kind, body = await asyncio.wait_for(self._read(reader), 15)
            if kind != 0x20 or len(body) < 2:
                raise OSError("Adafruit IO did not answer like an MQTT server")
            if body[1] in (4, 5):
                raise Rejected("Adafruit IO did not accept that username and key")
            if body[1]:
                raise OSError(f"Adafruit IO refused the connection (code {body[1]})")
            topics = [f"{self.username}/feeds/{k}" for k in self.feeds]
            topics += [f"{self.username}/errors", f"{self.username}/throttle"]
            for i in range(0, len(topics), 20):
                self._packet_id = self._packet_id % 65535 + 1
                body = struct.pack(">H", self._packet_id) + b"".join(_string(t) + b"\0" for t in topics[i:i + 20])
                writer.write(_packet(0x82, body))
            await writer.drain()
            self.connected, self.error = True, ""
            self.on_change()
            ping = asyncio.create_task(self._ping(writer))
            refreshed = time.monotonic()
            try:
                while not self._changed.is_set():
                    try:
                        kind, body = await asyncio.wait_for(self._read(reader), 5)
                    except asyncio.TimeoutError:
                        if time.monotonic() - refreshed > REFRESH:
                            known = set(self.feeds)
                            fresh = await asyncio.to_thread(self._fetch_feeds)
                            for k, f in fresh.items():
                                f["value"] = self.feeds.get(k, f)["value"] if k in known else f["value"]
                            self.feeds, refreshed = fresh, time.monotonic()
                            if set(fresh) != known:
                                self._changed.set()   # new feeds: reconnect to subscribe to them
                                return
                        continue
                    if kind & 0xF0 == 0x30:
                        self._message(kind, body)
            finally:
                ping.cancel()
        finally:
            self.connected, self._writer = False, None
            writer.close()

    def _message(self, kind, body):
        n, = struct.unpack_from(">H", body)
        topic = body[2:2 + n].decode(errors="replace")
        rest = body[2 + n:]
        if kind & 0x06:                                # QoS 1 or 2 carries a packet id
            rest = rest[2:]
        payload = rest.decode(errors="replace")
        what = topic.split("/")
        if len(what) == 3 and what[1] == "feeds" and what[2] in self.feeds:
            if what[2] not in self._pending:           # don't jump back while a knob is still turning
                self.feeds[what[2]]["value"] = payload
            self.on_change()
        elif topic.endswith(("/errors", "/throttle")):
            self.error = payload.strip()[:200]
            self.on_change()

    async def _ping(self, writer):
        while True:
            await asyncio.sleep(KEEPALIVE / 2)
            writer.write(b"\xc0\x00")
            await writer.drain()

    @staticmethod
    async def _read(reader):
        kind = (await reader.readexactly(1))[0]
        length, shift = 0, 0
        while True:
            b = (await reader.readexactly(1))[0]
            length |= (b & 0x7F) << shift
            shift += 7
            if not b & 0x80:
                break
        return kind, await reader.readexactly(length) if length else b""

    async def run(self):
        """Stay connected for as long as a username and key are set. Runs forever."""
        while True:
            self._changed.clear()
            if self.configured and not self._rejected:
                try:
                    await self._session()
                except Rejected as e:
                    self._rejected, self.error = True, str(e)
                except (OSError, asyncio.TimeoutError, asyncio.IncompleteReadError, ssl.SSLError, ValueError) as e:
                    self.error = "" if self._changed.is_set() else \
                        "could not reach Adafruit IO" + (f" ({e})" if str(e) else "")
                self.on_change()
            try:
                await asyncio.wait_for(self._changed.wait(), 10 if self.configured and not self._rejected else None)
            except asyncio.TimeoutError:
                pass
