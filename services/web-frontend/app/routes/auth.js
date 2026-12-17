'use strict';

const express = require('express');
const { storeTokens } = require('../core/session-auth');

// The Tenant ID people type is plain text such as "acme-corp" (older UUIDs still work).
const TENANT_RE = /^[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?$/;
const PROVIDER_RE = /^[a-z0-9][a-z0-9_-]{0,39}$/;
// Host names worth asking about: at least two labels, ending in a letter TLD (no IPs or bare hosts).
const HOST_RE = /^(?=.{4,253}$)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z][a-z0-9-]{1,62}$/;
const LOCAL = { method: 'local', label: 'Portal password', sso_provider: null };
const PROVIDER_LABEL = { local: 'Portal password', ad: 'Microsoft Active Directory', ldap: 'LDAP' };

// Messages from the identity service that help people sign in the right way; anything else
// stays a plain "Invalid credentials" so the page never tells an attacker which part was wrong.
const SAFE_MESSAGES = [
  /^Your organisation signs in with /,
  /^Sign-in is temporarily unavailable/,
  /sign-in is not enabled for your organisation$/,
  /^Your directory account is not in a group allowed/,
];

function friendlyError(err) {
  if (err.status === 429) return { status: 429, message: 'Too many attempts. Try again later.' };
  const detail = err.body && typeof err.body.detail === 'string' ? err.body.detail : '';
  if (err.status === 401 && SAFE_MESSAGES.some((re) => re.test(detail))) return { status: 401, message: detail };
  return { status: 401, message: 'Invalid credentials.' };
}

function createAuthRouter(identityClient) {
  const router = express.Router();

  async function methodFor(tenant) {
    if (!TENANT_RE.test(tenant || '')) return LOCAL;
    try {
      return await identityClient.signInMethod(tenant);
    } catch {
      return LOCAL;
    }
  }

  async function renderLogin(res, status, { error = null, form = {} } = {}) {
    const method = await methodFor(form.tenant);
    return res.status(status).render('login', { error, form, method, providerLabel: PROVIDER_LABEL });
  }

  function startSession(req, res, tokens, form) {
    // Regenerate to prevent session fixation, keeping nothing from the anonymous session.
    return req.session.regenerate((err) => {
      if (err) return renderLogin(res, 500, { error: 'Could not start a session.', form });
      storeTokens(req.session, tokens);
      return res.redirect('/');
    });
  }

  // A tenant's verified personal domain (Settings → Personalize Tenant Domain) fills in its Tenant ID.
  async function tenantForHost(req) {
    const host = String(req.hostname || '').toLowerCase();
    if (!HOST_RE.test(host) || typeof identityClient.tenantForDomain !== 'function') return '';
    try {
      const tenant = await identityClient.tenantForDomain(host);
      return TENANT_RE.test(tenant || '') ? tenant : '';
    } catch {
      return '';
    }
  }

  router.get('/login', async (req, res) => {
    if (req.session.auth) return res.redirect('/');
    let tenant = String(req.query.tenant || '').trim().slice(0, 63);
    if (!tenant) tenant = await tenantForHost(req);
    const error = req.query.error === 'sso' ? 'Single sign-on did not complete. Try again.' : null;
    return renderLogin(res, 200, { error, form: { tenant: TENANT_RE.test(tenant) ? tenant : '' } });
  });

  // Public: the login page asks which sign-in a Tenant ID uses (no configuration details).
  router.get('/login/methods', async (req, res) => {
    res.set('cache-control', 'no-store');
    res.json(await methodFor(String(req.query.tenant || '').trim()));
  });

  router.post('/login', express.urlencoded({ extended: false, limit: '16kb' }), async (req, res) => {
    const { tenant = '', email = '', password = '', provider = 'local' } = req.body;
    const tenantId = String(tenant).trim();
    const form = { tenant: tenantId, email, provider };
    if (!TENANT_RE.test(tenantId) || !email || !password || !['local', 'ad', 'ldap'].includes(provider)) {
      return renderLogin(res, 400, { error: 'Enter a valid tenant ID, email and password.', form });
    }
    try {
      const tokens = await identityClient.login(tenantId, email, password, provider, req.ip);
      return startSession(req, res, tokens, form);
    } catch (err) {
      const { status, message } = friendlyError(err);
      return renderLogin(res, status, { error: message, form });
    }
  });

  // OpenID Connect: send the browser to the tenant's identity provider ...
  router.get('/login/sso', async (req, res) => {
    const tenant = String(req.query.tenant || '').trim();
    if (!TENANT_RE.test(tenant)) return renderLogin(res, 400, { error: 'Enter your Tenant ID first.' });
    const method = await methodFor(tenant);
    if (method.method !== 'sso' || !PROVIDER_RE.test(method.sso_provider || '')) {
      return renderLogin(res, 400, { error: 'Single sign-on is not enabled for this Tenant ID.', form: { tenant } });
    }
    try {
      const location = await identityClient.ssoStart(tenant, method.sso_provider);
      const state = new URL(location).searchParams.get('state');
      // The state ties the provider's answer to this browser (login CSRF protection).
      req.session.ssoPending = { tenant, provider: method.sso_provider, state, at: Date.now() };
      return req.session.save(() => res.redirect(location));
    } catch {
      return renderLogin(res, 502, { error: 'Could not reach the single sign-on provider.', form: { tenant } });
    }
  });

  // ... and finish when it sends the browser back with a code.
  router.get('/login/sso/callback', async (req, res) => {
    const pending = req.session.ssoPending;
    delete req.session.ssoPending;
    const { code, state, error } = req.query;
    const fresh = pending && Date.now() - pending.at < 10 * 60 * 1000;
    const tenantQs = pending ? `&tenant=${encodeURIComponent(pending.tenant)}` : '';
    if (error || !fresh || typeof code !== 'string' || typeof state !== 'string' || state !== pending.state) {
      return res.redirect(`/login?error=sso${tenantQs}`);
    }
    try {
      const tokens = await identityClient.ssoFinish(pending.provider, code, state, req.ip);
      return startSession(req, res, tokens, { tenant: pending.tenant });
    } catch {
      return res.redirect(`/login?error=sso${tenantQs}`);
    }
  });

  router.post('/logout', (req, res) => {
    req.session.destroy(() => {
      res.clearCookie('mystock.sid');
      res.redirect('/login');
    });
  });

  return router;
}

module.exports = { createAuthRouter };
