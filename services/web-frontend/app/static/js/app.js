'use strict';

// Client-side helpers. All data is rendered with textContent (never innerHTML)
// so values coming from the APIs cannot inject markup.
(function () {
  const csrf = document.querySelector('meta[name="csrf-token"]').content;

  async function api(url, options = {}) {
    const headers = Object.assign({ 'x-csrf-token': csrf }, options.headers || {});
    if (options.json !== undefined) {
      headers['content-type'] = 'application/json';
      options.body = JSON.stringify(options.json);
    }
    const res = await fetch(url, { method: options.method || 'GET', headers, body: options.body, credentials: 'same-origin' });
    if (res.status === 401) {
      window.location.href = '/login';
      throw new Error('Session expired');
    }
    const data = res.status === 204 ? null : await res.json().catch(() => null);
    if (!res.ok) {
      const detail = data && data.detail;
      throw new Error(typeof detail === 'string' ? detail : (data && data.error_code) || `Request failed (${res.status})`);
    }
    return data;
  }

  function el(tag, text, attrs) {
    const node = document.createElement(tag);
    if (text !== undefined && text !== null) node.textContent = String(text);
    for (const [k, v] of Object.entries(attrs || {})) node.setAttribute(k, v);
    return node;
  }

  // Shared with page scripts such as dashboard.js.
  window.myStock = { api, el };

  function showError(id, message) {
    const node = document.getElementById(id);
    if (!node) return;
    node.textContent = message || '';
    node.hidden = !message;
  }

  function fmt(value) {
    if (value === null || value === undefined) return '';
    if (typeof value === 'object') return JSON.stringify(value);
    return String(value);
  }

  // ---- OS picker: tenant list + "Other" free text ----
  const OTHER = '__other__';
  let osListPromise = null;
  function osList(url) {
    if (!osListPromise) osListPromise = api(url).then((d) => d.items).catch(() => []);
    return osListPromise;
  }

  function setOsValue(picker, value) {
    const select = picker.querySelector('select');
    const other = picker.querySelector('[data-os-other]');
    const known = [...select.options].some((o) => o.value === value && o.value !== OTHER);
    if (!value) { select.value = ''; other.value = ''; other.hidden = true; return; }
    if (known) { select.value = value; other.value = ''; other.hidden = true; return; }
    select.value = OTHER; other.value = value; other.hidden = false;
  }

  function osValue(picker) {
    const select = picker.querySelector('select');
    return select.value === OTHER ? picker.querySelector('[data-os-other]').value.trim() : select.value;
  }

  async function initOsPicker(picker) {
    const select = picker.querySelector('select');
    const other = picker.querySelector('[data-os-other]');
    const names = await osList(picker.dataset.osApi);
    for (const name of names) select.append(el('option', name, { value: name }));
    select.append(el('option', 'Other…', { value: OTHER }));
    select.addEventListener('change', () => {
      other.hidden = select.value !== OTHER;
      if (!other.hidden) other.focus();
    });
    setOsValue(picker, picker.dataset.value || '');
  }

  function initOsPickers() {
    return Promise.all([...document.querySelectorAll('[data-os-picker]')].map(initOsPicker));
  }

  // ---- Generic module list + create ----
  function initModule() {
    const root = document.getElementById('module');
    if (!root) return;
    const columns = JSON.parse(root.dataset.columns);
    const idField = root.dataset.idField;
    const canReveal = root.dataset.canReveal === 'true';
    const detailBase = root.dataset.detailBase;
    let page = 1;
    let pages = 1;

    async function load() {
      showError('module-error');
      try {
        const data = await api(`${root.dataset.api}?page=${page}&limit=25`);
        pages = Math.max(data.pages, 1);
        document.getElementById('page-info').textContent = `Page ${data.page} of ${pages} · ${data.total} total`;
        const body = root.querySelector('tbody');
        body.replaceChildren();
        for (const item of data.items) {
          const tr = el('tr');
          columns.forEach((c, i) => {
            if (detailBase && i === 0) {
              const td = el('td');
              td.append(el('a', fmt(item[c]), { href: detailBase + encodeURIComponent(item[idField]) }));
              tr.append(td);
            } else {
              tr.append(el('td', c.endsWith('status') ? fmt(item[c]).replace(/_/g, ' ') : fmt(item[c])));
            }
          });
          const actions = el('td');
          if (detailBase) {
            actions.append(el('a', 'Details ›', { href: detailBase + encodeURIComponent(item[idField]), class: 'row-link' }));
          }
          if (canReveal) {
            const btn = el('button', 'Reveal', { type: 'button' });
            btn.addEventListener('click', () => reveal(item[idField], tr));
            actions.append(btn);
          }
          tr.append(actions);
          body.append(tr);
        }
      } catch (err) {
        showError('module-error', err.message);
      }
    }

    async function reveal(id, row) {
      const reason = window.prompt('Reason for revealing this credential (audited):');
      if (!reason) return;
      try {
        const secret = await api(`${root.dataset.api}/${encodeURIComponent(id)}/reveal`, { method: 'POST', json: { reason } });
        await navigator.clipboard.writeText(secret.password);
        const note = el('td', `Copied. Clipboard clears in ${secret.clipboard_ttl_seconds}s`);
        row.append(note);
        setTimeout(() => { navigator.clipboard.writeText('').catch(() => {}); note.remove(); },
          secret.clipboard_ttl_seconds * 1000);
      } catch (err) {
        showError('module-error', err.message);
      }
    }

    root.querySelector('[data-action="prev"]').addEventListener('click', () => { if (page > 1) { page -= 1; load(); } });
    root.querySelector('[data-action="next"]').addEventListener('click', () => { if (page < pages) { page += 1; load(); } });

    const form = document.getElementById('create-form');
    if (form) {
      form.addEventListener('submit', async (event) => {
        event.preventDefault();
        showError('create-error');
        const payload = {};
        try {
          for (const input of form.querySelectorAll('[name]')) {
            const type = input.dataset.type;
            if (type === 'checkbox') { payload[input.name] = input.checked; continue; }
            const value = type === 'os-select' ? osValue(input.closest('[data-os-picker]')) : input.value.trim();
            if (value === '') continue;
            if (type === 'number') payload[input.name] = Number(value);
            else if (type === 'json') payload[input.name] = JSON.parse(value);
            else if (type === 'datetime-local') payload[input.name] = new Date(value).toISOString();
            else payload[input.name] = value;
          }
          await api(form.dataset.api, { method: 'POST', json: payload });
          form.reset();
          for (const picker of form.querySelectorAll('[data-os-picker]')) setOsValue(picker, '');
          load();
        } catch (err) {
          showError('create-error', err.message);
        }
      });
    }
    load();
  }

  // ---- VM detail: general, security posture, mount points ----
  async function initVmDetail() {
    const form = document.getElementById('vm-detail');
    if (!form) return;
    const canWrite = form.dataset.canWrite === 'true';
    const mountBody = form.querySelector('#mounts tbody');
    const emptyNote = document.getElementById('mounts-empty');
    const status = document.getElementById('vm-status');
    const picker = form.querySelector('[data-os-picker]');
    const TEXT = ['hostname', 'ip_address', 'host_node', 'edr_product', 'av_product', 'siem_platform'];
    const NUM = ['vcpu', 'ram_gb', 'storage_gb'];
    const SELECT = ['status', 'edr_status', 'av_status'];

    function refreshEmpty() { emptyNote.hidden = mountBody.children.length > 0; }

    function addMountRow(m = {}) {
      const tr = el('tr');
      const cell = (input) => { const td = el('td'); td.append(input); return td; };
      const path = el('input', null, { 'data-k': 'path', maxlength: '1024', placeholder: '/data or D:\\', 'aria-label': 'Mount path', required: '' });
      path.value = m.path || '';
      const size = el('input', null, { 'data-k': 'size_gb', type: 'number', min: '0', 'aria-label': 'Size in GB' });
      size.value = m.size_gb ?? '';
      const fs = el('input', null, { 'data-k': 'filesystem', maxlength: '50', placeholder: 'xfs, ext4, NTFS…', 'aria-label': 'Filesystem' });
      fs.value = m.filesystem || '';
      tr.append(cell(path), cell(size), cell(fs));
      const actions = el('td');
      if (canWrite) {
        const rm = el('button', 'Remove', { type: 'button', class: 'link danger' });
        rm.addEventListener('click', () => { tr.remove(); refreshEmpty(); });
        actions.append(rm);
      }
      tr.append(actions);
      mountBody.append(tr);
      refreshEmpty();
      return path;
    }

    function fill(vm) {
      document.getElementById('vm-title').textContent = vm.hostname;
      document.title = `${vm.hostname} · myStock`;
      for (const k of [...TEXT, ...NUM, ...SELECT]) form.elements[k].value = vm[k] ?? '';
      form.elements.siem_integrated.checked = Boolean(vm.siem_integrated);
      setOsValue(picker, vm.os_name || '');
      mountBody.replaceChildren();
      for (const m of vm.mount_points || []) addMountRow(m);
      refreshEmpty();
    }

    function payload() {
      const out = {};
      for (const k of TEXT) out[k] = form.elements[k].value.trim() || null;
      out.hostname = form.elements.hostname.value.trim();
      for (const k of NUM) { const v = form.elements[k].value; out[k] = v === '' ? null : Number(v); }
      for (const k of SELECT) out[k] = form.elements[k].value || null;
      out.os_name = osValue(picker) || null;
      out.siem_integrated = form.elements.siem_integrated.checked;
      out.mount_points = [...mountBody.children].map((tr) => {
        const get = (k) => tr.querySelector(`[data-k="${k}"]`).value.trim();
        return { path: get('path'), size_gb: get('size_gb') === '' ? null : Number(get('size_gb')), filesystem: get('filesystem') || null };
      });
      return out;
    }

    const addBtn = document.getElementById('add-mount');
    if (addBtn) addBtn.addEventListener('click', () => addMountRow().focus());

    form.addEventListener('submit', async (event) => {
      event.preventDefault();
      showError('vm-error');
      status.textContent = 'Saving…';
      try {
        fill(await api(form.dataset.api, { method: 'PATCH', json: payload() }));
        status.textContent = `Saved ${new Date().toLocaleTimeString()}`;
      } catch (err) {
        status.textContent = '';
        showError('vm-error', err.message);
      }
    });

    try {
      const [vm] = await Promise.all([api(form.dataset.api), initOsPicker(picker)]);
      fill(vm);
      form.hidden = false;
    } catch (err) {
      showError('vm-error', err.message);
    }
  }

  // ---- Settings: VM operating systems list ----
  function initVmOsSettings() {
    const card = document.getElementById('vm-os-settings');
    if (!card) return;
    const form = document.getElementById('vm-os-form');
    const box = form.elements.items;
    const source = document.getElementById('vm-os-source');
    const status = document.getElementById('vm-os-status');
    function show(data) {
      box.value = data.items.join('\n');
      source.textContent = data.is_default ? 'Showing the built-in defaults; saving makes this list your own.' : '';
    }
    async function save(items) {
      showError('vm-os-error');
      try {
        show(await api(card.dataset.endpoint, { method: 'PUT', json: { items } }));
        if (status) status.textContent = `Saved ${new Date().toLocaleTimeString()}`;
      } catch (err) { showError('vm-os-error', err.message); }
    }
    form.addEventListener('submit', (event) => {
      event.preventDefault();
      save(box.value.split('\n').map((l) => l.trim()).filter(Boolean));
    });
    const reset = document.getElementById('vm-os-reset');
    if (reset) reset.addEventListener('click', () => save([]));
    api(card.dataset.endpoint).then(show).catch((err) => showError('vm-os-error', err.message));
  }

  // ---- Mailbox ----
  function initMailbox() {
    const table = document.getElementById('mail-list');
    if (!table) return;
    const status = document.getElementById('mail-status');
    async function load() {
      const data = await api(`${table.dataset.endpoint}?limit=50`);
      const body = table.querySelector('tbody');
      body.replaceChildren();
      for (const m of data.items) {
        const tr = el('tr');
        tr.append(el('td', m.direction), el('td', m.sender), el('td', m.subject),
          el('td', new Date(m.sent_received_at).toLocaleString()));
        body.append(tr);
      }
    }
    document.getElementById('sync-inbox').addEventListener('click', async () => {
      status.textContent = 'Syncing…';
      try {
        const result = await api('/api/v1/communications/emails/sync-inbox', { method: 'POST' });
        status.textContent = `Fetched ${result.fetched}, stored ${result.stored}`;
        load();
      } catch (err) { status.textContent = err.message; }
    });
    document.getElementById('compose-form').addEventListener('submit', async (event) => {
      event.preventDefault();
      showError('compose-error');
      try {
        await api('/api/v1/communications/emails/send', { method: 'POST', body: new FormData(event.target) });
        event.target.reset();
        load();
      } catch (err) { showError('compose-error', err.message); }
    });
    load().catch((err) => { status.textContent = err.message; });
  }

  // ---- Search ----
  async function initSearch() {
    const list = document.getElementById('search-results');
    if (!list || !list.dataset.q) return;
    try {
      const data = await api(`/api/v1/system/search?q=${encodeURIComponent(list.dataset.q)}`);
      if (!data.results.length) list.append(el('li', 'No results'));
      for (const r of data.results) {
        const li = el('li');
        const title = el('strong', r.title);
        if (r.module === 'procurement_records' && r.record_id) {
          const a = el('a', null, { href: `/modules/procurement?open=${encodeURIComponent(r.record_id)}` });
          a.append(title);
          li.append(a);
        } else li.append(title);
        li.append(el('span', ` · ${r.module}`), el('p', r.highlight, { class: 'muted' }));
        list.append(li);
      }
    } catch (err) { list.append(el('li', err.message)); }
  }

  // ---- Settings ----
  function initSettings() {
    const table = document.getElementById('settings');
    if (!table) return;
    async function load() {
      const data = await api(table.dataset.endpoint);
      const body = table.querySelector('tbody');
      body.replaceChildren();
      // AD, LDAP, SSO and SMTP have their own forms above; this table lists everything else.
      const formCategories = new Set(['auth_ad', 'auth_ldap', 'auth_sso', 'smtp']);
      for (const s of data.items.filter((item) => !formCategories.has(item.category))) {
        const tr = el('tr');
        tr.append(el('td', s.category), el('td', s.config_key), el('td', s.config_value), el('td', s.is_secret ? 'yes' : ''));
        body.append(tr);
      }
    }
    const form = document.getElementById('settings-form');
    if (form) {
      form.addEventListener('submit', async (event) => {
        event.preventDefault();
        showError('settings-error');
        const f = new FormData(form);
        const url = `/api/v1/system/settings/${encodeURIComponent(f.get('category'))}/${encodeURIComponent(f.get('key'))}`;
        try {
          await api(url, { method: 'PUT', json: { config_value: f.get('value'), is_secret: f.get('is_secret') === 'on' } });
          form.reset();
          load();
        } catch (err) { showError('settings-error', err.message); }
      });
    }
    load().catch((err) => showError('settings-error', err.message));
  }

  // ---- Dark / light mode (remembered for a year in a cookie the server reads) ----
  function initThemeToggle() {
    for (const btn of document.querySelectorAll('[data-theme-toggle]')) {
      btn.addEventListener('click', () => {
        const next = document.documentElement.dataset.theme === 'light' ? 'dark' : 'light';
        document.documentElement.dataset.theme = next;
        const meta = document.querySelector('meta[name="theme-color"]');
        if (meta) meta.content = next === 'light' ? '#f4f6fb' : '#070b16';
        const secure = window.location.protocol === 'https:' ? '; Secure' : '';
        document.cookie = `mystock_theme=${next}; Path=/; Max-Age=31536000; SameSite=Lax${secure}`;
        document.dispatchEvent(new CustomEvent('mystock:theme', { detail: next }));
      });
    }
  }

  document.addEventListener('DOMContentLoaded', () => {
    initThemeToggle();
    if (!document.getElementById('vm-detail')) initOsPickers();
    initModule();
    initVmDetail();
    initVmOsSettings();
    initMailbox();
    initSearch();
    initSettings();
  });
})();
