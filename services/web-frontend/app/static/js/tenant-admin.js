'use strict';

// Settings (organisation, AD/LDAP/SSO, SMTP, my SMTP, audit log) and Users & roles.
// Values are always written with textContent / .value, never innerHTML.
// Runs on every visit to the page, also after partial navigation (nav.js); `scope` ends with the page.
window.myStock.page(function (scope) {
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
  // A timestamp in the app's shared date format (static/js/datetime-picker.js).
  const stamp = (iso) => (window.myStockDates ? window.myStockDates.formatIso(iso) : new Date(iso).toLocaleString());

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
        badge.textContent = values.host ? 'Configured' : 'Not configured';
        badge.className = `badge ${values.host ? 'on' : 'off'}`;
      }
      // Collapsed SMTP panel: the key details stay readable in its summary line.
      const summary = form.closest('.card') && form.closest('.card').querySelector('[data-smtp-summary]');
      if (summary) {
        const SECURITY = { starttls: 'STARTTLS', ssl: 'SSL/TLS', none: 'no encryption' };
        summary.textContent = values.host ? [
          `${values.host}${values.port ? `:${values.port}` : ''}`,
          SECURITY[values.security] || '',
          values.from_address ? `from ${values.from_name ? `${values.from_name} <${values.from_address}>` : values.from_address}` : '',
          values.username ? `user ${values.username}` : '',
          secrets.has('password') ? 'password saved' : '',
          String(values.allow_user_override).toLowerCase() === 'true' ? 'personal SMTP allowed' : '',
        ].filter(Boolean).join(' · ') : 'No server yet. Open to set one up.';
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
    'user.tenant_role_changed': 'Access level changed',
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
    'task.created': 'Task created', 'task.status_changed': 'Task status changed', 'task.updated': 'Task changed',
    'task.commented': 'Task comment added',
    'integration.updated': 'Meeting client changed', 'integration.tested': 'Meeting client tested',
    'integration.enable_blocked': 'Meeting client enable blocked',
    'vault.create': 'Credential added', 'vault.update': 'Credential changed', 'vault.rotate': 'Credential password changed',
    'vault.delete': 'Credential deleted', 'vault.reveal': 'Password revealed', 'vault.copy': 'Password copied',
    'vault.share': 'Credential shared', 'vault.unshare': 'Credential sharing revoked',
    'vault.denied': 'Vault access refused',
  };
  const METHOD_NAMES = { local: 'portal password', ad: 'Active Directory', ldap: 'LDAP', sso: 'SSO' };
  const REASONS = {
    bad_credentials: 'wrong email or password', empty_password: 'empty password',
    local_sign_in_disabled: 'portal password not allowed for this user', method_not_enabled: 'method not enabled',
    provider_mismatch: 'account belongs to another sign-in method', not_in_allowed_group: 'not in the permitted group',
    no_account: 'no myStock account', account_disabled: 'account disabled',
  };
  const CATEGORY_NAMES = { auth_ad: 'Active Directory', auth_ldap: 'LDAP', auth_sso: 'SSO', smtp: 'SMTP', imap: 'IMAP',
    meeting_teams: 'Microsoft Teams', meeting_google_meet: 'Google Meet', meeting_zoom: 'Zoom', meeting_slack: 'Slack',
    meeting_calendar: 'Calendar' };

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
    if (e.target_type === 'task') {
      const status = d.from_status && d.to_status ? `status ${d.from_status.replace(/_/g, ' ')} → ${d.to_status.replace(/_/g, ' ')}` : '';
      const title = d.changes && d.changes.title ? d.changes.title.to : '';
      const other = Object.keys(d.changes || {}).filter((k) => k !== 'status' && e.action !== 'task.created');
      return [title, status, other.length ? `changed ${other.join(', ')}` : '', d.comment ? `“${d.comment}”` : '']
        .filter(Boolean).join(' · ');
    }
    if (e.target_type === 'credential') return [d.credential, d.reason].filter(Boolean).join(' · ');
    if (e.target_type === 'signin') {
      const name = { ad: 'Active Directory', ldap: 'LDAP', sso: 'SSO' }[e.target_id] || e.target_id;
      return [name, d.result, d.summary, d.test_user ? `test user ${d.test_user}` : ''].filter(Boolean).join(' · ');
    }
    const changes = d.changes ? Object.entries(d.changes).map(([k, c]) => (
      c && typeof c === 'object' && 'to' in c ? `${k}: ${JSON.stringify(c.from)} → ${JSON.stringify(c.to)}` : `${k}: ${c}`)) : [];
    const who = d.email || d.name || [d.pr_number, d.po_number].filter(Boolean).join(' / ') || e.target_id || '';
    return [who, ...changes].filter(Boolean).join(' · ');
  }

  const AREAS = { identity: 'Users & sign-in', system: 'Settings', procurement: 'Procurement', operations: 'Tasks', vault: 'Vault' };
  const TARGETS = { user: 'User', role: 'Role', tenant: 'Organisation', signin: 'Sign-in method', pr: 'Purchase requisition',
    po: 'Purchase order', item: 'PR/PO item', report: 'Report', task: 'Task', credential: 'Vault credential' };

  // Vault Service audit rows have their own shape: map them onto the common one (never holds secrets).
  function fromVault(e) {
    return {
      ...e, action: `vault.${e.action}`, target_type: 'credential', target_id: e.vault_id, source_ip: e.ip_address,
      details: { credential: e.credential_title || undefined, reason: e.reason || undefined },
    };
  }
  const PAGE_SIZE = 25;

  // {field: {from, to}} from any service's entry (gateway: changes; others: details.changes).
  function changesOf(e) {
    const raw = e.category !== undefined ? (e.changes || {}) : ((e.details || {}).changes || {});
    return Object.entries(raw).filter(([, c]) => c && typeof c === 'object' && ('from' in c || 'to' in c));
  }
  // Everything in the entry that is not a before/after pair: reasons, notes, comments, test results…
  function contextOf(e) {
    const out = [];
    if (e.category !== undefined) {
      for (const [k, c] of Object.entries(e.changes || {})) if (!(c && typeof c === 'object' && ('from' in c || 'to' in c))) out.push([k, c]);
      return out;
    }
    for (const [k, v] of Object.entries(e.details || {})) {
      if (k === 'changes' && v && typeof v === 'object') {
        for (const [ck, c] of Object.entries(v)) if (!(c && typeof c === 'object' && ('from' in c || 'to' in c))) out.push([ck, c]);
      } else out.push([k, v]);
    }
    return out;
  }
  const show = (v) => (v === null || v === undefined || v === '' ? '—' : (typeof v === 'object' ? JSON.stringify(v) : String(v)));
  const label = (k) => { const t = String(k).replace(/_/g, ' '); return t.charAt(0).toUpperCase() + t.slice(1); };

  async function initAudit() {
    const card = document.getElementById('audit-log');
    if (!card) return;
    const body = card.querySelector('tbody');
    const q = card.querySelector('[data-audit-q]');
    const source = card.querySelector('[data-audit-source]');
    const from = card.querySelector('[data-audit-from]');
    const to = card.querySelector('[data-audit-to]');
    const count = card.querySelector('[data-audit-count]');
    const pager = card.querySelector('.list-pager');
    const dialog = document.getElementById('audit-dialog');
    let entries = [];
    let shown = [];
    let page = 1;

    function dl(name, rows) {
      const node = dialog.querySelector(`[data-ad="${name}"]`);
      node.replaceChildren();
      for (const [k, v] of rows) {
        node.append(el('dt', k));
        const dd = el('dd');
        dd.append(el('span', show(v), { class: `vd-value${show(v) === '—' ? ' is-empty' : ''}` }));
        node.append(dd);
      }
    }

    function openEntry(e) {
      const when = new Date(e.created_at);
      dialog.querySelector('#ad-title').textContent = `${ACTIONS[e.action] || e.action} · ${stamp(e.created_at)}`;
      dl('who', [['User', e.actor_email || 'system'], ['User ID', e.actor_id]]);
      const record = e.category !== undefined
        ? [['Settings category', CATEGORY_NAMES[e.category] || e.category]]
        : [['Record type', TARGETS[e.target_type] || e.target_type], ['Record', (e.details || {}).email || (e.details || {}).name
            || (e.details || {}).pr_number || e.target_id], ['Record ID', e.target_id]];
      dl('what', [['Action', ACTIONS[e.action] || e.action], ['Action code', e.action], ['Module', AREAS[e.area] || e.area], ...record]);
      dl('source', [['Timestamp', when.toLocaleString(undefined, { dateStyle: 'full', timeStyle: 'long' })], ['UTC', e.created_at],
        ['Source IP address', e.source_ip || ((e.details || {}).ip) || 'Not recorded (before this was tracked)'],
        ['Browser / client', e.user_agent], ['Request (correlation) ID', e.correlation_id], ['Audit entry ID', e.audit_id]]);
      const changes = changesOf(e);
      const tbody = dialog.querySelector('[data-ad="changes"]');
      tbody.replaceChildren();
      for (const [k, c] of changes) {
        const tr = el('tr');
        tr.append(el('td', label(k)), el('td', show(c.from), { class: 'diff-from wrap' }), el('td', show(c.to), { class: 'diff-to wrap' }));
        tbody.append(tr);
      }
      dialog.querySelector('[data-ad-changes-block]').hidden = !changes.length;
      const context = contextOf(e);
      dl('context', context.map(([k, v]) => [label(k), v]));
      dialog.querySelector('[data-ad-context-block]').hidden = !context.length;
      const raw = { ...e };
      delete raw.text;
      dialog.querySelector('[data-ad="raw"]').textContent = JSON.stringify(raw, null, 2);
      dialog.querySelector('[data-ad-copy]').onclick = () => {
        if (navigator.clipboard) navigator.clipboard.writeText(JSON.stringify(raw, null, 2)).catch(() => {});
      };
      dialog.querySelector('[data-ad-filter]').onclick = () => {
        q.value = e.actor_email || '';
        dialog.close();
        page = 1;
        render();
      };
      dialog.showModal();
    }

    function render() {
      const needle = q ? q.value.trim().toLowerCase() : '';
      const area = source ? source.value : '';
      // From / To are whole local days, inclusive, compared with each entry's local date.
      const since = from && from.value;
      const until = to && to.value;
      shown = entries.filter((e) => (!area || e.area === area) && (!needle || e.text.includes(needle))
        && (!since || e.day >= since) && (!until || e.day <= until));
      const pages = Math.max(Math.ceil(shown.length / PAGE_SIZE), 1);
      page = Math.min(page, pages);
      body.replaceChildren();
      for (const e of shown.slice((page - 1) * PAGE_SIZE, page * PAGE_SIZE)) {
        const tr = el('tr');
        const more = el('button', 'Details', { type: 'button', class: 'link row-more' });
        more.addEventListener('click', () => openEntry(e));
        const act = el('td', null, { class: 'act' });
        act.append(more);
        tr.append(el('td', stamp(e.created_at), { class: 'nowrap' }), el('td', e.actor_email || 'system'),
          el('td', AREAS[e.area] || e.area, { class: 'nowrap muted col-area' }), el('td', ACTIONS[e.action] || e.action),
          el('td', describe(e), { class: 'wrap' }), el('td', e.source_ip || (e.details || {}).ip || '—', { class: 'nowrap muted col-ip' }), act);
        body.append(tr);
      }
      if (count) count.textContent = String(shown.length);
      if (!shown.length) body.append(el('tr')).append(el('td', entries.length ? 'Nothing matches these filters' : 'No changes yet', { colspan: '7', class: 'muted' }));
      pager.querySelector('[data-page-info]').textContent = `Page ${page} of ${pages}`;
      pager.hidden = pages <= 1;
    }
    pager.querySelector('[data-action="prev"]').addEventListener('click', () => { if (page > 1) { page -= 1; render(); } });
    pager.querySelector('[data-action="next"]').addEventListener('click', () => { page += 1; render(); });
    try {
      // A service that is down or not reachable must not hide the other audit sources.
      const urls = card.dataset.endpoints.split(',');
      const pages = await Promise.all(urls.map((u) => api(`${u}?limit=100`).catch(() => ({ items: [] }))));
      entries = pages.flatMap((p, i) => {
        const area = (urls[i].match(/\/api\/v1\/([a-z]+)\//) || [])[1] || '';
        return p.items.map((e) => Object.assign({}, area === 'vault' ? fromVault(e) : e, { area }));
      }).sort((a, b) => b.created_at.localeCompare(a.created_at));
      for (const e of entries) {
        const d = new Date(e.created_at);
        e.day = `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
        e.text = [e.actor_email, ACTIONS[e.action] || e.action, describe(e), e.source_ip].join(' ').toLowerCase();
      }
      render();
    } catch (err) { error(card, err.message); }
    if (q) q.addEventListener('input', () => { page = 1; render(); });
    if (source) source.addEventListener('change', () => { page = 1; render(); });
    // The two dates bound each other, so the picker greys out days that would give an empty range.
    if (from && to) {
      from.addEventListener('change', () => { to.min = from.value; page = 1; render(); });
      to.addEventListener('change', () => { from.max = to.value; page = 1; render(); });
    }
  }

  // ---- Users & roles: split layout (add panel for Tenant Administrators) + list + details dialog ----
  const ACCESS = { tenant_admin: 'Tenant Administrator', contributor: 'Contributor', tenant_user: 'Tenant User' };
  const ACCESS_TONE = { tenant_admin: 'info', contributor: 'ok', tenant_user: 'muted' };
  const ACCESS_HELP = {
    tenant_user: 'Read-only by default; their role can grant more. They never see Vault usernames or passwords.',
    contributor: 'Adds, edits and deletes data in every module and uses the Vault (Private and Global credentials). '
      + 'No user, role or tenant settings unless their role allows it.',
    tenant_admin: 'Everything, including users, roles, sign-in, SMTP, audit logs and every Private credential.',
  };
  const PROVIDERS = { local: 'Portal password', ad: 'Microsoft AD', ldap: 'LDAP', sso: 'Single sign-on' };

  function initUsers() {
    const root = document.getElementById('users');
    if (!root) return;
    const canWrite = root.dataset.canWrite === 'true';
    const isAdmin = root.dataset.isAdmin === 'true';
    const self = root.dataset.self;
    const q = root.querySelector('[data-q]');
    const filters = [...root.querySelectorAll('[data-filter]')];
    const list = root.querySelector('.split-list');
    const toastNode = document.querySelector('.toast');
    let page = 1;
    let pages = 1;
    let toastTimer = null;
    function toast(text) {
      toastNode.textContent = text;
      toastNode.hidden = false;
      clearTimeout(toastTimer);
      toastTimer = setTimeout(() => { toastNode.hidden = true; }, 2600);
    }

    function pill(text, tone) { return el('span', text, { class: `status-pill ${tone}` }); }

    async function load() {
      error(list);
      try {
        const params = new URLSearchParams({ page: String(page), limit: '25' });
        if (q.value.trim()) params.set('q', q.value.trim());
        for (const f of filters) if (f.value) params.set(f.dataset.filter, f.value);
        const [data, roleList] = await Promise.all([api(`${root.dataset.api}?${params}`), roles()]);
        pages = Math.max(data.pages, 1);
        list.querySelector('[data-page-info]').textContent = `Page ${data.page} of ${pages}`;
        list.querySelector('[data-count]').textContent = String(data.total);
        const body = list.querySelector('tbody');
        body.replaceChildren();
        for (const u of data.items) {
          const tr = el('tr');
          const who = el('td');
          const open = el('button', u.full_name || u.email, { type: 'button', class: 'row-title' });
          open.addEventListener('click', () => openUser(u, roleList));
          who.append(open, el('span', u.full_name ? u.email : (u.user_id === self ? 'you' : ''), { class: 'row-sub' }));
          const roleName = u.tenant_role === 'tenant_admin' ? 'All permissions'
            : ((roleList.find((r) => r.role_id === u.role_id) || {}).name || '—');
          const actions = el('td', null, { class: 'act' });
          const more = el('button', 'Details', { type: 'button', class: 'link row-more' });
          more.addEventListener('click', () => openUser(u, roleList));
          actions.append(more);
          tr.append(who, el('td', PROVIDERS[u.auth_provider] || u.auth_provider),
            el('td').appendChild(pill(ACCESS[u.tenant_role] || u.tenant_role, ACCESS_TONE[u.tenant_role] || 'muted')).parentNode,
            el('td', roleName, { class: `col-opt${u.tenant_role === 'tenant_admin' ? ' muted' : ''}` }),
            el('td').appendChild(pill(u.is_active ? 'Active' : 'Disabled', u.is_active ? 'ok' : 'bad')).parentNode, actions);
          body.append(tr);
        }
        list.querySelector('[data-empty]').hidden = data.items.length > 0;
        list.querySelector('.list-pager').hidden = pages <= 1;
      } catch (err) { error(list, err.message); }
    }

    let timer = null;
    q.addEventListener('input', () => { clearTimeout(timer); timer = setTimeout(() => { page = 1; load(); }, 250); });
    for (const f of filters) f.addEventListener('change', () => { page = 1; load(); });
    list.querySelector('[data-action="prev"]').addEventListener('click', () => { if (page > 1) { page -= 1; load(); } });
    list.querySelector('[data-action="next"]').addEventListener('click', () => { if (page < pages) { page += 1; load(); } });

    // ---- details dialog ----
    const dialog = document.getElementById('user-dialog');
    const view = dialog.querySelector('[data-view]');
    const editForm = dialog.querySelector('[data-edit-form]');
    const dialogError = dialog.querySelector('[data-dialog-error]');
    let current = null;
    let currentRoles = [];
    const showDialogError = (text) => { dialogError.textContent = text || ''; dialogError.hidden = !text; };

    function render(u) {
      current = u;
      dialog.querySelector('#ud-title').textContent = u.full_name || u.email;
      const dl = dialog.querySelector('[data-fields]');
      dl.replaceChildren();
      const roleName = (currentRoles.find((r) => r.role_id === u.role_id) || {}).name;
      const rows = [['Email', u.email], ['Full name', u.full_name], ['Signs in with', PROVIDERS[u.auth_provider]],
        ['Access', ACCESS[u.tenant_role]], ['Role', u.tenant_role === 'tenant_admin' ? 'All permissions' : roleName],
        ['Status', u.is_active ? 'Active' : 'Disabled (cannot sign in)'],
        ['Added', stamp(u.created_at)]];
      for (const [label, value] of rows) {
        dl.append(el('dt', label));
        const dd = el('dd');
        dd.append(el('span', value || '—', { class: `vd-value${value ? '' : ' is-empty'}` }));
        dl.append(dd);
      }
      const edit = dialog.querySelector('[data-edit]');
      if (edit) {
        // Tenant Users with users:write manage Tenant Users only.
        const editable = canWrite && (isAdmin || u.tenant_role !== 'tenant_admin');
        edit.hidden = !editable;
      }
      view.hidden = false;
      if (editForm) editForm.hidden = true;
      showDialogError();
    }
    function openUser(u, roleList) {
      currentRoles = roleList;
      render(u);
      dialog.showModal();
    }

    if (editForm) {
      fillRoleSelects(editForm);
      dialog.querySelector('[data-edit]').addEventListener('click', () => {
        editForm.elements.full_name.value = current.full_name || '';
        editForm.elements.tenant_role.value = current.tenant_role;
        editForm.elements.role_id.value = current.role_id || '';
        editForm.elements.is_active.checked = current.is_active;
        editForm.elements.is_active.disabled = current.user_id === self;
        editForm.elements.password.value = '';
        editForm.querySelector('[data-reset-password]').hidden = current.auth_provider !== 'local';
        view.hidden = true;
        editForm.hidden = false;
        editForm.elements.full_name.focus();
      });
      editForm.querySelector('[data-cancel]').addEventListener('click', () => render(current));
      editForm.addEventListener('submit', async (event) => {
        event.preventDefault();
        showDialogError();
        const f = editForm.elements;
        const body = {};
        if (f.full_name.value.trim() !== (current.full_name || '')) body.full_name = f.full_name.value.trim();
        if (isAdmin && f.tenant_role.value !== current.tenant_role) {
          const promote = f.tenant_role.value === 'tenant_admin';
          const question = promote
            ? `Make ${current.email} a Tenant Administrator? They will manage sign-in, SMTP and all settings.`
            : `Change ${current.email} to ${ACCESS[f.tenant_role.value]}? They sign in again with the new access.`;
          if (!window.confirm(question)) return;
          body.tenant_role = f.tenant_role.value;
        }
        if (f.role_id.value && f.role_id.value !== (current.role_id || '')) body.role_id = f.role_id.value;
        if (f.is_active.checked !== current.is_active && current.user_id !== self) body.is_active = f.is_active.checked;
        if (f.password.value) body.password = f.password.value;
        if (!Object.keys(body).length) { render(current); return; }
        try {
          const saved = await api(`${root.dataset.api}/${encodeURIComponent(current.user_id)}`, { method: 'PATCH', json: body });
          render(saved);
          toast(`${saved.email} updated`);
          load();
        } catch (err) { showDialogError(err.message); }
      });
    }

    // ---- add new user (Tenant Administrators; local users only while AD/LDAP sign-in is off) ----
    const form = document.getElementById('user-create-form');
    if (form && isAdmin) {
      const provider = form.querySelector('[data-provider]');
      const tenantRole = form.querySelector('[data-tenant-role]');
      const syncFields = () => {
        const local = provider.value === 'local';
        form.querySelector('[data-password-field]').hidden = !local;
        form.querySelector('[data-password-help]').hidden = !local;
        form.elements.password.required = local;
        form.querySelector('[data-role-field]').hidden = tenantRole.value === 'tenant_admin';
        const help = form.querySelector('[data-access-help]');
        if (help) help.textContent = ACCESS_HELP[tenantRole.value] || '';
      };
      provider.addEventListener('change', syncFields);
      tenantRole.addEventListener('change', syncFields);
      form.addEventListener('reset', () => setTimeout(syncFields, 0));
      syncFields();
      fillRoleSelects(form);
      api(root.dataset.signinApi).then((data) => {
        const active = data.methods.find((m) => m.enabled);
        if (!active || !['ad', 'ldap'].includes(active.method)) return;
        const note = root.querySelector('[data-directory-note]');
        note.querySelector('[data-directory-name]').textContent = active.label;
        note.hidden = false;
        form.hidden = true;
        root.querySelector('.split-toggle span[id]').textContent = 'Add new user (off)';
      }).catch(() => {});
      form.addEventListener('submit', async (event) => {
        event.preventDefault();
        error(form);
        if (!form.reportValidity()) return;
        const payload = {};
        for (const input of form.querySelectorAll('[name]')) {
          if (input.closest('[hidden]') || !input.value.trim()) continue;
          payload[input.name] = input.name === 'password' ? input.value : input.value.trim();
        }
        try {
          const created = await api(root.dataset.api, { method: 'POST', json: payload });
          form.reset();
          status(form, `Saved ${new Date().toLocaleTimeString()}`);
          toast(`${created.email} added`);
          page = 1;
          load();
        } catch (err) { error(form, err.message); }
      });
    }
    load();
  }

  (() => {
    for (const form of document.querySelectorAll('.config-form')) initConfigForm(form);
    initSignIn();
    initTenantCard();
    initMySmtp();
    initAudit();
    initUsers();
  })();
});
