'use strict';

// Vault Service screen: compact add form (Global/Private type, Share with), compact saved-credentials
// list with copy-on-click, and a details dialog with show/hide password, sharing, Update and Delete.
// Plain-text passwords only come from the audited reveal endpoint, are kept in memory for the
// vault's clipboard TTL at most, and are never written to the DOM except into the dialog while shown.
// What each person may do comes from the API (item.access, username_masked): the Vault Service
// enforces it, this screen only hides buttons that would be refused.
// Runs on every visit to the page, also after partial navigation (nav.js); `scope` ends with the page.
window.myStock.page(function (scope) {
  const root = document.getElementById('vault');
  if (!root) return;
  const { api, el } = window.myStock;
  const API = root.dataset.api;
  const canReveal = root.dataset.canReveal === 'true';
  const RECIPIENTS = root.dataset.recipientsApi;
  const MASK = '••••••••';
  const TYPE_LABEL = { global: 'Global', private: 'Private' };
  const TYPE_HINT = {
    global: 'Everyone in your organisation sees it. Tenant Users see it with the username and password hidden.',
    private: 'Only you, the people you share it with, and Tenant Administrators can see it.',
  };
  const access = (item) => item.access || {};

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

  // vault_id -> { password, reason, expires }; dropped after the vault's clipboard TTL.
  // purpose 'copy' is recorded as a password copy; a copy is always sent to the vault (re-using the
  // reason just given) so the audit log has every copy, even of a password already shown.
  const revealed = new Map();
  async function revealPassword(id, purpose = 'reveal') {
    const cached = revealed.get(id);
    const fresh = cached && cached.expires > Date.now();
    if (fresh && purpose === 'reveal') return cached;
    const reason = fresh ? cached.reason : await askReason();
    if (!reason) return null;
    const secret = await api(`${API}/${encodeURIComponent(id)}/reveal`, { method: 'POST', json: { reason, purpose } });
    const ttl = Math.max(Number(secret.clipboard_ttl_seconds) || 30, 5);
    const entry = { password: secret.password, reason, ttl, expires: Date.now() + ttl * 1000 };
    revealed.set(id, entry);
    setTimeout(() => { if (revealed.get(id) === entry) { revealed.delete(id); onForget(id); } }, ttl * 1000);
    return entry;
  }

  let clipboardTimer;
  async function copyPassword(id, button) {
    try {
      const entry = await revealPassword(id, 'copy');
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
  let typeFilter = '';
  const items = new Map();

  function copyCell(value, label, iconName, extraClass) {
    const text = value || '';
    if (!text) return el('span', '—', { class: `vi-cell is-empty ${extraClass || ''}` });
    const btn = el('button', null, { type: 'button', class: `vi-cell copyable ${extraClass || ''}`, title: `${text}\nClick to copy ${label.toLowerCase()}` });
    btn.append(icon(iconName), el('span', text, { class: 'vi-text' }), icon('copy'));
    btn.addEventListener('click', () => copy(text, label, btn));
    return btn;
  }

  function typeMark(item) {
    const kind = item.credential_type === 'global' ? 'global' : 'private';
    const label = `${TYPE_LABEL[kind]} credential${item.shared_with_me ? ', shared with you' : ''}`;
    const mark = el('span', null, { class: `type-mark t-${kind}`, title: label, role: 'img', 'aria-label': label });
    mark.append(icon(kind === 'global' ? 'globe' : 'lock'));
    if (item.shared_with_me) mark.append(icon('share'));
    return mark;
  }

  function maskedCell(iconName, why) {
    const span = el('span', null, { class: 'vi-cell is-masked mono', title: why });
    span.append(icon(iconName), el('span', MASK, { class: 'vi-text' }));
    return span;
  }

  function row(item) {
    const li = el('li', null, { class: `vault-item t-${item.credential_type}` });
    const open = el('button', null, { type: 'button', class: 'vi-title', title: `${item.title}\nOpen details` });
    open.append(el('span', (item.title || '?').charAt(0).toUpperCase(), { class: 'vi-badge', 'aria-hidden': 'true' }),
      el('span', item.title, { class: 'vi-text' }), typeMark(item));
    open.addEventListener('click', () => openDetail(item.vault_id));

    let pw;
    if (canReveal && access(item).can_copy) {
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
      item.username_masked ? maskedCell('user', 'Your role cannot see usernames')
        : copyCell(item.username, 'Username', 'user', 'mono'),
      pw, more);
    return li;
  }

  async function load() {
    showError('module-error');
    try {
      const q = (query ? `&q=${encodeURIComponent(query)}` : '')
        + (typeFilter ? `&credential_type=${typeFilter}` : '');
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
      empty.textContent = query || typeFilter ? 'No credentials match your search.' : 'No credentials yet.';
      empty.hidden = data.items.length > 0;
    } catch (err) {
      showError('module-error', err.message);
    }
    return undefined;
  }

  root.querySelector('[data-action="prev"]').addEventListener('click', () => { if (page > 1) { page -= 1; load(); } });
  root.querySelector('[data-action="next"]').addEventListener('click', () => { if (page < pages) { page += 1; load(); } });
  for (const chip of root.querySelectorAll('[data-type-filter]')) {
    chip.addEventListener('click', () => {
      typeFilter = chip.dataset.typeFilter;
      for (const c of root.querySelectorAll('[data-type-filter]')) {
        c.classList.toggle('on', c === chip);
        c.setAttribute('aria-pressed', String(c === chip));
      }
      page = 1;
      load();
    });
  }
  let searchTimer;
  $('vault-q').addEventListener('input', (event) => {
    clearTimeout(searchTimer);
    searchTimer = setTimeout(() => { query = event.target.value.trim(); page = 1; load(); }, 250);
  });

  // ---- people picker (Share with) ----
  let recipientsPromise = null;
  function recipients() {
    if (!RECIPIENTS) return Promise.resolve([]);
    if (!recipientsPromise) {
      recipientsPromise = api(RECIPIENTS).catch((err) => { recipientsPromise = null; throw err; });
    }
    return recipientsPromise;
  }

  // Wires a [data-people-picker]; returns { selected(), clear(), exclude(ids) }.
  function peoplePicker(node) {
    const input = node.querySelector('[data-pp-input]');
    const results = node.querySelector('[data-pp-results]');
    const chips = node.querySelector('[data-pp-chips]');
    const chosen = new Map();
    let excluded = new Set();
    let active = -1;

    function renderChips() {
      chips.replaceChildren(...[...chosen.values()].map((p) => {
        const li = el('li', null, { class: 'pp-chip' });
        const remove = el('button', null, { type: 'button', class: 'icon-btn', 'aria-label': `Remove ${p.name}`, title: 'Remove' });
        remove.append(icon('close'));
        remove.addEventListener('click', () => { chosen.delete(p.user_id); renderChips(); input.focus(); });
        li.append(el('span', p.name, { title: p.email }), remove);
        return li;
      }));
    }
    function close() { results.hidden = true; input.setAttribute('aria-expanded', 'false'); active = -1; }
    function pick(p) { chosen.set(p.user_id, p); renderChips(); input.value = ''; close(); input.focus(); }
    async function show() {
      let people;
      try { people = await recipients(); } catch (err) { toast(err.message); return; }
      const term = input.value.trim().toLowerCase();
      const matches = people.filter((p) => !chosen.has(p.user_id) && !excluded.has(p.user_id)
        && (!term || `${p.name} ${p.email}`.toLowerCase().includes(term))).slice(0, 8);
      active = -1;
      results.replaceChildren(...(matches.length ? matches.map((p, i) => {
        const li = el('li', null, { role: 'option', id: `${node.id}-opt-${i}`, class: 'pp-option' });
        li.append(el('strong', p.name), el('span', p.email, { class: 'muted small' }));
        li.addEventListener('mousedown', (event) => { event.preventDefault(); pick(p); });
        li.person = p;
        return li;
      }) : [el('li', term ? 'Nobody matches.' : 'Nobody else to share with.', { class: 'muted small pp-none' })]));
      results.hidden = false;
      input.setAttribute('aria-expanded', 'true');
    }
    function highlight(step) {
      const options = [...results.querySelectorAll('.pp-option')];
      if (!options.length) return;
      active = (active + step + options.length) % options.length;
      options.forEach((o, i) => o.classList.toggle('on', i === active));
      input.setAttribute('aria-activedescendant', options[active].id);
    }
    input.addEventListener('focus', show);
    input.addEventListener('input', show);
    input.addEventListener('blur', () => setTimeout(close, 120));
    input.addEventListener('keydown', (event) => {
      if (event.key === 'ArrowDown') { event.preventDefault(); if (results.hidden) show(); else highlight(1); }
      else if (event.key === 'ArrowUp') { event.preventDefault(); highlight(-1); }
      else if (event.key === 'Enter') {
        const option = results.querySelectorAll('.pp-option')[active];
        if (!results.hidden && option) { event.preventDefault(); pick(option.person); }
      } else if (event.key === 'Escape' && !results.hidden) { event.preventDefault(); event.stopPropagation(); close(); }
    });
    return {
      selected: () => [...chosen.keys()],
      clear: () => { chosen.clear(); renderChips(); input.value = ''; close(); },
      exclude: (ids) => { excluded = new Set(ids); },
    };
  }

  // Credential type select: hint text, and the Share with field only for Private credentials.
  function wireType(form, shareField) {
    const select = form.querySelector('[data-cred-type]');
    const hint = form.querySelector('[data-type-hint]');
    const sync = () => {
      hint.textContent = TYPE_HINT[select.value];
      if (shareField) shareField.hidden = select.value !== 'private' || !RECIPIENTS;
    };
    select.addEventListener('change', sync);
    sync();
    return sync;
  }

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
    out.credential_type = form.elements.credential_type.value;
    return out;
  }
  if (createForm) {
    const shareField = createForm.querySelector('[data-share-field]');
    const createShare = peoplePicker($('create-share'));
    const syncCreateType = wireType(createForm, shareField);
    createForm.addEventListener('submit', async (event) => {
      event.preventDefault();
      showError('create-error');
      const payload = formPayload(createForm, { keepBlankPassword: false });
      if (!payload.title) { showError('create-error', 'Title is required.'); createForm.elements.title.focus(); return; }
      if (!payload.password) { showError('create-error', 'Password is required.'); createForm.elements.password.focus(); return; }
      for (const k of Object.keys(payload)) if (payload[k] === null) delete payload[k];
      if (payload.credential_type === 'private') {
        const shareWith = createShare.selected();
        if (shareWith.length) payload.share_with = shareWith;
      }
      try {
        await api(API, { method: 'POST', json: payload });
        createForm.reset();
        createShare.clear();
        syncCreateType();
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
    createForm.addEventListener('reset', () => {
      showError('create-error');
      hidePasswordInputs(createForm);
      createShare.clear();
      setTimeout(syncCreateType);
    });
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
    const userNode = view.querySelector('[data-f="username"]');
    if (item.username_masked) {
      userNode.textContent = MASK;
      userNode.classList.add('is-empty');
      userNode.title = 'Your role cannot see usernames';
    } else userNode.removeAttribute('title');
    view.querySelector('[data-copy-f="username"]').hidden = !item.username || item.username_masked;

    const kind = item.credential_type === 'global' ? 'global' : 'private';
    const typeNode = $('vd-type');
    typeNode.replaceChildren(typeMark(item), el('span', TYPE_LABEL[kind]));
    typeNode.className = `vd-value t-${kind}`;
    let how;
    if (kind === 'global') how = 'Everyone in your organisation can see this record.';
    else if (item.is_owner) how = 'Private: you own it.';
    else if (item.shared_with_me) how = 'Private: shared with you.';
    else how = 'Private: you can see it as a Tenant Administrator.';
    const a = access(item);
    if (!a.can_reveal) how += ' Your role cannot reveal or copy its username and password.';
    else if (!a.can_edit) how += ' You can reveal and copy it, but only its owner or a Tenant Administrator can change it.';
    $('vd-access').textContent = how;

    for (const id of ['vd-eye', 'vd-copy-pw']) if ($(id)) $(id).hidden = !a.can_reveal;
    if ($('vd-edit')) $('vd-edit').hidden = !a.can_edit;
    if ($('vd-delete')) $('vd-delete').hidden = !a.can_delete;
    fillSharing(item);

    const stamp = (iso) => (window.myStockDates ? window.myStockDates.formatIso(iso) : new Date(iso).toLocaleString());
    const created = stamp(item.created_at);
    const updated = stamp(item.updated_at);
    $('vd-meta').textContent = `Created ${created} · Updated ${updated}`;
  }

  // ---- sharing (owners and Tenant Administrators, Private credentials) ----
  const detailShare = $('detail-share') ? peoplePicker($('detail-share')) : null;
  function fillSharing(item) {
    const section = $('vd-sharing');
    const manage = Boolean(access(item).can_share);
    const shares = item.shared_with || [];
    section.hidden = !(manage || shares.length);
    $('vd-share-add').hidden = !manage || !detailShare;
    $('vd-share-empty').hidden = shares.length > 0;
    $('vd-share-list').replaceChildren(...shares.map((s) => {
      const li = el('li', null, { class: 'share-row' });
      li.append(icon('user'), el('span', s.name || 'Member', { class: 'share-name' }));
      if (manage) {
        const revoke = el('button', 'Revoke', { type: 'button', class: 'link danger-link', 'aria-label': `Stop sharing with ${s.name || 'this member'}` });
        revoke.addEventListener('click', async () => {
          try {
            current = await api(`${API}/${encodeURIComponent(item.vault_id)}/shares/${encodeURIComponent(s.user_id)}`, { method: 'DELETE' });
            fillView(current);
            toast(`Stopped sharing with ${s.name || 'that member'}`);
          } catch (err) { showError('vd-error', err.message); }
        });
        li.append(revoke);
      }
      return li;
    }));
    if (detailShare) { detailShare.clear(); detailShare.exclude(shares.map((s) => s.user_id)); }
  }
  if (detailShare) {
    $('vd-share-btn').addEventListener('click', async () => {
      const ids = detailShare.selected();
      if (!current || !ids.length) { showError('vd-error', 'Choose at least one person to share with.'); return; }
      showError('vd-error');
      try {
        current = await api(`${API}/${encodeURIComponent(current.vault_id)}/shares`, { method: 'POST', json: { user_ids: ids } });
        fillView(current);
        toast(ids.length === 1 ? 'Shared with 1 person' : `Shared with ${ids.length} people`);
        load();
      } catch (err) { showError('vd-error', err.message); }
    });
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
      if (f === 'username' && current && current.username_masked) return;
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
    const baseSyncEditType = wireType(editForm, null);
    // Switching a shared Private credential to Global drops its per-person shares: say so first.
    const syncEditType = () => {
      baseSyncEditType();
      const shared = (current && current.shared_with) || [];
      if (current && current.credential_type === 'private' && editForm.elements.credential_type.value === 'global' && shared.length) {
        editForm.querySelector('[data-type-hint]').textContent += ` Saving stops sharing it with ${shared.length === 1 ? '1 person' : `${shared.length} people`}.`;
      }
    };
    editForm.elements.credential_type.addEventListener('change', syncEditType);
    editBtn.addEventListener('click', () => {
      for (const name of ['title', 'target_url', 'username', 'notes']) editForm.elements[name].value = current[name] || '';
      editForm.elements.credential_type.value = current.credential_type || 'private';
      syncEditType();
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
      if (payload.credential_type === current.credential_type) delete payload.credential_type;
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
