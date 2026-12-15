# SPDX-License-Identifier: AGPL-3.0-or-later
"""Shared WebSocket transport for Home Assistant and uffda."""
import asyncio
import base64
import hashlib
import json
import os
import ssl
import struct
import urllib.parse


class Closed(Exception):
    pass


class Socket:
    """Just enough of a WebSocket client: text frames in and out, ping/pong, close."""

    def __init__(self, reader, writer):
        self.reader, self.writer = reader, writer

    @classmethod
    async def connect(cls, url, path="/api/websocket", token=None):
        u = urllib.parse.urlparse(url)
        secure = u.scheme in ("https", "wss")
        host, port = u.hostname, u.port or (443 if secure else 80)
        reader, writer = await asyncio.wait_for(
            asyncio.open_connection(host, port, ssl=ssl.create_default_context() if secure else None), 10)
        key = base64.b64encode(os.urandom(16)).decode()
        auth = f"Authorization: Bearer {token}\r\n" if token else ""
        writer.write((f"GET {path} HTTP/1.1\r\nHost: {host}:{port}\r\nUpgrade: websocket\r\n"
                      f"{auth}Connection: Upgrade\r\nSec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n").encode())
        await writer.drain()
        head = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), 10)
        accept = base64.b64encode(hashlib.sha1((key + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11").encode()).digest())
        lines = head.split(b"\r\n")
        headers = {k.lower(): v.strip() for k, v in (l.split(b":", 1) for l in lines[1:] if b":" in l)}
        if b" 101 " not in lines[0] or headers.get(b"sec-websocket-accept") != accept:
            writer.close()
            raise Closed("WebSocket handshake failed")
        return cls(reader, writer)

    def _frame(self, opcode, payload):
        mask = os.urandom(4)
        n = len(payload)
        head = bytes([0x80 | opcode]) + (bytes([0x80 | n]) if n < 126 else
                                         bytes([0x80 | 126]) + struct.pack(">H", n) if n < 65536 else
                                         bytes([0x80 | 127]) + struct.pack(">Q", n))
        self.writer.write(head + mask + bytes(b ^ mask[i % 4] for i, b in enumerate(payload)))

    async def send(self, obj):
        self._frame(1, json.dumps(obj, separators=(",", ":")).encode())
        await self.writer.drain()

    async def recv(self):
        parts = []
        size = 0
        while True:
            b0, b1 = await self.reader.readexactly(2)
            n = b1 & 0x7F
            if n == 126:
                n = struct.unpack(">H", await self.reader.readexactly(2))[0]
            elif n == 127:
                n = struct.unpack(">Q", await self.reader.readexactly(8))[0]
            size += n
            if size > 16 * 1024 * 1024:
                raise Closed("Message too large")
            mask = await self.reader.readexactly(4) if b1 & 0x80 else None
            data = await self.reader.readexactly(n)
            if mask:
                data = bytes(b ^ mask[i % 4] for i, b in enumerate(data))
            opcode = b0 & 0x0F
            if opcode == 8:
                raise Closed("Server closed the connection")
            if opcode == 9:
                self._frame(10, data)
                await self.writer.drain()
                continue
            if opcode == 10:
                continue
            parts.append(data)
            if b0 & 0x80:
                return json.loads(b"".join(parts))

    def close(self):
        try:
            self.writer.close()
        except Exception:
            pass
