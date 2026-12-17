'use strict';

const { test, before, after } = require('node:test');
const assert = require('node:assert/strict');
const http = require('node:http');
const { createApp } = require('../app/app');
const { loadConfig } = require('../app/core/config');

const TENANT = '11111111-1111-4111-8111-111111111111';
const USER = '22222222-2222-4222-8222-222222222222';
const b64 = (o) => Buffer.from(JSON.stringify(o)).toString('base64url');
const fakeJwt = (perms) => `${b64({ alg: 'HS256' })}.${b64({ permissions: perms })}.sig`;

let upstream; let upstreamUrl; let server; let base; const seen = [];

function listen(handler) {
  return new Promise((resolve) => {
    const s = http.createServer(handler).listen(0, '127.0.0.1', () => resolve(s));
  });
}

before(async () => {
  upstream = await listen((req, res) => {
    let body = '';
    req.on('data', (c) => { body += c; });
    req.on('end', () => {
      seen.push({ method: req.method, url: req.url, headers: req.headers, body });
      if (req.url === '/api/v1/identity/auth/login') {
        const { password, email, tenant } = JSON.parse(body);
        if (password !== 'correct-horse' || tenant !== 'acme-corp') {
          res.writeHead(401, { 'content-type': 'application/json' });
          return res.end(JSON.stringify({ error_code: 'INVALID_CREDENTIALS' }));
        }
        const admin = email.startsWith('admin@');
        const perms = admin
          ? ['vm:read', 'vm:write', 'settings:read', 'settings:write', 'users:read', 'users:write', 'tenant:admin']
          : ['vm:read', 'vm:write', 'settings:read'];
        res.writeHead(200, { 'content-type': 'application/json' });
        return res.end(JSON.stringify({
          access_token: fakeJwt(perms), refresh_token: 'r'.repeat(40), token_type: 'bearer', expires_in: 900,
          user: { user_id: USER, tenant_id: TENANT, tenant: 'acme-corp', tenant_name: 'Acme Corp', email,
                  role: admin ? 'Tenant Administrator' : 'Tenant User',
                  tenant_role: admin ? 'tenant_admin' : 'tenant_user' },
        }));
      }
      res.writeHead(200, { 'content-type': 'application/json', 'set-cookie': 'leak=1' });
      return res.end(JSON.stringify({ items: [], total: 0, page: 1, limit: 25, pages: 0 }));
    });
  });
  upstreamUrl = `http://127.0.0.1:${upstream.address().port}`;
  const env = { SESSION_SECRET: 'x'.repeat(40), COOKIE_SECURE: 'false' };
  for (const key of ['IDENTITY', 'INVENTORY', 'VAULT', 'PROCUREMENT', 'OPERATIONS', 'COMMUNICATION', 'SYSTEM']) {
    env[`${key}_SERVICE_URL`] = upstreamUrl;
  }
  server = await listen(createApp(loadConfig(env)));
  base = `http://127.0.0.1:${server.address().port}`;
});

after(() => { upstream.close(); server.close(); });

class Agent {
  constructor() { this.cookie = ''; }
  async req(path, opts = {}) {
    const headers = Object.assign({}, opts.headers, this.cookie ? { cookie: this.cookie } : {});
    const res = await fetch(base + path, { ...opts, headers, redirect: 'manual' });
    const setCookie = res.headers.get('set-cookie');
    if (setCookie) this.cookie = setCookie.split(';')[0];
    return res;
  }
  async csrf() {
    const html = await (await this.req('/login')).text();
    return /name="_csrf" value="([0-9a-f]+)"/.exec(html)[1];
  }
  async login(password = 'correct-horse', email = 'a@b.co', tenant = 'acme-corp') {
    const token = await this.csrf();
    const form = new URLSearchParams({ _csrf: token, tenant, email, password, provider: 'local' });
    return this.req('/login', { method: 'POST', body: form, headers: { 'content-type': 'application/x-www-form-urlencoded' } });
  }
}

test('config refuses to start without required values', () => {
  assert.throws(() => loadConfig({}), /Missing required configuration/);
});

test('unauthenticated pages redirect to login and API returns 401', async () => {
  const agent = new Agent();
  assert.equal((await agent.req('/')).headers.get('location'), '/login');
  assert.equal((await agent.req('/api/v1/inventory/vms')).status, 401);
});

test('login without CSRF token is rejected', async () => {
  const res = await new Agent().req('/login', {
    method: 'POST', body: 'tenant_id=x', headers: { 'content-type': 'application/x-www-form-urlencoded' },
  });
  assert.equal(res.status, 403);
});

test('bad credentials re-render the form with 401', async () => {
  const res = await new Agent().login('wrong');
  assert.equal(res.status, 401);
  assert.match(await res.text(), /Invalid credentials/);
});

test('proxy injects bearer token and tenant header, strips client-supplied tenant', async () => {
  const agent = new Agent();
  const login = await agent.login();
  assert.equal(login.status, 302);
  seen.length = 0;
  const res = await agent.req('/api/v1/inventory/vms?page=2', {
    headers: { 'x-tenant-id': '99999999-9999-4999-8999-999999999999', 'x-internal-token': 'forged' },
  });
  assert.equal(res.status, 200);
  assert.doesNotMatch(res.headers.get('set-cookie') || '', /leak=1/);
  const call = seen.at(-1);
  assert.equal(call.url, '/api/v1/inventory/vms?page=2');
  assert.equal(call.headers['x-tenant-id'], TENANT);
  assert.equal(call.headers.authorization.startsWith('Bearer '), true);
  assert.equal(call.headers['x-internal-token'], undefined);
  assert.equal(call.headers.cookie, undefined);
});

test('proxy requires CSRF token on writes and blocks traversal and auth routes', async () => {
  const agent = new Agent();
  await agent.login();
  const noCsrf = await agent.req('/api/v1/inventory/vms', { method: 'POST', body: '{}', headers: { 'content-type': 'application/json' } });
  assert.equal(noCsrf.status, 403);
  const rawStatus = await new Promise((resolve) => {
    http.get({ host: '127.0.0.1', port: server.address().port, path: '/api/v1/inventory/%2e%2e/%2e%2e/%2e%2e/internal/v1/expiring',
      headers: { cookie: agent.cookie } },
      (r) => { r.resume(); resolve(r.statusCode); });
  });
  assert.equal(rawStatus, 400);
  assert.equal((await agent.req('/api/v1/identity/tenants')).status, 404);
  assert.equal((await agent.req('/api/v1/unknown/x')).status, 404);

  const page = await (await agent.req('/modules/vms')).text();
  const token = /name="csrf-token" content="([0-9a-f]+)"/.exec(page)[1];
  const ok = await agent.req('/api/v1/inventory/vms', {
    method: 'POST', body: JSON.stringify({ hostname: 'web-01' }),
    headers: { 'content-type': 'application/json', 'x-csrf-token': token },
  });
  assert.equal(ok.status, 200);
  assert.deepEqual(JSON.parse(seen.at(-1).body), { hostname: 'web-01' });
});

test('module pages honour permissions from the token', async () => {
  const agent = new Agent();
  await agent.login();
  const vms = await agent.req('/modules/vms');
  assert.equal(vms.status, 200);
  assert.match(await vms.text(), /create-form/);
  assert.equal((await agent.req('/modules/credentials')).status, 403);
  assert.equal((await agent.req('/modules/nope')).status, 404);
  for (const page of ['/', '/mailbox', '/search?q=lap', '/settings']) {
    assert.equal((await agent.req(page)).status, 200, page);
  }
});

test('logout destroys the session', async () => {
  const agent = new Agent();
  await agent.login();
  const page = await (await agent.req('/')).text();
  const token = /name="csrf-token" content="([0-9a-f]+)"/.exec(page)[1];
  await agent.req('/logout', { method: 'POST', body: new URLSearchParams({ _csrf: token }),
    headers: { 'content-type': 'application/x-www-form-urlencoded' } });
  assert.equal((await agent.req('/api/v1/inventory/vms')).status, 401);
});

test('dashboard is branded myStock and only wires endpoints the user may read', async () => {
  const agent = new Agent();
  await agent.login();
  const res = await agent.req('/');
  assert.equal(res.status, 200);
  const html = await res.text();
  assert.match(html, /<title>Dashboard · myStock<\/title>/);
  assert.doesNotMatch(html, /IT Inventory/);
  assert.match(html, /src="\/static\/js\/dashboard\.js\?v=[0-9a-f]{12}"/);
  // The fake token grants vm/settings only: no inventory or dashboard permission.
  assert.match(html, /data-analytics=""/);
  assert.match(html, /data-summary=""/);
  const css = await agent.req('/static/js/dashboard.js');
  assert.equal(css.status, 200);
});

test('login page shows the myStock brand', async () => {
  const html = await (await new Agent().req('/login')).text();
  assert.match(html, /<title>Sign in · myStock<\/title>/);
  assert.match(html, /class="wordmark">my<b>Stock<\/b>/);
});

test('theme follows the saved cookie and assets are compressed', async () => {
  const dark = await (await new Agent().req('/login')).text();
  assert.match(dark, /<html lang="en" data-theme="dark">/);
  assert.match(dark, /data-theme-toggle/);
  const light = await (await new Agent().req('/login', { headers: { cookie: 'mystock_theme=light' } })).text();
  assert.match(light, /<html lang="en" data-theme="light">/);
  const odd = await (await new Agent().req('/login', { headers: { cookie: 'mystock_theme=<script>' } })).text();
  assert.match(odd, /data-theme="dark"/);
  const css = await fetch(`${base}/static/css/app.css`, { headers: { 'accept-encoding': 'gzip' } });
  assert.equal(css.headers.get('content-encoding'), 'gzip');
});

test('static assets use content-hashed URLs so deploys never mix old JS with new pages', async () => {
  const html = await (await new Agent().req('/login')).text();
  const m = /<script src="(\/static\/js\/app\.js\?v=([0-9a-f]{12}))" defer>/.exec(html);
  assert.ok(m, 'app.js is versioned');
  assert.match(html, new RegExp(`/static/css/app\\.css\\?v=${m[2]}`));
  const versioned = await fetch(base + m[1]);
  assert.equal(versioned.status, 200);
  assert.match(versioned.headers.get('cache-control'), /immutable/);
  assert.match(await versioned.text(), /initThemeToggle/);
  const bare = await fetch(`${base}/static/js/app.js`);
  assert.equal(bare.headers.get('cache-control'), 'no-cache');
});

test('VM list links to a detail page with security fields, mount points and the OS picker', async () => {
  const agent = new Agent();
  await agent.login();
  const list = await (await agent.req('/modules/vms')).text();
  assert.match(list, /data-detail-base="\/modules\/vms\/"/);
  assert.match(list, /data-os-picker data-os-api="\/api\/v1\/inventory\/vm-os-options"/);

  const id = '3f2b1c4d-5e6f-4a1b-8c9d-0e1f2a3b4c5d';
  const detail = await agent.req(`/modules/vms/${id}`);
  assert.equal(detail.status, 200);
  const html = await detail.text();
  assert.match(html, new RegExp(`data-api="/api/v1/inventory/vms/${id}"`));
  for (const name of ['edr_product', 'edr_status', 'av_product', 'av_status', 'siem_integrated', 'siem_platform']) {
    assert.match(html, new RegExp(`name="${name}"`), name);
  }
  assert.match(html, /id="mounts"/);
  assert.match(html, /id="add-mount"/); // vm:write granted
  assert.match(html, /<option value="not_installed">not installed<\/option>/);

  assert.equal((await agent.req('/modules/vms/not-a-uuid')).status, 404);
  assert.equal((await agent.req('/modules/vms/../x')).status, 404);
});

test('settings page shows the VM operating system list editor read-only without settings:write', async () => {
  const agent = new Agent();
  await agent.login();
  const html = await (await agent.req('/settings')).text();
  assert.match(html, /id="vm-os-settings" data-endpoint="\/api\/v1\/inventory\/vm-os-options"/);
  assert.match(html, /<textarea name="items" rows="12" readonly>/);
  assert.doesNotMatch(html, /id="vm-os-reset"/);
});

test('sign-in takes the plain-text Tenant ID and sends it to the identity service', async () => {
  const agent = new Agent();
  const html = await (await agent.req('/login')).text();
  assert.match(html, /name="tenant" required/);
  assert.match(html, /placeholder="e\.g\. acme-corp"/);
  seen.length = 0;
  const res = await agent.login('correct-horse', 'a@b.co', 'acme-corp');
  assert.equal(res.status, 302);
  const call = seen.find((c) => c.url === '/api/v1/identity/auth/login');
  assert.equal(JSON.parse(call.body).tenant, 'acme-corp');
  // invalid Tenant IDs never reach the identity service
  for (const bad of ['', 'acme corp', '-acme', 'a'.repeat(64), '<script>']) {
    const r = await new Agent().login('correct-horse', 'a@b.co', bad);
    assert.equal(r.status, 400, bad);
  }
  const home = await (await agent.req('/')).text();
  assert.match(home, /class="tenant-chip">Acme Corp</);
});

test('settings shows AD/LDAP/SSO and SMTP only to Tenant Administrators', async () => {
  const user = new Agent();
  await user.login();
  const userHtml = await (await user.req('/settings')).text();
  assert.match(userHtml, /<code id="tenant-slug">acme-corp<\/code>/);
  assert.match(userHtml, /id="my-smtp" data-endpoint="\/api\/v1\/system\/me\/smtp"/);
  for (const hidden of ['data-category="auth_ad"', 'data-category="auth_ldap"', 'data-category="auth_sso"',
    'data-category="smtp"', 'id="audit-log"']) {
    assert.doesNotMatch(userHtml, new RegExp(hidden), hidden);
  }
  assert.match(userHtml, /name="name"[^>]*readonly/);
  assert.equal((await user.req('/users')).status, 403);

  const admin = new Agent();
  await admin.login('correct-horse', 'admin@acme.com');
  const html = await (await admin.req('/settings')).text();
  for (const shown of ['data-category="auth_ad"', 'data-category="auth_ldap"', 'data-category="auth_sso"',
    'data-category="smtp"', 'name="allow_user_override"', 'name="bind_password" data-kind="secret"',
    'id="audit-log" data-endpoints="/api/v1/identity/audit,/api/v1/system/audit"']) {
    assert.ok(html.includes(shown), shown);
  }
  assert.match(html, /src="\/static\/js\/tenant-admin\.js\?v=[0-9a-f]{12}"/);
  assert.equal((await admin.req('/static/js/tenant-admin.js')).status, 200);
});

test('users page lets only Tenant Administrators grant administrator access', async () => {
  const admin = new Agent();
  await admin.login('correct-horse', 'admin@acme.com');
  const res = await admin.req('/users');
  assert.equal(res.status, 200);
  const html = await res.text();
  assert.match(html, /data-is-admin="true"/);
  assert.match(html, /<option value="tenant_admin">Tenant Administrator<\/option>/);
  assert.equal((await admin.req('/modules/users')).headers.get('location'), '/users');

  // the settings write proxied for the admin keeps the tenant UUID upstream
  const page = await (await admin.req('/settings')).text();
  const token = /name="csrf-token" content="([0-9a-f]+)"/.exec(page)[1];
  seen.length = 0;
  await admin.req('/api/v1/system/settings/smtp', {
    method: 'PUT', body: JSON.stringify({ values: { host: 'smtp.acme.com' } }),
    headers: { 'content-type': 'application/json', 'x-csrf-token': token },
  });
  assert.equal(seen.at(-1).url, '/api/v1/system/settings/smtp');
  assert.equal(seen.at(-1).headers['x-tenant-id'], TENANT);
});
