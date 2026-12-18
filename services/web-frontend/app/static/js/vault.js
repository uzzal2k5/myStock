'use strict';

// Vault Service screen: compact add form, compact saved-credentials list with copy-on-click,
// and a details dialog with show/hide password, Update and Delete.
// Plain-text passwords only come from the audited reveal endpoint, are kept in memory for the
// vault's clipboard TTL at most, and are never written to the DOM except into the dialog while shown.
// Runs on every visit to the page, also after partial navigation (nav.js); `scope` ends with the page.
window.myStock.page(function (scope) {
  const root = document.getElementById('vault');
  if (!root) return;
  const { api, el } = window.myStock;
  const API = root.dataset.api;
  const canReveal = root.dataset.canReveal === 'true';
  const MASK = '••••••••';

  const $ = (id) => document.getElementById(id);
  const icon = (name) => $(`icon-${name}`).content.firstElementChild.cloneNode(true);

  function showError(id, message) {
    const node = $(id);
    if (!node) return;
    node.textContent = message || '';
    node.hidden = !message;
  }

  // ---- toast + clipboard ----
  let toastTimer;
  function toast(message) {
    const t = $('vault-toast');
    t.textContent = message;
    t.hidden = false;
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => { t.hidden = true; }, 2600);
  }

  async function writeClipboard(text) {
    if (navigator.clipboard && window.isSecureContext) {
      await navigator.clipboard.writeText(text);
      return;
    }
    // Plain-HTTP fallback (e.g. a LAN address): copy through a temporary off-screen field.
    const area = el('textarea', null, { class: 'clip-buffer', 'aria-hidden': 'true', readonly: '' });
    area.value = text;
    document.body.append(area);
    area.select();
    const ok = document.execCommand('copy');
    area.remove();
    if (!ok) throw new Error('Copy is blocked by this browser');
  }

  async function copy(text, label, button) {
    try {
      await writeClipboard(text);
      toast(`${label} copied`);
      if (button) {
        button.classList.add('copied');
        setTimeout(() => button.classList.remove('copied'), 1200);
      }
    } catch (err) {
      toast(err.message || 'Copy failed');
    }
  }

  // ---- password reveal (audited) ----
  let lastReason = '';
  const reasonDialog = $('vault-reason');
  function askReason() {
    return new Promise((resolve) => {
      const form = $('vr-form');
      const input = form.elements.reason;
      input.value = lastReason;
      showError('vr-error');
      const done = (value) => {
        form.removeEventListener('submit', onSubmit);
        $('vr-cancel').removeEventListener('click', onCancel);
        reasonDialog.removeEventListener('cancel', onCancel);
        if (reasonDialog.open) reasonDialog.close();
        resolve(value);
      };
      const onSubmit = (event) => {
        event.preventDefault();
        const value = input.value.trim();
        if (value.length < 5) { showError('vr-error', 'Give a reason of at least 5 characters.'); return; }
        lastReason = value;
        done(value);
      };
      const onCancel = (event) => { if (event) event.preventDefault(); done(null); };
      form.addEventListener('submit', onSubmit);
      $('vr-cancel').addEventListener('click', onCancel);
      reasonDialog.addEventListener('cancel', onCancel);
      reasonDialog.showModal();
      if (lastReason) $('vr-ok').focus(); else input.focus();
    });
  }

  // vault_id -> { password, expires }; dropped after the vault's clipboard TTL.
  const revealed = new Map();
  async function revealPassword(id) {
    const cached = revealed.get(id);
    if (cached && cached.expires > Date.now()) return cached;
    const reason = await askReason();
    if (!reason) return null;
    const secret = await api(`${API}/${encodeURIComponent(id)}/reveal`, { method: 'POST', json: { reason } });
    const ttl = Math.max(Number(secret.clipboard_ttl_seconds) || 30, 5);
    const entry = { password: secret.password, ttl, expires: Date.now() + ttl * 1000 };
    revealed.set(id, entry);
    setTimeout(() => { if (revealed.get(id) === entry) { revealed.delete(id); onForget(id); } }, ttl * 1000);
    return entry;
  }

  let clipboardTimer;
  async function copyPassword(id, button) {
    try {
      const entry = await revealPassword(id);
      if (!entry) return;
      await writeClipboard(entry.password);
      toast(`Password copied. Clipboard clears in ${entry.ttl}s`);
      if (button) { button.classList.add('copied'); setTimeout(() => button.classList.remove('copied'), 1200); }
      clearTimeout(clipboardTimer);
      clipboardTimer = setTimeout(() => { writeClipboard('').catch(() => {}); }, entry.ttl * 1000);
    } catch (err) {
      toast(err.message || 'Could not copy the password');
    }
  }

  // ---- eye toggle on password inputs ----
  function setEye(button, shown) {
    button.replaceChildren(icon(shown ? 'eye-off' : 'eye'));
    const label = shown ? 'Hide password' : 'Show password';
    button.setAttribute('aria-label', label);
    button.title = label;
    button.setAttribute('aria-pressed', String(shown));
  }
  for (const btn of document.querySelectorAll('[data-pw-toggle]')) {
    const input = btn.parentElement.querySelector('input');
    btn.addEventListener('click', () => {
      const show = input.type === 'password';
      input.type = show ? 'text' : 'password';
      setEye(btn, show);
    });
  }
  function hidePasswordInputs(form) {
    for (const btn of form.querySelectorAll('[data-pw-toggle]')) {
      btn.parentElement.querySelector('input').type = 'password';
      setEye(btn, false);
    }
  }

  // ---- list ----
  let page = 1;
  let pages = 1;
  let query = '';
  const items = new Map();

  function copyCell(value, label, iconName, extraClass) {
    const text = value || '';
    if (!text) return el('span', '—', { class: `vi-cell is-empty ${extraClass || ''}` });
    const btn = el('button', null, { type: 'button', class: `vi-cell copyable ${extraClass || ''}`, title: `${text}\nClick to copy ${label.toLowerCase()}` });
    btn.append(icon(iconName), el('span', text, { class: 'vi-text' }), icon('copy'));
    btn.addEventListener('click', () => copy(text, label, btn));
    return btn;
  }

  function row(item) {
    const li = el('li', null, { class: 'vault-item' });
    const open = el('button', null, { type: 'button', class: 'vi-title', title: `${item.title}\nOpen details` });
    open.append(el('span', (item.title || '?').charAt(0).toUpperCase(), { class: 'vi-badge', 'aria-hidden': 'true' }),
      el('span', item.title, { class: 'vi-text' }));
    open.addEventListener('click', () => openDetail(item.vault_id));

    let pw;
    if (canReveal) {
      pw = el('button', null, { type: 'button', class: 'vi-cell copyable pw', title: 'Click to copy password (audited)' });
      pw.append(icon('key'), el('span', MASK, { class: 'vi-text' }), icon('copy'));
      pw.addEventListener('click', () => copyPassword(item.vault_id, pw));
    } else {
      pw = el('span', MASK, { class: 'vi-cell pw is-empty', title: 'You do not have permission to reveal passwords' });
    }
    const more = el('button', 'Details', { type: 'button', class: 'link vi-more' });
    more.addEventListener('click', () => openDetail(item.vault_id));

    li.append(open,
      copyCell(item.target_url, 'Target URL / IP', 'link', 'mono'),
      copyCell(item.username, 'Username', 'user', 'mono'),
      pw, more);
    return li;
  }

  async function load() {
    showError('module-error');
    try {
      const q = query ? `&q=${encodeURIComponent(query)}` : '';
      const data = await api(`${API}?page=${page}&limit=25${q}`);
      pages = Math.max(data.pages, 1);
      if (page > pages) { page = pages; return load(); }
      items.clear();
      const list = $('vault-items');
      list.replaceChildren(...data.items.map((item) => { items.set(item.vault_id, item); return row(item); }));
      $('vault-count').textContent = String(data.total);
      $('page-info').textContent = `Page ${data.page} of ${pages}`;
      root.querySelector('.vault-pager').hidden = pages <= 1;
      root.querySelector('.vault-cols').hidden = data.items.length === 0;
      const empty = $('vault-empty');
      empty.textContent = query ? 'No credentials match your search.' : 'No credentials yet.';
      empty.hidden = data.items.length > 0;
    } catch (err) {
      showError('module-error', err.message);
    }
    return undefined;
  }

  root.querySelector('[data-action="prev"]').addEventListener('click', () => { if (page > 1) { page -= 1; load(); } });
  root.querySelector('[data-action="next"]').addEventListener('click', () => { if (page < pages) { page += 1; load(); } });
  let searchTimer;
  $('vault-q').addEventListener('input', (event) => {
    clearTimeout(searchTimer);
    searchTimer = setTimeout(() => { query = event.target.value.trim(); page = 1; load(); }, 250);
  });

  // ---- add ----
  const createForm = $('vault-create');
  function formPayload(form, { keepBlankPassword }) {
    const out = {};
    for (const name of ['title', 'target_url', 'username', 'notes']) {
      const value = form.elements[name].value.trim();
      out[name] = value === '' ? null : value;
    }
    const password = form.elements.password.value;
    if (password !== '' || !keepBlankPassword) out.password = password;
    return out;
  }
  if (createForm) {
    createForm.addEventListener('submit', async (event) => {
      event.preventDefault();
      showError('create-error');
      const payload = formPayload(createForm, { keepBlankPassword: false });
      if (!payload.title) { showError('create-error', 'Title is required.'); createForm.elements.title.focus(); return; }
      if (!payload.password) { showError('create-error', 'Password is required.'); createForm.elements.password.focus(); return; }
      for (const k of Object.keys(payload)) if (payload[k] === null) delete payload[k];
      try {
        await api(API, { method: 'POST', json: payload });
        createForm.reset();
        hidePasswordInputs(createForm);
        $('create-status').textContent = `Saved “${payload.title}”`;
        setTimeout(() => { $('create-status').textContent = ''; }, 4000);
        page = 1;
        load();
        createForm.elements.title.focus();
      } catch (err) {
        showError('create-error', err.message);
      }
    });
    createForm.addEventListener('reset', () => { showError('create-error'); hidePasswordInputs(createForm); });
  }

  // ---- details dialog ----
  const dialog = $('vault-detail');
  const view = $('vd-view');
  const editForm = $('vd-edit-form');
  const eye = $('vd-eye');
  let current = null;
  let shown = false;

  function setShown(value) {
    shown = value;
    const entry = current && revealed.get(current.vault_id);
    $('vd-password').textContent = shown && entry ? entry.password : MASK;
    $('vd-password').classList.toggle('revealed', shown);
    if (eye) setEye(eye, shown);
  }

  // Called when a revealed password expires: mask it again.
  function onForget(id) { if (current && current.vault_id === id && shown) setShown(false); }

  function fillView(item) {
    $('vd-title').textContent = item.title;
    for (const node of view.querySelectorAll('[data-f]')) {
      const value = item[node.dataset.f];
      node.textContent = value || '—';
      node.classList.toggle('is-empty', !value);
    }
    for (const btn of view.querySelectorAll('[data-copy-f]')) btn.hidden = !item[btn.dataset.copyF];
    const stamp = (iso) => (window.myStockDates ? window.myStockDates.formatIso(iso) : new Date(iso).toLocaleString());
    const created = stamp(item.created_at);
    const updated = stamp(item.updated_at);
    $('vd-meta').textContent = `Created ${created} · Updated ${updated}`;
  }

  function showView() {
    view.hidden = false;
    if (editForm) editForm.hidden = true;
    $('vd-confirm').hidden = true;
    showError('vd-error');
  }

  async function openDetail(id) {
    showError('vd-error');
    current = items.get(id) || null;
    try {
      current = await api(`${API}/${encodeURIComponent(id)}`);
    } catch (err) {
      if (!current) { toast(err.message); return; }
    }
    fillView(current);
    showView();
    setShown(false);
    dialog.showModal();
  }

  dialog.addEventListener('close', () => { setShown(false); current = null; if (editForm) { editForm.reset(); hidePasswordInputs(editForm); } });

  for (const btn of view.querySelectorAll('[data-copy-f]')) {
    const labels = { title: 'Title', target_url: 'Target URL / IP', username: 'Username' };
    btn.addEventListener('click', () => { if (current) copy(current[btn.dataset.copyF] || '', labels[btn.dataset.copyF], btn); });
  }
  for (const node of view.querySelectorAll('.vd-value[data-f]:not(.notes)')) {
    node.classList.add('copyable');
    node.title = 'Click to copy';
    node.addEventListener('click', () => {
      const f = node.dataset.f;
      if (current && current[f]) copy(current[f], node.closest('dd').previousElementSibling.textContent, null);
    });
  }

  if (eye) {
    eye.addEventListener('click', async () => {
      if (!current) return;
      if (shown) { setShown(false); return; }
      try {
        const entry = await revealPassword(current.vault_id);
        if (entry) setShown(true);
      } catch (err) { showError('vd-error', err.message); }
    });
    $('vd-copy-pw').addEventListener('click', (event) => { if (current) copyPassword(current.vault_id, event.currentTarget); });
  }

  // Update
  const editBtn = $('vd-edit');
  if (editBtn && editForm) {
    editBtn.addEventListener('click', () => {
      for (const name of ['title', 'target_url', 'username', 'notes']) editForm.elements[name].value = current[name] || '';
      editForm.elements.password.value = '';
      hidePasswordInputs(editForm);
      view.hidden = true;
      editForm.hidden = false;
      showError('vd-error');
      editForm.elements.title.focus();
    });
    $('vd-edit-cancel').addEventListener('click', showView);
    editForm.addEventListener('submit', async (event) => {
      event.preventDefault();
      showError('vd-error');
      const payload = formPayload(editForm, { keepBlankPassword: true });
      if (!payload.title) { showError('vd-error', 'Title is required.'); return; }
      try {
        current = await api(`${API}/${encodeURIComponent(current.vault_id)}`, { method: 'PATCH', json: payload });
        if (payload.password) revealed.delete(current.vault_id);
        fillView(current);
        showView();
        setShown(false);
        toast('Credential updated');
        load();
      } catch (err) {
        showError('vd-error', err.message);
      }
    });
  }

  // Delete (confirmed inside the dialog)
  const delBtn = $('vd-delete');
  if (delBtn) {
    delBtn.addEventListener('click', () => {
      $('vd-confirm-name').textContent = current.title;
      $('vd-confirm').hidden = false;
      $('vd-delete-no').focus();
    });
    $('vd-delete-no').addEventListener('click', () => { $('vd-confirm').hidden = true; });
    $('vd-delete-yes').addEventListener('click', async () => {
      try {
        await api(`${API}/${encodeURIComponent(current.vault_id)}`, { method: 'DELETE' });
        revealed.delete(current.vault_id);
        const title = current.title;
        dialog.close();
        toast(`Deleted “${title}”`);
        load();
      } catch (err) {
        showError('vd-error', err.message);
      }
    });
  }

  load();
});
