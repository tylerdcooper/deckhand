// SPDX-License-Identifier: AGPL-3.0-or-later
// The desktop holds the PKCE verifier. Only this Worker holds the client
// secret and refresh token. The browser only carries the one-use code.
export const HUB = 'https://uffdahub.com';
const bytes = new TextEncoder();
const decode = s => Uint8Array.from(atob(s.replace(/-/g, '+').replace(/_/g, '/')), c => c.charCodeAt(0));
const part = s => JSON.parse(new TextDecoder().decode(decode(s)));
export const digest = async text => btoa(String.fromCharCode(...new Uint8Array(
  await crypto.subtle.digest('SHA-256', bytes.encode(text)))));
const algorithm = { name: 'ECDSA', namedCurve: 'P-256' };
const callback = env => env.PUBLIC_URL + '/auth/uffda/callback';
const random = /^[a-zA-Z0-9_-]{43}$/;
const statePattern = /^([a-zA-Z0-9_-]{43})\.([1-9][0-9]{0,4})$/;
const redirect = location => new Response(null, { status: 302, headers: {
  Location: location, 'Cache-Control': 'no-store', 'Referrer-Policy': 'no-referrer',
} });
export const failure = (status = 401) => new Response('Deckhand could not complete this request.', { status });

export function browser(path, params, env) {
  const state = params.get('state');
  const match = statePattern.exec(state);
  if (!match || +match[2] > 65535 || +match[2] < 1024) return failure(400);
  if (path === '/auth/uffda') {
    const nonce = params.get('nonce'), challenge = params.get('challenge');
    if (!random.test(nonce) || !random.test(challenge)) return failure(400);
    return redirect(HUB + '/oidc/authorize?' + new URLSearchParams({
      client_id: env.UFFDA_CLIENT_ID, redirect_uri: callback(env), response_type: 'code',
      scope: 'openid email offline_access', state, nonce,
      code_challenge: challenge, code_challenge_method: 'S256',
    }));
  }
  if (params.get('iss') !== HUB) return failure(400);
  const back = new URL('http://127.0.0.1:' + match[2] + '/uffda/callback');
  back.searchParams.set('state', state);
  if (params.has('code')) back.searchParams.set('code', params.get('code'));
  return redirect(back.href);
}

let keys, until = 0;
export async function verify(env, token, type) {
  try {
    const parts = token.split('.');
    if (parts.length !== 3) return null;
    const [h, p, s] = parts;
    const { alg, typ, kid } = part(h);
    if (alg !== 'ES256' || typ !== type || !kid) return null;
    if (until <= Date.now() || !keys?.some(k => k.kid === kid)) {
      const res = await env.HUB.fetch(HUB + '/.well-known/jwks.json');
      if (!res.ok) return null;
      keys = (await res.json()).keys;
      until = Date.now() + 600000;
    }
    const jwk = keys.find(k => k.kid === kid);
    if (!jwk) return null;
    const key = await crypto.subtle.importKey('jwk', jwk, algorithm, false, ['verify']);
    if (!await crypto.subtle.verify({ name: 'ECDSA', hash: 'SHA-256' }, key, decode(s), bytes.encode(h + '.' + p))) return null;
    const claims = part(p), now = Math.floor(Date.now() / 1000);
    const { iss, aud, sub, iat, exp, jti } = claims;
    if (iss !== HUB || aud !== env.UFFDA_CLIENT_ID || !/^[0-9a-f]{32}$/.test(sub) ||
        !Number.isSafeInteger(iat) || !Number.isSafeInteger(exp) || iat > now + 5 || exp <= now || exp <= iat) return null;
    if (type !== 'JWT' && (typeof jti !== 'string' || !jti || 'nonce' in claims)) return null;
    if (type === 'hub-pass+jwt' && (claims.app !== 'deckhand' || claims.scope !== 'mcp' || exp - iat > 60)) return null;
    if (type === 'logout+jwt' && (!claims.events?.['http://schemas.openid.net/event/backchannel-logout'] || exp - iat > 120)) return null;
    return claims;
  } catch { return null; }
}

export async function tokens(env, { code, verifier, nonce, refresh }) {
  if (!refresh && (!random.test(code) || !random.test(verifier) || !random.test(nonce))) return null;
  const body = refresh ? { grant_type: 'refresh_token', refresh_token: refresh } :
    { grant_type: 'authorization_code', redirect_uri: callback(env), code, code_verifier: verifier };
  const client = encodeURIComponent(env.UFFDA_CLIENT_ID) + ':' + encodeURIComponent(env.UFFDA_CLIENT_SECRET);
  const res = await env.HUB.fetch(HUB + '/oidc/token', {
    method: 'POST', body: new URLSearchParams(body),
    headers: { Authorization: 'Basic ' + btoa(client), 'Content-Type': 'application/x-www-form-urlencoded' },
  });
  const result = await res.json();
  if (!res.ok) {
    if (result.error === 'invalid_grant') return null;
    throw new Error('Hub unavailable');
  }
  const id = await verify(env, result.id_token, 'JWT');
  if (!id || (!refresh && id.nonce !== nonce) || id.email_verified !== true || !id.email || !result.refresh_token) return null;
  return { sub: id.sub, email: id.email, refresh: result.refresh_token };
}
