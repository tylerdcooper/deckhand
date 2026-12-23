// SPDX-License-Identifier: AGPL-3.0-or-later
export function home() {
  return new Response(`<!doctype html>
<html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1, viewport-fit=cover">
<title>Deckhand for Windows and Linux · UffdaHub</title>
<meta name="description" content="Set up your Elgato Stream Deck + on Windows or Linux with UffdaHub Desktop. Customize keys, dials and the touch strip in Deckhand.">
<link rel="icon" type="image/svg+xml" sizes="any" href="https://uffdahub.com/icons/deckhand.svg">
<link rel="icon" type="image/svg+xml" sizes="any" media="(prefers-color-scheme: dark)" href="https://uffdahub.com/icons/deckhand-dark.svg">
<link rel="stylesheet" href="https://uffdahub.com/styles.css">
<link rel="stylesheet" href="https://uffdahub.com/hub.css">
<main><div class="wrap page narrow">
  <a href="https://uffdahub.com/apps">UffdaHub</a>
  <h1>Deckhand<span class="dot">.</span></h1>
  <ul class="apps"><li class="app">
    <picture>
      <source media="(prefers-color-scheme: dark)" srcset="https://uffdahub.com/icons/deckhand-dark.svg">
      <img src="https://uffdahub.com/icons/deckhand.svg" alt="" width="56" height="56">
    </picture>
    <div class="t"><h3>Stream Deck + for Windows and Linux</h3>
      <p>Customize keys, dials and the touch strip in the local editor. Open Deckhand on this computer first.</p>
    </div>
    <a class="btn small" href="http://localhost:7337/#connections">Open editor</a>
  </li></ul>
  <section class="installer block"><h2>Get Deckhand</h2>
  <p>Deckhand comes with UffdaHub Desktop. Sign in with a Hub account that has access to Deckhand to download it.</p>
  <div class="actions">
    <a class="btn small" href="https://uffdahub.com/apps/deckhand/download/windows">Windows x64 · EXE</a>
    <a class="btn small" href="https://uffdahub.com/apps/deckhand/download/linux">Linux x86-64 · AppImage</a>
  </div>
  <details><summary>Windows 10 or 11 setup</summary><ol>
    <li>Run <code>UffdaHub-Setup-x64.exe</code>. The installer is unsigned.</li>
    <li>Quit Elgato Stream Deck, including its tray process. Open <strong>Deckhand</strong> from Start or select it in <strong>UffdaHub → Manage apps</strong>.</li>
    <li>Plug in your Stream Deck + and check <strong>Connections</strong>. If you import Linux screens, review commands for PowerShell before approving them.</li>
  </ol></details>
  <details><summary>Linux setup</summary><ol>
    <li>Use a systemd user session and install <code>pactl</code>. KDE Plasma 6 on Wayland supports desktop controls. For a GNOME panel icon, enable <a href="https://extensions.gnome.org/extension/615/appindicator-support/">AppIndicator support</a>.</li>
    <li>Allow the AppImage to run as a program, open it and select <strong>Deckhand</strong>. If you used the separate Linux download, run the AppImage once to migrate.</li>
    <li>Connect your Stream Deck + and open Deckhand from Applications. If the device is unavailable, check <a href="https://github.com/tylerdcooper/deckhand#linux-usb-access">USB access</a>.</li>
  </ol></details>
  <p>Choose <strong>Updates</strong> in UffdaHub to get new versions. Open <strong>Connections</strong> in Deckhand to sign in for optional backups and agent access.</p>
  </section>
  <p><a href="https://uffdahub.com/privacy/#deckhand">Privacy</a> · <a href="https://github.com/tylerdcooper/deckhand">Source code</a></p>
</div></main></html>`, { headers: {
    'Content-Type': 'text/html; charset=utf-8', 'Referrer-Policy': 'no-referrer',
    'Content-Security-Policy': "default-src 'none'; style-src https://uffdahub.com; img-src https://uffdahub.com; font-src https://uffdahub.com; frame-ancestors 'none'",
  } });
}
