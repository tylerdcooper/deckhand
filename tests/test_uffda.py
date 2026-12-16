# SPDX-License-Identifier: AGPL-3.0-or-later
"""Use an empty home and a fake transport. Never upload a real deck."""
import asyncio
import base64
import hashlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, Mock, patch
from urllib.parse import parse_qs, urlsplit

from PIL import Image

from deckhand import aio, app, backup, ha, history, trust, uffda
from deckhand.web import Web


class Desktop(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = root = Path(tmp.name)
        for module, locations in [
            (app, dict(CONFIG_DIR=root, SCREENS_DIR=root / "screens", IMAGES_DIR=root / "images")),
            (history, dict(DIR=root / "history")), (trust, dict(STORE=root / "approved.json")),
            (ha, dict(STORE=root / "ha.json")), (aio, dict(STORE=root / "aio.json")),
            (uffda, dict(STORE=root / "uffda.json")),
        ]:
            self.enterContext(patch.multiple(module, **locations))
        app.SCREENS_DIR.mkdir()
        self.app = app.App()
        self.app.save_screen("demo", {"screen": "demo", "title": "Original"})
        self.web = Web(self.app, 7337)
        self.cloud = self.web.uffda
        self.info = dict(count=0, saved=0, revision="")

    def test_update_status_defers_during_activity(self):
        status = lambda: self.web.api("GET", "/api/update-status", {})
        self.app._last_input = 0
        self.assertFalse(status()["busy"])
        self.assertEqual(set(status()), {"busy", "tree", "connected"})
        # Only Deckhand's own request would be lost by restarting. Plasma's
        # manual switch can stay on independently, even after unplugging.
        with patch.object(self.app.desktop, "_power_blocks", return_value={"plasmashell": {"sleep", "idle"}}):
            self.app.desktop._refresh_power()
        self.assertTrue(self.app.desktop.awake)
        self.assertFalse(status()["busy"])
        with patch.object(self.app.desktop, "_sleep_block", Mock()):
            self.assertTrue(status()["busy"])
        self.app.desktop.awake = self.app.desktop.plasma_awake = False
        self.app.timers["tea"] = {"ends": 100}
        self.assertTrue(status()["busy"])
        self.app.timers.clear()
        self.app.overlays.append({"kind": "ask"})
        self.assertTrue(status()["busy"])
        self.app.overlays.clear()
        self.cloud.start_login()
        self.assertTrue(status()["busy"])

    async def test_private_session_and_one_time_sign_in(self):
        self.enterContext(patch("asyncio.to_thread", new=AsyncMock(side_effect=lambda fn, *args: fn(*args))))
        url = (await self.cloud.action("login"))["url"]
        params = parse_qs(urlsplit(url).query)
        state = params["state"][0]
        with patch.object(uffda, "request", return_value=dict(self.info, token="private", email="a@example.org")) as req:
            self.assertFalse(await self.cloud.callback("other", "code"))
            req.assert_not_called()
            self.assertTrue(await self.cloud.callback(state, "code"))
            self.assertFalse(await self.cloud.callback(state, "code"))
            sent = json.loads(req.call_args.args[-1])
            self.assertEqual(sent["nonce"], params["nonce"][0])
            digest = hashlib.sha256(sent["verifier"].encode()).digest()
            self.assertEqual(base64.urlsafe_b64encode(digest).decode().rstrip("="), params["challenge"][0])
        self.assertEqual(uffda.STORE.stat().st_mode & 0o777, 0o600)
        self.assertNotIn("private", json.dumps(self.web.state()))
        self.assertFalse(self.cloud.session["automatic"])
        self.assertTrue(self.cloud.session["live"])
        again = uffda.Uffda(self.app, 7337)
        self.assertEqual(again.summary()["email"], "a@example.org")
        with patch.object(uffda, "request", side_effect=uffda.Expired):
            await again.action("status")
        self.assertFalse(uffda.STORE.exists())
        self.assertFalse(again.summary()["email"])

    async def test_callback_page_and_no_local_connector(self):
        async def get(path):
            reader, writer = AsyncMock(), Mock()
            writer.drain = AsyncMock()
            reader.readuntil.return_value = f"GET {path} HTTP/1.1\r\nHost: localhost:7337\r\n\r\n".encode()
            await self.web._client(reader, writer)
            return writer.write.call_args.args[0].decode()
        self.assertIn("404 Not Found", await get("/mcp"))
        for ok, title in [(True, "Deckhand is connected"), (False, "Sign-in didn’t finish")]:
            with patch.object(self.cloud, "callback", return_value=ok):
                page = await get("/uffda/callback?code=disposable&state=test")
            self.assertIn(title, page)
            self.assertIn("Cache-Control: no-store", page)
            self.assertNotIn("disposable", page)
            self.assertIn("Open Connections", page)
        for theme in ("dark", "light"):
            self.assertIn("image/svg+xml", await get(f"/icons/uffda-{theme}.svg"))

    async def test_pause_survives_restart_without_changing_backup(self):
        self.cloud.save(**self.info, token="private", email="a@example.org", live=True, automatic=True)
        await self.cloud.action("disable")
        again = uffda.Uffda(self.app, 7337)
        self.assertFalse(again.summary()["live"])
        self.assertTrue(again.summary()["automatic"])
        await again.action("enable")
        self.assertTrue(again.summary()["live"])

    async def test_automatic_outage_and_manual_retry(self):
        self.cloud.save(**self.info, automatic=True)
        self.cloud.remote = AsyncMock(side_effect=OSError())
        clock = Mock()
        with patch.object(uffda, 'time', clock):
            for now in range(0, 86400, 3):
                clock.monotonic.return_value = now
                await self.cloud.action("auto")
            self.assertEqual(self.cloud.remote.await_count, 100)
            self.cloud.remote.side_effect = None
            self.cloud.remote.return_value = dict(revision="r", saved=100, count=1)
            await self.cloud.action("backup")
            self.assertEqual(self.cloud.remote.await_count, 101)
            self.assertEqual(self.cloud.retry_at, 0)

    async def test_idle_probes_but_normal_timers_and_reconnect(self):
        fake = Mock(deck=None, asks={}, _flash={})
        clock = Mock()
        tick = 0
        async def sleep(_):
            nonlocal tick
            if tick == 61:
                raise asyncio.CancelledError
            clock.monotonic.return_value = tick
            if tick == 60:
                fake.deck = True
            tick += 1
        with patch.object(app, 'time', clock), patch.object(app.asyncio, 'sleep', sleep):
            with self.assertRaises(asyncio.CancelledError):
                await app.App._tick(fake)
        self.assertEqual(fake._timer_check.call_count, 61)
        for service in (fake.desktop, fake.agents, fake.media):
            self.assertEqual(service.refresh.call_count, 7)

    async def test_reap_commands_and_bound_feed(self):
        from deckhand import processes
        proc = await asyncio.create_subprocess_exec("sleep", "10", stdout=asyncio.subprocess.PIPE)
        with self.assertRaises(asyncio.TimeoutError):
            await processes.output(proc, .02)
        self.assertIsNotNone(proc.returncode)
        code, result = await self.app._shell("head -c 1100000 /dev/zero", 2, feed=True)
        self.assertEqual(code, 125)
        self.assertLess(len(result), 100)
        self.assertEqual((await self.app._shell("sleep 2", .05))[0], 124)

    async def test_setup_failure_releases_device(self):
        handle = Mock()
        handle.serial.side_effect = OSError()
        with patch.object(app.device, 'scan', return_value=('fake', [])), patch.object(app.device, 'Deck', return_value=handle):
            await self.app._session()
        handle.close.assert_called_once()
        self.assertIsNone(self.app.deck)

    async def test_automatic_backup_only_after_opt_in_and_changes(self):
        self.cloud.save(**self.info, token="private", email="a@example.org")
        self.app.config.update(port=1234, extra="private", agents="rex")
        self.app.ha._token = self.app.aio._key = "private"
        self.cloud.remote = AsyncMock(return_value=dict(revision="r", saved=100, count=1))
        await self.cloud.action("auto")
        self.cloud.remote.assert_not_awaited()
        await self.cloud.action("backup")
        raw = self.cloud.remote.call_args.args[2]
        self.assertNotIn(b"private", raw)
        self.assertNotIn(b"port", raw)
        await self.cloud.action("auto")
        self.assertEqual(self.cloud.remote.await_count, 1)
        self.app.set_brightness(80)
        await self.cloud.action("auto")
        self.assertEqual(self.cloud.remote.await_count, 2)
        self.app.delete_screen("demo")
        self.cloud.remote.side_effect = uffda.backup.BackupError("changed")
        await self.cloud.action("auto")
        self.assertFalse(self.cloud.session["automatic"])
        self.assertEqual(self.cloud.notice, "changed")

    async def test_restore_keeps_local_screens_and_requires_command_approval(self):
        image = io.BytesIO()
        Image.new("RGB", (16, 16)).save(image, format="PNG")
        self.app.save_image("photo", image.getvalue())
        data = json.loads(backup.snapshot(self.app))
        data["screens"][0]["keys"] = {"1": {"do": "run", "cmd": "echo pending"}}
        self.app.save_screen("local", {"screen": "local"})
        self.app.set_brightness(80)
        self.app.save_config(port=5555)
        (app.IMAGES_DIR / "photo.png").unlink()
        backup.restore(self.app, data)
        self.assertEqual(self.app.images(), ["photo"])
        self.assertEqual([n for n, _ in self.app.screens], ["demo", "local"])
        self.assertEqual(self.app.config["brightness"], 60)
        self.assertEqual(self.app.config["port"], 5555)
        self.assertFalse(trust.is_approved("demo", dict(self.app.screens)["demo"]))
        self.assertEqual(history.versions("demo")[0]["by"], "restore")
        self.assertEqual(len(list(self.root.glob("before-restore*"))), 1)

    async def test_reject_bad_restore_before_writing(self):
        data = json.loads(backup.snapshot(self.app))
        data["screens"][0]["title"] = "Changed"
        data["screens"].append({"screen": "../bad"})
        with self.assertRaises(backup.BackupError):
            backup.restore(self.app, data)
        data["screens"].pop()
        data["settings"]["port"] = 99
        with self.assertRaises(backup.BackupError):
            backup.restore(self.app, data)
        self.assertEqual(self.app.screens[0][1]["title"], "Original")

    async def test_agent_uses_only_deck_tools_and_reviewed_commands(self):
        self.assertIsNone(self.web.api("POST", "/api/ask-agent", {"text": "edit"}))
        sock = AsyncMock()
        async def call(tool, **args):
            await self.cloud.respond(sock, {"call": "1", "name": tool, "args": args})
            return sock.send.call_args.args[0]
        for unsupported in ("approve", "input", "uffda/backup"):
            self.assertTrue((await call(unsupported))["error"])
        screen = {"screen": "demo", "keys": {"1": {"do": "run", "cmd": "echo first"}}}
        result = await call("deck_save_screen", screen=screen)
        approved = json.loads(result["text"])
        self.assertTrue(approved["needs_approval"])
        self.app.open_approval("demo")
        screen["keys"]["1"]["cmd"] = "echo second"
        await call("deck_save_screen", screen=screen)
        await self.app.overlay_input({"act": "approve"}, 0)
        self.assertFalse(trust.is_approved("demo", screen))
        reviewed = dict(name="demo", commands=approved["commands"])
        self.assertFalse(self.web.api("POST", "/api/approve", reviewed)["approved"])
        self.assertTrue((await call("deck_screen_history", name="../"))["error"])
