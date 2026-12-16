// SPDX-License-Identifier: AGPL-3.0-or-later
// Exercise the real hub OIDC provider and gateway, with disposable data.
import test from 'node:test';
import { spawn } from 'node:child_process';
import { once } from 'node:events';
import { createInterface } from 'node:readline';
import assert from 'node:assert/strict';
import { resolve } from 'node:path';
import { pathToFileURL } from 'node:url';
import { build } from 'esbuild';
import { Miniflare, Response, convertV4MiniflareOptions } from 'miniflare';

const hub = file => import(pathToFileURL(resolve(process.env.UFFDA_REPO || '../../uffda', file)));
const base = 'https://uffdahub.com', site = 'https://deckhand.uffdahub.com';
const callback = site + '/auth/uffda/callback';
const owner = { id: 'owner', email: 'owner@example.org', name: 'Owner' };
const guest = { id: 'guest', email: 'guest@example.org', name: 'Guest' };

test('hub sign-in, personal storage, tool pinning, live calls and revocation', async t => {
  const { makeD1 } = await hub('test/d1.mjs');
  const { migrate } = await hub('src/db.js');
  const { authorize, token, issueClient, logoutEverywhere } = await hub('src/oidc.js');
  const { jwks, makeSigningKey, b64u } = await hub('src/jwt.js');
  const { pinTools, handleMessage, mintPass } = await hub('src/gateway.js');
  const env = { DB: makeD1(), ADMIN_EMAILS: owner.email, HUB_SIGNING_KEY: await makeSigningKey(),
    SERVICE_HOSTS: { 'deckhand.uffdahub.com': 'DECKHAND' } };
  await migrate(env);
  for (const user of [owner, guest]) await env.DB.prepare(
    "INSERT INTO users (id,email,name,avatar,created_at,seen_at) VALUES (?,?,?,'',1,1)"
  ).bind(user.id, user.email, user.name).run();
  await env.DB.exec("INSERT INTO apps (id,slug,owner_id,name,visibility,status,created_at,updated_at) VALUES ('d','deckhand','owner','Deckhand','all','live',1,1)");
  const { clientId, secret } = await issueClient(env, 'd', { redirectUris: [callback], logoutUri: site + '/auth/uffda/logout' });
  const app = { id: 'd', slug: 'deckhand', name: 'Deckhand', owner_email: owner.email, client_id: clientId, mcp_url: site + '/mcp' };
  await env.DB.prepare("UPDATE app_clients SET mcp_url=? WHERE app_id='d'").bind(app.mcp_url).run();
  const bundle = await build({ entryPoints: ['src/index.js'], bundle: true, format: 'esm', external: ['cloudflare:workers'], write: false });
  const mf = new Miniflare(convertV4MiniflareOptions({
    modules: true, script: bundle.outputFiles[0].text, compatibilityDate: '2026-09-01',
    durableObjects: { ACCOUNTS: { className: 'Account', useSQLite: true } },
    bindings: { PUBLIC_URL: site, UFFDA_CLIENT_ID: clientId, UFFDA_CLIENT_SECRET: secret },
    serviceBindings: { HUB: async req => {
      if (req.url === base + '/.well-known/jwks.json') return Response.json(jwks(env));
      assert.equal(req.url, base + '/oidc/token');
      const r = await token(new Request(req.url, { method: 'POST', headers: req.headers, body: await req.text() }), env, base);
      return Response.json(await r.json(), { status: r.status });
    } },
  }));
  t.after(() => mf.dispose());
  env.DECKHAND = { fetch: (url, init) => mf.dispatchFetch(url, init) };
  const request = (path, init) => mf.dispatchFetch(site + path, { redirect: 'manual', ...init });
  const auth = session => ({ Authorization: 'Bearer ' + session.token });
  async function login(user, decision = 'allow') {
    const verifier = b64u.encode(crypto.getRandomValues(new Uint8Array(32)));
    const challenge = b64u.encode(await crypto.subtle.digest('SHA-256', new TextEncoder().encode(verifier)));
    const nonce = 'a'.repeat(43), state = 'b'.repeat(43) + '.7337';
    const start = await request('/auth/uffda?' + new URLSearchParams({ challenge, nonce, state }));
    const url = new URL(start.headers.get('location'));
    const account = { ...user, userId: user.id };
    let signed = await authorize(new Request(url), env, account, base);
    if (signed.status === 200) {
      assert.match(await signed.text(), /Connect Deckhand on this computer/);
      const body = new URLSearchParams(url.search);
      body.set('decision', decision);
      signed = await authorize(new Request(base + '/oidc/authorize', { method: 'POST', body }), env, account, base);
    }
    if (decision === 'deny') {
      const result = new URL(signed.headers.get('location'));
      assert.equal(result.searchParams.get('error'), 'access_denied');
      assert.equal(result.searchParams.has('code'), false);
      return;
    }
    const back = await mf.dispatchFetch(signed.headers.get('location'), { redirect: 'manual' });
    const local = new URL(back.headers.get('location'));
    assert.equal(local.origin, 'http://127.0.0.1:7337');
    assert.equal(local.searchParams.get('state'), state);
    const body = JSON.stringify({ code: local.searchParams.get('code'), verifier, nonce });
    const res = await request('/session', { method: 'POST', body });
    assert.equal(res.status, 200, await res.clone().text());
    const session = await res.json();
    assert.equal(session.email, user.email);
    assert.equal(session.refresh, undefined);
    return session;
  }
  assert.equal((await request('/mcp', { method: 'POST' })).status, 401);
  assert.equal(await pinTools(env, base, app, owner), 12);
  const pass = await mintPass(env, base, app, owner);
  const list = (ticket = pass) => request('/mcp', { method: 'POST', headers: { Authorization: 'Bearer ' + ticket },
    body: JSON.stringify({ jsonrpc: '2.0', method: 'tools/list', id: 1 }) });
  const otherApp = await mintPass(env, base, { ...app, slug: 'another' }, owner);
  assert.equal((await list(otherApp)).status, 401);
  assert.equal((await list()).status, 200);
  assert.equal((await list()).status, 401);
  await login(owner, 'deny');
  const a = await login(owner), b = await login(guest);
  const body = JSON.stringify({ version: 1, screens: [{ screen: 'office' }], images: { test: 'a'.repeat(2000000) } });
  const put = () => request('/backup', { method: 'PUT', headers: { ...auth(a), 'X-Deckhand-Revision': 'new' }, body });
  assert.equal((await put()).status, 200);
  assert.equal((await put()).status, 409);
  assert.equal((await request('/backup', { headers: auth(a) })).status, 200);
  assert.equal(await (await request('/backup', { headers: auth(a) })).text(), body);
  assert.equal((await request('/backup', { headers: auth(b) })).status, 404);
  const live = await request('/live', { headers: { ...auth(a), Upgrade: 'websocket' } });
  assert.equal(live.status, 101);
  live.webSocket.accept();
  live.webSocket.addEventListener('message', e => {
    const msg = JSON.parse(e.data);
    assert.equal(msg.name, 'deck_list_screens');
    live.webSocket.send(JSON.stringify({ call: msg.call, text: 'office' }));
  });
  const call = user => handleMessage(env, base, user, { jsonrpc: '2.0', id: 5, method: 'tools/call',
    params: { name: 'deckhand_deck_list_screens', arguments: { sub: a.token.split('.')[0] } } });
  assert.equal((await call(guest)).result.isError, true);
  assert.equal((await call(owner)).result.content[0].text, 'office');
  await logoutEverywhere(env, base, owner.id);
  assert.equal((await request('/status', { headers: auth(a) })).status, 401);
  assert.equal((await call(owner)).result.isError, true);
  const again = await login(owner);
  assert.equal(again.count, 1);
  assert.equal((await request('/backup', { method: 'DELETE', headers: { ...auth(again), 'X-Deckhand-Revision': again.revision } })).status, 200);
  assert.equal((await request('/backup', { headers: auth(again) })).status, 404);
  assert.equal((await request('/sign-out', { method: 'POST', headers: auth(again) })).status, 200);
  assert.equal((await request('/status', { headers: auth(again) })).status, 401);

  // Drive the actual desktop through the same provider and gateway.
  const python = spawn('python3', ['test/desktop.py', (await mf.ready).origin], { stdio: ['pipe', 'pipe', 'inherit'] });
  const exit = once(python, 'exit');
  t.after(() => python.kill());
  const lines = createInterface({ input: python.stdout });
  const send = data => python.stdin.write(JSON.stringify(data) + '\n');
  let ready = false;
  for await (const line of lines) {
    if (line.startsWith('{')) {
      const start = await mf.dispatchFetch(JSON.parse(line).url, { redirect: 'manual' });
      const authReq = new Request(start.headers.get('location'));
      const response = await authorize(authReq, env, { ...owner, userId: owner.id }, base);
      const back = await mf.dispatchFetch(response.headers.get('location'), { redirect: 'manual' });
      send(Object.fromEntries(new URL(back.headers.get('location')).searchParams));
    } else if (line === 'ready') {
      ready = true;
      const result = await call(owner);
      assert.match(result.result.content[0].text, /desktop/);
      const save = await handleMessage(env, base, owner, { jsonrpc: '2.0', id: 6, method: 'tools/call',
        params: { name: 'deckhand_deck_save_screen', arguments: {
          screen: { screen: 'from-hub', keys: { 1: { do: 'run', cmd: 'echo pending' } } },
        } } });
      assert.equal(JSON.parse(save.result.content[0].text).needs_approval, true);
      send('done');
    }
  }
  assert.equal((await exit)[0], 0);
  assert.ok(ready);
});
