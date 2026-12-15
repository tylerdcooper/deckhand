// SPDX-License-Identifier: AGPL-3.0-or-later
export function home() {
  return new Response(`<!doctype html>
<html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Deckhand · uffda hub</title>
<link rel="stylesheet" href="https://uffdahub.com/styles.css">
<main><section><div class="wrap">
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
  <p>New here? <a href="https://github.com/tylerdcooper/deckhand#install">Install Deckhand</a> on your KDE Plasma desktop.</p>
  <p><a href="https://uffdahub.com/privacy/#deckhand">Privacy</a> · <a href="https://github.com/tylerdcooper/deckhand">Source code</a></p>
</div></section></main></html>`, { headers: {
    'Content-Type': 'text/html; charset=utf-8', 'Referrer-Policy': 'no-referrer',
    'Content-Security-Policy': "default-src 'none'; style-src https://uffdahub.com; img-src https://uffdahub.com; font-src https://uffdahub.com; frame-ancestors 'none'",
  } });
}
