# SPDX-License-Identifier: AGPL-3.0-or-later
"""Checks for the parts that keep the deck safe: screen validation, approval, history.

Run with:  python3 -m unittest discover -s tests
"""
import json
import tempfile
import time
import unittest
from pathlib import Path

import asyncio
import struct

from deckhand import aio, device, history, trust
from deckhand.builtins import ACTIONS
from deckhand.tray import status_text
from deckhand.schema import check_screen, steps


class Format(unittest.TestCase):
    def test_good_screen(self):
        data = {"screen": "x", "keys": {
            "1": {"do": "audio.mute"},
            "2": {"do": [{"do": "media.play_pause"}, {"do": "wait", "seconds": 1}, "deck.home"]},
            "3": {"do": "deck.home", "hold": "deck.next_page", "confirm": True},
        }, "knobs": {"1": {"turn": "audio.volume", "push": "audio.mute", "swipe_up": "media.next"}},
            "strip": {"show": "clock"}, "show_when": {"agent": "blocked"}}
        self.assertEqual(check_screen(data), [])

    def test_problems_are_reported(self):
        data = {"keys": {"9": {"do": "nope"}, "1": {"do": [{"do": "run"}]}, "2": {"do": "_overlay"},
                         "3": {"confirm": "yes"}, "4": {"do": [1]}},
                "knobs": {"1": {"turn": "audio.mute"}, "2": {"turn": "ha.brightness"}},
                "strip": {"show": "fireworks"}, "show_when": {"agent": "sleepy", "moon": 1}}
        text = " | ".join(check_screen(data))
        for bit in ('position must be 1 to 8', 'unknown action "nope"', '"run" needs a "cmd"',
                    'unknown action "_overlay"', '"confirm" must be true or false', 'must be an action name',
                    'cannot be turned', 'needs an "entity"', '"strip" must be', 'unknown condition "moon"',
                    '"agent" must be blocked'):
            self.assertIn(bit, text)

    def test_steps(self):
        item = {"do": ["a", {"do": "b", "x": 1}], "y": 2}
        self.assertEqual(steps(item, "do"), [("a", item), ("b", {"do": "b", "x": 1})])
        self.assertEqual(steps({"do": "a"}, "hold"), [])


class Approval(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.old, trust.STORE = trust.STORE, Path(self.tmp.name) / "approved.json"

    def tearDown(self):
        trust.STORE = self.old
        self.tmp.cleanup()

    def test_commands_found_everywhere(self):
        data = {"keys": {"1": {"do": "run", "cmd": "a"},
                         "2": {"do": "audio.mute", "hold": [{"do": "run", "cmd": "b"}]},
                         "3": {"do": [{"do": "ha.call", "service": "x.y"}]}},
                "knobs": {"1": {"swipe_up": {"do": "agent.prompt", "text": "hi"}, "items_cmd": "ls"}}}
        found = [c for _, c in trust.commands(data)]
        self.assertEqual(found, ["a", "b", "x.y on no entity", "hi", "ls"])

    def test_changing_a_command_needs_approval_again(self):
        data = {"keys": {"1": {"do": "audio.mute", "hold": {"do": "run", "cmd": "echo 1"}}}}
        self.assertFalse(trust.is_approved("s", data))
        trust.approve("s", data)
        self.assertTrue(trust.is_approved("s", data))
        data["keys"]["1"]["hold"]["cmd"] = "echo 2"
        self.assertFalse(trust.is_approved("s", data))

    def test_rename_keeps_approval(self):
        data = {"keys": {"1": {"do": "run", "cmd": "x"}}}
        trust.approve("a", data)
        trust.move("a", "b")
        self.assertTrue(trust.is_approved("b", data))
        self.assertFalse(trust.is_approved("a", data))

    def test_no_commands_needs_nothing(self):
        self.assertTrue(trust.is_approved("s", {"keys": {"1": {"do": "audio.mute"}}}))


class History(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.old, history.DIR = history.DIR, Path(self.tmp.name)

    def tearDown(self):
        history.DIR = self.old
        self.tmp.cleanup()

    def test_versions_and_restore(self):
        history.keep("s", json.dumps({"keys": {"1": {}}}), "agent")
        time.sleep(0.01)
        history.keep("s", json.dumps({"keys": {}}), "agent")
        v = history.versions("s")
        self.assertEqual([x["keys"] for x in v], [0, 1])
        self.assertEqual(history.read("s", v[1]["id"]), {"keys": {"1": {}}})

    def test_app_edits_in_a_row_keep_one_version(self):
        history.keep("s", "1", "app")
        history.keep("s", "2", "app")
        self.assertEqual(len(list((history.DIR / "s").glob("*.json"))), 1)

    def test_deleted_screens_are_listed(self):
        history.keep("gone", "{}", "deleted")
        self.assertEqual([d["name"] for d in history.deleted([])], ["gone"])
        self.assertEqual(history.deleted(["gone"]), [])


class Plugging(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.old, device.SYSFS = device.SYSFS, self.tmp.name

    def tearDown(self):
        device.SYSFS = self.old
        self.tmp.cleanup()

    def plug(self, n, hid_id, name):
        d = Path(self.tmp.name) / f"hidraw{n}" / "device"
        d.mkdir(parents=True)
        (d / "uevent").write_text(f"HID_ID=0003:{hid_id}\nHID_NAME={name}\n")

    def test_nothing_plugged_in(self):
        self.assertEqual(device.scan(), (None, []))

    def test_finds_the_deck_among_other_devices(self):
        self.plug(3, "0000046D:0000C52B", "Logitech USB Receiver")
        self.plug(7, "00000FD9:00000084", "Elgato Stream Deck Plus")
        self.assertEqual(device.scan(), ("/dev/hidraw7", []))

    def test_other_elgato_models_are_named(self):
        self.plug(2, "00000FD9:00000080", "Elgato Systems GmbH Stream Deck MK.2")
        self.assertEqual(device.scan(), (None, ["Stream Deck MK.2"]))
        self.assertIn("only the Stream Deck +", status_text(False, None, ["Stream Deck MK.2"]))

    def test_tray_text(self):
        self.assertEqual(status_text(True, None, []), "Stream Deck + connected")
        self.assertIn("asleep", status_text(True, "idle", []))
        self.assertEqual(status_text(False, None, []), "No Stream Deck + plugged in")


class AdafruitIOTests(unittest.TestCase):
    def setUp(self):
        self.c = aio.AdafruitIO()
        self.c.username, self.c._key = "me", "k"
        self.c.feeds = {"lamp": {"name": "Lamp", "value": "OFF", "unit": "", "group": ""},
                        "temp": {"name": "Temperature", "value": "21.5", "unit": "°C", "group": ""}}
        self.sent = []
        self.c.send = lambda feed, value, wait=0: self.sent.append((feed, value, wait))

    def test_remaining_length(self):
        self.assertEqual(aio._packet(0x30, b"x" * 321)[:3], bytes([0x30, 0xC1, 0x02]))
        self.assertEqual(aio._packet(0xC0, b""), b"\xc0\x00")

    def test_feed_update_arrives(self):
        topic = b"me/feeds/lamp"
        self.c._message(0x30, struct.pack(">H", len(topic)) + topic + b"ON")
        self.assertEqual(self.c.value("lamp"), "ON")

    def test_throttle_shows_as_error(self):
        topic = b"me/throttle"
        self.c._message(0x30, struct.pack(">H", len(topic)) + topic + b"slow down")
        self.assertEqual(self.c.error, "slow down")

    def test_actions(self):
        class App:
            pass
        app = App()
        app.aio = self.c
        asyncio.run(ACTIONS["aio.toggle"].press(app, {"feed": "lamp"}))
        self.assertEqual(self.sent[-1][:2], ("lamp", "ON"))
        self.assertEqual(ACTIONS["aio.value"].look(app, {"feed": "temp"})["label"], "21.5°C")
        asyncio.run(ACTIONS["aio.number"].turn(app, {"feed": "temp", "step": 0.5}, 2))
        self.assertEqual(self.sent[-1], ("temp", "22.5", 0.4))
        self.assertEqual(ACTIONS["aio.toggle"].look(app, {"feed": "nope"})["sub"], "not found")

    def test_screen_checks(self):
        bad = check_screen({"keys": {"1": {"do": "aio.toggle"}, "2": {"do": "aio.send", "feed": "x"}},
                            "knobs": {"1": {"turn": "aio.number"}}, "show_when": {"aio": "on"}})
        text = " | ".join(bad)
        for bit in ('"aio.toggle" needs a "feed"', '"aio.send" needs a "value"', '"aio.number" needs a "feed"',
                    '"aio" must be {"feed"'):
            self.assertIn(bit, text)
        self.assertEqual(check_screen({"keys": {"1": {"do": "aio.toggle", "feed": "home.lamp"}},
                                       "show_when": {"aio": {"feed": "lamp", "value": "ON"}}}), [])


class KeepAwake(unittest.TestCase):
    def setUp(self):
        from unittest.mock import Mock
        from deckhand.app import App
        from deckhand.desktop import POWER
        self.app = App()
        self.app.deck = Mock(path="/dev/hidraw-test")
        self.d = self.app.desktop
        self.d._bus = Mock()
        self.d._dbus = Mock()
        self.private = self.d._dbus.SessionBus.return_value
        self.apps = {}
        self.d._power_blocks = lambda: self.apps
        self.power, self.suspend = Mock(), Mock()
        self.private.get_object.return_value = self.power
        self.power.AddInhibition.return_value = 11
        self.suspend.CanSuspend.return_value = True
        objects = {POWER: self.suspend}
        self.d._obj = Mock(side_effect=lambda service, path: objects[service])
        self.d._refresh_power()
        self.knob = {"label": "Power", "turn": "desktop.keep_awake", "push": "desktop.sleep"}
        self.app.screens = [("audio", {"screen": "audio", "knobs": {"4": self.knob}})]

    def test_directions_and_sleep_gate(self):
        async def exercise():
            self.assertFalse(check_screen(self.app.screens[0][1]))
            self.assertEqual(self.app._segment(self.knob)["icon"], "moon")
            await self.app.handle(("turn", 3, 1))
            await self.app.handle(("turn", 3, 0))
            self.assertTrue(self.d.awake)
            self.d._dbus.SessionBus.assert_called_once_with(private=True)
            self.power.AddInhibition.assert_called_once()
            self.assertEqual(self.power.AddInhibition.call_args.args[:2], (5, "deckhand"))
            await self.app.handle(("push", 3, True))
            await self.app.handle(("push", 3, False))
            self.suspend.Suspend.assert_not_called()
            self.apps["deckhand"] = {"sleep"}
            self.d._refresh_power()
            self.assertFalse(self.d.power_verified)
            self.apps["deckhand"].add("idle")
            self.d._refresh_power()
            self.assertEqual(self.app._segment(self.knob)["icon"], "coffee")
            self.assertTrue(self.d.power_verified)
            await self.app.handle(("turn", 3, 1))
            self.assertEqual(self.power.ReleaseInhibition.call_args.args, (11,))
            self.apps.clear()
            self.d._refresh_power()
            self.assertFalse(self.d.awake)
            for ticks, enabled in [(-1, True), (-1, False), (3, True), (-2, False)]:
                await self.app.handle(("turn", 3, ticks))
                self.assertEqual(self.d.awake, enabled)
            self.suspend.Suspend.assert_not_called()
            await self.app.handle(("push", 3, True))
            await self.app.handle(("push", 3, False))
            self.suspend.Suspend.assert_called_once()
        asyncio.run(exercise())

    def test_fast_turns_while_plasma_is_updating(self):
        self.d.toggle_awake()
        self.apps["deckhand"] = {"sleep"}
        self.d.toggle_awake()
        self.d.sleep()
        self.suspend.Suspend.assert_not_called()
        self.d.toggle_awake()
        self.assertEqual(self.power.AddInhibition.call_count, 2)
        self.power.ReleaseInhibition.assert_called_once()
        self.assertTrue(self.d.awake)

    def test_manual_switch_and_unknown_state_veto_sleep(self):
        self.apps["org.kde.plasmashell"] = {"sleep", "idle"}
        self.d.sleep()
        self.d.toggle_awake()
        self.d.toggle_awake()
        self.assertTrue(self.d.plasma_awake)
        self.assertEqual(self.app._segment(self.knob)["detail"], "On in Plasma")
        self.power.AddInhibition.assert_not_called()
        self.power.ReleaseInhibition.assert_not_called()
        self.d._power_blocks = lambda: 1 / 0
        self.d.sleep()
        self.assertFalse(self.d.power_ready)
        self.suspend.Suspend.assert_not_called()

    def test_key_and_failed_inhibitor(self):
        key = ACTIONS["desktop.keep_awake"]
        self.assertEqual(key.look(self.app, {})["icon"], "moon")
        asyncio.run(key.press(self.app, {}))
        self.assertEqual(key.look(self.app, {})["icon"], "coffee")
        asyncio.run(key.press(self.app, {}))
        self.assertFalse(self.d.awake)
        self.power.AddInhibition.side_effect = RuntimeError("power service unavailable")
        self.d.toggle_awake()
        self.assertFalse(self.d.awake)
        self.power.ReleaseInhibition.assert_called_once()
        self.assertEqual(self.app._segment(self.knob)["color"], "red")
        self.d.sleep()
        self.suspend.Suspend.assert_not_called()
        self.assertEqual(self.private.close.call_count, 2)

    def test_failed_release_still_drops_private_connection(self):
        self.d.toggle_awake()
        self.power.ReleaseInhibition.side_effect = RuntimeError("busy")
        self.apps["deckhand"] = {"sleep", "idle"}
        self.app._device_changed("remove", self.app.deck.path)
        self.private.close.assert_called_once()
        self.d._bus.close.assert_not_called()
        self.assertFalse(self.d.keeping_awake)
        self.d.sleep()
        self.suspend.Suspend.assert_not_called()
        self.apps.clear()
        self.d._refresh_power()
        self.assertFalse(self.d.awake)

    def test_unplug_while_pending_blocks_queued_actions(self):
        self.d.toggle_awake()
        self.app._device_changed("remove", "/dev/another-device")
        self.assertTrue(self.d.keeping_awake)
        self.app._device_changed("remove", self.app.deck.path)
        self.assertFalse(self.d.keeping_awake)
        self.assertFalse(self.d.awake)
        asyncio.run(self.app.handle(("turn", 3, -1)))
        self.app.deck = None
        asyncio.run(ACTIONS["desktop.keep_awake"].press(self.app, {}))
        asyncio.run(self.app.handle(("push", 3, True)))
        self.suspend.Suspend.assert_not_called()
        self.power.AddInhibition.assert_called_once()
        self.power.ReleaseInhibition.assert_called_once()
        self.private.close.assert_called_once()

    def test_macro_cannot_restore_power_after_reconnect(self):
        from unittest.mock import Mock

        async def exercise():
            macro = {"do": [{"do": "wait", "seconds": 0.01}, "desktop.keep_awake", "desktop.sleep"]}
            await self.app._fire(macro, "do")
            self.app._device_changed("remove", self.app.deck.path)
            self.app.deck = Mock(path="/dev/reconnected")
            self.app._gone = False
            await asyncio.sleep(0.1)
            self.power.AddInhibition.assert_not_called()
            self.suspend.Suspend.assert_not_called()
        asyncio.run(exercise())

    def test_read_error_releases_only_deckhand(self):
        self.d.toggle_awake()
        self.apps["org.kde.plasmashell"] = {"sleep", "idle"}
        self.app._events = []
        self.app.deck.read_events.side_effect = OSError("unplugged")
        self.app._on_readable()
        self.assertFalse(self.app.deck_connected)
        self.assertFalse(self.d.keeping_awake)
        self.assertTrue(self.d.plasma_awake)
        self.assertTrue(self.d.awake)
        self.assertEqual(self.power.ReleaseInhibition.call_args.args, (11,))

    def test_missing_device_without_hotplug_event(self):
        from unittest.mock import patch
        self.d.toggle_awake()
        self.app.config["sleep_minutes"] = 0
        with patch.object(Path, "exists", return_value=False):
            self.app._sleep_check()
        self.assertFalse(self.app.deck_connected)
        self.assertFalse(self.d.keeping_awake)
        self.private.close.assert_called_once()

    def test_session_draw_failure_then_reconnect(self):
        from unittest.mock import AsyncMock, Mock, patch
        async def exercise():
            self.app.deck = None
            self.app.audio.refresh = AsyncMock()
            self.app._plug_screen = Mock()
            def draw():
                self.assertTrue(self.app.deck_connected)
                self.assertFalse(self.d.keeping_awake)
                if not self.power.AddInhibition.called:
                    self.d.toggle_awake()
                raise OSError("device gone")
            self.app.draw = draw
            loop = asyncio.get_running_loop()
            with patch.object(device, "scan", return_value=("/dev/test", [])), patch.object(device, "Deck"), \
                    patch.object(loop, "add_reader"), patch.object(loop, "remove_reader"):
                for _ in range(2):
                    await self.app._session()
                    self.assertFalse(self.app.deck_connected)
                    self.assertFalse(self.d.keeping_awake)
            self.power.AddInhibition.assert_called_once()
            self.power.ReleaseInhibition.assert_called_once()
        asyncio.run(exercise())

    def test_eof_is_a_disconnect(self):
        from unittest.mock import patch
        with patch("os.read", side_effect=[b"", BlockingIOError()]):
            with self.assertRaises(OSError):
                device.Deck.read_events(self.app.deck)

    def test_mic_cycle_wraps(self):
        from unittest.mock import AsyncMock
        from types import SimpleNamespace
        audio = self.app.audio
        audio.inputs = [SimpleNamespace(name="A", label="A"), SimpleNamespace(name="B", label="B")]
        audio.default_input = "B"
        audio.use_input = AsyncMock()
        asyncio.run(ACTIONS["audio.next_input"].press(self.app, {}))
        audio.use_input.assert_awaited_once_with(audio.inputs[0])


if __name__ == "__main__":
    unittest.main()


class Looks(unittest.TestCase):
    def test_icon_only_key_has_no_words(self):
        from deckhand import render
        both = render.key_image({"icon": "headphones", "label": "Headphones", "sub": "45%"})
        alone = render.key_image({"icon": "headphones", "label": "Headphones", "sub": "45%", "icon_only": True})
        self.assertNotEqual(both.tobytes(), alone.tobytes())
        self.assertEqual(alone.tobytes(), render.key_image({"icon": "headphones", "icon_only": True}).tobytes())
        modes = {m: render.key_image({"icon": "headphones", "label": "Headphones", "sub": "45%", "show": m}).tobytes()
                 for m in ("all", "icon", "icon_label", "icon_sub")}
        self.assertEqual(len(set(modes.values())), 4)
        self.assertEqual(modes["icon"], alone.tobytes())
        self.assertEqual(modes["all"], both.tobytes())

    def test_icon_groups_cover_every_icon(self):
        from deckhand import render
        grouped = [n for _, names in render.ICON_GROUPS for n in names]
        self.assertEqual(sorted(grouped), sorted(render.ICONS))
