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

// Footer "Developed by PipaOps" link. Only http(s) and mailto addresses are accepted; anything else
// (or nothing) leaves the name as plain text.
function contactUrl(raw) {
  const value = String(raw || '').trim();
  if (!value) return '';
  try {
    const url = new URL(value);
    return ['https:', 'http:', 'mailto:'].includes(url.protocol) ? url.href : '';
  } catch {
    return '';
  }
}

// WhatsApp click-to-chat and map search are public link formats, not environment values.
const WHATSAPP_CHAT_BASE = 'https://wa.me/'; // hardcoding: allow (WhatsApp's public click-to-chat link format)
const MAP_SEARCH_BASE = 'https://www.google.com/maps/search/?api=1&query='; // hardcoding: allow (public map search link format)

const clean = (raw, max) => String(raw || '').replace(/[\u0000-\u001f\u007f]/g, ' ').trim().slice(0, max);

function webUrl(raw) {
  const url = contactUrl(raw);
  return url.startsWith('http') ? url : '';
}

// PipaOps contact details for the in-app Contact page. Only official details belong here: each one is
// optional, and the page hides whatever is not set (nothing is ever filled in with a placeholder).
function developerContact(env) {
  const phone = clean(env.PIPAOPS_PHONE, 40);
  const phoneDigits = phone.replace(/[^\d+]/g, '').replace(/(?!^)\+/g, '');
  const email = clean(env.PIPAOPS_EMAIL, 254);
  const whatsapp = clean(env.PIPAOPS_WHATSAPP, 40);
  const whatsappDigits = whatsapp.replace(/\D/g, '');
  const address = clean(env.PIPAOPS_ADDRESS, 300);
  const mapUrl = webUrl(env.PIPAOPS_MAP_URL);
  return {
    phone: /^\+?\d{6,15}$/.test(phoneDigits) ? { label: phone, href: `tel:${phoneDigits}` } : null,
    email: /^[^\s@<>()",;:]+@[^\s@<>()",;:]+\.[a-z]{2,}$/i.test(email) ? { label: email, href: `mailto:${email}` } : null,
    whatsapp: /^\d{6,15}$/.test(whatsappDigits) ? { label: whatsapp, href: `${WHATSAPP_CHAT_BASE}${whatsappDigits}` } : null,
    address: address ? { label: address, href: mapUrl || `${MAP_SEARCH_BASE}${encodeURIComponent(address)}` } : null,
    website: (() => {
      const url = webUrl(env.PIPAOPS_WEBSITE_URL) || webUrl(env.PIPAOPS_CONTACT_URL);
      return url ? { label: new URL(url).host, href: url } : null;
    })(),
  };
}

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
    notificationPollSeconds: Math.max(15, Number(env.NOTIFICATION_POLL_SECONDS || 60)),
    developer: {
      name: (env.DEVELOPER_NAME || 'PipaOps').trim().slice(0, 60),
      contactUrl: contactUrl(env.PIPAOPS_CONTACT_URL),
      contact: developerContact(env),
    },
    services,
  };
}

module.exports = { loadConfig, SERVICES, contactUrl, developerContact };
