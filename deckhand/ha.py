# SPDX-License-Identifier: AGPL-3.0-or-later
"""Home Assistant: live device state and service calls over its WebSocket API.

The address and access token are kept in ~/.config/deckhand/ha.json (readable only by you)
and never leave this computer except to go to Home Assistant itself.

The WebSocket client is written by hand so the program needs nothing installed.
"""
import asyncio
import json
import os
import ssl
from pathlib import Path

from .ws import Closed, Socket

STORE = Path.home() / ".config" / "deckhand" / "ha.json"


class HomeAssistant:
    def __init__(self, on_change=lambda: None):
        self.on_change = on_change
        self.url, self._token = "", ""
        self.connected, self.error = False, ""
        self.states = {}          # entity_id -> {"state": ..., "attributes": {...}}
        self.areas = {}           # area_id -> name
        self.area_of = {}         # entity_id -> area name
        self._sock = None
        self._id = 0
        self._waiting = {}
        self._changed = asyncio.Event()
        self._rejected = False
        self.load()

    # ----------------------------------------------------------- settings
    @property
    def configured(self):
        return bool(self.url and self._token)

    def load(self):
        try:
            d = json.loads(STORE.read_text())
            self.url, self._token = d.get("url", ""), d.get("token", "")
        except (OSError, json.JSONDecodeError):
            pass

    def configure(self, url, token):
        url = (url or "").strip().rstrip("/")
        if url and not url.startswith(("http://", "https://")):
            url = "http://" + url
        self.url, self._token = url, (token or "").strip()
        STORE.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(STORE, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            json.dump({"url": self.url, "token": self._token}, f)
        os.chmod(STORE, 0o600)
        self._restart()

    def forget(self):
        self.url = self._token = ""
        try:
            STORE.unlink()
        except OSError:
            pass
        self._restart()

    def _restart(self):
        self._rejected, self.error = False, ""
        if self._sock:
            self._sock.close()
        self._changed.set()

    # ------------------------------------------------------------ reading
    def get(self, entity):
        return self.states.get(entity or "")

    def name(self, entity):
        s = self.get(entity)
        return (s or {}).get("attributes", {}).get("friendly_name") or (entity or "").split(".")[-1].replace("_", " ")

    def entities(self, area=None, domain=None, search=None, limit=300):
        out = []
        for eid in sorted(self.states):
            s = self.states[eid]
            item = {"entity": eid, "name": self.name(eid), "area": self.area_of.get(eid, ""), "state": s.get("state")}
            if domain and not eid.startswith(domain + "."):
                continue
            if area and area.lower() not in item["area"].lower():
                continue
            if search and search.lower() not in (eid + " " + item["name"] + " " + item["area"]).lower():
                continue
            out.append(item)
            if len(out) >= limit:
                break
        return out

    def summary(self):
        counts = {}
        for eid in self.states:
            a = self.area_of.get(eid)
            if a:
                counts[a] = counts.get(a, 0) + 1
        return {"configured": self.configured, "connected": self.connected, "error": self.error, "url": self.url,
                "entities": len(self.states), "areas": [{"name": a, "entities": n} for a, n in sorted(counts.items())]}

    # ------------------------------------------------------------- acting
    def call(self, service, entity=None, **data):
        """Fire a service such as 'light.turn_on'. Does not wait for the result."""
        if not (self._sock and self.connected) or "." not in service:
            return
        domain, name = service.split(".", 1)
        self._id += 1
        msg = {"id": self._id, "type": "call_service", "domain": domain, "service": name, "service_data": data}
        if entity:
            msg["target"] = {"entity_id": entity}
        asyncio.create_task(self._send(msg))

    def patch(self, entity, state=None, **attributes):
        """Update our copy at once so the deck redraws before Home Assistant confirms."""
        s = self.states.get(entity)
        if s:
            if state is not None:
                s["state"] = state
            s.setdefault("attributes", {}).update(attributes)

    async def _send(self, msg):
        try:
            await self._sock.send(msg)
        except Exception:
            pass

    async def _ask(self, kind, **extra):
        self._id += 1
        fut = asyncio.get_running_loop().create_future()
        self._waiting[self._id] = fut
        await self._sock.send({"id": self._id, "type": kind, **extra})
        return await asyncio.wait_for(fut, 30)

    # ---------------------------------------------------------- connection
    async def _session(self):
        self._sock = sock = await Socket.connect(self.url)
        try:
            if (await asyncio.wait_for(sock.recv(), 10)).get("type") != "auth_required":
                raise Closed("that address did not answer like Home Assistant")
            await sock.send({"type": "auth", "access_token": self._token})
            if (await asyncio.wait_for(sock.recv(), 10)).get("type") != "auth_ok":
                self._rejected = True
                raise Closed("Home Assistant rejected the access token")
            reader = asyncio.create_task(self._read(sock))
            try:
                states = await self._ask("get_states")
                self.states = {s["entity_id"]: {"state": s.get("state"), "attributes": s.get("attributes") or {}}
                               for s in states or []}
                await self._ask("subscribe_events", event_type="state_changed")
                await self._load_areas()
                self.connected, self.error = True, ""
                self.on_change()
                while not reader.done():
                    await asyncio.sleep(30)
                    await sock.send({"id": self._next(), "type": "ping"})
                reader.result()
            finally:
                reader.cancel()
        finally:
            self.connected = False
            sock.close()
            self._sock = None
            for fut in self._waiting.values():
                fut.cancel()
            self._waiting = {}

    def _next(self):
        self._id += 1
        return self._id

    async def _load_areas(self):
        try:
            areas = await self._ask("config/area_registry/list")
            ents = await self._ask("config/entity_registry/list")
            devs = await self._ask("config/device_registry/list")
        except (asyncio.TimeoutError, asyncio.CancelledError):
            return
        self.areas = {a["area_id"]: a.get("name") or a["area_id"] for a in areas or []}
        dev_area = {d["id"]: d.get("area_id") for d in devs or []}
        self.area_of = {}
        for e in ents or []:
            area = e.get("area_id") or dev_area.get(e.get("device_id"))
            if area in self.areas:
                self.area_of[e["entity_id"]] = self.areas[area]

    async def _read(self, sock):
        while True:
            msg = await sock.recv()
            kind = msg.get("type")
            if kind == "result":
                fut = self._waiting.pop(msg.get("id"), None)
                if fut and not fut.done():
                    fut.set_result(msg.get("result"))
            elif kind == "event":
                data = msg.get("event", {}).get("data", {})
                eid, new = data.get("entity_id"), data.get("new_state")
                if eid and new:
                    self.states[eid] = {"state": new.get("state"), "attributes": new.get("attributes") or {}}
                elif eid:
                    self.states.pop(eid, None)
                self.on_change()

    async def run(self):
        """Stay connected for as long as an address and token are set. Runs forever."""
        while True:
            self._changed.clear()
            if self.configured and not self._rejected:
                try:
                    await self._session()
                    self.error = "the connection dropped"
                except Closed as e:
                    self.error = str(e)
                except (OSError, asyncio.TimeoutError, asyncio.IncompleteReadError, ssl.SSLError, ValueError) as e:
                    self.error = f"could not reach {self.url}" + (f" ({e})" if str(e) else "")
                self.on_change()
            try:
                await asyncio.wait_for(self._changed.wait(), 5 if self.configured and not self._rejected else None)
            except asyncio.TimeoutError:
                pass
