# SPDX-License-Identifier: AGPL-3.0-or-later
"""Open the Deckhand app in its own window."""
import shutil
import subprocess
import time
import urllib.request

APP_ID = "deckhand"
BROWSERS = ("google-chrome", "google-chrome-stable", "chromium-browser", "chromium", "brave-browser",
            "microsoft-edge")


def url(port=7337):
    return f"http://localhost:{port}/"


def running(port=7337):
    try:
        urllib.request.urlopen(url(port) + "api/state", timeout=1).close()
        return True
    except OSError:
        return False


def open_window(port=7337):
    """A Chromium-family browser opens it as an app window (no tabs or address bar); anything
    else opens it as an ordinary tab in the default browser."""
    browser = next((b for b in BROWSERS if shutil.which(b)), None)
    cmd = [browser, "--app=" + url(port)] if browser else ["xdg-open", url(port)]
    # In its own systemd scope, so the window outlives a restart of the Deckhand service.
    if shutil.which("systemd-run"):
        cmd = ["systemd-run", "--user", "--scope", "--collect", "--quiet", "--unit",
               f"app-deckhand-window-{int(time.time())}"] + cmd
    subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     start_new_session=True)


def open_app(port=7337):
    """`deckhand open`: start the background service if it is not running, then open the window."""
    if not running(port):
        subprocess.run(["systemctl", "--user", "start", "deckhand"], check=False)
        for _ in range(50):
            if running(port):
                break
            time.sleep(0.1)
        else:
            raise SystemExit("Deckhand did not start: see  journalctl --user -u deckhand")
    open_window(port)
