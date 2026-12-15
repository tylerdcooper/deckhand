# SPDX-License-Identifier: AGPL-3.0-or-later
"""An isolated upstream and clone exercise real Git without touching a user's checkout."""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import Mock, patch

from tools import auto_update as updater


class OlderDesktop(unittest.TestCase):
    def test_first_restart_waits_for_keep_awake(self):
        state = dict(desktop=dict(awake=True), deck=dict(connected=True), asks=[], approving=None)
        with patch.object(updater.http.client, "HTTPConnection") as connect, tempfile.TemporaryDirectory() as home:
            with patch.object(Path, "home", return_value=Path(home)):
                for awake in (True, False):
                    state["desktop"]["awake"] = awake
                    legacy = Mock(status=200)
                    legacy.read.return_value = json.dumps(state).encode()
                    connect.return_value.getresponse.side_effect = [Mock(status=404), legacy]
                    self.assertEqual(updater.status(), dict(tree="legacy", busy=awake, connected=True))


class AutoUpdate(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, {"GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}))
        base = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.source = base / "upstream"
        self.local = base / "install"
        self.source.mkdir()
        self.cmd("init", "-q", "-b", "main")
        self.commit("deckhand/app.py", "original")
        self.commit("tests/test_core.py", "import unittest\nclass Check(unittest.TestCase):\n    def test_ok(self): pass\n")
        self.cmd("clone", "-q", str(self.source), str(self.local))
        self.addCleanup(os.chdir, Path.cwd())
        os.chdir(self.local)
        self.before = updater.git("rev-parse", "HEAD")
        self.state = dict(tree=updater.git("rev-parse", "HEAD:deckhand"), busy=False, connected=True)
        for key, val in [("ORIGIN", str(self.source)), ("active_here", lambda: True), ("status", lambda: self.state)]:
            self.enterContext(patch.object(updater, key, val))
        self.restart = self.enterContext(patch.object(updater, "restart"))

    def cmd(self, *args):
        subprocess.run(["git", "-c", "user.name=Test", "-c", "user.email=test@example.org", *args],
                       cwd=self.source, check=True)

    def commit(self, path, content):
        file = self.source / path
        file.parent.mkdir(exist_ok=True)
        file.write_text(content)
        self.cmd("add", path)
        self.cmd("commit", "-qm", path)

    def test_update_and_noop(self):
        self.assertIn("Up to date", updater.update())
        self.commit("README.md", "Documentation")
        updater.update()
        self.restart.assert_not_called()
        self.commit("deckhand/app.py", "updated")
        updater.update()
        self.assertEqual(Path("deckhand/app.py").read_text(), "updated")
        self.restart.assert_called_once_with(updater.git("rev-parse", "HEAD:deckhand"), True)

    def test_existing_checkout_restarts_old_process_without_pulling(self):
        self.state["tree"] = "legacy"
        updater.update()
        self.restart.assert_called_once_with(updater.git("rev-parse", "HEAD:deckhand"), True)

    def test_local_or_busy_skipped(self):
        self.commit("deckhand/app.py", "incoming")
        self.state["busy"] = True
        self.assertIn("Deferred", updater.update())
        self.state["busy"] = False
        Path("deckhand/app.py").write_text("personal edit")
        self.assertIn("Skipped", updater.update())
        self.assertEqual(Path("deckhand/app.py").read_text(), "personal edit")
        self.assertEqual(updater.git("rev-parse", "HEAD"), self.before)
        self.restart.assert_not_called()

    def test_changed_during_testing(self):
        self.commit("deckhand/app.py", "incoming")
        with patch.object(updater, "check_candidate", side_effect=lambda _: Path("draft").touch()):
            self.assertIn("Deferred", updater.update())
        self.assertEqual(updater.git("rev-parse", "HEAD"), self.before)
        self.restart.assert_not_called()

    def test_failure_before_and_after_install(self):
        self.commit("deckhand/app.py", "incoming")
        with patch.object(updater, "check_candidate", side_effect=RuntimeError):
            with self.assertRaises(RuntimeError):
                updater.update()
        self.assertEqual(updater.git("rev-parse", "HEAD"), self.before)
        self.restart.assert_not_called()
        self.restart.side_effect = RuntimeError("failed to start")
        run = subprocess.run

        def intercept(args, **kwargs):
            if args[0] == "systemctl":
                self.assertEqual(args[1:], ["--user", "restart", "deckhand.service"])
                return
            return run(args, **kwargs)

        with patch.object(subprocess, "run", side_effect=intercept):
            with self.assertRaisesRegex(RuntimeError, "failed to start"):
                updater.update()
        self.assertEqual(updater.git("rev-parse", "HEAD"), self.before)
        self.assertIn("previously failed", updater.update())
