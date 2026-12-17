'use strict';

const { test, before, after } = require('node:test');
const assert = require('node:assert/strict');
const http = require('node:http');
const crypto = require('node:crypto');
const { createApp } = require('../app/app');
const { loadConfig } = require('../app/core/config');

const TENANT = '11111111-1111-4111-8111-111111111111';
const b64 = (o) => Buffer.from(JSON.stringify(o)).toString('base64url');
const jwt = () => `${b64({ alg: 'HS256' })}.${b64({ permissions: ['inventory:read', 'dashboard:read'], n: crypto.randomUUID() })}.sig`;

// Identity double with one-time refresh tokens, like the real service (rotation).
function rotatingIdentity({ expiresIn }) {
  const live = new Set();
  const calls = { refresh: 0, rejected: 0 };
  const pair = () => {
    const refresh = crypto.randomUUID();
    live.add(refresh);
    return {
      access_token: jwt(), refresh_token: refresh, token_type: 'bearer', expires_in: expiresIn,
      user: { user_id: crypto.randomUUID(), tenant_id: TENANT, email: 'a@b.co', role: 'Tenant_Admin' },
    };
  };
  return {
    calls,
    login: async () => pair(),
    refresh: async (token) => {
      calls.refresh += 1;
      await new Promise((r) => setTimeout(r, 25)); // network latency widens the race window
      if (!live.delete(token)) {
        calls.rejected += 1;
        const err = new Error('invalid refresh token');
        err.status = 401;
        throw err;
      }
      return pair();
    },
  };
}

let upstream; let server; let base; let identity;

before(async () => {
  upstream = await new Promise((resolve) => {
    const s = http.createServer((req, res) => {
      res.writeHead(200, { 'content-type': 'application/json' });
      res.end('{"ok":true}');
    }).listen(0, '127.0.0.1', () => resolve(s));
  });
  const url = `http://127.0.0.1:${upstream.address().port}`;
  const env = { SESSION_SECRET: 'x'.repeat(40), COOKIE_SECURE: 'false' };
  for (const key of ['IDENTITY', 'INVENTORY', 'VAULT', 'PROCUREMENT', 'OPERATIONS', 'COMMUNICATION', 'SYSTEM']) {
    env[`${key}_SERVICE_URL`] = url;
  }
  // expires_in 1s is inside the refresh window, so every request wants a refresh.
  identity = rotatingIdentity({ expiresIn: 1 });
  server = await new Promise((resolve) => {
    const s = createApp(loadConfig(env), { identityClient: identity }).listen(0, '127.0.0.1', () => resolve(s));
  });
  base = `http://127.0.0.1:${server.address().port}`;
});

after(() => { upstream.close(); server.close(); });

async function login() {
  let cookie = '';
  const keep = (res) => { const c = res.headers.get('set-cookie'); if (c) cookie = c.split(';')[0]; return res; };
  const html = await (await keep(await fetch(`${base}/login`))).text();
  const csrf = /name="_csrf" value="([0-9a-f]+)"/.exec(html)[1];
  const form = new URLSearchParams({ _csrf: csrf, tenant: 'acme-corp', email: 'a@b.co', password: 'pw', provider: 'local' });
  keep(await fetch(`${base}/login`, {
    method: 'POST', body: form, redirect: 'manual',
    headers: { 'content-type': 'application/x-www-form-urlencoded', cookie },
  }));
  return cookie;
}

test('parallel dashboard calls share one refresh and keep the session alive', async () => {
  const cookie = await login();
  for (let round = 0; round < 3; round += 1) {
    const before = identity.calls.refresh;
    const statuses = await Promise.all([
      '/api/v1/operations/dashboard/summary', '/api/v1/inventory/analytics', '/api/v1/inventory/expiring?days=90',
    ].map(async (p) => (await fetch(base + p, { headers: { cookie } })).status));
    assert.deepEqual(statuses, [200, 200, 200], `round ${round}`);
    assert.equal(identity.calls.refresh - before, 1, 'one refresh per burst');
    await new Promise((r) => setTimeout(r, 40));
  }
  assert.equal(identity.calls.rejected, 0);
  // A later request (loaded after the refresh) still works with the rotated token.
  assert.equal((await fetch(`${base}/`, { headers: { cookie }, redirect: 'manual' })).status, 200);
});
