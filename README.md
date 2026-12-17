<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="logo/deckhand-logo.svg">
    <img src="logo/deckhand-logo-light.svg" alt="Deckhand" height="72">
  </picture>
</p>

<p align="center">Software for the Elgato Stream Deck + for Windows and Linux. Customize it yourself or with an AI agent.</p>

---

Deckhand runs the Stream Deck + (8 LCD keys, a touch strip and 4 knobs) on Windows or Linux
without Elgato's software. It controls sound, music, the desktop, Home Assistant, Adafruit IO and coding agents.
Each screen of keys is one small JSON file, so you can edit screens in the app, write them by hand,
or let a connected agent such as Codex or Claude write them through [uffda hub](#uffda-hub).

- **A desktop app.** Open Deckhand from the shared UffdaHub tray, the Windows Start menu or Linux Applications. You can have it start at sign-in.
- **A visual editor.** It shows a drawing of the deck. Click a key, knob or strip section to change
  it, drag keys to swap them, copy and paste them, add your own pictures, and undo any change.
- **Screens that work on their own.** Every key names what it does, so a saved screen just works.
  A screen can also bring itself up when something happens: a call starts, music plays, an agent
  needs you, a certain app is in front, or a Home Assistant device or Adafruit IO feed changes.
- **Safe with agents.** Agents can write screens but can't press keys. A screen that would run
  commands on your computer does nothing until you approve it, in the app or on the deck itself.

<p align="center"><img src="docs/screenshots/editor.png" alt="The Deckhand app: a drawing of the Stream Deck + with its keys, strip and knobs, and the settings for the selected key beside it" width="100%"></p>

## A quick tour

<table>
<tr>
<td width="42%"><img src="docs/screenshots/deck.png" alt="An Office screen: desk lamp lit in its own amber color, a purple shelf light, temperature and humidity from Adafruit IO, Night Light, Lock, and a clock across the strip"></td>
<td>
<b>What you see is what the deck shows.</b> Keys are drawn by the same code that draws the real
deck, with live state: a light shows its own color and brightness, a sensor shows its reading, and a
key is lit while its thing is on. Here the strip shows a clock across its full width.
</td>
</tr>
</table>

**Agents can ask you things.** A coding agent asks a question, the choices appear on the deck's
keys and at the top of the app, and your press is the answer. Keys 7 and 8 show what each agent is
doing; orange means it needs you.

![An agent's question across the top of the app, with its three answers as buttons](docs/screenshots/question.png)

**Nothing runs until you say so.** A screen that would run commands on your computer waits under
**Screens**, showing exactly which command each key would run. Approve it here or on the deck itself.
The raw file and every earlier version are on the same page.

![The Screens tab, with a Deploy screen waiting for approval and its three commands listed](docs/screenshots/screens.png)

**Everything it can reach, on one page.** The deck's own settings, the desktop, sound, media,
coding agents, Home Assistant, Adafruit IO and your uffda hub connection.

![The Connections tab](docs/screenshots/connections.png)

<sub>These pictures are made with sample data by `python3 tools/screenshots.py`.</sub>

## Install

[Download UffdaHub Desktop](https://uffdahub.com/apps/deckhand#install) with a Hub account that has access to Deckhand. The shared installer includes the Go version of Deckhand. Quit any other controller for the Stream Deck +, including the Elgato tray app.

- **Windows 10 or 11 x64** — Run the unsigned installer. Choose Deckhand in **UffdaHub → Manage apps** or open Deckhand from Start. See the [Windows guide](docs/windows.md) for device setup and moving screens.
- **Linux x86-64** — Use a systemd user session and install `pactl`. Allow the AppImage to run as a program, open it and select Deckhand. Run it once to migrate from a separate Linux package. KDE Plasma 6 on Wayland supports desktop controls. On GNOME, enable [AppIndicator support](https://extensions.gnome.org/extension/615/appindicator-support/) for the panel icon or open UffdaHub from Applications.

Connect the Stream Deck + and check **Connections** in the local editor. Choose **Updates** in UffdaHub to install future releases.

### Linux USB access

If the editor reports a permission problem, check that the active desktop user can access the device. On systems using udev and logind, an administrator can add the following rule in `/etc/udev/rules.d/70-deckhand.rules` for the Stream Deck +.

```text
SUBSYSTEM=="hidraw", ATTRS{idVendor}=="0fd9", ATTRS{idProduct}=="0084", TAG+="uaccess"
```

Reload the rules with `sudo udevadm control --reload`, then unplug and reconnect the deck. The AppImage already installs the service. Running the Python installer would replace it.

### Standalone Linux source installation

This repository contains the earlier Python controller for Linux and the Deckhand cloud service. The following commands apply only to the standalone Linux controller. Use one installation at a time.

The Python controller needs Python 3 with Pillow, PyGObject (with librsvg and cairo), dbus-python and pyudev,
plus `pactl`. KDE Plasma 6 on Wayland is needed for the desktop actions, the tray icon and the
idle detection. On Fedora:

    sudo dnf install python3-pillow python3-gobject python3-dbus python3-pyudev librsvg2 pulseaudio-utils

Then, from this folder:

    ./install.sh

This adds a login service, a "Deckhand" entry in the app launcher with its icon, the tray icon, and
a `deckhand` command in `~/.local/bin`. Deckhand runs straight from this folder: to update, `git pull`
and then `systemctl --user restart deckhand`. `./uninstall.sh` removes it all and keeps your screens.

Most systems already let the logged-in user open the deck. If the app says it isn't allowed to,
run `./install.sh --udev` once. It asks for your password to add a udev rule for Elgato devices.

## Automatic updates on Linux

For the standalone Python controller only, you can follow the official [GitHub main branch](https://github.com/tylerdcooper/deckhand/tree/main). Clone the repository over HTTPS and run `./install.sh --auto-update` from that directory. This is optional. It installs a systemd user timer that checks two minutes after login and every 15 minutes after each check. It runs independently of your editor and any AI agent. Enabling the timer leaves an existing Deckhand session running until the first safe update check. Updates execute code from main as your desktop user, including the incoming Python tests. Use this only if you trust that branch.

The updater waits for a clean main checkout, a running Deckhand service and the local web interface. It defers while Keep Awake, timers, questions, command approvals, active commands or recent deck input are in progress. A disconnected deck can update too. An offline check retries on the next interval.

The incoming commit must pass the desktop tests in a temporary directory with a separate home. The updater fast-forwards the checkout and restarts the service only when desktop code changes. If the new process fails its readiness check, the updater reverses its own fast-forward when the checkout is still clean and unchanged. It skips that failed revision until a newer one arrives. It never installs system packages, reruns the installer or deploys the cloud service. Rerun `./install.sh --auto-update` to refresh the installed updater or service definitions.

| Task | Command |
| --- | --- |
| See the next check | `systemctl --user list-timers deckhand-update.timer` |
| Check now | `systemctl --user start deckhand-update.service` |
| Review results | `journalctl --user -u deckhand-update.service -n 20` |
| Turn off | `systemctl --user disable --now deckhand-update.timer` |
| Turn back on | `systemctl --user enable --now deckhand-update.timer` |

## Using it

Open **Deckhand** from the shared UffdaHub tray. On Linux, turning off **Group tray icons** also shows a separate Deckhand icon. The editor at http://localhost:7337 accepts connections only from this computer.

The examples below use Linux paths. On Windows, use `%LOCALAPPDATA%\UffdaHub\Deckhand` in place of `~/.config/deckhand`. The `deckhand` command examples apply to the standalone Linux installation. Desktop actions vary by platform.

- **Deck:** edit the current screen on a drawing of the deck, or switch to *Use* to press its keys
  from the page. With nothing selected, the side panel holds settings for the whole screen.
- **Screens:** order, rename, duplicate or delete screens; approve their commands; read the raw
  JSON; go back to an earlier version; bring back a deleted screen.
- **Connections:** deck brightness, sleep, the screen to show when the deck is plugged in, and the
  status of sound, media, the desktop, agents, Home Assistant and Adafruit IO. Sign in here for uffda hub.

On the deck, swipe sideways along the touch strip to change screens.

**Sleep.** The deck goes dark when neither it nor the computer has been touched for 15 minutes
(change this under Connections), or when the computer is locked. It lights up again when you come
back to the computer; touching the deck also wakes it, and that first touch does nothing else.

## What keys and knobs can do

| Area | Actions |
| --- | --- |
| Sound | Volume, mute, switch outputs and microphones (keys light up for the current one), microphone level and mute, volume of each app |
| Media | Play/pause, next, previous, now playing (title and artist) |
| Desktop | Virtual desktops, overview and window views, lock, screenshot, Night Light, Do Not Disturb, keep the computer and screen awake, monitor brightness |
| Time | Clock, countdown timer |
| Home Assistant | Toggle, on and off, brightness, color temperature, scenes and scripts, thermostats, media players, numbers, any service |
| Adafruit IO | Switch a feed between two values, send a value, show a feed's latest value live, turn a knob to change a number feed |
| Agents | Each coding agent's state (working, needs you, done), jump to it, send it a prompt |
| Deck | Next screen, home, go to a screen, wait (between steps) |
| Anything else | Run a shell command, open a link, pick from a list a command produces |

`deckhand --catalog` prints every action with its settings.

A key does one thing when pressed and can do another when held for half a second. `"confirm": true`
makes a key need a one-second hold, which is good for anything you'd hate to trigger by accident.
Any of these can be a list of steps run in order. Knobs respond to turning, pushing and holding,
and the strip section above each knob responds to tapping and swiping up or down. The strip can
also show one thing across its full width: the clock, what's playing, or your own text.

### Sleep control on KDE Plasma

Use this assignment for the far-right knob in a screen’s `knobs` object.

```json
{
  "4": { "label": "Power", "turn": "desktop.keep_awake", "push": "desktop.sleep" }
}
```

Turn the knob in either direction to switch between **Stay awake** (coffee) and **Auto sleep** (moon). You can keep turning the same way to cycle between them. Pressing the knob suspends the computer only in Auto sleep. Turning alone never triggers suspend.

Stay awake keeps the computer running and the display on. **KDE also pauses automatic screen locking** while this is active. You can still lock the session manually. The Stream Deck’s own display timeout is separate.

Deckhand makes one combined [KDE PowerDevil request](https://github.com/KDE/powerdevil/blob/master/daemon/powerdevilpolicyagent.h) and checks both sleep and display protection. Confirmation can take several seconds. Switching to Auto sleep, unplugging the Stream Deck or quitting Deckhand releases the request. Reconnecting starts with Deckhand’s request off. The power controls require a connected Stream Deck.

The [battery widget’s manual switch](https://github.com/KDE/powerdevil/blob/master/applets/batterymonitor/main.qml) controls its own requests. If the strip says **On in Plasma**, turn that switch off in Power and Battery. Other apps and system policies can also affect idle sleep.

A key assigned `desktop.keep_awake` toggles the same Deckhand setting. Use `audio.next_input` on a spare key to cycle microphones when the input knob is used for power.

## Screens

Screens live in `~/.config/deckhand/screens/`, one JSON file each, and the deck redraws within a
second of a file changing. A small example:

```json
{
  "screen": "music",
  "title": "Music",
  "keys": {
    "1": { "do": "media.previous" },
    "2": { "do": "media.play_pause" },
    "3": { "do": "media.next" },
    "4": { "do": "audio.mic_mute" },
    "8": { "do": "desktop.lock", "confirm": true }
  },
  "knobs": {
    "1": { "label": "Volume", "turn": "audio.volume", "push": "audio.mute" },
    "2": { "label": "Lights", "turn": "ha.brightness", "entity": "light.office", "push": "ha.toggle" }
  },
  "strip": { "show": "now_playing" },
  "show_when": { "media": "playing" }
}
```

Keys are numbered 1–4 on the top row and 5–8 on the bottom; knobs 1–4 from left to right. Actions
fill in their own icon, label and live state, so `label` and `icon` are only needed to override them.
Add `"show": "icon"` for one big icon with no words, or `"icon_sub"` / `"icon_label"` for a big
icon over just the details (like the volume) or just the name. There are almost 300 icons; the app's
icon picker shows them all, grouped and searchable.
`deckhand --check file.json` checks a screen before you save it.

Every change, by you or by an agent, keeps the previous version in `~/.config/deckhand/history/`.

## uffda hub

Deckhand works offline. To use the online features, you need an uffda account with access to [Deckhand](https://uffdahub.com/apps/deckhand).

1. Start Deckhand and choose **Sign in with uffda** in [Connections](http://localhost:7337/#connections). Signing in connects this desktop to your enabled hub agents and signs out any previous Deckhand desktop.
2. If your agent is already connected to uffda, refresh its tools. Otherwise give the agent the MCP URL `https://uffdahub.com/mcp` and approve access at the hub once. Remove any old localhost Deckhand connector. This one connection covers every available hub app with published tools.
3. Try asking the agent to list your Deckhand screens. Keep the desktop running. **Pause on this computer** stops live requests. [Connected agents](https://uffdahub.com/account#agents) lets you revoke one connection or turn off Deckhand for every agent.

### Online backup

Choose **Back up automatically** in Connections to keep one online copy of your screens, order, pictures and deck settings (8 MiB total). Commands and links in screens are included, so take out any private values first. Service credentials, command approvals and local history stay on this computer.

Use **Restore** before turning backups on when moving to another machine. Restore replaces matching files and settings, keeps extra local screens, and saves a recovery copy in `~/.config/deckhand/before-restore-*.json`. Backups pause after a restore. **Delete backup** removes the online copy and leaves local files in place. Signing out leaves the online copy available for next time.

### Agent tools and approvals

Agents can read the catalog, list, read, check, save and show screens, review and restore local history, list devices and feeds, and ask a question on the deck. Agents cannot press keys or approve commands.

Screens that use `run`, `items_cmd`, `agent.prompt` or `ha.call` do nothing until you approve them.
They need approving again whenever one of those commands changes. Approve a screen under
**Screens**, or on the deck: press one of its locked keys, step through its commands on the strip,
then hold the Approve key.

Coding-agent keys follow herdr sessions by default. Set
`"agents": "rex"` in `~/.config/deckhand/config.json` to follow Rex instead; that part was written
from Rex's documentation and hasn't been tried against a real Rex install yet.

## Home Assistant

Under **Connections**, enter your Home Assistant address and a long-lived access token (from your
Home Assistant profile). They are kept in `~/.config/deckhand/ha.json`, readable only by you.
Deckhand then follows device states live, so keys show whether a light is on and in what color.

## Adafruit IO

Under **Connections**, enter your Adafruit IO username and key (click the key icon on
[io.adafruit.com](https://io.adafruit.com) to see them). They are kept in `~/.config/deckhand/aio.json`,
readable only by you, and are only ever sent to Adafruit IO.

Deckhand reads your feed list, then follows every feed live over Adafruit IO's MQTT service, so
keys show the latest value the moment it changes. A knob turning a number feed sends only once
you stop turning, which keeps within Adafruit IO's rate limit; if Adafruit IO does say you are
sending too fast, the message appears on its card. For example:

```json
{
  "keys": {
    "1": { "do": "aio.toggle", "feed": "desk-lamp" },
    "2": { "do": "aio.value", "feed": "office.temperature" },
    "3": { "do": "aio.send", "feed": "doorbell", "value": "ring", "label": "Ring" }
  },
  "knobs": { "1": { "label": "Fan", "turn": "aio.number", "feed": "fan-speed", "min": 0, "max": 10 } }
}
```

`aio.toggle` sends `ON` and `OFF` unless you set `"on"` and `"off"` (for example `"1"` and `"0"`).

## Troubleshooting

- **Linux logs:** `journalctl --user -u deckhand -f`.
- **The deck isn't found** — Quit competing controllers, reconnect the Stream Deck + and check **Connections**. See [Windows device setup](docs/windows.md) or [Linux USB access](#linux-usb-access). Other Elgato models are unsupported.
- **Docks and hubs:** every USB 2.0 device behind a dock shares that dock's single 480 Mbit/s link.
  The Stream Deck + reserves a large share of it. Together with a webcam this can leave too little,
  and the camera fails to start or the deck drops off. The kernel log then says "Not enough
  bandwidth". Plug the deck or the camera straight into the computer.

## Standalone Linux development

    python3 -m deckhand                 run in the foreground (stop the service first)
    python3 -m unittest discover -s tests
    python3 tools/screenshots.py        retake the README pictures (sample data, needs Chrome)

No drivers or Elgato libraries are involved: the deck is driven over `/dev/hidraw*`. The code:

| File | What it does |
| --- | --- |
| `device.py` | The deck's USB protocol, and noticing when decks come and go |
| `app.py` | The main loop: drawing, input, sleep, automatic screens |
| `render.py`, `icon_library.py` | Drawing keys and the strip; the icon set and its groups |
| `schema.py` | The screen format and its checks |
| `builtins.py` | Every action |
| `audio.py`, `media.py`, `desktop.py`, `ha.py`, `aio.py`, `agents.py`, `rex.py` | What the actions talk to |
| `idle.py` | Whether anyone is at the computer (Wayland's ext-idle-notify) |
| `tray.py`, `launch.py` | The tray icon and the app window |
| `trust.py`, `history.py` | Approving commands, and earlier versions of screens |
| `mcp.py`, `tools.json`, `web.py`, `web/index.html` | Hub tools, local web server and editor |
| `uffda.py`, `backup.py`, `ws.py` | Desktop sign-in, backups and live connection |

See the [cloud service guide](cloud/README.md) for deployment and integration tests, and the [Windows guide](docs/windows.md) for UffdaHub Desktop.

The logo and its guide are in [`logo/`](logo).

## License

Copyright © 2026 Tyler Cooper.

Deckhand is free software under the [GNU Affero General Public License v3.0 or later](LICENSE).
You may use, study, change and share it. If you share a changed version, or run one that other
people use over a network, you must make its source available under the same license.

Deckhand isn't made by or affiliated with Elgato or Corsair. Stream Deck is their trademark.


## Background resource use

While waiting for hardware, Deckhand refreshes media, desktop state and coding agents every ten seconds. Connected hardware and pending questions use the usual one-second cycle. Timers and device detection stay active. Some disconnected editor previews and automatic screen conditions can take up to ten seconds to catch up.

Network failures delay the next automatic backup by 30 seconds, doubling to a maximum of 15 minutes. A manual backup can run immediately. The 8 MiB backup limit applies while reading pictures as well as after encoding. At most four list commands refresh concurrently, one per command. Each list result is limited to 1 MiB. The editor keeps up to 16 cached command lists.
