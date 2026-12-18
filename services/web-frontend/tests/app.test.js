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
      const json = (status, data, headers = {}) => {
        res.writeHead(status, { 'content-type': 'application/json', ...headers });
        return res.end(JSON.stringify(data));
      };
      if (req.url.startsWith('/api/v1/identity/auth/domain-tenant')) {
        const domain = new URL(req.url, 'http://x').searchParams.get('domain');
        return domain === 'inventory.acme.example' ? json(200, { tenant: 'acme-corp' }) : json(404, { detail: 'No' });
      }
      if (req.url.startsWith('/api/v1/identity/auth/methods')) {
        const tenant = new URL(req.url, 'http://x').searchParams.get('tenant');
        if (tenant === 'sso-corp') return json(200, { method: 'sso', label: 'Okta', sso_provider: 'okta' });
        if (tenant === 'ad-corp') return json(200, { method: 'ad', label: 'Microsoft Active Directory', sso_provider: null });
        if (tenant === 'broken') return json(500, {});
        return json(200, { method: 'local', label: 'Portal password', sso_provider: null });
      }
      if (req.url.startsWith('/api/v1/identity/auth/sso/okta/authorize')) {
        res.writeHead(307, { location: 'https://idp.example.test/authorize?state=st4te&client_id=c' });
        return res.end();
      }
      if (req.url === '/api/v1/identity/auth/sso/okta/callback') {
        const { code, state } = JSON.parse(body);
        if (code !== 'good' || state !== 'st4te') return json(401, { detail: 'No platform account' });
        return json(200, {
          access_token: fakeJwt(['vm:read']), refresh_token: 'r'.repeat(40), token_type: 'bearer', expires_in: 900,
          user: { user_id: USER, tenant_id: TENANT, tenant: 'sso-corp', tenant_name: 'SSO Corp', email: 'sso@x.co',
                  role: 'Tenant User', tenant_role: 'tenant_user', auth_provider: 'sso' },
        });
      }
      if (req.url === '/api/v1/identity/auth/login') {
        const { password, email, tenant } = JSON.parse(body);
        if (email === 'blocked@acme.com') {
          return json(401, { detail: 'Your organisation signs in with LDAP. Choose it on the sign-in page.' });
        }
        if (email === 'secret@acme.com') return json(401, { detail: 'Internal reason that must not leak' });
        if (password !== 'correct-horse' || tenant !== 'acme-corp') {
          return json(401, { error_code: 'INVALID_CREDENTIALS' });
        }
        const admin = email.startsWith('admin@');
        const VAULT_PERMS = {
          'vault@acme.com': ['vault:read', 'vault:write', 'vault:reveal', 'vault:delete'],
          'vault-ro@acme.com': ['vault:read'],
          'buyer@acme.com': ['procurement:read', 'procurement:write'],
          'proc-ro@acme.com': ['procurement:read'],
          'mail@acme.com': ['email:read', 'email:write'],
          'mail-ro@acme.com': ['email:read'],
          'tasks@acme.com': ['tasks:read', 'tasks:write', 'meetings:read', 'meetings:write'],
          'helpdesk@acme.com': ['users:read', 'users:write'],
        };
        const perms = VAULT_PERMS[email] || (admin
          ? ['vm:read', 'vm:write', 'settings:read', 'settings:write', 'users:read', 'users:write', 'tenant:admin']
          : ['vm:read', 'vm:write', 'settings:read']);
        res.writeHead(200, { 'content-type': 'application/json' });
        return res.end(JSON.stringify({
          access_token: fakeJwt(perms), refresh_token: 'r'.repeat(40), token_type: 'bearer', expires_in: 900,
          user: { user_id: USER, tenant_id: TENANT, tenant: 'acme-corp', tenant_name: 'Acme Corp', email,
                  role: admin ? 'Tenant Administrator' : 'Tenant User', full_name: admin ? 'Sarah Jenkins' : null,
                  auth_provider: admin ? 'local' : 'ldap',
                  tenant_role: admin ? 'tenant_admin' : (email === 'vault@acme.com' ? 'contributor' : 'tenant_user') },
        }));
      }
      res.writeHead(200, { 'content-type': 'application/json', 'set-cookie': 'leak=1' });
      return res.end(JSON.stringify({ items: [], total: 0, page: 1, limit: 25, pages: 0 }));
    });
  });
  upstreamUrl = `http://127.0.0.1:${upstream.address().port}`;
  const env = { SESSION_SECRET: 'x'.repeat(40), COOKIE_SECURE: 'false', PIPAOPS_CONTACT_URL: 'https://pipaops.example.test/contact' };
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
  async login(password = 'correct-horse', email = 'a@b.co', tenant = 'acme-corp', provider = 'local') {
    const token = await this.csrf();
    const form = new URLSearchParams({ _csrf: token, tenant, email, password, provider });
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

test('Vault Service page shows the add form, update and delete only with permission', async () => {
  const full = new Agent();
  await full.login('correct-horse', 'vault@acme.com');
  const res = await full.req('/modules/credentials');
  assert.equal(res.status, 200);
  const html = await res.text();
  assert.match(html, /<h1>Vault Service<\/h1>/);
  // shared layout: the add form sits in a collapsible panel, collapsed by default
  assert.match(html, /class="split collapsed" data-split/);
  assert.match(html, /data-split-toggle aria-expanded="false" aria-controls="vault-add-body"/);
  assert.doesNotMatch(html, /Credential Vault/);
  for (const id of ['vault-create', 'vd-edit-form', 'vd-delete', 'vd-eye', 'vd-copy-pw']) assert.match(html, new RegExp(`id="${id}"`), id);
  assert.match(html, /data-pw-toggle/);
  assert.match(html, /js\/vault\.js/);
  // Credential type (Global / Private) and Share with for people who may add credentials
  assert.match(html, /<select name="credential_type" data-cred-type>\s*<option value="private" selected>Private<\/option>\s*<option value="global">Global<\/option>/);
  assert.match(html, /data-share-field/);
  assert.match(html, /data-recipients-api="\/api\/v1\/vault\/share-recipients"/);
  assert.match(html, /data-type-filter="private"/);
  assert.doesNotMatch(html, /usernames and passwords stay hidden/);
  assert.match(html, /<dd data-me="role_label">Contributor<\/dd>/);

  const readOnly = new Agent();
  await readOnly.login('correct-horse', 'vault-ro@acme.com');
  const ro = await (await readOnly.req('/modules/credentials')).text();
  assert.match(ro, /class="split list-only" data-split/);
  for (const id of ['vault-create', 'vd-edit-form', 'vd-delete', 'vd-eye']) assert.doesNotMatch(ro, new RegExp(`id="${id}"`), id);
  assert.match(ro, /No permission to reveal/);
  // Tenant Users: told why values are hidden, and no share picker endpoint in the page
  assert.match(ro, /usernames and passwords stay hidden/);
  assert.match(ro, /data-recipients-api=""/);
});

test('Procurement page: collapsed add panel for writers, list-only for readers', async () => {
  const buyer = new Agent();
  await buyer.login('correct-horse', 'buyer@acme.com');
  const res = await buyer.req('/modules/procurement');
  assert.equal(res.status, 200);
  const html = await res.text();
  assert.match(html, /class="split collapsed" data-split/);
  assert.match(html, /aria-controls="proc-add-body"/);
  for (const id of ['proc-track', 'pr-create', 'po-create', 'proc-detail', 'export-menu', 'pd-add-item']) {
    assert.match(html, new RegExp(`id="${id}"`), id);
  }
  assert.match(html, /data-can-assign="false"/);
  assert.match(html, /js\/procurement\.js/);

  const reader = new Agent();
  await reader.login('correct-horse', 'proc-ro@acme.com');
  const ro = await (await reader.req('/modules/procurement')).text();
  assert.match(ro, /class="split list-only" data-split/);
  for (const id of ['pr-create', 'po-create', 'pd-edit-pr', 'pd-add-item']) assert.doesNotMatch(ro, new RegExp(`id="${id}"`), id);

  const none = new Agent();
  await none.login('correct-horse', 'vault-ro@acme.com');
  assert.equal((await none.req('/modules/procurement')).status, 403);
});

test('module pages honour permissions from the token', async () => {
  const agent = new Agent();
  await agent.login();
  const vms = await agent.req('/modules/vms');
  assert.equal(vms.status, 200);
  assert.match(await vms.text(), /create-form/);
  assert.equal((await agent.req('/modules/credentials')).status, 403);
  assert.equal((await agent.req('/modules/nope')).status, 404);
  assert.equal((await agent.req('/mailbox')).status, 403);
  for (const page of ['/', '/search?q=lap', '/settings', '/settings/smtp', '/settings/configuration-data',
    '/settings/advanced']) {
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
  assert.match(dark, /<html lang="en" data-theme="dark" data-asset-version="[0-9a-f]{12}">/);
  assert.match(dark, /data-theme-toggle/);
  const light = await (await new Agent().req('/login', { headers: { cookie: 'mystock_theme=light' } })).text();
  assert.match(light, /<html lang="en" data-theme="light" data-asset-version="[0-9a-f]{12}">/);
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

test('configuration data lists VM operating systems read-only without settings:write', async () => {
  const agent = new Agent();
  await agent.login();
  const html = await (await agent.req('/settings/configuration-data')).text();
  assert.match(html, /id="vm-os-settings" class="split list-only" data-split role="tabpanel"\s+data-endpoint="\/api\/v1\/inventory\/vm-os-options" data-can-write="false"/);
  assert.match(html, /VM operating systems/);
  assert.match(html, /js\/config-data\.js/);
  for (const id of ['vm-os-add', 'vm-os-reset']) assert.doesNotMatch(html, new RegExp(`id="${id}"`), id);

  const admin = new Agent();
  await admin.login('correct-horse', 'admin@acme.com');
  const rw = await (await admin.req('/settings/configuration-data')).text();
  assert.match(rw, /class="split collapsed" data-split/);
  for (const id of ['vm-os-add', 'vm-os-reset', 'os-add-body']) assert.match(rw, new RegExp(`id="${id}"`), id);
  assert.match(rw, /Add new operating system/);
});

test('every list module uses the shared split layout with a collapsed add panel', async () => {
  const agent = new Agent();
  await agent.login();
  const html = await (await agent.req('/modules/vms')).text();
  assert.match(html, /<div id="module" class="split collapsed" data-split/);
  assert.match(html, /aria-controls="create-body" title="Add new VM"/);
  assert.match(html, /id="create-body" class="split-body" hidden/);
  assert.match(html, /<select id="flt-status" class="mini" data-filter="status">/);
  assert.match(html, /id="list-q"/);
  // VMs open their own detail page, so there is no details dialog
  assert.doesNotMatch(html, /id="record-dialog"/);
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
  assert.match(home, /class="tenant-chip" title="Tenant ID: acme-corp">Acme Corp</);
});

test('settings pages: sign-in, SMTP, audit each on their own page, admin-only where needed', async () => {
  const user = new Agent();
  await user.login();
  const userHtml = await (await user.req('/settings')).text();
  assert.match(userHtml, /<code id="tenant-slug">acme-corp<\/code>/);
  assert.match(userHtml, /name="name"[^>]*readonly/);
  // the sidebar lists only the settings pages this user may open
  assert.match(userHtml, /<a href="\/settings\/smtp"/);
  for (const hidden of ['href="/settings/sign-in"', 'href="/settings/audit"']) assert.ok(!userHtml.includes(hidden), hidden);
  assert.equal((await user.req('/settings/sign-in')).status, 403);
  assert.equal((await user.req('/settings/audit')).status, 403);
  const userSmtp = await (await user.req('/settings/smtp')).text();
  assert.match(userSmtp, /id="my-smtp" data-endpoint="\/api\/v1\/system\/me\/smtp"/);
  for (const hidden of ['data-category="smtp"', 'id="org-smtp"']) assert.ok(!userSmtp.includes(hidden), hidden);
  assert.equal((await user.req('/users')).status, 403);

  const admin = new Agent();
  await admin.login('correct-horse', 'admin@acme.com');
  const home = await (await admin.req('/settings')).text();
  for (const link of ['/settings/sign-in', '/settings/smtp', '/settings/configuration-data', '/settings/audit', '/settings/advanced']) {
    assert.ok(home.includes(`<a href="${link}"`), link);
  }
  const html = await (await admin.req('/settings/sign-in')).text();
  for (const shown of ['id="sign-in-config" data-endpoint="/api/v1/identity/sign-in"',
    '<details class="signin-panel" data-method="ad" name="sign-in-method">',
    '<details class="signin-panel" data-method="ldap" name="sign-in-method">',
    '<details class="signin-panel" data-method="sso" name="sign-in-method">',
    'name="allowed_group_cn"', 'name="admin_group_cn"', 'name="group_role_map"', 'data-test>Test connection',
    'data-enabled> Enable Microsoft Active Directory sign-in', 'name="client_secret" data-kind="secret"',
    'name="bind_password" data-kind="secret"']) {
    assert.ok(html.includes(shown), shown);
  }
  assert.match(html, /src="\/static\/js\/tenant-admin\.js\?v=[0-9a-f]{12}"/);
  const smtp = await (await admin.req('/settings/smtp')).text();
  for (const shown of ['data-category="smtp"', 'name="allow_user_override"', '<legend>Server</legend>', 'id="my-smtp"']) {
    assert.ok(smtp.includes(shown), shown);
  }
  const audit = await (await admin.req('/settings/audit')).text();
  assert.ok(audit.includes('id="audit-log" data-endpoints="/api/v1/identity/audit,/api/v1/system/audit,/api/v1/procurement/audit,/api/v1/operations/audit,/api/v1/vault/audit-logs"'));
  for (const shown of ['id="audit-dialog"', 'data-ad="changes"', 'Source IP', '<option value="operations">Tasks</option>']) {
    assert.ok(audit.includes(shown), shown);
  }
  assert.match(audit, /<a href="\/settings\/audit" data-nav-key="[\w:-]+" class="active" aria-current="page"><svg[^]*?<span>Audit log<\/span><\/a>/);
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
  assert.match(html, /<option value="contributor">Contributor \(data entry\)<\/option>/);
  assert.match(html, /<option value="contributor">Contributors<\/option>/);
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

test('sign-in configuration panels start collapsed', async () => {
  const admin = new Agent();
  await admin.login('correct-horse', 'admin@acme.com');
  const html = await (await admin.req('/settings/sign-in')).text();
  assert.equal((html.match(/<details class="signin-panel"/g) || []).length, 3);
  assert.doesNotMatch(html, /<details class="signin-panel"[^>]*\bopen\b/);
  // no "create users on first sign-in" option in any panel
  assert.doesNotMatch(html, /name="jit_provision"|name="default_role_id"|<h4>New users<\/h4>/);
});

test('login page adapts to the tenant\'s sign-in method', async () => {
  const agent = new Agent();
  const local = await (await agent.req('/login/methods?tenant=acme-corp')).json();
  assert.equal(local.method, 'local');
  assert.equal((await (await agent.req('/login/methods?tenant=bad%20id')).json()).method, 'local');
  assert.equal((await (await agent.req('/login/methods?tenant=broken')).json()).method, 'local');

  const sso = await (await agent.req('/login?tenant=sso-corp')).text();
  assert.match(sso, /data-method="sso"/);
  assert.match(sso, /href="\/login\/sso\?tenant=sso-corp">Sign in with <span data-sso-label>Okta<\/span>/);
  assert.match(sso, /<details class="break-glass" data-password-box >/); // folded away for admins
  const ad = await (await agent.req('/login?tenant=ad-corp')).text();
  assert.match(ad, /<option value="ad" selected>Microsoft Active Directory<\/option>/);
  assert.match(ad, /Portal passwords only work for local Tenant Administrators/);
  assert.match(await (await agent.req('/login')).text(), /src="\/static\/js\/login\.js\?v=/);
});

test('sign-in errors explain the right way in without leaking details', async () => {
  const blocked = await new Agent().login('pw', 'blocked@acme.com');
  assert.equal(blocked.status, 401);
  assert.match(await blocked.text(), /Your organisation signs in with LDAP\. Choose it on the sign-in page\./);
  const secret = await new Agent().login('pw', 'secret@acme.com');
  const text = await secret.text();
  assert.doesNotMatch(text, /Internal reason/);
  assert.match(text, /Invalid credentials\./);
  seen.length = 0;
  await new Agent().login();
  assert.ok(seen.find((c) => c.url === '/api/v1/identity/auth/login').headers['x-forwarded-for']);
});

test('single sign-on round trip through the identity provider', async () => {
  const agent = new Agent();
  await agent.csrf();
  // not an SSO tenant, or no tenant
  assert.equal((await agent.req('/login/sso?tenant=acme-corp')).status, 400);
  assert.equal((await agent.req('/login/sso')).status, 400);
  // callback without a started flow
  assert.equal((await agent.req('/login/sso/callback?code=good&state=st4te')).headers.get('location'), '/login?error=sso');

  const start = await agent.req('/login/sso?tenant=sso-corp');
  assert.equal(start.status, 302);
  assert.equal(start.headers.get('location'), 'https://idp.example.test/authorize?state=st4te&client_id=c');
  // a state that doesn't match this browser's flow is refused
  const forged = await agent.req('/login/sso/callback?code=good&state=other');
  assert.equal(forged.headers.get('location'), '/login?error=sso&tenant=sso-corp');
  assert.match(await (await agent.req('/login?error=sso&tenant=sso-corp')).text(), /Single sign-on did not complete/);

  await agent.req('/login/sso?tenant=sso-corp');
  const bad = await agent.req('/login/sso/callback?code=bad&state=st4te');
  assert.equal(bad.headers.get('location'), '/login?error=sso&tenant=sso-corp');

  await agent.req('/login/sso?tenant=sso-corp');
  const done = await agent.req('/login/sso/callback?code=good&state=st4te');
  assert.equal(done.status, 302);
  assert.equal(done.headers.get('location'), '/');
  const home = await (await agent.req('/')).text();
  assert.match(home, /class="tenant-chip" title="Tenant ID: sso-corp">SSO Corp</);
});


test('organisation SMTP panel is collapsible and summarises the saved server', async () => {
  const admin = new Agent();
  await admin.login('correct-horse', 'admin@acme.com');
  const html = await (await admin.req('/settings/smtp')).text();
  assert.match(html, /<details class="card collapse-card smtp-card" id="org-smtp">/);
  assert.doesNotMatch(html, /id="org-smtp"[^>]*\bopen\b/);
  assert.match(html, /<summary aria-describedby="org-smtp-summary">[\s\S]*data-smtp-badge[\s\S]*data-smtp-summary[\s\S]*<\/summary>/);
});

test('meeting clients page is for Tenant Administrators only', async () => {
  const user = new Agent();
  await user.login();
  assert.equal((await user.req('/settings/meeting-clients')).status, 403);
  assert.ok(!(await (await user.req('/settings')).text()).includes('href="/settings/meeting-clients"'));

  const admin = new Agent();
  await admin.login('correct-horse', 'admin@acme.com');
  const res = await admin.req('/settings/meeting-clients');
  assert.equal(res.status, 200);
  const html = await res.text();
  assert.match(html, /<a href="\/settings\/meeting-clients" data-nav-key="[\w:-]+" class="active" aria-current="page"><svg[^]*?<span>Meeting clients<\/span><\/a>/);
  assert.match(html, /id="meeting-clients" data-endpoint="\/api\/v1\/system\/integrations"/);
  for (const key of ['teams', 'google_meet', 'zoom', 'slack', 'calendar']) {
    assert.ok(html.includes(`<details class="signin-panel" data-integration="${key}" name="meeting-client">`), key);
  }
  for (const shown of ['name="client_secret" data-kind="secret"', 'name="bot_token" data-kind="secret"',
    '<textarea id="google_meet-service_account_json" name="service_account_json" data-kind="secret"',
    'name="user_mapping"', 'name="allowed_group_cn"', 'data-caldav', 'Enable Microsoft Teams']) {
    assert.ok(html.includes(shown), shown);
  }
  assert.match(html, /src="\/static\/js\/meeting-clients\.js\?v=[0-9a-f]{12}"/);
});

test('users page: split layout, add panel only for Tenant Administrators', async () => {
  const admin = new Agent();
  await admin.login('correct-horse', 'admin@acme.com');
  const html = await (await admin.req('/users')).text();
  assert.match(html, /id="users" class="split collapsed" data-split/);
  assert.match(html, /Add new user/);
  assert.match(html, /id="user-create-form"/);
  assert.match(html, /data-signin-api="\/api\/v1\/identity\/sign-in"/);
  assert.match(html, /data-directory-note hidden/);
  assert.match(html, /id="user-dialog"/);

  const helpdesk = new Agent();
  await helpdesk.login('correct-horse', 'helpdesk@acme.com');
  const page = await (await helpdesk.req('/users')).text();
  assert.match(page, /id="users" class="split list-only" data-split/);
  assert.doesNotMatch(page, /id="user-create-form"/);
  assert.match(page, /data-edit>Update/);
});

test('mailbox uses the standard layout and its permissions', async () => {
  const writer = new Agent();
  await writer.login('correct-horse', 'mail@acme.com');
  const html = await (await writer.req('/mailbox')).text();
  assert.match(html, /id="mailbox" class="split collapsed" data-split/);
  assert.match(html, /Compose new email/);
  assert.match(html, /<a href="\/mailbox" data-nav-key="[\w:-]+" class="active"><svg[^]*?<span>Mailbox<\/span><\/a>/);
  assert.match(html, /id="mail-dialog"/);
  const reader = new Agent();
  await reader.login('correct-horse', 'mail-ro@acme.com');
  const ro = await (await reader.req('/mailbox')).text();
  assert.match(ro, /class="split list-only"/);
  assert.doesNotMatch(ro, /id="compose-form"|data-sync>/);
});

test('task details keep a status history and take a comment on update', async () => {
  const agent = new Agent();
  await agent.login('correct-horse', 'tasks@acme.com');
  const html = await (await agent.req('/modules/tasks')).text();
  assert.match(html, /data-history="true"/);
  assert.match(html, /id="rd-history"/);
  assert.match(html, /<textarea name="comment" data-type="textarea" rows="3"[^>]*maxlength="4000"[^>]*data-transient/);
  const create = html.slice(html.indexOf('id="create-form"'), html.indexOf('</form>', html.indexOf('id="create-form"')));
  assert.ok(!create.includes('name="comment"'), 'comment is only on the update form');
  const meetings = await (await agent.req('/modules/meetings')).text();
  assert.match(meetings, /<option value="google_meet">Google Meet<\/option>/);
  assert.match(meetings, /name="join_url" type="url"/);
  assert.match(meetings, /data-history="false"/);
});

test('task details have a Close button beside Update and ask before dropping unsaved edits', async () => {
  const agent = new Agent();
  await agent.login('correct-horse', 'tasks@acme.com');
  const html = await (await agent.req('/modules/tasks')).text();
  assert.match(html, /id="rd-edit">Update<\/button>\s*<button type="button" id="rd-close" data-rd-close>Close<\/button>/);
  assert.match(html, /<button type="submit" class="primary">Save changes<\/button>\s*<button type="button" id="rd-edit-close" data-rd-close>Close<\/button>/);
  assert.match(html, /id="rd-discard"[^>]*hidden/);
  assert.match(html, /aria-label="Close" title="Close" data-rd-close/);
  // date fields keep their native type and name in the markup; the shared picker enhances them in the browser
  assert.match(html, /name="due_date" type="datetime-local" data-type="datetime-local"/);
  assert.match(html, /js\/datetime-picker\.js/);
  assert.match(html, /css\/datetime-picker\.css/);
});

test('the audit log can be filtered by a date range', async () => {
  const agent = new Agent();
  await agent.login('correct-horse', 'admin@acme.com');
  const html = await (await agent.req('/settings/audit')).text();
  assert.match(html, /<input type="date" id="audit-from" data-audit-from/);
  assert.match(html, /<input type="date" id="audit-to" data-audit-to/);
});

test('the proxy sends one client IP (from the trusted hop), never the browser-supplied chain', async () => {
  const agent = new Agent();
  await agent.login();
  seen.length = 0;
  // With trust proxy = 1 the address the nearest proxy appended (the last entry) is the client.
  await agent.req('/api/v1/inventory/vms', { headers: { 'x-forwarded-for': '6.6.6.6, 198.51.100.7', 'x-real-ip': '6.6.6.6' } });
  const sent = seen.at(-1).headers;
  assert.equal(sent['x-forwarded-for'], '198.51.100.7');
  assert.equal(sent['x-real-ip'], undefined);
  seen.length = 0;
  await agent.req('/api/v1/inventory/vms');
  assert.match(seen.at(-1).headers['x-forwarded-for'], /127\.0\.0\.1/);
});

test('every signed-in page has the chrome: About, bell, profile panel, collapsible Settings and the footer', async () => {
  const admin = new Agent();
  await admin.login('correct-horse', 'admin@acme.com');
  const html = await (await admin.req('/modules/vms')).text();
  // MyStock opens the About dialog
  assert.match(html, /<button type="button" class="brand" data-about-open aria-haspopup="dialog" aria-controls="about-dialog"/);
  assert.match(html, /<dialog class="vault-dialog about-dialog" id="about-dialog"/);
  assert.match(html, /data-about-close>Close<\/button>/);
  // notification bell with its unread badge and panel
  assert.match(html, /aria-controls="notif-panel" aria-label="Notifications"/);
  assert.match(html, /class="count-badge" data-notif-badge hidden/);
  assert.match(html, /data-notif-read-all/);
  assert.match(html, /data-poll-seconds="60"/);
  // profile: name, details and Sign out
  assert.match(html, /<span class="profile-name">Sarah Jenkins<\/span>/);
  for (const shown of ['<dt>Full name</dt>', '<dt>Username</dt><dd data-me="username">admin</dd>',
    '<dt>Email address</dt><dd data-me="email">admin@acme.com</dd>', '<dd data-me="role_label">Tenant Administrator</dd>',
    '<dd data-me="auth_label">Local (portal password)</dd>', 'data-profile-api="/api/v1/identity/me"']) {
    assert.ok(html.includes(shown), shown);
  }
  assert.match(html, /<form action="\/logout" method="post" class="menu-signout">/);
  // Settings collapses (closed away from Settings, open on a Settings page) and lists General first, with icons
  assert.match(html, /class="nav-parent" data-nav-toggle="settings" aria-expanded="false" aria-controls="settings-subnav"/);
  assert.match(html, /id="settings-subnav" role="group" aria-label="Settings" hidden>/);
  assert.match(html, /<a href="\/modules\/vms" data-nav-key="[\w:-]+" class="active"><svg class="ico nav-ico"/);
  const settings = await (await admin.req('/settings')).text();
  assert.match(settings, /class="nav-parent current" data-nav-toggle="settings" aria-expanded="true"/);
  assert.match(settings, /<a href="\/settings" data-nav-key="[\w:-]+" class="active" aria-current="page"><svg[^]*?<span>General<\/span>/);
  // footer with the developer link from configuration
  const year = new Date().getFullYear();
  assert.ok(html.includes(`© ${year} myStock. All rights reserved.`));
  // signed in, PipaOps opens the in-app Contact page; the sign-in page links the configured address
  assert.match(html, /<a href="\/pipaops" data-nav-key="pipaops" title="About and contact PipaOps">PipaOps<\/a>/);
  assert.match(html, /src="\/static\/js\/chrome\.js\?v=[0-9a-f]{12}"/);
  // the sign-in page has the footer but none of the signed-in chrome
  const login = await (await new Agent().req('/login')).text();
  assert.match(login, /class="app-footer"/);
  assert.match(login, /<a href="https:\/\/pipaops\.example\.test\/contact" target="_blank" rel="noopener noreferrer"[^>]*>PipaOps/);
  assert.doesNotMatch(login, /nav\.js/);
  assert.doesNotMatch(login, /data-notif-badge|chrome\.js|about-dialog/);
  // a directory user sees their sign-in method
  const user = new Agent();
  await user.login();
  assert.match(await (await user.req('/')).text(), /<dd data-me="auth_label">LDAP<\/dd>/);
});

test('favicon: SVG, PNGs, ICO and the web manifest are served', async () => {
  const agent = new Agent();
  const login = await (await agent.req('/login')).text();
  for (const re of [/rel="icon" type="image\/svg\+xml" href="\/static\/img\/favicon\.svg\?v=/, /rel="apple-touch-icon" sizes="180x180"/,
    /rel="manifest" href="\/static\/site\.webmanifest\?v=/]) assert.match(login, re);
  const ico = await agent.req('/favicon.ico');
  assert.equal(ico.status, 200);
  assert.equal(ico.headers.get('content-type'), 'image/x-icon');
  for (const file of ['img/favicon.svg', 'img/favicon-32.png', 'img/favicon-16.png', 'img/apple-touch-icon.png', 'img/icon-192.png', 'img/icon-512.png']) {
    assert.equal((await agent.req(`/static/${file}`)).status, 200, file);
  }
  const manifest = await (await agent.req('/static/site.webmanifest')).json();
  assert.equal(manifest.name, 'myStock');
});

test('developer contact link only accepts http(s) and mailto addresses', () => {
  const { contactUrl } = require('../app/core/config');
  assert.equal(contactUrl('https://pipaops.example.test/contact'), 'https://pipaops.example.test/contact');
  assert.equal(contactUrl('mailto:hello@pipaops.example.test'), 'mailto:hello@pipaops.example.test');
  for (const bad of ['javascript:alert(1)', 'not a url', '', undefined]) assert.equal(contactUrl(bad), '', String(bad));
  const env = { SESSION_SECRET: 'x'.repeat(40) };
  for (const key of ['IDENTITY', 'INVENTORY', 'VAULT', 'PROCUREMENT', 'OPERATIONS', 'COMMUNICATION', 'SYSTEM']) env[`${key}_SERVICE_URL`] = 'http://svc';
  const none = { phone: null, email: null, whatsapp: null, address: null, website: null };
  assert.deepEqual(loadConfig(env).developer, { name: 'PipaOps', contactUrl: '', contact: none });
  assert.equal(loadConfig({ ...env, NOTIFICATION_POLL_SECONDS: '1' }).notificationPollSeconds, 15);
});

test('Personalize Tenant Domain: everyone can view it, only Tenant Administrators get the controls', async () => {
  const admin = new Agent();
  await admin.login('correct-horse', 'admin@acme.com');
  const html = await (await admin.req('/settings/domain')).text();
  assert.match(html, /id="tenant-domain" data-endpoint="\/api\/v1\/identity\/tenant\/domain" data-admin="true"/);
  for (const shown of ['id="domain-form"', 'id="domain-confirm"', 'data-dom-remove', 'data-dom-verify', 'name="confirm" required']) {
    assert.ok(html.includes(shown), shown);
  }
  assert.match(html, /<a href="\/settings\/domain" data-nav-key="[\w:-]+" class="active" aria-current="page"><svg[^]*?<span>Personalize Tenant Domain<\/span>/);
  assert.match(html, /src="\/static\/js\/tenant-domain\.js\?v=[0-9a-f]{12}"/);

  const user = new Agent();
  await user.login();
  const page = await (await user.req('/settings/domain')).text();
  assert.match(page, /data-admin="false"/);
  assert.match(page, /Only Tenant Administrators can change the portal domain/);
  assert.doesNotMatch(page, /id="domain-form"|id="domain-confirm"/);
});

test('the sign-in page fills in the Tenant ID on a verified personal domain', async () => {
  const get = (host) => new Promise((resolve, reject) => {
    const r = http.get({ host: '127.0.0.1', port: server.address().port, path: '/login', headers: { host } }, (res) => {
      let body = '';
      res.on('data', (c) => { body += c; });
      res.on('end', () => resolve(body));
    });
    r.on('error', reject);
  });
  assert.match(await get('inventory.acme.example'), /name="tenant" required value="acme-corp"/);
  assert.match(await get('other.example'), /name="tenant" required value=""/);
  assert.match(await get('localhost'), /name="tenant" required value=""/);
});

test('partial navigation: only the page body is rendered, with its title, menu key and scripts', async () => {
  const agent = new Agent();
  await agent.login('correct-horse', 'admin@acme.com');
  const full = await agent.req('/settings/domain');
  const fullHtml = await full.text();
  assert.match(full.headers.get('vary') || '', /X-myStock-Nav/i);
  assert.match(fullHtml, /src="\/static\/js\/nav\.js\?v=[0-9a-f]{12}" defer/);
  assert.match(fullHtml, /<script src="\/static\/js\/tenant-domain\.js\?v=[0-9a-f]{12}" defer data-page-script>/);
  assert.match(fullHtml, /<main class="content" id="main">/);

  const res = await agent.req('/settings/domain', { headers: { 'x-mystock-nav': 'partial' } });
  assert.equal(res.status, 200);
  const html = (await res.text()).trim();
  assert.match(html, /^<div class="page-body" data-partial data-asset-version="[0-9a-f]{12}" data-title="Personalize Tenant Domain · myStock"/);
  assert.match(html, /data-active="settings:domain"/);
  assert.match(html, /data-scripts="\[&#34;\/static\/js\/tenant-domain\.js\?v=[0-9a-f]{12}&#34;\]"/);
  assert.match(html, /<\/div>$/);
  // header, sidebar, footer and page <head> are not sent again
  assert.doesNotMatch(html, /<html|<head|class="topbar"|class="sidebar"|app-footer|about-dialog|<script/);
  assert.match(html, /id="tenant-domain"/);
  // errors render into the content area too
  const missing = await (await agent.req('/modules/nope', { headers: { 'x-mystock-nav': 'partial' } })).text();
  assert.match(missing, /^\s*<div class="page-body" data-partial[^]*Module not found/);
  // signed out, the header is ignored and the browser gets the sign-in redirect
  const anon = await new Agent().req('/modules/vms', { headers: { 'x-mystock-nav': 'partial' } });
  assert.equal(anon.headers.get('location'), '/login');
});

test('PipaOps Contact page: marketing sections, inquiry form, and no contact details unless configured', async () => {
  const agent = new Agent();
  await agent.login('correct-horse', 'admin@acme.com');
  const html = await (await agent.req('/pipaops')).text();
  assert.match(html, /<title>Contact PipaOps · myStock<\/title>/);
  assert.match(html, /Simplifying IT Operations, Securing Infrastructure, Empowering Businesses\./);
  for (const title of ['IT Infrastructure Management', 'DevOps &amp; Automation', 'Cloud &amp; Data Center Solutions',
    'Enterprise Software Solutions', 'Security &amp; Compliance', 'Software as a Service (SaaS)']) {
    assert.ok(html.includes(`<h3>${title}</h3>`), title);
  }
  for (const cta of ['data-inquiry-action="purchase"', 'data-inquiry-action="demo"', 'data-inquiry-action="sales"']) assert.ok(html.includes(cta), cta);
  // this test app only has the older PIPAOPS_CONTACT_URL, used as the website: no other rows are invented
  assert.doesNotMatch(html, /href="tel:|href="mailto:|wa\.me|data-contact="(phone|email|whatsapp|address)"/);
  assert.match(html, /<a class="contact-item" href="https:\/\/pipaops\.example\.test\/contact" target="_blank" rel="noopener noreferrer"[^>]*data-contact="website">/);
  // the form has every field, prefilled from the signed-in person
  for (const name of ['full_name', 'organization', 'email', 'mobile', 'service', 'subject', 'message']) {
    assert.match(html, new RegExp(`name="${name}"`), name);
  }
  assert.match(html, /name="full_name" required minlength="2" maxlength="120" autocomplete="name" value="Sarah Jenkins"/);
  assert.match(html, /name="organization" required minlength="2" maxlength="160" autocomplete="organization" value="Acme Corp"/);
  assert.match(html, /data-api="\/api\/v1\/communications\/vendor-inquiries"/);
  assert.match(html, /<option value="saas">Software as a Service \(SaaS\)<\/option>/);
  assert.match(html, /src="\/static\/js\/pipaops\.js\?v=[0-9a-f]{12}" defer data-page-script/);
});

test('PipaOps contact details come from configuration and are linked for calling, mail, WhatsApp and maps', async () => {
  const { developerContact } = require('../app/core/config');
  const c = developerContact({
    PIPAOPS_PHONE: '+1 (555) 010-0000', PIPAOPS_EMAIL: 'sales@pipaops.example.test', PIPAOPS_WHATSAPP: '+1 555 010 0000',
    PIPAOPS_ADDRESS: '1 Example Street, Springfield', PIPAOPS_WEBSITE_URL: 'https://pipaops.example.test/',
  });
  assert.deepEqual(c.phone, { label: '+1 (555) 010-0000', href: 'tel:+15550100000' });
  assert.deepEqual(c.email, { label: 'sales@pipaops.example.test', href: 'mailto:sales@pipaops.example.test' });
  assert.equal(c.whatsapp.href, 'https://wa.me/15550100000');
  assert.match(c.address.href, /^https:\/\/www\.google\.com\/maps\/search\/\?api=1&query=1%20Example%20Street%2C%20Springfield$/);
  assert.deepEqual(c.website, { label: 'pipaops.example.test', href: 'https://pipaops.example.test/' });
  // an explicit map link wins; anything malformed is dropped (hidden), never shown as-is
  assert.equal(developerContact({ PIPAOPS_ADDRESS: 'HQ', PIPAOPS_MAP_URL: 'https://maps.example.test/hq' }).address.href, 'https://maps.example.test/hq');
  const bad = developerContact({ PIPAOPS_PHONE: 'call us', PIPAOPS_EMAIL: 'not-an-email', PIPAOPS_WHATSAPP: '12',
    PIPAOPS_WEBSITE_URL: 'javascript:alert(1)', PIPAOPS_MAP_URL: 'javascript:alert(1)' });
  assert.deepEqual(bad, { phone: null, email: null, whatsapp: null, address: null, website: null });

  const env = { SESSION_SECRET: 'x'.repeat(40), COOKIE_SECURE: 'false', PIPAOPS_PHONE: '+1 (555) 010-0000', PIPAOPS_WHATSAPP: '+1 555 010 0000' };
  for (const key of ['IDENTITY', 'INVENTORY', 'VAULT', 'PROCUREMENT', 'OPERATIONS', 'COMMUNICATION', 'SYSTEM']) env[`${key}_SERVICE_URL`] = upstreamUrl;
  const other = await listen(createApp(loadConfig(env)));
  try {
    const prev = base;
    base = `http://127.0.0.1:${other.address().port}`;
    const agent = new Agent();
    await agent.login('correct-horse', 'admin@acme.com');
    const html = await (await agent.req('/pipaops')).text();
    base = prev;
    assert.match(html, /<a class="contact-item" href="tel:\+15550100000"[^>]*data-contact="phone">/);
    assert.match(html, /<a class="contact-item" href="https:\/\/wa\.me\/15550100000" target="_blank" rel="noopener noreferrer"/);
    assert.doesNotMatch(html, /data-contact="email"|data-contact="address"|data-contact="website"/);
    assert.doesNotMatch(html, /contact details have not been added/);
    // with nothing configured at all, the page says so instead of showing made-up details
    const empty = await listen(createApp(loadConfig({ ...env, PIPAOPS_PHONE: '', PIPAOPS_WHATSAPP: '' })));
    base = `http://127.0.0.1:${empty.address().port}`;
    const viewer = new Agent();
    await viewer.login('correct-horse', 'admin@acme.com');
    const bare = await (await viewer.req('/pipaops')).text();
    base = prev;
    empty.close();
    assert.doesNotMatch(bare, /data-contact=/);
    assert.match(bare, /phone, email and office details have not been added/);
  } finally {
    other.close();
  }
});

test('person pickers use the member directory, so Contributors can assign without user management', async () => {
  const agent = new Agent();
  await agent.login('correct-horse', 'tasks@acme.com');
  const html = await (await agent.req('/modules/tasks')).text();
  assert.match(html, /data-people-api="\/api\/v1\/identity\/directory"/);
});
