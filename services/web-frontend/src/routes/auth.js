'use strict';

const express = require('express');
const { storeTokens } = require('../middleware/session-auth');

const UUID_RE = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

function createAuthRouter(identityClient) {
  const router = express.Router();

  router.get('/login', (req, res) => {
    if (req.session.auth) return res.redirect('/');
    return res.render('login', { error: null, form: {} });
  });

  router.post('/login', express.urlencoded({ extended: false, limit: '16kb' }), async (req, res) => {
    const { tenant_id: tenantId = '', email = '', password = '', provider = 'local' } = req.body;
    const form = { tenant_id: tenantId, email, provider };
    if (!UUID_RE.test(tenantId) || !email || !password || !['local', 'ad', 'ldap'].includes(provider)) {
      return res.status(400).render('login', { error: 'Enter a valid tenant ID, email and password.', form });
    }
    try {
      const tokens = await identityClient.login(tenantId, email, password, provider);
      // Regenerate to prevent session fixation, keeping nothing from the anonymous session.
      return req.session.regenerate((err) => {
        if (err) return res.status(500).render('login', { error: 'Could not start a session.', form });
        storeTokens(req.session, tokens);
        return res.redirect('/');
      });
    } catch (err) {
      const status = err.status === 429 ? 429 : 401;
      const message = status === 429 ? 'Too many attempts. Try again later.' : 'Invalid credentials.';
      return res.status(status).render('login', { error: message, form });
    }
  });

  router.post('/logout', (req, res) => {
    req.session.destroy(() => {
      res.clearCookie('itinv.sid');
      res.redirect('/login');
    });
  });

  return router;
}

module.exports = { createAuthRouter };
