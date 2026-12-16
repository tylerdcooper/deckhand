# SPDX-License-Identifier: AGPL-3.0-or-later
"""Coding agents running in herdr: their state, focusing one, sending it a prompt.

This is the only file that knows about herdr, so another source (Rex) can replace it later.
"""
import asyncio
from . import processes
import json
import shutil


class Agent:
    def __init__(self, raw):
        self.id = raw.get("pane_id") or raw.get("terminal_id")
        self.title = raw.get("terminal_title_stripped") or raw.get("agent") or "Agent"
        self.status = raw.get("agent_status") or "unknown"  # idle, working, blocked, done, unknown
        self.focused = bool(raw.get("focused"))

    def matches(self, needle):
        return bool(needle) and needle.lower() in self.title.lower()


class Agents:
    def __init__(self):
        self.list = []
        self.available = bool(shutil.which("herdr"))

    async def _herdr(self, *args):
        proc = await asyncio.create_subprocess_exec(
            "herdr", *args, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
        out, _ = await processes.output(proc)
        return out.decode(errors="replace")

    async def refresh(self):
        """Returns True when anything changed."""
        if not self.available:
            return False
        try:
            raw = json.loads(await self._herdr("agent", "list"))
            new = [Agent(a) for a in raw.get("result", {}).get("agents", [])]
        except (json.JSONDecodeError, OSError, asyncio.TimeoutError):
            new = []
        changed = [(a.id, a.title, a.status) for a in new] != [(a.id, a.title, a.status) for a in self.list]
        self.list = new
        return changed

    def find(self, needle=None, seat=None):
        """By part of the title, or by seat number (1 = first agent)."""
        if needle:
            return next((a for a in self.list if a.matches(needle)), None)
        if seat and 1 <= int(seat) <= len(self.list):
            return self.list[int(seat) - 1]
        return None

    def summary(self):
        return [{"title": a.title, "status": a.status} for a in self.list]

    async def focus(self, agent):
        await self._herdr("agent", "focus", agent.id)

    async def prompt(self, agent, text):
        await self._herdr("agent", "prompt", agent.id, text)
