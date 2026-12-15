# Windows feasibility

A Windows 11 version for the Stream Deck + looks feasible with a shared Python core. The editor, screen JSON, action catalog, validation, history, approval model, Home Assistant, Adafruit IO and uffda integration can carry over. The first decision depends on testing a physical deck with Windows USB drivers.

## Effort estimate

These are cumulative estimates for one developer with a Windows 11 x64 machine and a Stream Deck +. They come from reviewing the Linux code. No Windows hardware test has run yet.

| Milestone | Effort | Exit test |
| --- | --- | --- |
| Hardware prototype | 2–4 days | Read key, dial and touch events, draw all eight keys and the strip, adjust brightness, unplug and reconnect. |
| Usable first release | 3–5 weeks | Install as a normal user, edit and switch screens, use basic audio and media, connect to Home Assistant and Adafruit IO, sign in, restore a backup and use the existing hub agent. |
| Broad feature coverage | 6–10 weeks | Handle lock, sleep, hotplug and startup, exercise desktop and agent controls, package upgrades and test against multiple Windows devices and display layouts. |

Start with the prototype. Test the deck with Elgato’s software closed and running. If both programs contend for the device, show a clear busy state and require the user to close the other controller. Measure redraw time under rapid knob input and repeat the test across suspend and resume. Resolve these issues before committing to a release date.

## Porting plan

| Current code | Windows work |
| --- | --- |
| [device.py](../deckhand/device.py), [app.py](../deckhand/app.py) | Separate packet encoding from Linux hidraw, sysfs, fcntl and udev. Try [HIDAPI](https://github.com/libusb/hidapi) for enumeration, report I/O and feature reports. Feed a reader thread into the event loop with `call_soon_threadsafe`. Windows [asyncio](https://docs.python.org/3/library/asyncio-platforms.html#windows) has different reader and signal support. |
| [render.py](../deckhand/render.py) | Keep Pillow and existing layouts. Bundle licensed fonts and rasterize the icon library at build time to avoid requiring system GTK, Cairo or librsvg. Compare rendered fixtures on both platforms. |
| [audio.py](../deckhand/audio.py), [media.py](../deckhand/media.py) | Replace pactl and MPRIS with [Core Audio](https://learn.microsoft.com/en-us/windows/win32/coreaudio/core-audio-apis-in-windows-vista) and [Windows media sessions](https://learn.microsoft.com/en-us/uwp/api/windows.media.control.globalsystemmediatransportcontrolssessionmanager.requestasync?view=winrt-26100). Test volume, mute, microphone and playback first. Gate per-app routing and default output switching on a working Windows implementation. |
| [desktop.py](../deckhand/desktop.py), [idle.py](../deckhand/idle.py) | Replace KDE, D-Bus and Wayland calls with Windows focus, lock and idle notifications. The documented [virtual desktop interface](https://learn.microsoft.com/en-us/windows/win32/api/shobjidl_core/nn-shobjidl_core-ivirtualdesktopmanager) covers window membership and movement. Treat full workspace switching and Plasma-specific actions as separate feasibility questions. |
| [tray.py](../deckhand/tray.py), [launch.py](../deckhand/launch.py), [install.sh](../install.sh) | Provide a Windows tray menu, default browser launch, per-user startup, installer and clean uninstall. Package dependencies and test on a clean VM without Python. Allow extra calendar time for signing and distribution. |

Expose platform capabilities in the editor and tool catalog. Preserve unsupported actions when importing Linux screens and label them unavailable. Keep Windows commands explicit and require fresh local approvals. Never translate shell commands automatically. Store settings under the user profile and protect sign-in state with Windows user-scoped storage. Test local agent adapters separately, especially when their sessions run inside WSL.

Keep one uffda app identity and one shared MCP connection per agent. The current desktop policy allows a single active computer per account. Signing in on Windows would replace the Linux session. Simultaneous control of both machines would need a device picker, separate backup slots and routing changes.
