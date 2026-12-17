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
    let items = [];

    function render() {
      const values = {};
      const secrets = new Set();
      for (const s of items) {
        if (s.is_secret) secrets.add(s.config_key);
        else values[s.config_key] = s.config_value;
      }
      fillForm(form, values, secrets);
      // SMTP page: show at a glance whether the organisation server is set up.
      const badge = form.closest('.card') && form.closest('.card').querySelector('[data-smtp-badge]');
      if (badge) {
        badge.textContent = values.host ? `Configured · ${values.host}${values.port ? `:${values.port}` : ''}` : 'Not configured';
        badge.className = `badge ${values.host ? 'on' : 'off'}`;
      }
    }

    async function load() {
      const data = await api(`/api/v1/system/settings?category=${encodeURIComponent(category)}`);
      items = data.items;
      render();
    }

    form.addEventListener('submit', async (event) => {
      event.preventDefault();
      error(form);
      status(form, 'Saving…');
      const values = readForm(form);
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


  // ---- Sign-in configuration: AD, LDAP and SSO panels, one method enabled at a time ----
  const MASK = '********';

  function initSignIn() {
    const card = document.getElementById('sign-in-config');
    if (!card) return;
    const endpoint = card.dataset.endpoint;
    const panels = [...card.querySelectorAll('.signin-panel')];
    const labels = {};

    // Opening one panel closes the others (also where <details name> is not supported).
    for (const panel of panels) {
      panel.addEventListener('toggle', () => {
        if (panel.open) for (const other of panels) if (other !== panel) other.open = false;
      });
    }

    function badge(panel, m) {
      const node = panel.querySelector('[data-badge]');
      node.textContent = m.enabled ? 'Enabled' : (m.configured ? 'Disabled' : 'Not configured');
      node.className = `badge ${m.enabled ? 'on' : 'off'}`;
    }

    // ---- group to role mapping rows (stored as JSON in group_role_map) ----
    function groupMap(form) {
      const box = form.querySelector('[data-group-map]');
      if (!box) return null;
      const hidden = box.querySelector('[name="group_role_map"]');
      const rows = box.querySelector('[data-group-rows]');
      function sync() {
        const list = [...rows.children].map((row) => ({
          group: row.querySelector('[data-group]').value.trim(), role_id: row.querySelector('select').value,
        })).filter((r) => r.group && r.role_id);
        hidden.value = list.length ? JSON.stringify(list) : '';
      }
      async function addRow(group = '', roleId = '') {
        const row = el('div', null, { class: 'group-row' });
        const input = el('input', null, { type: 'text', placeholder: 'Group CN, e.g. IT-Auditors', 'data-group': '', 'aria-label': 'Group CN', maxlength: '256' });
        input.value = group;
        const select = el('select', null, { 'aria-label': 'Role for this group' });
        select.append(el('option', 'Choose a role', { value: '' }));
        for (const r of await roles()) if (r.name !== 'Tenant Administrator') select.append(el('option', r.name, { value: r.role_id }));
        select.value = roleId;
        const remove = el('button', 'Remove', { type: 'button', class: 'link danger' });
        remove.addEventListener('click', () => { row.remove(); sync(); });
        input.addEventListener('input', sync);
        select.addEventListener('change', sync);
        row.append(input, select, remove);
        rows.append(row);
        sync();
      }
      box.querySelector('[data-add-group]').addEventListener('click', () => addRow());
      return {
        async load(json) {
          rows.replaceChildren();
          let list = [];
          try { list = JSON.parse(json || '[]'); } catch { list = []; }
          for (const r of list) await addRow(r.group, r.role_id); // eslint-disable-line no-await-in-loop
          sync();
        },
      };
    }

    function initPanel(panel) {
      const method = panel.dataset.method;
      const form = panel.querySelector('form');
      const enabled = form.querySelector('[data-enabled]');
      const result = form.querySelector('[data-test-result]');
      const success = form.querySelector('[data-success]');
      const provider = form.querySelector('[data-sso-provider]');
      const mapping = groupMap(form);

      function message(kind, text) {
        success.hidden = kind !== 'ok' || !text;
        success.textContent = kind === 'ok' ? text : '';
        error(form, kind === 'error' ? text : '');
      }

      function showTest(report) {
        result.replaceChildren();
        result.hidden = !report;
        if (!report) return;
        for (const step of report.steps) {
          result.append(el('li', `${step.ok ? '✓' : '✗'} ${step.message}`, { class: step.ok ? 'ok' : 'fail' }));
        }
      }

      async function fill(m) {
        const values = { ...m.values };
        const secrets = new Set(Object.keys(values).filter((k) => values[k] === MASK));
        for (const k of secrets) delete values[k];
        if (method === 'sso' && !values.redirect_uri) values.redirect_uri = `${window.location.origin}/login/sso/callback`;
        fillForm(form, values, secrets);
        if (provider) provider.value = values.provider || provider.options[0].value;
        if (mapping) await mapping.load(values.group_role_map);
        enabled.checked = m.enabled;
        badge(panel, m);
      }

      const presetBtn = form.querySelector('[data-sso-preset]');
      if (presetBtn) {
        presetBtn.addEventListener('click', () => {
          const preset = JSON.parse(form.dataset.presets)[provider.value] || {};
          for (const [key, value] of Object.entries(preset)) {
            const input = form.querySelector(`[name="${key}"]`);
            if (input) input.value = value;
          }
          if (!form.querySelector('[name="display_name"]').value) {
            form.querySelector('[name="display_name"]').value = provider.selectedOptions[0].textContent.replace(/ \(.*\)$/, '');
          }
        });
      }

      form.querySelector('[data-test]').addEventListener('click', async () => {
        message();
        status(form, 'Testing…');
        const email = form.querySelector('[data-test-email]');
        const password = form.querySelector('[data-test-password]');
        const body = { values: readForm(form) };
        if (email && email.value.trim() && password && password.value) {
          body.test_email = email.value.trim();
          body.test_password = password.value;
        }
        try {
          const report = await api(`${endpoint}/${method}/test`, { method: 'POST', json: body });
          showTest(report);
          status(form, '');
          message(report.ok ? 'ok' : 'error', report.ok ? 'Connection test passed.' : `Connection test failed: ${report.summary}`);
        } catch (err) {
          status(form, '');
          message('error', err.message);
        } finally {
          if (password) password.value = '';
        }
      });

      form.addEventListener('submit', async (event) => {
        event.preventDefault();
        message();
        if (!form.reportValidity()) { message('error', 'Fill in the required fields marked *.'); return; }
        status(form, enabled.checked ? 'Testing and saving…' : 'Saving…');
        try {
          const data = await api(`${endpoint}/${method}`, { method: 'PUT', json: { values: readForm(form), enabled: enabled.checked } });
          showTest(data.test);
          status(form, '');
          message('ok', data.message);
          render(data, method);
        } catch (err) {
          status(form, '');
          message('error', err.message);
          load(method).catch(() => {});
        }
      });

      return { fill };
    }

    const controllers = Object.fromEntries(panels.map((p) => [p.dataset.method, initPanel(p)]));

    async function render(data, skip) {
      const active = data.methods.find((m) => m.enabled);
      card.querySelector('[data-active-method]').textContent = active
        ? active.label : 'None. Everyone signs in with portal passwords.';
      for (const m of data.methods) {
        labels[m.method] = m.label;
        const panel = panels.find((p) => p.dataset.method === m.method);
        if (!panel) continue;
        if (m.method === skip) {
          // Keep what the admin typed (and the Enable tick) in the panel they saved; only refresh
          // its status badge and the saved-secret hints.
          badge(panel, m);
          for (const input of panel.querySelectorAll('[data-kind="secret"]')) {
            input.value = '';
            input.placeholder = m.values[input.name] === MASK ? 'Saved. Leave blank to keep it' : '';
          }
        } else {
          await controllers[m.method].fill(m); // eslint-disable-line no-await-in-loop
        }
      }
    }

    async function load(skip) {
      render(await api(endpoint), skip);
    }

    for (const p of panels) setBusy(p.querySelector('form'), true);
    fillRoleSelects(card).then(() => load())
      .then(() => { for (const p of panels) setBusy(p.querySelector('form'), false); })
      .catch((err) => error(card, err.message));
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
    'signin.updated': 'Sign-in method saved',
    'signin.disabled': 'Sign-in method switched off',
    'signin.tested': 'Sign-in connection tested',
    'signin.enable_blocked': 'Sign-in not enabled (test failed)',
    'auth.login_failed': 'Failed sign-in',
    'user.provisioned': 'User created at sign-in',
    'user.synced_from_directory': 'User access synced from directory',
    'pr.created': 'PR created', 'pr.updated': 'PR changed', 'pr.status_changed': 'PR status changed',
    'po.created': 'PO raised', 'po.updated': 'PO changed', 'po.status_changed': 'PO status changed',
    'item.added': 'PR/PO item added', 'item.updated': 'PR/PO item changed', 'item.status_changed': 'PR/PO item status changed',
    'quote.uploaded': 'Vendor quote attached', 'po.converted': 'PO items added to inventory',
    'report.exported': 'PR/PO report downloaded', 'record.migrated': 'PR/PO record upgraded',
  };
  const METHOD_NAMES = { local: 'portal password', ad: 'Active Directory', ldap: 'LDAP', sso: 'SSO' };
  const REASONS = {
    bad_credentials: 'wrong email or password', empty_password: 'empty password',
    local_sign_in_disabled: 'portal password not allowed for this user', method_not_enabled: 'method not enabled',
    provider_mismatch: 'account belongs to another sign-in method', not_in_allowed_group: 'not in the permitted group',
    no_account: 'no myStock account', account_disabled: 'account disabled',
  };
  const CATEGORY_NAMES = { auth_ad: 'Active Directory', auth_ldap: 'LDAP', auth_sso: 'SSO', smtp: 'SMTP', imap: 'IMAP' };

  function describe(e) {
    if (e.category !== undefined) {
      const name = e.category.startsWith('user_smtp.') ? 'personal SMTP' : (CATEGORY_NAMES[e.category] || e.category);
      const keys = Object.entries(e.changes || {}).map(([k, c]) => {
        if (c && typeof c === 'object' && 'to' in c) return `${k}: ${c.from ?? '∅'} → ${c.to ?? '∅'}`;
        return typeof c === 'string' ? c : k;
      });
      return `${name} · ${keys.join('; ')}`;
    }
    const d = e.details || {};
    if (e.action === 'auth.login_failed') {
      return [e.target_id, `via ${METHOD_NAMES[d.method] || d.method}`, REASONS[d.reason] || d.reason, d.ip ? `from ${d.ip}` : '']
        .filter(Boolean).join(' · ');
    }
    if (e.target_type === 'signin') {
      const name = { ad: 'Active Directory', ldap: 'LDAP', sso: 'SSO' }[e.target_id] || e.target_id;
      return [name, d.result, d.summary, d.test_user ? `test user ${d.test_user}` : ''].filter(Boolean).join(' · ');
    }
    const changes = d.changes ? Object.entries(d.changes).map(([k, c]) => (
      c && typeof c === 'object' && 'to' in c ? `${k}: ${JSON.stringify(c.from)} → ${JSON.stringify(c.to)}` : `${k}: ${c}`)) : [];
    const who = d.email || d.name || [d.pr_number, d.po_number].filter(Boolean).join(' / ') || e.target_id || '';
    return [who, ...changes].filter(Boolean).join(' · ');
  }

  const AREAS = { identity: 'Users & sign-in', system: 'Settings', procurement: 'Procurement' };
  async function initAudit() {
    const card = document.getElementById('audit-log');
    if (!card) return;
    const body = card.querySelector('tbody');
    const q = card.querySelector('[data-audit-q]');
    const source = card.querySelector('[data-audit-source]');
    const count = card.querySelector('[data-audit-count]');
    let entries = [];
    function render() {
      const needle = q ? q.value.trim().toLowerCase() : '';
      const area = source ? source.value : '';
      const shown = entries.filter((e) => (!area || e.area === area) && (!needle || e.text.includes(needle))).slice(0, 300);
      body.replaceChildren();
      for (const e of shown) {
        const tr = el('tr');
        tr.append(el('td', new Date(e.created_at).toLocaleString(), { class: 'nowrap' }), el('td', e.actor_email || 'system'),
          el('td', AREAS[e.area] || e.area, { class: 'nowrap muted' }), el('td', ACTIONS[e.action] || e.action), el('td', describe(e), { class: 'wrap' }));
        body.append(tr);
      }
      if (count) count.textContent = String(shown.length);
      if (!shown.length) body.append(el('tr')).append(el('td', entries.length ? 'Nothing matches these filters' : 'No changes yet', { colspan: '5', class: 'muted' }));
    }
    try {
      // A service that is down or not reachable must not hide the other audit sources.
      const urls = card.dataset.endpoints.split(',');
      const pages = await Promise.all(urls.map((u) => api(`${u}?limit=100`).catch(() => ({ items: [] }))));
      entries = pages.flatMap((p, i) => {
        const area = (urls[i].match(/\/api\/v1\/([a-z]+)\//) || [])[1] || '';
        return p.items.map((e) => Object.assign({}, e, { area }));
      }).sort((a, b) => b.created_at.localeCompare(a.created_at));
      for (const e of entries) e.text = [e.actor_email, ACTIONS[e.action] || e.action, describe(e)].join(' ').toLowerCase();
      render();
    } catch (err) { error(card, err.message); }
    if (q) q.addEventListener('input', render);
    if (source) source.addEventListener('change', render);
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
    initSignIn();
    initTenantCard();
    initMySmtp();
    initAudit();
    initUsers();
  });
}());
