'use strict';

const crypto = require('node:crypto');

// Synchroniser-token CSRF protection: the token lives in the server-side session
// and must accompany every state-changing request (form field or header).
function ensureCsrfToken(req) {
  if (!req.session.csrfToken) {
    req.session.csrfToken = crypto.randomBytes(32).toString('hex');
  }
  return req.session.csrfToken;
}

function csrfProtection(req, res, next) {
  res.locals.csrfToken = ensureCsrfToken(req);
  if (['GET', 'HEAD', 'OPTIONS'].includes(req.method)) return next();
  const supplied = req.get('x-csrf-token') || (req.body && req.body._csrf);
  const expected = req.session.csrfToken;
  if (
    typeof supplied === 'string' &&
    supplied.length === expected.length &&
    crypto.timingSafeEqual(Buffer.from(supplied), Buffer.from(expected))
  ) {
    return next();
  }
  return res.status(403).json({ error_code: 'CSRF_TOKEN_INVALID', detail: 'Missing or invalid CSRF token' });
}

module.exports = { csrfProtection, ensureCsrfToken };
