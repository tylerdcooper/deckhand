# SPDX-License-Identifier: AGPL-3.0-or-later
"""Coding agents running in Rex (superlogical.com/rex), as a drop-in for agents.py (herdr).

Written from Rex's documentation and not yet tried against a real Rex install. Rex has no command
that lists terminals with their status, so this follows `rex events -s SESSION --json` for each
session and keeps the latest program status (OSC 7501) per terminal block:
idle, working, done, blocked or error.
"""
import asyncio
from . import processes
import base64
import json
import shutil


def _b64(text):
    try:
        return base64.b64decode(text).decode(errors="replace") if text else ""
    except ValueError:
        return str(text)


class Agent:
    def __init__(self, block):
        self.id = block
        self.title = "Agent"
        self.status = "unknown"
        self.focused = False

    def matches(self, needle):
        return bool(needle) and needle.lower() in self.title.lower()


class Agents:
    def __init__(self):
        self.available = bool(shutil.which("rex"))
        self._blocks = {}            # block id -> Agent, in the order they first reported
        self._watching = {}          # session id -> task
        self.list = []

    async def _rex(self, *args, timeout=5):
        proc = await asyncio.create_subprocess_exec(
            "rex", *args, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
        out, _ = await processes.output(proc, timeout)
        return out.decode(errors="replace")

    async def refresh(self):
        """Start following any new session. Returns True when the list changed."""
        if not self.available:
            return False
        try:
            sessions = json.loads(await self._rex("ls", "--json")).get("sessions", [])
        except (json.JSONDecodeError, OSError, asyncio.TimeoutError, AttributeError):
            sessions = []
        for sid, task in list(self._watching.items()):
            if task.done():
                if not task.cancelled():
                    task.exception()
                self._watching.pop(sid)
        for s in sessions:
            sid = s.get("session_id")
            if sid and (sid not in self._watching or self._watching[sid].done()):
                self._watching[sid] = asyncio.create_task(self._follow(sid))
        before = [(a.id, a.title, a.status) for a in self.list]
        self.list = [a for a in self._blocks.values() if a.status != "clear"]
        return before != [(a.id, a.title, a.status) for a in self.list]

    async def _follow(self, session):
        proc = await asyncio.create_subprocess_exec(
            "rex", "events", "-s", session, "--json", stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL)
        try:
            async for line in proc.stdout:
                try:
                    self._event(json.loads(line))
                except (json.JSONDecodeError, AttributeError, TypeError):
                    continue

        finally:
            await processes.finish(proc)

    def _event(self, msg):
        ev = (msg.get("payload") or {}).get("event") or {}
        if ev.get("type") != "block_event":
            return
        p = ev.get("payload") or {}
        block, name, data = p.get("block_id"), p.get("name"), p.get("payload") or {}
        if not block:
            return
        if name == "program_status_changed":
            record = data.get("record") or {}
            if data.get("id") not in (None, "", "root") and record.get("app") is None:
                return                   # a sub-record of a program: the root one speaks for the terminal
            agent = self._blocks.setdefault(block, Agent(block))
            agent.status = str(record.get("state") or agent.status)
            agent.title = _b64(record.get("title")) or record.get("app") or agent.title
        elif name == "program_status_removed" and block in self._blocks:
            self._blocks[block].status = "clear"
        elif name == "title_changed" and block in self._blocks and data.get("title"):
            self._blocks[block].title = str(data["title"])
        elif name == "child_exited":
            self._blocks.pop(block, None)

    def find(self, needle=None, seat=None):
        if needle:
            return next((a for a in self.list if a.matches(needle)), None)
        if seat and 1 <= int(seat) <= len(self.list):
            return self.list[int(seat) - 1]
        return None

    def summary(self):
        return [{"title": a.title, "status": a.status} for a in self.list]

    async def focus(self, agent):
        await self._rex("block", "focus", agent.id)

    async def prompt(self, agent, text):
        await self._rex("send", "-b", agent.id, text)
        await self._rex("send-key", "-b", agent.id, "enter")
