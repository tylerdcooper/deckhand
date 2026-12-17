// SPDX-License-Identifier: AGPL-3.0-or-later
import test from 'node:test';
import assert from 'node:assert/strict';
import { home } from '../src/home.js';

test('Deckhand offers the two Hub packages and their setup instructions', async () => {
  const html = await home().text();
  for (const os of ['windows', 'linux']) {
    assert.ok(html.includes('href="https://uffdahub.com/apps/deckhand/download/' + os + '"'));
  }
  assert.match(html, /Windows 10 or 11/);
  assert.match(html, /AppImage/);
  assert.doesNotMatch(html, /Windows hardware control is not available|install[.]sh|Install Python/);
});
