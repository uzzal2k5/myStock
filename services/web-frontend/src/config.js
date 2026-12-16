'use strict';

// Every runtime value comes from the environment (zero-hardcoding rule).
const SERVICES = {
  identity: 'IDENTITY_SERVICE_URL',
  inventory: 'INVENTORY_SERVICE_URL',
  vault: 'VAULT_SERVICE_URL',
  procurement: 'PROCUREMENT_SERVICE_URL',
  operations: 'OPERATIONS_SERVICE_URL',
  communications: 'COMMUNICATION_SERVICE_URL',
  system: 'SYSTEM_SERVICE_URL',
};

function loadConfig(env = process.env) {
  const missing = [];
  const services = {};
  for (const [name, key] of Object.entries(SERVICES)) {
    if (!env[key]) missing.push(key);
    else services[name] = env[key].replace(/\/+$/, '');
  }
  if (!env.SESSION_SECRET || env.SESSION_SECRET.length < 32) {
    missing.push('SESSION_SECRET (min 32 chars)');
  }
  if (missing.length) {
    throw new Error(`Missing required configuration: ${missing.join(', ')}`);
  }
  return {
    port: Number(env.PORT || 3000),
    sessionSecret: env.SESSION_SECRET,
    secureCookies: (env.COOKIE_SECURE || 'true').toLowerCase() === 'true',
    sessionMaxAgeMs: Number(env.SESSION_MAX_AGE_SECONDS || 8 * 3600) * 1000,
    dashboardPollSeconds: Number(env.DASHBOARD_POLL_SECONDS || 30),
    upstreamTimeoutMs: Number(env.UPSTREAM_TIMEOUT_MS || 30000),
    services,
  };
}

module.exports = { loadConfig, SERVICES };
