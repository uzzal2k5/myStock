'use strict';

// Settings (organisation, AD/LDAP/SSO, SMTP, my SMTP, audit log) and Users & roles.
// Values are always written with textContent / .value, never innerHTML.
(function () {
  const { api, el } = window.myStock;

  function status(root, text) {
    const node = root.querySelector('[data-status]');
    if (node) node.textContent = text || '';
  }

  function error(root, message) {
    const node = root.querySelector('[data-error]');
    if (!node) return;
    node.textContent = message || '';
    node.hidden = !message;
  }

  const saved = () => `Saved ${new Date().toLocaleTimeString()}`;

  function setBusy(form, busy) {
    form.setAttribute('aria-busy', String(busy));
    for (const node of form.querySelectorAll('input, select, textarea, button')) {
      if (busy) { node.dataset.wasDisabled = String(node.disabled); node.disabled = true; } else {
        node.disabled = node.dataset.wasDisabled === 'true';
        delete node.dataset.wasDisabled;
      }
    }
    if (!busy) form.dataset.loaded = 'true';
  }

  // ---- role pickers (default role for directory sign-ins, user role) ----
  let rolesPromise = null;
  function roles() {
    if (!rolesPromise) {
      rolesPromise = api('/api/v1/identity/roles?limit=100').then((d) => d.items).catch(() => []);
    }
    return rolesPromise;
  }

  async function fillRoleSelects(scope) {
    const selects = [...scope.querySelectorAll('[data-role-select]')];
    if (!selects.length) return;
    const list = await roles();
    for (const select of selects) {
      const keep = select.value || select.dataset.value || '';
      for (const r of list) select.append(el('option', r.name, { value: r.role_id }));
      select.value = keep;
    }
  }

  // ---- generic config forms: one settings category per form ----
  function formFields(form) {
    return [...form.querySelectorAll('[data-kind]')];
  }

  function fillForm(form, values, secretsSet) {
    for (const input of formFields(form)) {
      const value = values[input.name];
      if (input.dataset.kind === 'checkbox') input.checked = String(value).toLowerCase() === 'true';
      else if (input.dataset.kind === 'secret') {
        input.value = '';
        input.placeholder = secretsSet.has(input.name) ? 'Saved. Leave blank to keep it' : '';
      } else {
        input.value = value ?? '';
        input.dataset.value = value ?? '';
      }
    }
  }

  function readForm(form) {
    const values = {};
    for (const input of formFields(form)) {
      if (input.disabled) continue;
      values[input.name] = input.dataset.kind === 'checkbox' ? String(input.checked) : input.value.trim();
    }
    return values;
  }

  function initConfigForm(form) {
    const category = form.dataset.category;
    const sso = form.hasAttribute('data-sso');
    const providerSelect = form.querySelector('[data-sso-provider]');
    let items = [];
    const prefix = () => (sso ? `${providerSelect.value}.` : '');

    function render() {
      const values = {};
      const secrets = new Set();
      for (const s of items) {
        if (!s.config_key.startsWith(prefix())) continue;
        const key = s.config_key.slice(prefix().length);
        if (s.is_secret) secrets.add(key);
        else values[key] = s.config_value;
      }
      fillForm(form, values, secrets);
    }

    async function load() {
      const data = await api(`/api/v1/system/settings?category=${encodeURIComponent(category)}`);
      items = data.items;
      render();
    }

    if (providerSelect) providerSelect.addEventListener('change', render);
    const presetBtn = form.querySelector('[data-sso-preset]');
    if (presetBtn) {
      presetBtn.addEventListener('click', () => {
        const preset = JSON.parse(form.dataset.presets)[providerSelect.value] || {};
        for (const [key, value] of Object.entries(preset)) {
          const input = form.querySelector(`[name="${key}"]`);
          if (input && !input.value) input.value = value;
        }
      });
    }

    form.addEventListener('submit', async (event) => {
      event.preventDefault();
      error(form);
      status(form, 'Saving…');
      const raw = readForm(form);
      const values = {};
      for (const [key, value] of Object.entries(raw)) values[prefix() + key] = value;
      try {
        const data = await api(`/api/v1/system/settings/${encodeURIComponent(category)}`, { method: 'PUT', json: { values } });
        items = data.items;
        render();
        status(form, saved());
      } catch (err) {
        status(form, '');
        error(form, err.message);
      }
    });

    // Keep the form locked until the saved values are in, so nothing typed early is overwritten.
    setBusy(form, true);
    fillRoleSelects(form).then(load)
      .then(() => setBusy(form, false))
      .catch((err) => error(form, err.message));
  }

  // ---- organisation name ----
  function initTenantCard() {
    const card = document.getElementById('tenant-card');
    if (!card) return;
    const form = document.getElementById('tenant-form');
    form.addEventListener('submit', async (event) => {
      event.preventDefault();
      error(form);
      try {
        const t = await api(card.dataset.endpoint, { method: 'PATCH', json: { name: form.elements.name.value.trim() } });
        form.elements.name.value = t.name;
        status(form, `${saved()}. Sign in again to see it in the header.`);
      } catch (err) { error(form, err.message); }
    });
  }

  // ---- my SMTP server ----
  function initMySmtp() {
    const card = document.getElementById('my-smtp');
    if (!card) return;
    const form = document.getElementById('my-smtp-form');
    const note = card.querySelector('[data-my-smtp-note]');

    function show(data) {
      if (!data.allowed) {
        note.textContent = 'Mail you send uses your organisation\'s SMTP server. Your Tenant Administrator can allow '
          + 'people to use their own server instead.';
        form.hidden = true;
        return;
      }
      note.textContent = data.configured
        ? 'Mail you send from the mailbox goes through your own SMTP server below. Alerts and notifications still use the organisation\'s server.'
        : 'You can send your mail through your own SMTP server. Until you save one, the organisation\'s server is used.';
      form.hidden = false;
      const secrets = new Set(Object.entries(data.values).filter(([, v]) => v === '********').map(([k]) => k));
      fillForm(form, data.values, secrets);
      form.querySelector('[data-my-smtp-clear]').hidden = !data.configured;
    }

    form.addEventListener('submit', async (event) => {
      event.preventDefault();
      error(form);
      const values = readForm(form);
      for (const [k, v] of Object.entries(values)) if (v === '') delete values[k];
      try {
        show(await api(card.dataset.endpoint, { method: 'PUT', json: values }));
        status(form, saved());
      } catch (err) { error(form, err.message); }
    });
    form.querySelector('[data-my-smtp-clear]').addEventListener('click', async () => {
      error(form);
      try {
        await api(card.dataset.endpoint, { method: 'DELETE' });
        show(await api(card.dataset.endpoint));
        status(form, 'Removed. Your mail uses the organisation\'s server again.');
      } catch (err) { error(form, err.message); }
    });
    api(card.dataset.endpoint).then((data) => { show(data); form.dataset.loaded = 'true'; })
      .catch((err) => { note.textContent = err.message; });
  }

  // ---- audit log: identity (users, roles, tenant) + system (settings) merged by time ----
  const ACTIONS = {
    'tenant.created': 'Organisation created',
    'tenant.renamed': 'Organisation renamed',
    'user.created': 'User added',
    'user.updated': 'User changed',
    'user.tenant_role_changed': 'Administrator access changed',
    'role.created': 'Role created',
    'role.updated': 'Role changed',
    'settings.updated': 'Settings changed',
    'settings.deleted': 'Setting removed',
    'user_smtp.updated': 'Personal SMTP saved',
    'user_smtp.deleted': 'Personal SMTP removed',
  };
  const CATEGORY_NAMES = { auth_ad: 'Active Directory', auth_ldap: 'LDAP', auth_sso: 'SSO', smtp: 'SMTP', imap: 'IMAP' };

  function describe(e) {
    if (e.category !== undefined) {
      const name = e.category.startsWith('user_smtp.') ? 'personal SMTP' : (CATEGORY_NAMES[e.category] || e.category);
      const keys = Object.entries(e.changes || {}).map(([k, c]) => {
        if (c && typeof c === 'object' && 'to' in c) return `${k}: ${c.from ?? '∅'} → ${c.to ?? '∅'}`;
        return k;
      });
      return `${name} · ${keys.join('; ')}`;
    }
    const d = e.details || {};
    const changes = d.changes ? Object.entries(d.changes).map(([k, c]) => (
      c && typeof c === 'object' && 'to' in c ? `${k}: ${JSON.stringify(c.from)} → ${JSON.stringify(c.to)}` : `${k}: ${c}`)) : [];
    const who = d.email || d.name || e.target_id || '';
    return [who, ...changes].filter(Boolean).join(' · ');
  }

  async function initAudit() {
    const card = document.getElementById('audit-log');
    if (!card) return;
    try {
      const pages = await Promise.all(card.dataset.endpoints.split(',').map((u) => api(`${u}?limit=100`)));
      const entries = pages.flatMap((p) => p.items).sort((a, b) => b.created_at.localeCompare(a.created_at));
      const body = card.querySelector('tbody');
      body.replaceChildren();
      for (const e of entries.slice(0, 100)) {
        const tr = el('tr');
        tr.append(el('td', new Date(e.created_at).toLocaleString()), el('td', e.actor_email || 'system'),
          el('td', ACTIONS[e.action] || e.action), el('td', describe(e), { class: 'wrap' }));
        body.append(tr);
      }
      if (!entries.length) body.append(el('tr')).append(el('td', 'No changes yet', { colspan: '4' }));
    } catch (err) { error(card, err.message); }
  }

  // ---- Users & roles ----
  function initUsers() {
    const root = document.getElementById('users');
    if (!root) return;
    const canWrite = root.dataset.canWrite === 'true';
    const isAdmin = root.dataset.isAdmin === 'true';
    const self = root.dataset.self;
    const filter = root.querySelector('[data-filter="tenant_role"]');
    let page = 1;
    let pages = 1;

    async function patch(user, body, row) {
      error(root);
      try {
        await api(`${root.dataset.api}/${encodeURIComponent(user.user_id)}`, { method: 'PATCH', json: body });
        status(root, `${user.email}: ${saved()}`);
      } catch (err) {
        error(root, `${user.email}: ${err.message}`);
      }
      return load(row);
    }

    function accessCell(u) {
      const td = el('td');
      const label = u.tenant_role === 'tenant_admin' ? 'Tenant Administrator' : 'Tenant User';
      if (!isAdmin) { td.textContent = label; return td; }
      const select = el('select', null, { 'aria-label': `Access for ${u.email}` });
      select.append(el('option', 'Tenant User', { value: 'tenant_user' }), el('option', 'Tenant Administrator', { value: 'tenant_admin' }));
      select.value = u.tenant_role;
      select.addEventListener('change', () => {
        const promote = select.value === 'tenant_admin';
        const question = promote
          ? `Make ${u.email} a Tenant Administrator? They will manage sign-in, SMTP and all settings.`
          : `Remove Tenant Administrator access from ${u.email}?`;
        if (!window.confirm(question)) { select.value = u.tenant_role; return; }
        patch(u, { tenant_role: select.value });
      });
      td.append(select);
      return td;
    }

    async function roleCell(u, list) {
      const td = el('td');
      const name = (list.find((r) => r.role_id === u.role_id) || {}).name || '—';
      if (u.tenant_role === 'tenant_admin') { td.textContent = 'All permissions'; td.className = 'muted'; return td; }
      if (!canWrite) { td.textContent = name; return td; }
      const select = el('select', null, { 'aria-label': `Role for ${u.email}` });
      select.append(el('option', '—', { value: '' }));
      for (const r of list) select.append(el('option', r.name, { value: r.role_id }));
      select.value = u.role_id || '';
      select.addEventListener('change', () => { if (select.value) patch(u, { role_id: select.value }); });
      td.append(select);
      return td;
    }

    function activeCell(u) {
      const td = el('td');
      const editable = canWrite && u.user_id !== self && (isAdmin || u.tenant_role !== 'tenant_admin');
      const box = el('input', null, { type: 'checkbox', 'aria-label': `${u.email} is active` });
      box.checked = u.is_active;
      box.disabled = !editable;
      box.addEventListener('change', () => patch(u, { is_active: box.checked }));
      td.append(box);
      return td;
    }

    async function load() {
      try {
        const q = filter.value ? `&tenant_role=${encodeURIComponent(filter.value)}` : '';
        const [data, list] = await Promise.all([api(`${root.dataset.api}?page=${page}&limit=25${q}`), roles()]);
        pages = Math.max(data.pages, 1);
        root.querySelector('[data-page-info]').textContent = `Page ${data.page} of ${pages} · ${data.total} total`;
        const body = root.querySelector('tbody');
        body.replaceChildren();
        for (const u of data.items) {
          const tr = el('tr');
          tr.append(el('td', u.email), el('td', u.full_name || ''), el('td', u.auth_provider.toUpperCase()),
            accessCell(u), await roleCell(u, list), activeCell(u));
          body.append(tr);
        }
      } catch (err) { error(root, err.message); }
    }

    filter.addEventListener('change', () => { page = 1; load(); });
    root.querySelector('[data-action="prev"]').addEventListener('click', () => { if (page > 1) { page -= 1; load(); } });
    root.querySelector('[data-action="next"]').addEventListener('click', () => { if (page < pages) { page += 1; load(); } });

    const form = document.getElementById('user-create-form');
    if (form) {
      fillRoleSelects(form);
      form.addEventListener('submit', async (event) => {
        event.preventDefault();
        error(form);
        const payload = {};
        for (const input of form.querySelectorAll('[name]')) if (input.value.trim()) payload[input.name] = input.value.trim();
        try {
          await api(root.dataset.api, { method: 'POST', json: payload });
          form.reset();
          load();
        } catch (err) { error(form, err.message); }
      });
    }
    load();
  }

  document.addEventListener('DOMContentLoaded', () => {
    for (const form of document.querySelectorAll('.config-form')) initConfigForm(form);
    initTenantCard();
    initMySmtp();
    initAudit();
    initUsers();
  });
}());
