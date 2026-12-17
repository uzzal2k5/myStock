'use strict';

// Sign-in page: once a Tenant ID is typed, ask which sign-in the organisation uses and show it.
// SSO tenants get a "Sign in with …" button; the portal password stays available (folded away)
// for local Tenant Administrators, the break-glass account.
(function () {
  const TENANT_RE = /^[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?$/;

  function apply(card, method) {
    const sso = method.method === 'sso';
    const directory = method.method === 'ad' || method.method === 'ldap';
    card.dataset.method = method.method;
    card.querySelector('[data-sso]').hidden = !sso;
    card.querySelector('[data-sso-label]').textContent = sso ? method.label : 'single sign-on';
    const box = card.querySelector('[data-password-box]');
    card.querySelector('[data-password-summary]').hidden = !sso;
    box.open = !sso;
    const hint = card.querySelector('[data-method-hint]');
    hint.hidden = !directory;
    if (directory) {
      card.querySelector('[data-method-label]').textContent = method.label;
      card.querySelector('[data-provider]').value = method.method;
    } else if (!sso) {
      card.querySelector('[data-provider]').value = 'local';
    }
    // The password fields are only required when that box is in use.
    for (const input of box.querySelectorAll('input')) input.required = !sso;
  }

  document.addEventListener('DOMContentLoaded', () => {
    const card = document.getElementById('login-card');
    if (!card) return;
    const form = document.getElementById('login-form');
    const tenant = form.querySelector('[name="tenant"]');
    const link = card.querySelector('[data-sso-link]');
    const box = card.querySelector('[data-password-box]');
    let last = null;

    async function lookup() {
      const value = tenant.value.trim();
      link.href = `/login/sso?tenant=${encodeURIComponent(value)}`;
      if (value === last) return;
      last = value;
      if (!TENANT_RE.test(value)) { apply(card, { method: 'local' }); return; }
      try {
        const res = await fetch(`/login/methods?tenant=${encodeURIComponent(value)}`, { credentials: 'same-origin' });
        if (res.ok && tenant.value.trim() === value) apply(card, await res.json());
      } catch { /* keep the password form */ }
    }

    box.addEventListener('toggle', () => {
      if (card.dataset.method === 'sso') for (const input of box.querySelectorAll('input')) input.required = box.open;
    });
    tenant.addEventListener('change', lookup);
    tenant.addEventListener('blur', lookup);
    let timer;
    tenant.addEventListener('input', () => { clearTimeout(timer); timer = setTimeout(lookup, 400); });
    if (tenant.value) lookup();
  });
}());
