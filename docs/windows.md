# Deckhand on Windows

UffdaHub Desktop 1.3.0 includes Deckhand for the Elgato Stream Deck + on Windows 10 and 11 x64.

## Connect the device

1. [Download the Windows installer](https://uffdahub.com/apps/deckhand/download/windows) with a Hub account that has Deckhand access. Run the unsigned installer as your desktop user.
2. Quit the Elgato Stream Deck application, including its tray process. If it takes control again at sign-in, check its startup setting.
3. Open **Start → UffdaHub → Deckhand** or enable Deckhand in **Manage apps**. Plug in the Stream Deck + and open **Connections** to check its status, firmware and audio devices. The editor also works without a connected deck.
4. If the device is missing, check for another controller and reconnect the USB cable. If the editor will not open, check whether another program is using port 7337.
5. Choose **Start UffdaHub at sign-in** to run the selected companions automatically. Use **Updates** in the shared tray for future versions.

## Move screens from Linux

Windows stores settings in `%LOCALAPPDATA%\UffdaHub\Deckhand`. If using online backup, restore before enabling automatic backups on the new computer. Signing in replaces the previously connected desktop. Review the audio devices and applications assigned to each control.

Approved commands and dynamic lists run in Windows PowerShell. Rewrite Linux shell commands and paths before approving them. Local credentials and command approvals stay on the original machine. Reconnect any services you use.

## Windows controls

Use Windows Sound settings to rename audio endpoints. The output selector can open Sound settings if Windows declines a default device change. Night light and Do Not Disturb open their Windows Settings pages. Virtual desktop controls move to the next or previous desktop. Monitor brightness requires a display that supports DDC/CI.

Automated tests cover the installer, editor and simulated input. Physical Stream Deck + testing on Windows is still pending.
