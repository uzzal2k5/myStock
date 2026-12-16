'use strict';

const crypto = require('node:crypto');
const path = require('node:path');
const express = require('express');
const session = require('express-session');
const helmet = require('helmet');

const { MODULES } = require('./modules');
const { csrfProtection } = require('./middleware/csrf');
const { makeRequireLogin } = require('./middleware/session-auth');
const { createIdentityClient } = require('./identity-client');
const { createAuthRouter } = require('./routes/auth');
const { createPagesRouter } = require('./routes/pages');
const { createApiProxy } = require('./routes/proxy');

function createApp(config, { sessionStore, identityClient } = {}) {
  const app = express();
  const identity = identityClient || createIdentityClient(config.services.identity, config.upstreamTimeoutMs);

  app.disable('x-powered-by');
  app.set('trust proxy', 1);
  app.set('view engine', 'ejs');
  app.set('views', path.join(__dirname, '..', 'views'));

  app.use(helmet({
    contentSecurityPolicy: {
      directives: {
        defaultSrc: ["'self'"],
        scriptSrc: ["'self'"],
        styleSrc: ["'self'"],
        imgSrc: ["'self'", 'data:'],
        connectSrc: ["'self'"],
        frameAncestors: ["'none'"],
        formAction: ["'self'"],
      },
    },
  }));
  app.use((req, res, next) => {
    const incoming = req.get('x-correlation-id');
    req.correlationId = incoming && /^[\w-]{8,64}$/.test(incoming) ? incoming : crypto.randomUUID();
    res.set('x-correlation-id', req.correlationId);
    next();
  });
  app.get('/healthz', (req, res) => res.json({ status: 'ok' }));
  app.use('/static', express.static(path.join(__dirname, '..', 'public'), { maxAge: '1h' }));

  app.use(session({
    name: 'itinv.sid',
    secret: config.sessionSecret,
    store: sessionStore,
    resave: false,
    saveUninitialized: false,
    rolling: true,
    cookie: { httpOnly: true, sameSite: 'lax', secure: config.secureCookies, maxAge: config.sessionMaxAgeMs },
  }));
  app.use((req, res, next) => {
    res.locals.modules = MODULES;
    res.locals.auth = null;
    res.locals.can = () => false;
    next();
  });

  // Login form posts carry the CSRF token in the body; parse it before checking.
  app.use('/login', express.urlencoded({ extended: false, limit: '16kb' }));
  app.use('/logout', express.urlencoded({ extended: false, limit: '16kb' }));
  app.use(csrfProtection);
  app.use(createAuthRouter(identity));

  const requireLogin = makeRequireLogin(identity);
  app.use('/api', requireLogin, createApiProxy(config));
  app.use(requireLogin, createPagesRouter(config));

  app.use((req, res) => res.status(404).render('error', { message: 'Page not found' }));
  // eslint-disable-next-line no-unused-vars
  app.use((err, req, res, next) => {
    console.error(JSON.stringify({ level: 'error', msg: err.message, correlation_id: req.correlationId }));
    res.status(500).render('error', { message: 'Something went wrong' });
  });
  return app;
}

module.exports = { createApp };
