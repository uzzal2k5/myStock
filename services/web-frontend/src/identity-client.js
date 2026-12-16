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
  return {
    login: (tenantId, email, password, provider) =>
      post('/api/v1/identity/auth/login', { email, password, provider }, { 'x-tenant-id': tenantId }),
    refresh: (refreshToken) => post('/api/v1/identity/auth/refresh', { refresh_token: refreshToken }),
  };
}

module.exports = { createIdentityClient, UpstreamError };
