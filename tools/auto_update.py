# SPDX-License-Identifier: AGPL-3.0-or-later
"""User service that updates a clean, running Deckhand installation."""
import http.client
import json
from pathlib import Path
import subprocess
import sys
import tarfile
import tempfile
import time

ORIGIN = "https://github.com/tylerdcooper/deckhand"
SERVICE = "deckhand.service"


def git(*args):
    return subprocess.check_output(["git", *args], text=True, timeout=60).strip()


def clean_main():
    return (git("branch", "--show-current") == "main"
            and not git("status", "--porcelain", "--untracked-files=normal")
            and not any(Path(git("rev-parse", "--git-path", path)).exists()
                        for path in ("MERGE_HEAD", "CHERRY_PICK_HEAD", "REVERT_HEAD", "BISECT_START")))


def active_here():
    directory = subprocess.check_output(
        ["systemctl", "--user", "show", SERVICE, "-p", "WorkingDirectory", "--value"], text=True)
    return (directory.strip() == str(Path.cwd())
            and subprocess.run(["systemctl", "--user", "is-active", "--quiet", SERVICE]).returncode == 0)


def status():
    config = Path.home() / ".config/deckhand/config.json"
    port = int(json.loads(config.read_text()).get("port", 7337)) if config.exists() else 7337
    if not port:
        return None
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=2)
    try:
        conn.request("GET", "/api/update-status")
        response = conn.getresponse()
        if response.status == 200:
            return json.loads(response.read())
        if response.status == 404:
            # An older process can keep running during install. Protect its Keep Awake
            # inhibition and pending questions until the first safe restart.
            conn.close()
            conn.request("GET", "/api/state")
            response = conn.getresponse()
            if response.status == 200:
                state = json.loads(response.read())
                busy = state["desktop"]["awake"] or state["asks"] or state["approving"]
                return {"tree": "legacy", "busy": bool(busy), "connected": state["deck"]["connected"]}
    except (OSError, ValueError, KeyError, TypeError, http.client.HTTPException):
        pass
    finally:
        conn.close()
    return None


def check_candidate(commit):
    # Run the exact incoming tree without changing the installation or using personal settings.
    with tempfile.TemporaryDirectory(prefix="deckhand-update-") as tmp:
        source = Path(tmp) / "src"
        home = Path(tmp) / "home"
        home.mkdir()
        with tempfile.TemporaryFile() as archive:
            subprocess.run(["git", "archive", "--format=tar", commit], stdout=archive, check=True, timeout=30)
            archive.seek(0)
            with tarfile.open(fileobj=archive) as files:
                files.extractall(source, filter="data")
        if not (source / "tests/test_core.py").is_file():
            raise RuntimeError("Desktop test suite missing")
        env = {"HOME": str(home), "PATH": "/usr/bin:/bin", "LANG": "C.UTF-8"}
        subprocess.run([sys.executable, "-m", "unittest", "discover", "-s", "tests"],
                       cwd=source, env=env, check=True, timeout=90)


def restart(tree, connected):
    subprocess.run(["systemctl", "--user", "try-restart", SERVICE], check=True, timeout=35)
    for _ in range(30):
        time.sleep(0.5)
        current = status()
        if current and current["tree"] == tree and (not connected or current["connected"]):
            return
    raise RuntimeError("Deckhand did not become ready after restart")


def update():
    if not active_here():
        return "Skipped. Deckhand is stopped or running from a different installation."
    if not clean_main():
        return "Skipped. Keep main clean to allow automatic updates."
    if git("remote", "get-url", "origin").removesuffix(".git") != ORIGIN:
        return "Skipped. Expected the official Deckhand HTTPS origin."
    before = git("rev-parse", "HEAD")
    git("fetch", "--quiet", "--no-tags", "--no-recurse-submodules", "origin",
        "refs/heads/main:refs/remotes/origin/main")
    target = git("rev-parse", "refs/remotes/origin/main")
    tree = git("rev-parse", target + ":deckhand")
    state = status()
    if not state or not state.get("tree") or state["busy"]:
        return f"Checked {target[:10]}. Deferred while Deckhand is busy or unavailable."
    if target == before and state["tree"] == tree:
        return "Up to date at " + target[:10]
    if git("merge-base", before, target) != before:
        return "Skipped. Local main has separate commits."
    failed = Path(git("rev-parse", "--git-path", "deckhand-failed-update"))
    if failed.exists() and failed.read_text().strip() == target:
        return "Skipped a previously failed restart at " + target[:10]

    check_candidate(target)
    # Both the user and other agents may have made changes while tests ran.
    state = status()
    if (not state or state["busy"] or not active_here() or not clean_main()
            or git("rev-parse", "HEAD") != before):
        return "Deferred. The checkout or desktop activity changed during testing."
    if before != target:
        git("merge", "--quiet", "--ff-only", "--no-overwrite-ignore", target)
    if state["tree"] == tree:
        return "Updated without restarting. Desktop code unchanged."
    try:
        restart(tree, state["connected"])
    except (RuntimeError, subprocess.SubprocessError, OSError, KeyError):
        # Undo only our own fast-forward. Never discard edits or another commit.
        if before != target and clean_main() and git("rev-parse", "HEAD") == target:
            git("reset", "--keep", before)
            failed.write_text(target)
            print("Reverted failed update to " + before[:10], flush=True)
            subprocess.run(["systemctl", "--user", "restart", SERVICE], check=True, timeout=35)
        raise
    return "Updated and restarted at " + target[:10]


if __name__ == "__main__":
    print(update())
