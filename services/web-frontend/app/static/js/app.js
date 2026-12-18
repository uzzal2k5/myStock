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

  // ---- Page lifecycle (used by nav.js for partial navigation) ----
  // Page scripts register with myStock.page(init) instead of DOMContentLoaded. init runs once the page's
  // DOM is there, and again each time nav.js swaps that page in. It gets a context whose `signal` aborts
  // when the page is left: pass it to document/window listeners, and use page.every() for intervals,
  // so nothing from the previous page keeps running.
  const scriptKey = (src) => new URL(src, window.location.href).pathname;
  const CORE_KEY = document.currentScript ? scriptKey(document.currentScript.src) : '';
  const pageInits = new Map();
  let pageController = new AbortController();

  function pageContext() {
    const { signal } = pageController;
    return {
      signal,
      every(fn, ms) {
        const id = setInterval(fn, ms);
        signal.addEventListener('abort', () => clearInterval(id), { once: true });
        return id;
      },
      onLeave(fn) { signal.addEventListener('abort', fn, { once: true }); },
    };
  }

  function runInit(init) {
    try { init(pageContext()); } catch (err) { console.error(err); } // one broken widget must not stop the page
  }

  function page(init) {
    const script = document.currentScript;
    if (script && script.src) pageInits.set(scriptKey(script.src), init);
    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', () => runInit(init), { once: true });
    else runInit(init);
  }

  function loadScript(src) {
    return new Promise((resolve) => {
      const node = document.createElement('script');
      node.src = src;
      node.dataset.pageScript = '';
      // The script registers itself with page(), which runs it straight away.
      node.addEventListener('load', resolve, { once: true });
      node.addEventListener('error', resolve, { once: true });
      document.head.append(node);
    });
  }

  const lifecycle = {
    // Stop everything the current page started (intervals, global listeners, pending timers it owns).
    leave() { pageController.abort(); },
    // Start the new page: shared widgets first, then each page script in order (loaded once, re-run after).
    async enter(scripts) {
      pageController = new AbortController();
      if (pageInits.has(CORE_KEY)) runInit(pageInits.get(CORE_KEY));
      for (const src of scripts) {
        const key = scriptKey(src);
        if (pageInits.has(key)) runInit(pageInits.get(key));
        else await loadScript(src); // eslint-disable-line no-await-in-loop
      }
    },
  };

  // Shared with page scripts such as dashboard.js.
  window.myStock = { api, el, page, lifecycle };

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

  // ---- Shared split layout: collapsible "Add new" panel (left) + listing (right) ----
  // Markup: partials/split-add-start.ejs inside a [data-split] container. The panel starts collapsed
  // (a slim rail) so the listing gets the width; other scripts listen for "split:toggle".
  function initSplitPanels() {
    for (const root of document.querySelectorAll('[data-split]')) {
      const toggle = root.querySelector('[data-split-toggle]');
      if (!toggle) continue;
      const body = document.getElementById(toggle.getAttribute('aria-controls'));
      const set = (open) => {
        root.classList.toggle('collapsed', !open);
        toggle.setAttribute('aria-expanded', String(open));
        body.hidden = !open;
        root.dispatchEvent(new CustomEvent('split:toggle', { detail: { open } }));
        if (open) {
          const first = body.querySelector('input:not([type="hidden"]):not([disabled]), select:not([disabled]), textarea');
          if (first) first.focus({ preventScroll: true });
        }
      };
      toggle.addEventListener('click', () => set(root.classList.contains('collapsed')));
      root.splitPanel = { open: () => set(true), close: () => set(false) };
    }
  }

  let toastTimer = null;
  function toast(message) {
    const node = document.querySelector('.toast');
    if (!node) return;
    node.textContent = message;
    node.hidden = false;
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => { node.hidden = true; }, 2600);
  }

  // ---- Generic module: list, filters, create, details dialog (update / delete) ----
  const TONES = {
    running: 'ok', active: 'ok', done: 'ok', in_stock: 'ok',
    open: 'info', in_progress: 'info', provisioning: 'info', assigned: 'info', medium: 'info',
    suspended: 'warn', in_repair: 'warn', inactive: 'warn', high: 'warn',
    stopped: 'bad', blocked: 'bad', critical: 'bad',
    decommissioned: 'muted', cancelled: 'muted', retired: 'muted', disposed: 'muted', not_installed: 'muted', low: 'muted',
  };
  const PILL_COL = /(^|_)(status|priority)$/;
  const DUE_COLS = new Set(['expiry_date', 'warranty_expiry', 'due_date']);
  const WORDS = { ssl_tls: 'SSL/TLS', ip_address: 'IP address', os_name: 'OS name', vcpu: 'vCPU', ram_gb: 'RAM (GB)', storage_gb: 'Storage (GB)',
    teams: 'Microsoft Teams', google_meet: 'Google Meet', zoom: 'Zoom', slack: 'Slack', in_person: 'In person', join_url: 'Join link' };
  const words = (v) => WORDS[v] || String(v).replace(/_/g, ' ');
  const cap = (t) => t.charAt(0).toUpperCase() + t.slice(1);
  const DATE_RE = /^\d{4}-\d{2}-\d{2}$/;
  const DATETIME_RE = /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}/;

  function niceValue(v) {
    if (v === null || v === undefined || v === '') return '';
    if (typeof v === 'boolean') return v ? 'Yes' : 'No';
    if (typeof v === 'object') return JSON.stringify(v);
    const str = String(v);
    // Same format as the date-time picker fields (static/js/datetime-picker.js), so lists, details and forms match.
    const dates = window.myStockDates;
    if (DATE_RE.test(str)) return dates ? dates.format('date', str) : new Date(`${str}T00:00:00`).toLocaleDateString(undefined, { dateStyle: 'medium' });
    if (DATETIME_RE.test(str)) {
      const d = new Date(str);
      return dates ? dates.format('datetime', { y: d.getFullYear(), m: d.getMonth(), d: d.getDate(), h: d.getHours(), mi: d.getMinutes() })
        : d.toLocaleString(undefined, { dateStyle: 'medium', timeStyle: 'short' });
    }
    return str;
  }

  // Days until a date (negative = past); null when there is no date.
  function daysUntil(v) {
    if (!v) return null;
    const d = DATE_RE.test(v) ? new Date(`${v}T00:00:00`) : new Date(v);
    return Math.floor((d - new Date()) / 86400000);
  }

  function toLocalInput(iso) {
    if (!iso) return '';
    const d = new Date(iso);
    return new Date(d.getTime() - d.getTimezoneOffset() * 60000).toISOString().slice(0, 16);
  }

  function initModule() {
    const root = document.getElementById('module');
    if (!root) return;
    const columns = JSON.parse(root.dataset.columns);
    const optional = new Set(JSON.parse(root.dataset.optional || '[]'));
    const fields = JSON.parse(root.dataset.fields || '[]');
    const fieldBy = Object.fromEntries(fields.map((f) => [f.name, f]));
    const idField = root.dataset.idField;
    const detailBase = root.dataset.detailBase;
    const singular = root.dataset.singular;
    const chipsDef = root.dataset.chips ? JSON.parse(root.dataset.chips) : null;
    const api0 = root.dataset.api;
    const meId = root.dataset.meId;
    const q = document.getElementById('list-q');
    const filters = [...root.querySelectorAll('[data-filter]')];
    const icon = (name) => document.getElementById(`icon-${name}`).content.firstElementChild.cloneNode(true);
    let page = 1;
    let pages = 1;
    let chip = '';
    let items = [];

    // ---- people (task assignee) ----
    const nameCache = {};
    let peoplePromise = null;
    function people() {
      if (!peoplePromise) {
        peoplePromise = (root.dataset.peopleApi
          ? api(`${root.dataset.peopleApi}?limit=200`).then((d) => d.items.filter((u) => u.is_active !== false)
            .map((u) => ({ id: u.user_id, name: u.full_name || u.email })))
          : Promise.resolve([])).catch(() => []).then((list) => {
          for (const p of list) nameCache[p.id] = p.name;
          return list;
        });
      }
      return peoplePromise;
    }
    async function fillPeople(select, value) {
      const list = await people();
      if (!select.dataset.filled) {
        select.dataset.filled = '1';
        const seen = new Set();
        for (const p of list) {
          seen.add(p.id);
          select.append(el('option', p.id === meId ? `${p.name} (me)` : p.name, { value: p.id }));
        }
        if (meId && !seen.has(meId)) select.append(el('option', `${root.dataset.meEmail} (me)`, { value: meId }));
      }
      if (value && ![...select.options].some((o) => o.value === value)) select.append(el('option', 'Current assignee', { value }));
      select.value = value || '';
    }
    function personName(id) {
      if (!id) return '';
      if (id === meId) return nameCache[id] ? `${nameCache[id]} (me)` : 'Me';
      return nameCache[id] || `User ${id.slice(0, 8)}`;
    }

    // ---- list ----
    function cell(item, c, i) {
      const td = el('td');
      const raw = item[c];
      if (i === 0) {
        const label = niceValue(raw) || '(untitled)';
        const node = detailBase
          ? el('a', label, { href: detailBase + encodeURIComponent(item[idField]), class: 'row-title' })
          : el('button', label, { type: 'button', class: 'row-title' });
        if (!detailBase) node.addEventListener('click', () => openRecord(item));
        td.append(node);
        if (item.description && c === 'title') td.append(el('span', item.description, { class: 'row-sub' }));
        return td;
      }
      if (raw === null || raw === undefined || raw === '') { td.append(el('span', '—', { class: 'muted' })); return td; }
      if (PILL_COL.test(c) || c === 'item_type' || c === 'record_type') {
        td.append(el('span', words(raw), { class: `status-pill ${TONES[raw] || 'muted'}` }));
        return td;
      }
      if (c === 'assigned_to') {
        const span = el('span', personName(raw), { class: 'row-person' });
        span.prepend(icon('user'));
        td.append(span);
        return td;
      }
      td.textContent = c === 'category' || c === 'platform' ? words(raw) : niceValue(raw);
      if (DUE_COLS.has(c) && !['done', 'cancelled'].includes(item.status)) {
        const days = daysUntil(raw);
        if (days !== null && days < 0) td.classList.add('due-bad');
        else if (days !== null && days <= 30) td.classList.add('due-warn');
        if (days !== null && days <= 30) td.title = days < 0 ? `${-days} day(s) ago` : `in ${days} day(s)`;
      }
      if (typeof raw === 'number' || /^\d+(\.\d+)?$/.test(String(raw))) td.classList.add('num');
      return td;
    }

    function query(extra) {
      const params = new URLSearchParams({ page: String(page), limit: '25' });
      if (q && q.value.trim()) params.set('q', q.value.trim());
      for (const f of filters) if (f.value) params.set(f.dataset.filter, f.value);
      if (chipsDef && chip) params.set(chipsDef.name, chip);
      for (const [k, v] of Object.entries(extra || {})) { if (v === null) params.delete(k); else params.set(k, v); }
      return `${api0}?${params}`;
    }

    async function load() {
      showError('module-error');
      try {
        const data = await api(query());
        await people();
        items = data.items;
        pages = Math.max(data.pages, 1);
        document.getElementById('page-info').textContent = `Page ${data.page} of ${pages}`;
        document.getElementById('list-count').textContent = String(data.total);
        const body = root.querySelector('tbody');
        body.replaceChildren();
        for (const item of items) {
          const tr = el('tr');
          columns.forEach((c, i) => {
            const td = cell(item, c, i);
            if (optional.has(c)) td.classList.add('col-opt');
            tr.append(td);
          });
          const actions = el('td', null, { class: 'act' });
          if (detailBase) actions.append(el('a', 'Details', { href: detailBase + encodeURIComponent(item[idField]), class: 'row-more' }));
          else {
            const more = el('button', 'Details', { type: 'button', class: 'link row-more' });
            more.addEventListener('click', () => openRecord(item));
            actions.append(more);
          }
          tr.append(actions);
          body.append(tr);
        }
        const filtered = (q && q.value.trim()) || filters.some((f) => f.value) || chip;
        const empty = document.getElementById('list-empty');
        empty.textContent = filtered ? 'Nothing matches these filters.' : `No ${singular}s yet.`;
        empty.hidden = items.length > 0;
        root.querySelector('.list-pager').hidden = pages <= 1;
      } catch (err) {
        showError('module-error', err.message);
      }
    }

    async function loadChips() {
      const list = document.getElementById('list-chips');
      if (!chipsDef || !list) return;
      const values = ['', ...chipsDef.options];
      const totals = await Promise.all(values.map((v) => api(query({ page: '1', limit: '1', [chipsDef.name]: v || null }))
        .then((d) => d.total).catch(() => null)));
      list.replaceChildren();
      values.forEach((v, i) => {
        const li = el('li');
        const b = el('button', v ? words(v) : 'All', { type: 'button', class: `stage ${v ? TONES[v] || 'muted' : 'info'}${chip === v ? ' on' : ''}`, 'aria-pressed': String(chip === v) });
        b.prepend(el('b', totals[i] === null ? '–' : totals[i]));
        b.addEventListener('click', () => { chip = v; page = 1; loadChips(); load(); });
        li.append(b);
        list.append(li);
      });
    }

    let timer = null;
    if (q) q.addEventListener('input', () => { clearTimeout(timer); timer = setTimeout(() => { page = 1; load(); loadChips(); }, 250); });
    for (const f of filters) f.addEventListener('change', () => { page = 1; load(); loadChips(); });
    root.querySelector('[data-action="prev"]').addEventListener('click', () => { if (page > 1) { page -= 1; load(); } });
    root.querySelector('[data-action="next"]').addEventListener('click', () => { if (page < pages) { page += 1; load(); } });

    // ---- reading form values (create + update share field types) ----
    function inputValue(input) {
      const type = input.dataset.type;
      if (type === 'checkbox') return input.checked;
      if (type === 'os-select') return osValue(input.closest('[data-os-picker]'));
      return input.value.trim();
    }
    function typed(type, value) {
      if (type === 'number') return Number(value);
      if (type === 'json') return JSON.parse(value);
      if (type === 'datetime-local') return new Date(value).toISOString();
      return value;
    }
    // The record's value as the form shows it, to tell which fields changed.
    function formValue(f, raw) {
      if (f.type === 'checkbox') return Boolean(raw);
      if (raw === null || raw === undefined) return '';
      if (f.type === 'datetime-local') return toLocalInput(raw);
      if (f.type === 'date') return String(raw).slice(0, 10);
      if (f.type === 'json') return JSON.stringify(raw);
      return String(raw);
    }

    const form = document.getElementById('create-form');
    if (form) {
      root.addEventListener('split:toggle', (e) => {
        if (e.detail.open) for (const s of form.querySelectorAll('select[data-people]')) fillPeople(s, '');
      });
      form.addEventListener('reset', () => {
        setTimeout(() => { for (const picker of form.querySelectorAll('[data-os-picker]')) setOsValue(picker, ''); }, 0);
      });
      form.addEventListener('submit', async (event) => {
        event.preventDefault();
        showError('create-error');
        if (!form.reportValidity()) return;
        const payload = {};
        try {
          for (const input of form.querySelectorAll('[name]')) {
            const value = inputValue(input);
            if (value === '') continue;
            payload[input.name] = typeof value === 'boolean' ? value : typed(input.dataset.type, value);
          }
          await api(form.dataset.api, { method: 'POST', json: payload });
          form.reset();
          document.getElementById('create-status').textContent = `Saved ${new Date().toLocaleTimeString()}`;
          toast(`${singular.charAt(0).toUpperCase()}${singular.slice(1)} saved`);
          page = 1;
          load();
          loadChips();
        } catch (err) {
          showError('create-error', err.message);
        }
      });
    }

    // ---- details dialog ----
    const dialog = document.getElementById('record-dialog');
    let current = null;
    function view(item) {
      current = item;
      const title = item[columns[0]];
      document.getElementById('rd-title').textContent = niceValue(title) || singular;
      const dl = document.getElementById('rd-fields');
      dl.replaceChildren();
      const names = [...fields.filter((f) => !f.transient).map((f) => f.name), ...columns.filter((c) => !fieldBy[c])];
      for (const name of names) {
        const f = fieldBy[name] || { name };
        let text;
        if (f.type === 'password') text = item[`has_${name}`] ? 'Saved (encrypted)' : '';
        else if (f.type === 'person' || name === 'assigned_to') text = personName(item[name]);
        else if (PILL_COL.test(name) || f.type === 'select') text = item[name] ? words(item[name]) : '';
        else text = niceValue(item[name]);
        dl.append(el('dt', f.label || cap(words(name))));
        const dd = el('dd');
        if (f.type === 'url' && /^https:\/\//.test(text)) {
          dd.append(el('a', text, { href: text, target: '_blank', rel: 'noopener noreferrer', class: 'vd-value' }));
          dl.append(dd);
          continue;
        }
        dd.append(el('span', text || '—', { class: `vd-value${text ? '' : ' is-empty'}${f.type === 'textarea' ? ' notes' : ''}` }));
        dl.append(dd);
      }
      const meta = [];
      if (item.created_at) meta.push(`Added ${niceValue(item.created_at)}`);
      if (item.updated_at && item.updated_at !== item.created_at) meta.push(`updated ${niceValue(item.updated_at)}`);
      document.getElementById('rd-meta').textContent = meta.join(' · ');
      document.getElementById('rd-view').hidden = false;
      const editForm = document.getElementById('rd-edit-form');
      if (editForm) editForm.hidden = true;
      document.getElementById('rd-confirm').hidden = true;
      const discard = document.getElementById('rd-discard');
      if (discard) discard.hidden = true;
      showError('rd-error');
      if (root.dataset.history === 'true') loadHistory(item);
    }

    // ---- status history and comments (tasks) ----
    async function loadHistory(item) {
      const list = document.getElementById('rd-history');
      const empty = document.getElementById('rd-history-empty');
      if (!list) return;
      list.replaceChildren(el('li', 'Loading…', { class: 'muted' }));
      try {
        const data = await api(`${api0}/${encodeURIComponent(item[idField])}/history`);
        if (current !== item) return;
        list.replaceChildren();
        for (const e of data.items) list.append(historyEntry(e));
        empty.hidden = data.items.length > 0;
      } catch (err) {
        list.replaceChildren(el('li', err.message, { class: 'error' }));
      }
    }
    function pill(value) { return el('span', words(value), { class: `status-pill ${TONES[value] || 'muted'}` }); }
    function historyEntry(e) {
      const li = el('li', null, { class: `h-${e.action}` });
      const head = el('div', null, { class: 'h-head' });
      if (e.action === 'created') head.append(el('strong', 'Created'), document.createTextNode(' as '), pill(e.to_status));
      else if (e.action === 'status_changed') head.append(pill(e.from_status), el('span', '→', { class: 'h-arrow', 'aria-label': 'changed to' }), pill(e.to_status));
      else head.append(el('strong', e.action === 'commented' ? 'Comment' : 'Updated'));
      li.append(head);
      const other = Object.entries(e.changes || {}).filter(([k]) => e.action !== 'created' && k !== 'status');
      if (other.length) {
        li.append(el('div', other.map(([k, c]) => {
          const show = (v) => (k === 'assigned_to' ? (personName(v) || 'nobody') : (niceValue(v) || '—'));
          return `${cap(words(k))}: ${show(c.from)} → ${show(c.to)}`;
        }).join(' · '), { class: 'h-changes muted small' }));
      }
      if (e.comment) li.append(el('blockquote', e.comment, { class: 'h-comment' }));
      li.append(el('div', `${e.actor_email || 'system'} · ${niceValue(e.created_at)}`, { class: 'h-meta muted small' }));
      return li;
    }
    function openRecord(item) {
      if (!dialog) return;
      view(item);
      dialog.showModal();
    }

    if (dialog) {
      const editForm = document.getElementById('rd-edit-form');
      const editBtn = document.getElementById('rd-edit');
      const discard = document.getElementById('rd-discard');

      // ---- closing: Close buttons, the header X and Escape; unsaved edits ask first ----
      let snapshot = null; // the edit form's values when it was filled
      const formState = () => [...editForm.elements]
        .filter((e) => e.matches('input, select, textarea') && e.type !== 'submit')
        .map((e) => (e.type === 'checkbox' ? String(e.checked) : e.value)).join('\u0001');
      const dirty = () => Boolean(editForm && !editForm.hidden && snapshot !== null && formState() !== snapshot);
      let afterDiscard = null;
      function leave(then) {
        if (!dirty()) { then(); return; }
        afterDiscard = then;
        discard.hidden = false;
        document.getElementById('rd-discard-no').focus();
      }
      const closeDialog = () => { snapshot = null; dialog.close(); };
      for (const b of dialog.querySelectorAll('[data-rd-close]')) {
        b.addEventListener('click', (event) => { event.preventDefault(); leave(closeDialog); });
      }
      dialog.addEventListener('cancel', (event) => {
        if (!dirty()) return;
        event.preventDefault();
        leave(closeDialog);
      });
      dialog.addEventListener('close', () => { snapshot = null; if (discard) discard.hidden = true; });
      if (discard) {
        document.getElementById('rd-discard-yes').addEventListener('click', () => {
          discard.hidden = true;
          snapshot = null;
          const then = afterDiscard;
          afterDiscard = null;
          if (then) then();
        });
        document.getElementById('rd-discard-no').addEventListener('click', () => {
          discard.hidden = true;
          afterDiscard = null;
          const first = editForm.querySelector('input:not([disabled]):not([hidden]), select:not([disabled]), textarea');
          if (first) first.focus();
        });
      }
      if (editBtn && editForm) {
        editBtn.addEventListener('click', async () => {
          for (const f of fields) {
            const input = editForm.elements[f.name];
            if (!input) continue;
            if (f.type === 'checkbox') input.checked = Boolean(current[f.name]);
            else if (f.type === 'password' || f.transient) input.value = '';
            else if (f.type === 'person') await fillPeople(input, current[f.name] || '');
            else if (f.type === 'os-select') setOsValue(input.closest('[data-os-picker]'), current[f.name] || '');
            else input.value = formValue(f, current[f.name]);
          }
          document.getElementById('rd-view').hidden = true;
          editForm.hidden = false;
          snapshot = formState();
          const first = editForm.querySelector('input:not([disabled]), select:not([disabled]), textarea');
          if (first) first.focus();
        });
        document.getElementById('rd-edit-cancel').addEventListener('click', () => leave(() => { snapshot = null; view(current); }));
        editForm.addEventListener('submit', async (event) => {
          event.preventDefault();
          showError('rd-error');
          if (!editForm.reportValidity()) return;
          const payload = {};
          try {
            for (const f of fields) {
              const input = editForm.elements[f.name];
              if (!input || f.fixed) continue;
              const value = inputValue(input);
              if (f.type === 'password' || f.transient) { if (value) payload[f.name] = value; continue; }
              if (value === formValue(f, current[f.name])) continue;
              payload[f.name] = typeof value === 'boolean' ? value : (value === '' ? null : typed(f.type, value));
            }
            if (!Object.keys(payload).length) { snapshot = null; view(current); return; }
            const saved = await api(`${api0}/${encodeURIComponent(current[idField])}`, { method: 'PATCH', json: payload });
            snapshot = null;
            view(saved);
            toast('Changes saved');
            load();
            loadChips();
          } catch (err) { showError('rd-error', err.message); }
        });
      }
      const del = document.getElementById('rd-delete');
      if (del) {
        del.addEventListener('click', () => {
          document.getElementById('rd-confirm-name').textContent = niceValue(current[columns[0]]);
          document.getElementById('rd-confirm').hidden = false;
        });
        document.getElementById('rd-delete-no').addEventListener('click', () => { document.getElementById('rd-confirm').hidden = true; });
        document.getElementById('rd-delete-yes').addEventListener('click', async () => {
          showError('rd-error');
          try {
            await api(`${api0}/${encodeURIComponent(current[idField])}`, { method: 'DELETE' });
            dialog.close();
            toast(`${niceValue(current[columns[0]])} deleted`);
            load();
            loadChips();
          } catch (err) { showError('rd-error', err.message); }
        });
      }
    }

    load();
    loadChips();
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
      const own = (c) => formCategories.has(c) || c.startsWith('meeting_');
      for (const s of data.items.filter((item) => !own(item.category))) {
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

  // The theme toggle lives in the header, which stays put during partial navigation: wire it once.
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', initThemeToggle, { once: true });
  else initThemeToggle();

  // Everything inside the page body is set up again for each page shown.
  page(() => {
    osListPromise = null; // the OS list may have been edited in Settings since the last page
    if (!document.getElementById('vm-detail')) initOsPickers();
    initSplitPanels();
    initModule();
    initVmDetail();
    initSearch();
    initSettings();
  });
})();
