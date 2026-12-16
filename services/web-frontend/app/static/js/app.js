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

  // ---- Dashboard (30s polling) ----
  function initDashboard() {
    const root = document.getElementById('dashboard');
    if (!root) return;
    const seconds = Number(root.dataset.pollSeconds) || 30;
    async function refresh() {
      try {
        const data = await api(root.dataset.endpoint);
        root.replaceChildren();
        for (const [key, value] of Object.entries(data)) {
          const tile = el('div', null, { class: 'tile' });
          tile.append(el('strong', value), el('span', key.replace(/_/g, ' ')));
          root.append(tile);
        }
        document.getElementById('dash-updated').textContent = `Updated ${new Date().toLocaleTimeString()}`;
      } catch (err) {
        document.getElementById('dash-updated').textContent = err.message;
      }
      const table = document.getElementById('expiring');
      try {
        const exp = await api(table.dataset.endpoint);
        const body = table.querySelector('tbody');
        body.replaceChildren();
        for (const item of exp.items) {
          const tr = el('tr');
          tr.append(el('td', item.kind), el('td', item.title), el('td', `${item.expiry_date} (${item.days_remaining} days)`));
          body.append(tr);
        }
      } catch { /* inventory permission may be missing; ignore */ }
    }
    refresh();
    setInterval(() => { if (!document.hidden) refresh(); }, seconds * 1000);
  }

  // ---- Generic module list + create ----
  function initModule() {
    const root = document.getElementById('module');
    if (!root) return;
    const columns = JSON.parse(root.dataset.columns);
    const idField = root.dataset.idField;
    const canReveal = root.dataset.canReveal === 'true';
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
          for (const c of columns) tr.append(el('td', fmt(item[c])));
          const actions = el('td');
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
            const value = input.value.trim();
            if (value === '') continue;
            if (type === 'number') payload[input.name] = Number(value);
            else if (type === 'json') payload[input.name] = JSON.parse(value);
            else if (type === 'datetime-local') payload[input.name] = new Date(value).toISOString();
            else payload[input.name] = value;
          }
          await api(form.dataset.api, { method: 'POST', json: payload });
          form.reset();
          load();
        } catch (err) {
          showError('create-error', err.message);
        }
      });
    }
    load();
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
        li.append(el('strong', r.title), el('span', ` · ${r.module}`), el('p', r.highlight, { class: 'muted' }));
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
      for (const s of data.items) {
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

  document.addEventListener('DOMContentLoaded', () => {
    initDashboard();
    initModule();
    initMailbox();
    initSearch();
    initSettings();
  });
})();
