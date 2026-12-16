// SPDX-License-Identifier: AGPL-3.0-or-later
export function home() {
  return new Response(`<!doctype html>
<html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Deckhand · uffda hub</title>
<link rel="icon" type="image/svg+xml" sizes="any" href="https://uffdahub.com/icons/deckhand.svg">
<link rel="icon" type="image/svg+xml" sizes="any" media="(prefers-color-scheme: dark)" href="https://uffdahub.com/icons/deckhand-dark.svg">
<link rel="stylesheet" href="https://uffdahub.com/styles.css">
<link rel="stylesheet" href="https://uffdahub.com/hub.css">
<main><div class="wrap page narrow">
  <a href="https://uffdahub.com/apps">uffda hub</a>
  <h1>Deckhand<span class="dot">.</span></h1>
  <ul class="apps"><li class="app">
    <picture>
      <source media="(prefers-color-scheme: dark)" srcset="https://uffdahub.com/icons/deckhand-dark.svg">
      <img src="https://uffdahub.com/icons/deckhand.svg" alt="" width="56" height="56">
    </picture>
    <div class="t"><h3>Stream Deck + for Linux</h3>
      <p>Sign in under Connections on your computer. Your hub agents can then use Deckhand. Online backups are optional.</p>
    </div>
    <a class="btn small" href="http://localhost:7337/#connections">Open Deckhand</a>
  </li></ul>
  <section class="installer block"><h2>Set up on Linux</h2>
  <p>Deckhand controls hardware on KDE Plasma 6 with Wayland. Windows hardware control is not available.</p>
  <p><a class="btn small" href="https://uffdahub.com/apps/deckhand/download/linux">Download for Linux</a></p>
  <ol>
    <li>Install Python 3, Pillow, PyGObject, librsvg, cairo, dbus-python, pyudev and pactl. See the <a href="https://github.com/tylerdcooper/deckhand#install">package instructions</a>.</li>
    <li>Extract the archive to a permanent folder. Open a terminal there and run <code>./install.sh</code>. The controller starts now and at sign-in.</li>
    <li>Connect your Stream Deck +, open Deckhand from the app menu and sign in under <strong>Connections</strong>.</li>
  </ol>
  <p>Keep it current with <strong>Check for updates</strong> in the UffdaHub tray or the update command printed by the installer. Existing Git installs can keep using their <a href="https://github.com/tylerdcooper/deckhand#automatic-updates-on-linux">automatic update timer</a>.</p>
  </section>
  <p><a href="https://uffdahub.com/privacy/#deckhand">Privacy</a> · <a href="https://github.com/tylerdcooper/deckhand">Source code</a></p>
</div></main></html>`, { headers: {
    'Content-Type': 'text/html; charset=utf-8', 'Referrer-Policy': 'no-referrer',
    'Content-Security-Policy': "default-src 'none'; style-src https://uffdahub.com; img-src https://uffdahub.com; font-src https://uffdahub.com; frame-ancestors 'none'",
  } });
}
