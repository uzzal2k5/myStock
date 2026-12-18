'use strict';

const crypto = require('node:crypto');
const fs = require('node:fs');
const path = require('node:path');
const compression = require('compression');
const express = require('express');
const session = require('express-session');
const helmet = require('helmet');

const { MODULES } = require('./models/modules');
const { icon } = require('./models/icons');
const { SETTINGS_SECTIONS } = require('./models/settings-sections');
const { csrfProtection } = require('./core/csrf');
const { createMetrics } = require('./core/metrics');
const { makeRequireLogin } = require('./core/session-auth');
const { createIdentityClient } = require('./services/identity-client');
const { createAuthRouter } = require('./routes/auth');
const { createPagesRouter } = require('./routes/pages');
const { createApiProxy } = require('./routes/proxy');

function hashDirectory(dir) {
  const hash = crypto.createHash('sha256');
  const walk = (d) => {
    for (const entry of fs.readdirSync(d, { withFileTypes: true }).sort((x, y) => x.name.localeCompare(y.name))) {
      const full = path.join(d, entry.name);
      if (entry.isDirectory()) walk(full);
      else hash.update(entry.name).update(fs.readFileSync(full));
    }
  };
  walk(dir);
  return hash.digest('hex').slice(0, 12);
}

function createApp(config, { sessionStore, identityClient, metrics } = {}) {
  const app = express();
  app.locals.metrics = metrics || createMetrics('web-frontend');
  const identity = identityClient || createIdentityClient(config.services.identity, config.upstreamTimeoutMs);

  app.disable('x-powered-by');
  app.set('trust proxy', 1);
  app.set('view engine', 'ejs');
  app.set('views', path.join(__dirname, 'templates'));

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
  app.use(app.locals.metrics.middleware);
  app.use((req, res, next) => {
    const incoming = req.get('x-correlation-id');
    req.correlationId = incoming && /^[\w-]{8,64}$/.test(incoming) ? incoming : crypto.randomUUID();
    res.set('x-correlation-id', req.correlationId);
    next();
  });
  // gzip HTML, CSS, JS and proxied JSON (about 4x smaller on the wire).
  app.use(compression());
  app.get('/healthz', (req, res) => res.json({ status: 'ok' }));
  // Static URLs carry a content hash (?v=...), so every deploy loads matching CSS/JS and
  // browsers never keep running an older app.js against newer pages.
  const assetVersion = hashDirectory(path.join(__dirname, 'static'));
  app.locals.asset = (file) => `/static/${file}?v=${assetVersion}`;
  app.locals.assetVersion = assetVersion;
  app.locals.icon = icon;
  app.locals.developer = config.developer || { name: 'PipaOps', contactUrl: '' };
  app.locals.notificationPollSeconds = config.notificationPollSeconds || 60;
  // Browsers ask for /favicon.ico on their own (bookmarks, old browsers): serve the bundled icon.
  app.get('/favicon.ico', (req, res) => {
    res.set('cache-control', 'public, max-age=86400');
    res.type('image/x-icon').sendFile(path.join(__dirname, 'static', 'img', 'favicon.ico'));
  });
  app.use('/static', (req, res, next) => {
    res.locals.versioned = req.query.v === assetVersion;
    next();
  }, express.static(path.join(__dirname, 'static'), {
    cacheControl: false,
    setHeaders: (res) => res.set('cache-control', res.locals.versioned ? 'public, max-age=31536000, immutable' : 'no-cache'),
  }));

  app.use(session({
    name: 'mystock.sid',
    secret: config.sessionSecret,
    store: sessionStore,
    resave: false,
    saveUninitialized: false,
    rolling: true,
    cookie: { httpOnly: true, sameSite: 'lax', secure: config.secureCookies, maxAge: config.sessionMaxAgeMs },
  }));
  app.use((req, res, next) => {
    // Theme chosen with the header toggle; read server-side so the first paint is already right.
    const theme = /(?:^|;\s*)mystock_theme=(light|dark)(?:;|$)/.exec(req.headers.cookie || '');
    res.locals.theme = theme ? theme[1] : 'dark';
    res.locals.modules = MODULES;
    res.locals.settingsSections = SETTINGS_SECTIONS;
    res.locals.auth = null;
    res.locals.can = () => false;
    res.locals.year = new Date().getFullYear();
    // Partial navigation (static/js/nav.js): render only the page body. The response differs by this
    // header, so caches must keep the two apart.
    res.locals.partial = req.get('x-mystock-nav') === 'partial';
    res.vary('X-myStock-Nav');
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
