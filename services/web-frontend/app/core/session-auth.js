'use strict';

const REFRESH_SKEW_MS = 60 * 1000;
// How long a rotated token pair stays in the per-process handoff cache below.
const HANDOFF_TTL_MS = 2 * 60 * 1000;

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
    // tenantId is the internal UUID sent upstream as X-Tenant-ID; tenant is the plain-text
    // Tenant ID people see and type at sign-in.
    tenantId: tokenResponse.user.tenant_id,
    tenant: tokenResponse.user.tenant || claims.tenant || '',
    tenantName: tokenResponse.user.tenant_name || '',
    tenantRole: tokenResponse.user.tenant_role || claims.tenant_role || 'tenant_user',
    userId: tokenResponse.user.user_id,
    email: tokenResponse.user.email,
    fullName: tokenResponse.user.full_name || '',
    authProvider: tokenResponse.user.auth_provider || 'local',
    role: tokenResponse.user.role,
    permissions: Array.isArray(claims.permissions) ? claims.permissions : [],
  };
}

// Refresh tokens are single use (the identity service rotates them). The dashboard
// fires several API calls at once, so without coordination each one would try to
// refresh with the same token: one wins and the others fail and end the session.
// Refreshes are therefore single-flight per session, and the newest pair is handed to
// requests that loaded the session before the refresh finished. This is per process,
// like the default session store; a shared store needs a shared lock instead.
function createRefresher(identityClient) {
  const inFlight = new Map(); // sessionID -> Promise<auth>
  const handoff = new Map(); // sessionID -> { auth, until }

  function newest(sessionId, auth) {
    const entry = handoff.get(sessionId);
    if (!entry) return auth;
    if (entry.until < Date.now()) { handoff.delete(sessionId); return auth; }
    return entry.auth.expiresAt > auth.expiresAt ? entry.auth : auth;
  }

  function refresh(sessionId, auth) {
    if (inFlight.has(sessionId)) return inFlight.get(sessionId);
    const p = identityClient.refresh(auth.refreshToken)
      .then((tokens) => {
        const holder = {};
        storeTokens(holder, tokens);
        handoff.set(sessionId, { auth: holder.auth, until: Date.now() + HANDOFF_TTL_MS });
        return holder.auth;
      })
      .finally(() => inFlight.delete(sessionId));
    inFlight.set(sessionId, p);
    return p;
  }

  function forget(sessionId) {
    handoff.delete(sessionId);
  }

  // Drop expired handoffs so the map cannot grow without bound.
  const sweep = setInterval(() => {
    const now = Date.now();
    for (const [id, entry] of handoff) if (entry.until < now) handoff.delete(id);
  }, HANDOFF_TTL_MS);
  sweep.unref();

  return { newest, refresh, forget };
}

function makeRequireLogin(identityClient) {
  const refresher = createRefresher(identityClient);
  function requireLogin(req, res, next) {
    return (async () => {
      let auth = req.session.auth;
      if (!auth) {
        if (req.originalUrl.startsWith('/api/')) {
          return res.status(401).json({ error_code: 'UNAUTHENTICATED', detail: 'Login required' });
        }
        return res.redirect('/login');
      }
      const latest = refresher.newest(req.sessionID, auth);
      if (latest !== auth) {
        req.session.auth = latest;
        auth = latest;
      }
      if (auth.expiresAt - Date.now() < REFRESH_SKEW_MS) {
        try {
          req.session.auth = await refresher.refresh(req.sessionID, auth);
        } catch (err) {
          // Only a rejected refresh token ends the session; an unreachable identity
          // service keeps it while the current access token is still valid.
          const rejected = err && err.status >= 400 && err.status < 500;
          if (!rejected && auth.expiresAt > Date.now()) {
            res.locals.auth = req.session.auth;
            res.locals.can = (permission) => hasPermission(req.session, permission);
            return next();
          }
          refresher.forget(req.sessionID);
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
    })().catch(next);
  }
  return requireLogin;
}

module.exports = { makeRequireLogin, createRefresher, storeTokens, hasPermission, decodeClaims };
