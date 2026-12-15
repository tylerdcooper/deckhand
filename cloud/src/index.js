// SPDX-License-Identifier: AGPL-3.0-or-later
import { home } from './home.js';
import { DurableObject } from 'cloudflare:workers';
import tools from '../../deckhand/tools.json';
import { browser, digest, failure, HUB, tokens, verify } from './auth.js';

const DAY = 86400000;
const LIMIT = 8 * 1024 * 1024;
const CHUNK = 512 * 1024;
const json = (value, status = 200) => Response.json(value, { status, headers: { 'Cache-Control': 'no-store' } });
const result = (id, value) => json({ jsonrpc: '2.0', id, result: value });
const toolError = text => ({ isError: true, content: [{ type: 'text', text }] });
const account = (env, sub) => env.ACCOUNTS.getByName(sub);
const bearer = req => (req.headers.get('Authorization') || '').match(/^Bearer (\S+)$/)?.[1];

export default {
  async fetch(req, env) {
    const { pathname: path, searchParams } = new URL(req.url);
    if (path === '/') return home();
    if (!env.UFFDA_CLIENT_ID || !env.UFFDA_CLIENT_SECRET) return failure(503);
    if (req.method === 'GET' && ['/auth/uffda', '/auth/uffda/callback'].includes(path))
      return browser(path, searchParams, env);
    if (req.method === 'GET' && path === '/signed-out')
      return new Response('Signed out. You can close this window and return to Deckhand.');
    if (req.method === 'POST' && path === '/auth/uffda/logout') {
      const token = new URLSearchParams(await req.text()).get('logout_token');
      const claims = await verify(env, token, 'logout+jwt');
      if (!claims) return failure();
      return account(env, claims.sub).logout(claims);
    }
    if (req.method === 'POST' && path === '/mcp') {
      const claims = await verify(env, bearer(req), 'hub-pass+jwt');
      if (!claims) return failure();
      const msg = await req.json().catch(() => null);
      if (!msg || msg.jsonrpc !== '2.0' || !msg.method || JSON.stringify(msg).length > 256000) return failure(400);
      return account(env, claims.sub).mcp(claims, msg);
    }
    if (req.method === 'POST' && path === '/session') {
      const { code, verifier, nonce } = await req.json().catch(() => null) || {};
      const user = await tokens(env, { code, verifier, nonce });
      if (!user) return failure();
      const secret = crypto.randomUUID() + crypto.randomUUID();
      const info = await account(env, user.sub).login(user, await digest(secret));
      return json({ ...info, token: user.sub + '.' + secret, email: user.email });
    }
    if (['/live', '/backup', '/status', '/sign-out'].includes(path)) {
      const match = /^([0-9a-f]{32})\.([a-f0-9-]{72})$/.exec(bearer(req));
      if (!match) return failure();
      return account(env, match[1]).fetch(req);
    }
    return failure(404);
  },
};

// One active desktop per account. A fresh sign-in replaces the session,
// never the backup. Only the outer Worker can invoke login/logout/mcp.
export class Account extends DurableObject {
  constructor(ctx, env) {
    super(ctx, env);
    this.kv = ctx.storage.kv;
    this.pending = new Map();
    ctx.storage.sql.exec('CREATE TABLE IF NOT EXISTS used (id TEXT PRIMARY KEY, expires INTEGER)');
    ctx.setWebSocketAutoResponse(new WebSocketRequestResponsePair('{"ping":1}', '{"pong":1}'));
  }

  info() {
    const { revision = '', saved = 0, count = 0 } = this.kv.get('backup') || {};
    return { revision, saved, count };
  }

  async login({ sub, refresh }, key) {
    this.disconnect();
    this.kv.put('session', { sub, key, refresh, checked: Date.now(), expires: Date.now() + 60 * DAY });
    await this.ctx.storage.setAlarm(Date.now() + 60 * DAY);
    return this.info();
  }

  alarm() {
    const session = this.kv.get('session');
    if (session && session.expires <= Date.now()) this.end();
  }

  end() {
    this.kv.delete('session');
    this.disconnect();
  }

  disconnect() {
    for (const socket of this.ctx.getWebSockets()) socket.close(4001, 'Disconnected');
    for (const call of this.pending.values()) call.finish(toolError('Deckhand disconnected.'));
  }

  consume({ jti, exp }) {
    const sql = this.ctx.storage.sql;
    const now = Math.floor(Date.now() / 1000);
    sql.exec('DELETE FROM used WHERE expires <= ?', now);
    return exp > now && sql.exec('INSERT OR IGNORE INTO used VALUES (?, ?)', jti, exp).rowsWritten > 0;
  }

  logout(claims) {
    if (this.consume(claims)) this.end();
    return json({ ok: true });
  }

  async session(key) {
    const user = this.kv.get('session');
    if (!user || user.key !== key) return false;
    if (user.expires <= Date.now()) { this.end(); return false; }
    if (user.checked + DAY > Date.now()) return true;
    // Serialize checks because refresh tokens rotate on every use.
    return this.ctx.blockConcurrencyWhile(async () => {
      const current = this.kv.get('session');
      if (current?.key !== key) return false;
      if (current.checked + DAY > Date.now()) return true;
      const updated = await tokens(this.env, { refresh: current.refresh });
      if (!updated || updated.sub !== current.sub) { this.end(); return false; }
      this.kv.put('session', { ...current, refresh: updated.refresh, checked: Date.now() });
      return true;
    });
  }

  async fetch(req) {
    const path = new URL(req.url).pathname;
    const key = await digest(bearer(req).split('.')[1]);
    if (!await this.session(key)) return failure();
    if (path === '/status' && req.method === 'GET') return json(this.info());
    if (path === '/sign-out' && req.method === 'POST') {
      this.end();
      return json({ url: HUB + '/oidc/logout?' + new URLSearchParams({
        client_id: this.env.UFFDA_CLIENT_ID, post_logout_redirect_uri: this.env.PUBLIC_URL + '/signed-out',
      }) });
    }
    if (path === '/live' && req.headers.get('Upgrade')?.toLowerCase() === 'websocket') {
      this.disconnect();
      const [client, server] = Object.values(new WebSocketPair());
      this.ctx.acceptWebSocket(server);
      server.serializeAttachment(key);
      return new Response(null, { status: 101, webSocket: client });
    }
    if (path !== '/backup') return failure(405);
    const previous = this.kv.get('backup');
    if (req.method === 'GET') {
      if (!previous) return failure(404);
      const data = new Uint8Array(previous.size);
      for (let i = 0; i < data.length; i += CHUNK) data.set(this.kv.get('part' + i), i);
      return new Response(data, { headers: { 'Content-Type': 'application/json', 'Cache-Control': 'no-store' } });
    }
    if (!['PUT', 'DELETE'].includes(req.method)) return failure(405);
    let data, count;
    if (req.method === 'PUT') {
      if (!req.headers.has('Content-Length')) return failure(411);
      if (+req.headers.get('Content-Length') > LIMIT) return failure(413);
      data = new Uint8Array(await req.arrayBuffer());
      if (data.length > LIMIT) return failure(413);
      let snapshot;
      try { snapshot = JSON.parse(new TextDecoder().decode(data)); } catch { return failure(400); }
      if (snapshot?.version !== 1 || !Array.isArray(snapshot.screens)) return failure(400);
      count = snapshot.screens.length;
    }
    // Recheck after reading the body. Compare and replace without yielding.
    if (this.kv.get('session')?.key !== key) return failure();
    const current = this.kv.get('backup');
    if (req.headers.get('X-Deckhand-Revision') !== (current?.revision || 'new')) return json(this.info(), 409);
    this.ctx.storage.transactionSync(() => {
      for (let i = 0; i < (current?.size || 0); i += CHUNK) this.kv.delete('part' + i);
      this.kv.delete('backup');
      if (!data) return;
      for (let i = 0; i < data.length; i += CHUNK) this.kv.put('part' + i, data.slice(i, i + CHUNK));
      this.kv.put('backup', { size: data.length, count, revision: crypto.randomUUID(), saved: Date.now() });
    });
    return json(this.info());
  }

  async mcp(claims, { id, method, params }) {
    if (!this.consume(claims)) return failure();
    if (id == null) return new Response(null, { status: 202 });
    if (method === 'tools/list') return result(id, { tools });
    if (method === 'ping') return result(id, {});
    if (method === 'initialize') return result(id, {
      protocolVersion: '2025-06-18', capabilities: { tools: {} }, serverInfo: { name: 'deckhand', version: '1.0' },
    });
    if (method !== 'tools/call' || !tools.some(t => t.name === params?.name))
      return json({ jsonrpc: '2.0', id, error: { code: -32602, message: 'Unknown Deckhand request' } });
    const socket = this.ctx.getWebSockets().find(ws => ws.readyState === 1);
    if (!socket || !await this.session(socket.deserializeAttachment()))
      return result(id, toolError('Open Deckhand and sign in or resume access under Connections.'));
    if (this.pending.size >= 8) return result(id, toolError('Deckhand is busy. Try again shortly.'));
    const call = crypto.randomUUID();
    // The hub gives each app 25 seconds. Never queue calls for a later login.
    const reply = await new Promise(resolve => {
      const finish = value => { clearTimeout(timer); this.pending.delete(call); resolve(value); };
      const timer = setTimeout(() => finish(toolError('Deckhand did not answer in time.')), 20000);
      this.pending.set(call, { socket, finish });
      try { socket.send(JSON.stringify({ call, name: params.name, args: params.arguments || {} })); }
      catch { finish(toolError('Deckhand disconnected.')); }
    });
    return result(id, reply);
  }

  webSocketMessage(socket, raw) {
    let msg;
    try { msg = JSON.parse(raw); } catch { return; }
    const pending = this.pending.get(msg?.call);
    if (pending?.socket !== socket || typeof msg.text !== 'string') return;
    const value = { content: [{ type: 'text', text: msg.text }], isError: !!msg.error };
    pending.finish(JSON.stringify(value).length > 250000 ? toolError('Result too large. Narrow the request.') : value);
  }

  webSocketClose(socket) {
    for (const call of this.pending.values()) if (call.socket === socket) call.finish(toolError('Deckhand disconnected.'));
  }
  webSocketError(socket) { this.webSocketClose(socket); }
}
