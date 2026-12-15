#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Take the README's screenshots: python3 tools/screenshots.py

Runs the real Deckhand app page and key drawing, but in a throwaway home folder and with made-up
sample data (sound devices, media, agents, Home Assistant, Adafruit IO) instead of this computer's,
so nothing personal ends up in a picture. Then drives headless Chrome over its DevTools protocol
and writes the pictures to docs/screenshots/. Needs Google Chrome or Chromium.
"""
import asyncio
import base64
import io
import json
import os
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path
from types import SimpleNamespace

REPO = Path(__file__).resolve().parent.parent
OUT = REPO / "docs" / "screenshots"
PORT, DEBUG_PORT = 7399, 9399
WIDTH, HEIGHT, SCALE = 1440, 900, 1.5

HOME = Path(tempfile.mkdtemp(prefix="deckhand-shots-"))
os.environ["HOME"] = str(HOME)              # before importing deckhand: its folders follow HOME
sys.path.insert(0, str(REPO))

from deckhand import trust  # noqa: E402
from deckhand.agents import Agent  # noqa: E402
from deckhand.app import App  # noqa: E402
from deckhand.audio import App as AudioApp, Device  # noqa: E402
from deckhand.desktop import Display  # noqa: E402
from deckhand.schema import check_screen  # noqa: E402
from deckhand.web import Web  # noqa: E402

LAMP = "light.desk_lamp"
SCREENS = {
    "home": {"screen": "home", "title": "Home", "keys": {
        "1": {"do": "audio.output", "device": "Speakers", "label": "Speakers", "icon": "speaker"},
        "2": {"do": "audio.output", "device": "Headphones", "label": "Headphones", "icon": "headphones"},
        "3": {"do": "audio.mic_mute"},
        "4": {"do": "media.play_pause"},
        "5": {"do": "ha.toggle", "entity": LAMP},
        "6": {"do": "aio.toggle", "feed": "office-fan", "label": "Fan", "icon": "fan"},
        "7": {"do": "agent.seat", "seat": 1},
        "8": {"do": "agent.seat", "seat": 2}},
        "knobs": {"1": {"label": "Volume", "turn": "audio.volume", "push": "audio.mute"},
                  "2": {"label": "Mic", "turn": "audio.mic_gain", "push": "audio.mic_mute"},
                  "3": {"label": "Lamp", "turn": "ha.brightness", "entity": LAMP, "push": "ha.toggle"},
                  "4": {"label": "Timer", "turn": "timer", "push": "timer"}}},
    "office": {"screen": "office", "title": "Office", "keys": {
        "1": {"do": "ha.toggle", "entity": LAMP},
        "2": {"do": "ha.toggle", "entity": "light.ceiling"},
        "3": {"do": "ha.toggle", "entity": "light.shelf_strip"},
        "4": {"do": "ha.scene", "entity": "scene.focus", "icon": "target"},
        "5": {"do": "aio.value", "feed": "office.temperature", "icon": "thermometer"},
        "6": {"do": "aio.value", "feed": "office.humidity", "icon": "droplet"},
        "7": {"do": "desktop.night_light"},
        "8": {"do": "desktop.lock", "confirm": True}},
        "knobs": {"1": {"label": "Lamp", "turn": "ha.brightness", "entity": LAMP, "push": "ha.toggle"},
                  "2": {"label": "Ceiling", "turn": "ha.brightness", "entity": "light.ceiling", "push": "ha.toggle"},
                  "3": {"label": "Fan speed", "turn": "aio.number", "feed": "fan-speed", "min": 0, "max": 10},
                  "4": {"label": "Monitors", "turn": "desktop.brightness"}},
        "strip": {"show": "clock"}},
    "music": {"screen": "music", "title": "Music", "keys": {
        "1": {"do": "media.previous"}, "2": {"do": "media.play_pause"}, "3": {"do": "media.next"},
        "4": {"do": "audio.mute"},
        "5": {"do": "audio.output", "device": "Speakers", "label": "Speakers", "icon": "speaker"},
        "6": {"do": "audio.output", "device": "Headphones", "label": "Headphones", "icon": "headphones"}},
        "knobs": {"1": {"label": "Volume", "turn": "audio.volume", "push": "audio.mute"},
                  "2": {"label": "Spotify", "turn": "audio.app_volume", "push": "audio.next_app"}},
        "strip": {"show": "now_playing"}, "show_when": {"media": "playing"}},
    "deploy": {"screen": "deploy", "title": "Deploy", "keys": {
        "1": {"do": "run", "cmd": "git -C ~/sites/blog pull", "label": "Pull", "icon": "download"},
        "2": {"do": "run", "cmd": "make -C ~/sites/blog test", "label": "Test", "icon": "check"},
        "3": {"do": "run", "cmd": "make -C ~/sites/blog deploy", "label": "Deploy", "icon": "upload", "confirm": True},
        "4": {"do": "open", "url": "https://example.com", "label": "Site", "icon": "globe"}}},
}


def fake_system(app):
    """Sample data in place of this computer's sound, media, desktop, agents and connections."""
    def dev(name, label, volume, muted=False):
        d = Device({"name": name, "properties": {"device.api": "alsa"}})
        d.name, d.description, d.label, d.volume, d.muted = name, label, label, volume, muted
        return d
    a = app.audio
    a.outputs = [dev("speakers", "Speakers", 42), dev("headphones", "Headphones", 60)]
    a.inputs = [dev("usb-mic", "USB Microphone", 80)]
    a.default_output, a.default_input = "speakers", "usb-mic"
    music = object.__new__(AudioApp)
    music.index, music.label, music.volume, music.muted = 1, "Spotify", 70, False
    a.apps, a.recording = [music], []

    async def nothing():
        return None
    a.refresh = nothing
    m = app.media
    m.player, m.label, m.playing, m.title, m.artist = "org.mpris.MediaPlayer2.spotify", "Spotify", True, "Weightless", "Marconi Union"
    d = app.desktop
    d.available, d.desktops, d.current = True, [("1", "Main"), ("2", "Code")], "1"
    d.displays = [Display("/demo/1", "Main monitor", 80, 100)]
    d.night_light, d.night_available, d.window, d.locked = True, True, ("firefox", "Deckhand"), False
    ag = app.agents
    ag.available = True
    ag.list = [Agent({"pane_id": "1", "terminal_title_stripped": "Fix the login bug", "agent_status": "blocked"}),
               Agent({"pane_id": "2", "terminal_title_stripped": "Write the docs", "agent_status": "working"})]

    async def same():
        return False
    ag.refresh = same
    ha = app.ha
    ha.url, ha._token, ha.connected = "http://homeassistant.local:8123", "demo", True
    ha.states = {
        LAMP: {"state": "on", "attributes": {"friendly_name": "Desk lamp", "brightness": 200, "color_mode": "hs",
                                            "rgb_color": [255, 170, 70]}},
        "light.ceiling": {"state": "off", "attributes": {"friendly_name": "Ceiling", "color_mode": "brightness"}},
        "light.shelf_strip": {"state": "on", "attributes": {"friendly_name": "Shelf", "brightness": 255,
                                                           "color_mode": "hs", "rgb_color": [120, 90, 255]}},
        "scene.focus": {"state": "scening", "attributes": {"friendly_name": "Focus"}},
    }
    ha.area_of = {LAMP: "Office", "light.ceiling": "Office", "light.shelf_strip": "Office", "scene.focus": "Office"}
    io_ = app.aio
    io_.username, io_._key, io_.connected = "demo", "demo", True
    io_.feeds = {"office-fan": {"name": "Office fan", "value": "ON", "unit": "", "group": ""},
                 "office.temperature": {"name": "Temperature", "value": "21.4", "unit": "°C", "group": "Office"},
                 "office.humidity": {"name": "Humidity", "value": "38", "unit": "%", "group": "Office"},
                 "fan-speed": {"name": "Fan speed", "value": "6", "unit": "", "group": ""}}
    app.idle.available = True
    app.deck = SimpleNamespace(path="/dev/hidraw-demo", set_brightness=lambda p: None,
                               set_key=lambda i, img: None, set_strip=lambda x, img: None)
    app.deck_info = {"serial": "DEMO00000000", "firmware": "1.0.0"}


# ------------------------------------------------- a tiny DevTools client
class Chrome:
    def __init__(self, reader, writer):
        self.reader, self.writer, self.n = reader, writer, 0

    @classmethod
    async def open(cls):
        url = json.load(urllib.request.urlopen(f"http://127.0.0.1:{DEBUG_PORT}/json/list"))
        url = next(t["webSocketDebuggerUrl"] for t in url if t["type"] == "page")
        path = url.split(str(DEBUG_PORT), 1)[1]
        reader, writer = await asyncio.open_connection("127.0.0.1", DEBUG_PORT)
        key = base64.b64encode(os.urandom(16)).decode()
        writer.write((f"GET {path} HTTP/1.1\r\nHost: 127.0.0.1:{DEBUG_PORT}\r\nUpgrade: websocket\r\n"
                      f"Connection: Upgrade\r\nSec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n").encode())
        await reader.readuntil(b"\r\n\r\n")
        return cls(reader, writer)

    async def call(self, method, **params):
        self.n += 1
        data, mask = json.dumps({"id": self.n, "method": method, "params": params}).encode(), os.urandom(4)
        n = len(data)
        head = bytes([0x81]) + (bytes([0x80 | n]) if n < 126 else bytes([0xFE]) + struct.pack(">H", n) if n < 65536
                                else bytes([0xFF]) + struct.pack(">Q", n))
        self.writer.write(head + mask + bytes(b ^ mask[i % 4] for i, b in enumerate(data)))
        await self.writer.drain()
        while True:
            msg = json.loads(await self._frame())
            if msg.get("id") == self.n:
                if "error" in msg:
                    raise RuntimeError(f"{method}: {msg['error']}")
                return msg.get("result", {})

    async def _frame(self):
        parts = []
        while True:
            b0, b1 = await self.reader.readexactly(2)
            n = b1 & 0x7F
            if n == 126:
                n = struct.unpack(">H", await self.reader.readexactly(2))[0]
            elif n == 127:
                n = struct.unpack(">Q", await self.reader.readexactly(8))[0]
            parts.append(await self.reader.readexactly(n))
            if b0 & 0x80:
                return b"".join(parts)

    async def js(self, expression):
        r = await self.call("Runtime.evaluate", expression=expression, returnByValue=True, awaitPromise=True)
        return r.get("result", {}).get("value")

    async def shot(self, name, element=None, pad=24):
        params = {"format": "png"}
        if element:
            box = await self.js(f"(() => {{ const r = document.querySelector({json.dumps(element)}).getBoundingClientRect();"
                                " return [r.x, r.y, r.width, r.height]; })()")
            x, y, w, h = box
            params["clip"] = {"x": max(0, x - pad), "y": max(0, y - pad), "width": w + 2 * pad, "height": h + 2 * pad, "scale": 1}
        data = base64.b64decode((await self.call("Page.captureScreenshot", **params))["data"])
        from PIL import Image
        img = Image.open(io.BytesIO(data))
        img.save(OUT / f"{name}.png", optimize=True)
        print("  wrote", (OUT / f"{name}.png").relative_to(REPO), f"{img.width}x{img.height}")


async def take(app):
    browser = next((b for b in ("google-chrome", "google-chrome-stable", "chromium-browser", "chromium") if shutil.which(b)), None)
    if not browser:
        sys.exit("needs Google Chrome or Chromium")
    proc = subprocess.Popen([browser, "--headless=new", f"--remote-debugging-port={DEBUG_PORT}", "--remote-allow-origins=*",
                             f"--user-data-dir={HOME / 'chrome'}", "--hide-scrollbars", "--no-first-run", "about:blank"],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        for _ in range(100):
            try:
                urllib.request.urlopen(f"http://127.0.0.1:{DEBUG_PORT}/json/version", timeout=1)
                break
            except OSError:
                await asyncio.sleep(0.1)
        c = await Chrome.open()
        await c.call("Emulation.setDeviceMetricsOverride", width=WIDTH, height=HEIGHT, deviceScaleFactor=SCALE, mobile=False)
        await c.call("Page.navigate", url=f"http://localhost:{PORT}/")
        await asyncio.sleep(2.5)

        async def screen(title):
            await c.js(f"[...document.querySelectorAll('.nav button')].find((b) => b.textContent.trim() === {json.dumps(title)}).click()")
            await asyncio.sleep(1.5)

        # 1. Editing a key on the Home screen.
        await c.js("document.querySelectorAll('.keys button')[4].click()")
        await asyncio.sleep(1)
        await c.shot("editor")
        # 2. The device drawing alone, on a screen with lights, sensors and a full-width clock.
        await screen("Office")
        await c.shot("deck", ".deck")
        # 3. An agent asks a question on the deck.
        await screen("Home")
        app.ask("The login tests pass. Open a pull request?", ["Open it", "Not yet", "Show me the diff"], "Fix the login bug")
        await asyncio.sleep(2)
        await c.shot("question")
        app.overlays.clear()
        app.asks.clear()
        # 4. A screen that runs commands, waiting for approval.
        await c.js("location.hash = '#screens'; location.reload()")
        await asyncio.sleep(2.5)
        await c.js("[...document.querySelectorAll('.screenrow button.plain')].find((b) => b.textContent.includes('Deploy')).click()")
        await asyncio.sleep(1.5)
        await c.shot("screens")
        # 5. Connections.
        await c.call("Emulation.setDeviceMetricsOverride", width=WIDTH, height=1450, deviceScaleFactor=SCALE, mobile=False)
        await c.js("location.hash = '#connections'; location.reload()")
        await asyncio.sleep(2.5)
        await c.shot("connections")
    finally:
        proc.terminate()


async def main():
    screens = HOME / ".config" / "deckhand" / "screens"
    screens.mkdir(parents=True)
    for name, data in SCREENS.items():
        problems = check_screen(data)
        if problems:
            sys.exit(f"{name}: {problems}")
        older = json.loads(json.dumps(data))
        older["keys"].pop("8", None)
        (screens / f"{name}.json").write_text(json.dumps(older if name == "home" else data, indent=2))
    (HOME / ".config" / "deckhand" / "config.json").write_text(json.dumps({"order": list(SCREENS)}))
    app = App()
    app.load_config()
    app.load_screens(force=True)
    app.save_screen("home", SCREENS["home"], show=False, by="agent")   # so Home has an earlier version
    app._approved = trust.load()
    fake_system(app)
    app.go_to("home")
    web = Web(app, PORT)
    state = web.state
    web.state = lambda: {**state(), "port": 7337}     # show the port people will really use
    server = asyncio.create_task(web.serve())
    await asyncio.sleep(0.5)
    OUT.mkdir(parents=True, exist_ok=True)
    try:
        await take(app)
    finally:
        server.cancel()
        shutil.rmtree(HOME, ignore_errors=True)


if __name__ == "__main__":
    with socket.socket() as s:
        if s.connect_ex(("127.0.0.1", PORT)) == 0:
            sys.exit(f"port {PORT} is busy")
    asyncio.run(main())
