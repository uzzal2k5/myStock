'use strict';

class UpstreamError extends Error {
  constructor(status, body) {
    super((body && body.detail) || `Upstream returned ${status}`);
    this.status = status;
    this.body = body;
  }
}

function createIdentityClient(baseUrl, timeoutMs) {
  async function post(path, body, headers = {}) {
    const res = await fetch(`${baseUrl}${path}`, {
      method: 'POST',
      headers: { 'content-type': 'application/json', ...headers },
      body: JSON.stringify(body),
      signal: AbortSignal.timeout(timeoutMs),
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new UpstreamError(res.status, data);
    return data;
  }

  // The browser's address, so failed sign-ins in the audit log show where they came from.
  const forwarded = (clientIp) => (clientIp ? { 'x-forwarded-for': clientIp } : {});

  return {
    login: (tenant, email, password, provider, clientIp) =>
      post('/api/v1/identity/auth/login', { tenant, email, password, provider }, forwarded(clientIp)),
    refresh: (refreshToken) => post('/api/v1/identity/auth/refresh', { refresh_token: refreshToken }),

    // Which sign-in the login page offers for a Tenant ID (local, ad, ldap or sso).
    async signInMethod(tenant) {
      const res = await fetch(`${baseUrl}/api/v1/identity/auth/methods?tenant=${encodeURIComponent(tenant)}`, {
        signal: AbortSignal.timeout(timeoutMs),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new UpstreamError(res.status, data);
      return data;
    },

    // Tenant ID for a verified personal portal domain (null when the host is not one).
    async tenantForDomain(host) {
      const res = await fetch(`${baseUrl}/api/v1/identity/auth/domain-tenant?domain=${encodeURIComponent(host)}`, {
        signal: AbortSignal.timeout(timeoutMs),
      });
      if (res.status === 404) return null;
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new UpstreamError(res.status, data);
      return data.tenant || null;
    },

    // Start OpenID Connect sign-in: the identity service answers with a redirect to the provider.
    async ssoStart(tenant, provider) {
      const url = `${baseUrl}/api/v1/identity/auth/sso/${encodeURIComponent(provider)}/authorize`
        + `?tenant=${encodeURIComponent(tenant)}`;
      const res = await fetch(url, { redirect: 'manual', signal: AbortSignal.timeout(timeoutMs) });
      const location = res.headers.get('location');
      if (res.status >= 300 && res.status < 400 && location) return location;
      throw new UpstreamError(res.status, await res.json().catch(() => ({})));
    },

    ssoFinish: (provider, code, state, clientIp) =>
      post(`/api/v1/identity/auth/sso/${encodeURIComponent(provider)}/callback`, { code, state },
        forwarded(clientIp)),
  };
}

module.exports = { createIdentityClient, UpstreamError };
