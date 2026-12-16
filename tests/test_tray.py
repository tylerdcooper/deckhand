# SPDX-License-Identifier: AGPL-3.0-or-later
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from deckhand.tray import Tray, tray_pixmaps
from deckhand.tray_theme import plasma_dark


class TrayIcons(unittest.TestCase):
    def test_panel_overrides_desktop_and_switches_live(self):
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, {
            "XDG_CONFIG_HOME": folder, "XDG_DATA_HOME": folder, "XDG_DATA_DIRS": folder,
        }):
            root = Path(folder)
            (root/"kdeglobals").write_text("[Colors:Window]\nBackgroundNormal=250,250,250")
            tray = Tray(None, None)
            tray._item = Mock()
            self.assertFalse(plasma_dark())
            colors = root/"plasma/desktoptheme/test/colors"
            colors.parent.mkdir(parents=True)
            colors.write_text("[Colors:Window]\nBackgroundNormal=32,35,38")
            (root/"plasmarc").write_text("[Theme]\nname=test")
            self.assertTrue(plasma_dark())
            tray._check_theme()
            tray._check_theme()
            tray._item.NewIcon.assert_called_once()
            colors.unlink()
            tray._check_theme()
            self.assertFalse(tray._dark)
            self.assertEqual(tray._item.NewIcon.call_count, 2)

    def test_network_argb_and_sleep(self):
        tray = Tray(None, None)
        for dark, color in [(True, (255,255,255)), (False, (34,38,42))]:
            tray._dark = dark
            for state, active in [((True,None,[]), True), ((True,"idle",[]), False),
                                  ((True,"lock",[]), False), ((False,None,[]), False)]:
                tray.state = state
                props = tray._sni_props()
                self.assertEqual(props["IconName"], "")
                self.assertEqual(props["IconPixmap"], tray_pixmaps(dark, active))
                for width, height, data in props["IconPixmap"]:
                    self.assertEqual(len(data), width*height*4)
                    self.assertEqual(data[0], 0)
                    self.assertEqual(max(data[::4]), 255 if active else 115)
                    if active:
                        offset = 4*((height//5)*width + width//4)
                        self.assertEqual(tuple(data[offset:offset+4]), (255, *color))
