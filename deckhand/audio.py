# SPDX-License-Identifier: AGPL-3.0-or-later
"""PipeWire / PulseAudio state and control through pactl."""
import asyncio
from . import processes
import json
import os
import re
from pathlib import Path

# KDE's sound settings keep device renames here, as WirePlumber rules. Deckhand edits the same file,
# so a name set in either place shows up in both (and in every other app).
RENAMES = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "wireplumber" / "wireplumber.conf.d" / "00-plasma-pa.conf"
RULES = {"alsa": "monitor.alsa.rules", "bluez5": "monitor.bluez.rules"}
NAME_KEYS = ("alsa.card_name", "alsa.long_card_name", "device.description", "device.name", "node.description", "node.nick")


async def _run(*args):
    proc = await asyncio.create_subprocess_exec(
        *args, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
    out, _ = await processes.output(proc)
    return out.decode(errors="replace")


async def _json(*args):
    try:
        return json.loads(await _run("pactl", "-f", "json", *args))
    except (json.JSONDecodeError, FileNotFoundError):
        return []


def _percent(volume):
    vals = [int(str(ch.get("value_percent", "0")).rstrip("%") or 0) for ch in (volume or {}).values()]
    return max(vals) if vals else 0


def short_name(description):
    """'CalDigit TS4 Audio - Rear Analog Stereo' -> 'CalDigit TS4 Audio - Rear'."""
    return re.sub(r"\s+(Analog|Digital)\s+(Stereo|Mono|Surround.*)(\s*\(.*\))?$", "", description or "").strip()


class Device:
    def __init__(self, raw):
        self.name = raw["name"]
        self.description = raw.get("description") or self.name
        self.label = short_name(self.description)
        self.volume = _percent(raw.get("volume"))
        self.muted = bool(raw.get("mute"))
        props = raw.get("properties") or {}
        self.api = props.get("device.api", "")
        self.hardware = props.get("api.alsa.card.name") or props.get("device.product.name") or ""

    @property
    def renamable(self):
        return self.api in RULES

    def matches(self, needle):
        needle = (needle or "").lower()
        return bool(needle) and (needle in self.name.lower() or needle in self.description.lower())


class App:
    def __init__(self, raw):
        props = raw.get("properties", {})
        self.index = raw["index"]
        self.label = props.get("application.name") or props.get("media.name") or f"Stream {self.index}"
        self.volume = _percent(raw.get("volume"))
        self.muted = bool(raw.get("mute"))


class Audio:
    def __init__(self):
        self.outputs, self.inputs, self.apps = [], [], []
        self.recording = []       # names of apps using a microphone right now
        self.default_output = self.default_input = None

    async def refresh(self):
        sinks, sources, streams, info, taps = await asyncio.gather(
            _json("list", "sinks"), _json("list", "sources"), _json("list", "sink-inputs"), _json("info"),
            _json("list", "source-outputs"))
        # Volume meters also open the microphone; they are not a call.
        self.recording = [p.get("application.name") or "app" for p in (t.get("properties", {}) for t in taps)
                          if "peak" not in str(p.get("media.name", "")).lower()
                          and "pavucontrol" not in str(p.get("application.id", "")).lower()
                          and p.get("stream.monitor") != "true"]
        self.outputs = [Device(s) for s in sinks]
        self.inputs = [Device(s) for s in sources
                       if s.get("properties", {}).get("device.class") != "monitor"
                       and not s["name"].endswith(".monitor")]
        self.apps = [App(s) for s in streams]
        info = info if isinstance(info, dict) else {}
        self.default_output = info.get("default_sink_name")
        self.default_input = info.get("default_source_name")

    # lookups -----------------------------------------------------------
    def output(self, needle=None):
        if needle:
            return next((d for d in self.outputs if d.matches(needle)), None)
        return next((d for d in self.outputs if d.name == self.default_output), None)

    def input(self, needle=None):
        if needle:
            return next((d for d in self.inputs if d.matches(needle)), None)
        return next((d for d in self.inputs if d.name == self.default_input), None)

    # changes (each also updates the local copy so the deck redraws at once) --
    async def _set_volume(self, kind, dev, percent):
        dev.volume = max(0, min(100, int(percent)))
        await _run("pactl", f"set-{kind}-volume", dev.name, f"{dev.volume}%")

    async def change_output_volume(self, delta):
        dev = self.output()
        if dev:
            await self._set_volume("sink", dev, dev.volume + delta)

    async def change_input_volume(self, delta):
        dev = self.input()
        if dev:
            await self._set_volume("source", dev, dev.volume + delta)

    async def toggle_output_mute(self):
        dev = self.output()
        if dev:
            dev.muted = not dev.muted
            await _run("pactl", "set-sink-mute", dev.name, "1" if dev.muted else "0")

    async def toggle_input_mute(self):
        dev = self.input()
        if dev:
            dev.muted = not dev.muted
            await _run("pactl", "set-source-mute", dev.name, "1" if dev.muted else "0")

    async def use_output(self, dev):
        self.default_output = dev.name
        await _run("pactl", "set-default-sink", dev.name)

    async def use_input(self, dev):
        self.default_input = dev.name
        await _run("pactl", "set-default-source", dev.name)

    async def change_app_volume(self, app, delta):
        app.volume = max(0, min(100, app.volume + delta))
        await _run("pactl", "set-sink-input-volume", str(app.index), f"{app.volume}%")

    async def watch(self, on_change):
        """Call on_change() whenever something audio-related changes. Runs forever."""
        while True:
            proc = None
            try:
                proc = await asyncio.create_subprocess_exec(
                    "pactl", "subscribe", stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
                # (Re)connected: the sound server may have restarted, e.g. after a device was
                # renamed, and a restart sends no change events. Read everything again.
                on_change()
                async for line in proc.stdout:
                    if any(w in line for w in (b"sink", b"source", b"server")):
                        on_change()
            except (OSError, asyncio.IncompleteReadError):
                pass
            finally:
                if proc is not None:
                    await processes.finish(proc)
            await asyncio.sleep(2)

    # renaming ------------------------------------------------------------
    async def rename(self, dev, new_name):
        """Give a device a new name everywhere, as KDE's sound settings do: a WirePlumber rule, then a
        restart of WirePlumber so it takes effect (sound cuts out for a moment). An empty name, or
        the hardware's own name, removes the rule and so goes back to the original name."""
        if not dev.renamable:
            raise ValueError("this device can't be renamed")
        new_name = " ".join(str(new_name or "").split())[:60]
        try:
            text = RENAMES.read_text() if RENAMES.exists() else ""
            conf = json.loads(text) if text.strip() else {}
        except (OSError, json.JSONDecodeError):
            raise ValueError(f"can't read {RENAMES}, so nothing was changed")
        if not isinstance(conf, dict):
            raise ValueError(f"{RENAMES} isn't in the expected form, so nothing was changed")
        for section in ("monitor.alsa.rules", "monitor.bluez-midi.rules", "monitor.bluez.rules"):
            conf.setdefault(section, [])
        rules = conf[RULES[dev.api]]
        rules[:] = [r for r in rules if not any(m.get("node.name") == dev.name for m in r.get("matches", []))]
        if new_name and new_name != dev.hardware:
            rules.append({"actions": {"update-props": {k: new_name for k in NAME_KEYS}},
                          "matches": [{"node.name": dev.name, "port.monitor": "!true"}]})
        RENAMES.parent.mkdir(parents=True, exist_ok=True)
        tmp = RENAMES.with_suffix(".tmp")
        tmp.write_text(json.dumps(conf, indent=4) + "\n")
        tmp.replace(RENAMES)
        dev.description = dev.label = new_name or dev.hardware
        await _run("systemctl", "--user", "restart", "wireplumber")
