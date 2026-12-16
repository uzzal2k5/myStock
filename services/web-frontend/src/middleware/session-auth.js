'use strict';

const REFRESH_SKEW_MS = 30 * 1000;

function hasPermission(session, permission) {
  const perms = (session.auth && session.auth.permissions) || [];
  return perms.includes(permission);
}

function decodeClaims(accessToken) {
  // The BFF never trusts these claims for authorization (services verify the
  // signature); they are only used to decide which navigation items to show.
  try {
    const payload = accessToken.split('.')[1];
    return JSON.parse(Buffer.from(payload, 'base64url').toString('utf8'));
  } catch {
    return {};
  }
}

function storeTokens(session, tokenResponse) {
  const claims = decodeClaims(tokenResponse.access_token);
  session.auth = {
    accessToken: tokenResponse.access_token,
    refreshToken: tokenResponse.refresh_token,
    expiresAt: Date.now() + tokenResponse.expires_in * 1000,
    tenantId: tokenResponse.user.tenant_id,
    userId: tokenResponse.user.user_id,
    email: tokenResponse.user.email,
    role: tokenResponse.user.role,
    permissions: Array.isArray(claims.permissions) ? claims.permissions : [],
  };
}

function makeRequireLogin(identityClient) {
  return async function requireLogin(req, res, next) {
    const auth = req.session.auth;
    if (!auth) {
      if (req.originalUrl.startsWith('/api/')) {
        return res.status(401).json({ error_code: 'UNAUTHENTICATED', detail: 'Login required' });
      }
      return res.redirect('/login');
    }
    if (auth.expiresAt - Date.now() < REFRESH_SKEW_MS) {
      try {
        const refreshed = await identityClient.refresh(auth.refreshToken);
        storeTokens(req.session, refreshed);
      } catch {
        return req.session.destroy(() => {
          if (req.originalUrl.startsWith('/api/')) {
            return res.status(401).json({ error_code: 'SESSION_EXPIRED', detail: 'Session expired' });
          }
          return res.redirect('/login');
        });
      }
    }
    res.locals.auth = req.session.auth;
    res.locals.can = (permission) => hasPermission(req.session, permission);
    return next();
  };
}

module.exports = { makeRequireLogin, storeTokens, hasPermission, decodeClaims };
