# SPDX-License-Identifier: AGPL-3.0-or-later
"""Sign in through the browser, back up local edits and receive hub tools outbound."""
import asyncio
import base64
import hashlib
import http.client
import json
import os
import secrets
import tempfile
import time
from pathlib import Path
from urllib.parse import urlencode, urlsplit

from . import backup
from .mcp import Server, TOOLS
from .ws import Closed, Socket

SITE = "https://deckhand.uffdahub.com"
STORE = Path.home() / ".config" / "deckhand" / "uffda.json"
TOOLS_BY_NAME = {t["name"] for t in TOOLS}


class Expired(Exception):
    pass


def request(method, path, token=None, body=None, revision=None):
    """Fixed HTTPS origin. Never follow redirects carrying a session token."""
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = "Bearer " + token
    if revision is not None:
        headers["X-Deckhand-Revision"] = revision or "new"
    conn = http.client.HTTPSConnection(urlsplit(SITE).netloc, timeout=15)
    try:
        conn.request(method, path, body, headers)
        res = conn.getresponse()
        if res.status == 401:
            raise Expired()
        if res.status == 409:
            raise backup.BackupError("Online backup changed. Sign in again to review it.")
        if res.status != 200:
            raise OSError("uffda unavailable")
        raw = res.read(backup.LIMIT + 1)
        if len(raw) > backup.LIMIT:
            raise ValueError("response too large")
        return json.loads(raw)
    finally:
        conn.close()


class Uffda:
    def __init__(self, app, port):
        self.app, self.port = app, port
        self.tools = Server(app, port)
        self.lock = asyncio.Lock()
        self.pending = self.link = None
        self.connected = False
        self.notice = ""
        self.last_stamp = None
        self.retry_at = self.failures = 0
        self.session = {}
        try:
            data = json.loads(STORE.read_text())
            if isinstance(data, dict) and data.get("token") and data.get("email"):
                self.session = data
        except (OSError, ValueError):
            pass

    def summary(self):
        # Only these fields may reach the web page.
        return {**{k: self.session.get(k) for k in ("email", "saved", "count", "automatic", "live")},
                "connected": self.connected, "notice": self.notice}

    def save(self, **changes):
        data = {**self.session, **changes}
        STORE.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(mode="w", dir=STORE.parent, delete=False) as f:
            json.dump(data, f)
        os.replace(f.name, STORE)
        self.session = data

    def start_login(self):
        if self.session:
            return {}
        state = secrets.token_urlsafe(32) + "." + str(self.port)
        nonce, verifier = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
        self.pending = (state, nonce, verifier, time.monotonic() + 600)
        self.notice = ""
        return {"url": SITE + "/auth/uffda?" + urlencode(dict(state=state, nonce=nonce, challenge=challenge))}

    async def callback(self, state, code):
        async with self.lock:
            if not self.pending or self.pending[0] != state or self.pending[3] < time.monotonic() or self.session:
                return False
            _, nonce, verifier, _ = self.pending
            self.pending = None
            try:
                if code:
                    body = json.dumps(dict(code=code, verifier=verifier, nonce=nonce))
                    data = await asyncio.to_thread(request, "POST", "/session", None, body)
                    self.save(**data, automatic=False, live=True)
                    self.notice = ""
                    return True
            except (Expired, OSError, ValueError, http.client.HTTPException):
                pass
            self.notice = "Sign-in failed. Check that Deckhand is shared with your account and try again."
            return False

    def stop_live(self):
        if self.link:
            self.link.cancel()
            self.link = None
        self.connected = False
        for ask in list(self.app.asks):
            self.app.answer(ask, None)
        self.app.asks.clear()

    def forget(self):
        self.stop_live()
        self.session = {}
        self.pending = self.last_stamp = None
        self.retry_at = self.failures = 0
        STORE.unlink(missing_ok=True)

    async def remote(self, method, path, body=None, replace=False):
        rev = self.session["revision"] if replace else None
        return await asyncio.to_thread(request, method, path, self.session["token"], body, rev)

    async def action(self, name):
        async with self.lock:
            if name == "login":
                return self.start_login()
            if not self.session:
                return {}
            if name not in ("auto", "status"):
                self.notice = ""
            try:
                if name == "logout":
                    self.stop_live()
                    try:
                        return await self.remote("POST", "/sign-out")
                    finally:
                        self.forget()
                if name in ("enable", "disable"):
                    self.stop_live()
                    self.save(live=name == "enable")
                elif name == "pause":
                    self.save(automatic=False)
                elif name == "delete":
                    info = await self.remote("DELETE", "/backup", replace=True)
                    self.save(**info, automatic=False, fingerprint="")
                elif name == "restore":
                    before = backup.stamp(self.app)
                    data = await self.remote("GET", "/backup")
                    if backup.stamp(self.app) != before:
                        raise backup.BackupError("Local changes during download. Try restoring again.")
                    self.save(automatic=False)
                    backup.restore(self.app, data)
                    self.notice = "Restored. Automatic backup is paused until you turn it on."
                elif name == "backup" or (name == "auto" and self.session.get("automatic")):
                    if name == "auto" and time.monotonic() < self.retry_at:
                        return {}
                    stamp = backup.stamp(self.app)
                    if name == "auto" and stamp == self.last_stamp:
                        return {}
                    raw = backup.snapshot(self.app)
                    fingerprint = hashlib.sha256(raw).hexdigest()
                    if name == "backup" or fingerprint != self.session.get("fingerprint"):
                        info = await self.remote("PUT", "/backup", raw, replace=True)
                        self.save(**info, automatic=True, fingerprint=fingerprint)
                        self.notice = ""
                    self.last_stamp = stamp
                    self.retry_at = self.failures = 0
                elif name == "status":
                    await self.remote("GET", "/status")
                    if self.notice == "Could not reach uffda. Retrying.":
                        self.notice = ""
                return {"ok": True}
            except Expired:
                self.forget()
                self.notice = "Your session ended. Sign in again."
            except backup.BackupError as e:
                self.notice = str(e)
                if name == "auto":
                    self.save(automatic=False)
            except (OSError, ValueError, TypeError, http.client.HTTPException):
                if name == "auto":
                    self.retry_at = time.monotonic() + min(900, 30 * 2**self.failures)
                    self.failures = min(5, self.failures + 1)
                    self.notice = "Automatic backup delayed. Retrying."
                elif name == "logout":
                    self.notice = "Signed out locally. Sign out at uffda to end the remote session."
                elif name == "status":
                    self.notice = "Could not reach uffda. Retrying."
                else:
                    self.notice = "Could not complete the operation. Check your connection and backup."
            return {"ok": False}

    async def respond(self, socket, msg):
        try:
            if msg["name"] not in TOOLS_BY_NAME or not isinstance(msg["args"], dict):
                raise ValueError("Invalid tool request")
            out = await self.tools.call(msg["name"], msg["args"])
            reply = {"text": json.dumps(out, ensure_ascii=False)}
        except ValueError as e:
            reply = {"error": True, "text": str(e)}
        except Exception:
            reply = {"error": True, "text": "Deckhand could not complete this request."}
        if len(reply["text"]) > 240000:
            reply = {"error": True, "text": "Result too large. Narrow the request."}
        try:
            await socket.send({"call": msg["call"], **reply})
        except OSError:
            socket.close()

    async def listen(self, token):
        while True:
            socket = None
            calls = set()
            try:
                socket = await Socket.connect(SITE, "/live", token)
                self.connected = True
                while True:
                    try:
                        msg = await asyncio.wait_for(socket.recv(), 60)
                    except asyncio.TimeoutError:
                        await socket.send({"ping": 1})
                        msg = await asyncio.wait_for(socket.recv(), 10)
                    if "call" in msg:
                        if len(calls) >= 8:
                            await socket.send({"call": msg["call"], "error": True, "text": "Deckhand is busy. Try again shortly."})
                            continue
                        # A pending question must not block another tool call.
                        task = asyncio.create_task(self.respond(socket, msg))
                        calls.add(task)
                        task.add_done_callback(calls.discard)
            except (Closed, OSError, ValueError, asyncio.IncompleteReadError, asyncio.TimeoutError):
                pass
            finally:
                for task in calls:
                    task.cancel()
                if socket:
                    socket.close()
                self.connected = False
                if calls:
                    await asyncio.gather(*calls, return_exceptions=True)
            await asyncio.sleep(10)

    async def run(self):
        check_at = 0
        try:
            while True:
                if self.session and time.monotonic() >= check_at:
                    await self.action("status")
                    check_at = time.monotonic() + 300
                if self.session.get("live") and not self.link and not self.lock.locked():
                    self.link = asyncio.create_task(self.listen(self.session["token"]))
                if self.session.get("automatic"):
                    await self.action("auto")
                await asyncio.sleep(3)
        finally:
            if self.link:
                self.link.cancel()
