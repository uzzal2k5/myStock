'use strict';

// Settings → Personalize Tenant Domain. Everyone sees the status; Tenant Administrators change it
// (save → confirm by typing the domain again → TXT record → verify). The identity API enforces all of it.
// Runs on every visit to the page, also after partial navigation (nav.js); `scope` ends with the page.
window.myStock.page(function (scope) {
  const { api } = window.myStock;

  // Same rules as the identity service, so most mistakes are caught before the confirm step.
  function clientCheck(raw) {
    const d = String(raw || '').trim().toLowerCase().replace(/\.$/, '');
    if (!d) return [null, 'Enter a domain name, for example inventory.your-company.com.'];
    if (/[/:@\s]/.test(d)) return [null, 'Enter only the domain name, without https://, a path or a port.'];
    if (/^\d{1,3}(\.\d{1,3}){3}$/.test(d)) return [null, 'Use a domain name, not an IP address.'];
    if (d.split('.').length < 2) return [null, 'Use a fully qualified domain name, for example inventory.your-company.com.'];
    if (d.length > 253) return [null, 'The domain name must be at most 253 characters.'];
    return [d, null];
  }

  const fmt = (iso) => (iso ? (window.myStockDates ? window.myStockDates.formatIso(iso) : new Date(iso).toLocaleString(undefined, { dateStyle: 'medium', timeStyle: 'short' })) : '—');
  const STATUS = { none: ['Not set', 'muted'], pending: ['Pending verification', 'warn'], verified: ['Verified', 'ok'] };

  (() => {
    const root = document.getElementById('tenant-domain');
    if (!root) return;
    const isAdmin = root.dataset.admin === 'true';
    const q = (sel) => document.querySelector(sel);
    const endpoint = root.dataset.endpoint;
    let current = null;

    function toast(message) {
      const node = q('.toast');
      node.textContent = message;
      node.hidden = false;
      setTimeout(() => { node.hidden = true; }, 2600);
    }
    function showError(sel, message) {
      const node = q(sel);
      if (!node) return;
      node.hidden = !message;
      node.textContent = message || '';
    }

    function render(d) {
      current = d;
      const [label, tone] = STATUS[d.status] || STATUS.none;
      const pill = q('[data-dom-status]');
      pill.textContent = label;
      pill.className = `status-pill ${tone}`;
      q('[data-dom-domain]').textContent = d.custom_domain || 'Not set';
      q('[data-dom-updated]').textContent = fmt(d.updated_at);
      q('[data-dom-verified]').textContent = d.status === 'verified' ? fmt(d.verified_at) : 'No';
      const dns = q('[data-dom-dns]');
      dns.hidden = !(isAdmin && d.status === 'pending' && d.txt_name);
      if (!dns.hidden) {
        q('[data-dom-txt-name]').textContent = d.txt_name;
        q('[data-dom-txt-value]').textContent = d.txt_value;
      }
      q('[data-dom-pending-user]').hidden = isAdmin || d.status !== 'pending';
      const remove = q('[data-dom-remove]');
      if (remove) remove.hidden = !d.custom_domain;
    }

    async function load() {
      try {
        render(await api(endpoint));
      } catch (err) { showError('[data-dom-error]', err.message); }
    }

    for (const chip of document.querySelectorAll('[data-copy]')) {
      chip.addEventListener('click', async () => {
        try {
          await navigator.clipboard.writeText(chip.textContent);
          toast('Copied');
        } catch { toast('Copy is not available here; select the text instead.'); }
      });
    }

    const verify = q('[data-dom-verify]');
    if (verify) {
      verify.addEventListener('click', async () => {
        const status = q('[data-dom-verify-status]');
        verify.disabled = true;
        status.textContent = 'Checking DNS…';
        try {
          const r = await api(`${endpoint}/verify`, { method: 'POST', json: {} });
          status.textContent = r.verified ? '' : r.message;
          render(r.domain);
          if (r.verified) toast('Domain verified');
        } catch (err) {
          status.textContent = '';
          showError('[data-dom-error]', err.message);
        } finally { verify.disabled = false; }
      });
    }

    // ---- change / remove, both confirmed by typing the domain again ----
    const form = document.getElementById('domain-form');
    const dialog = document.getElementById('domain-confirm');
    if (form && dialog) {
      const confirmForm = dialog.querySelector('[data-dom-confirm-form]');
      const confirmInput = confirmForm.elements.confirm;
      let pending = null; // { kind: 'set' | 'remove', domain }

      function openConfirm(kind, domain) {
        pending = { kind, domain };
        const removing = kind === 'remove';
        q('[data-dom-confirm-title]').textContent = removing ? 'Remove the personal domain?' : 'Confirm the new domain';
        q('[data-dom-confirm-change]').hidden = removing;
        q('[data-dom-confirm-remove]').hidden = !removing;
        q('[data-dom-from]').textContent = (current && current.custom_domain) || 'Not set';
        q('[data-dom-to]').textContent = domain;
        q('[data-dom-expected]').textContent = domain;
        const ok = q('[data-dom-confirm-ok]');
        ok.textContent = removing ? 'Remove domain' : 'Apply change';
        ok.className = removing ? 'danger' : 'primary';
        confirmInput.value = '';
        showError('[data-dom-confirm-error]');
        dialog.showModal();
        confirmInput.focus();
      }

      form.addEventListener('submit', (event) => {
        event.preventDefault();
        showError('[data-dom-form-error]');
        const [domain, problem] = clientCheck(form.elements.domain.value);
        if (problem) return showError('[data-dom-form-error]', problem);
        if (current && current.custom_domain === domain) {
          return showError('[data-dom-form-error]', 'This is already the portal domain.');
        }
        return openConfirm('set', domain);
      });
      q('[data-dom-remove]').addEventListener('click', () => {
        if (current && current.custom_domain) openConfirm('remove', current.custom_domain);
      });
      q('[data-dom-cancel]').addEventListener('click', () => dialog.close());

      confirmForm.addEventListener('submit', async (event) => {
        event.preventDefault();
        const typed = confirmInput.value.trim().toLowerCase().replace(/\.$/, '');
        if (typed !== pending.domain) {
          return showError('[data-dom-confirm-error]', `Type ${pending.domain} exactly to confirm.`);
        }
        const ok = q('[data-dom-confirm-ok]');
        ok.disabled = true;
        try {
          if (pending.kind === 'remove') {
            render(await api(`${endpoint}?confirm=${encodeURIComponent(typed)}`, { method: 'DELETE' }));
            toast('Personal domain removed');
          } else {
            render(await api(endpoint, { method: 'PUT', json: { domain: pending.domain, confirm: typed } }));
            form.reset();
            toast('Domain saved: add the TXT record to verify it');
          }
          dialog.close();
        } catch (err) {
          showError('[data-dom-confirm-error]', err.message);
        } finally { ok.disabled = false; }
        return undefined;
      });
    }

    load();
  })();
});
