'use strict';

const { Readable } = require('node:stream');

// Hop-by-hop and sensitive headers are never forwarded in either direction.
const DROP_REQUEST_HEADERS = new Set([
  'host', 'connection', 'cookie', 'authorization', 'x-tenant-id', 'x-internal-token',
  'x-platform-admin-key', 'x-csrf-token', 'content-length', 'transfer-encoding', 'keep-alive', 'upgrade',
  // Set by the BFF itself below, so a browser cannot choose the IP address that the audit log records.
  'x-forwarded-for', 'x-real-ip', 'forwarded',
]);
const FORWARD_RESPONSE_HEADERS = [
  'content-type', 'content-disposition', 'cache-control', 'x-correlation-id', 'retry-after',
];

function createApiProxy(config) {
  return async function apiProxy(req, res) {
    // /api/v1/<service>/<rest...>
    const pathname = req.originalUrl.split('?')[0];
    if (/\.\.|%2e|%2f|%5c|\\/i.test(pathname)) {
      return res.status(400).json({ error_code: 'INVALID_PATH', detail: 'Invalid API path' });
    }
    const match = /^\/api\/v1\/([a-z-]+)(\/.*)?$/.exec(pathname);
    const service = match && config.services[match[1]];
    // Login/refresh/onboarding are handled by the BFF itself, never proxied.
    if (!service || (match[1] === 'identity' && /^\/(tenants|auth)(\/|$)/.test(match[2] || ''))) {
      return res.status(404).json({ error_code: 'NOT_FOUND', detail: 'Unknown API route' });
    }
    const url = `${service}${req.originalUrl}`;
    const headers = {};
    for (const [key, value] of Object.entries(req.headers)) {
      if (!DROP_REQUEST_HEADERS.has(key.toLowerCase())) headers[key] = value;
    }
    headers.authorization = `Bearer ${req.session.auth.accessToken}`;
    headers['x-tenant-id'] = req.session.auth.tenantId;
    if (req.ip) headers['x-forwarded-for'] = req.ip;
    if (req.correlationId) headers['x-correlation-id'] = req.correlationId;

    const hasBody = !['GET', 'HEAD'].includes(req.method);
    let upstream;
    try {
      upstream = await fetch(url, {
        method: req.method,
        headers,
        body: hasBody ? Readable.toWeb(req) : undefined,
        duplex: hasBody ? 'half' : undefined,
        redirect: 'manual',
        signal: AbortSignal.timeout(config.upstreamTimeoutMs),
      });
    } catch (err) {
      const timedOut = err && err.name === 'TimeoutError';
      return res.status(timedOut ? 504 : 502).json({
        error_code: timedOut ? 'UPSTREAM_TIMEOUT' : 'UPSTREAM_UNAVAILABLE',
        detail: `The ${match[1]} service is unavailable`,
      });
    }
    res.status(upstream.status);
    for (const name of FORWARD_RESPONSE_HEADERS) {
      const value = upstream.headers.get(name);
      if (value) res.set(name, value);
    }
    if (!upstream.body || upstream.status === 204) return res.end();
    return Readable.fromWeb(upstream.body).pipe(res);
  };
}

module.exports = { createApiProxy };
