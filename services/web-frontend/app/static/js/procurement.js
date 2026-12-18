'use strict';

// Procurement (PR/PO) screen: status tracking, collapsible "add new PR/PO" panel, records list,
// details dialog (PR + PO, items, history), status workflow and Excel/PDF exports.
// Everything is rendered with textContent; the server decides which status moves the user may make.
// Runs on every visit to the page, also after partial navigation (nav.js); `scope` ends with the page.
window.myStock.page(function (scope) {
  const root = document.getElementById('proc');
  if (!root) return;
  const { api, el } = window.myStock;
  const API = root.dataset.api;
  const canWrite = root.dataset.canWrite === 'true';
  const canAssign = root.dataset.canAssign === 'true';
  const $ = (id) => document.getElementById(id);
  const icon = (name) => $(`icon-${name}`).content.firstElementChild.cloneNode(true);

  const LABELS = {
    draft: 'Draft', submitted: 'Submitted', under_review: 'Under Review', approved: 'Approved', rejected: 'Rejected',
    cancelled: 'Cancelled', po_issued: 'PO Issued', partially_delivered: 'Partially Delivered', completed: 'Completed',
    pending: 'Pending', ordered: 'Ordered', delivered: 'Delivered',
    pr_draft: 'PR draft', pr_pending_approval: 'PR awaiting approval', awaiting_po: 'Approved · awaiting PO',
    po_draft: 'PO draft', po_pending_approval: 'PO awaiting approval', ready_to_issue: 'PO approved · ready to issue',
  };
  // Verb shown on the button that moves a record to a status.
  const ACTIONS = {
    pr: { submitted: 'Submit for approval', under_review: 'Start review', approved: 'Approve', rejected: 'Reject',
      cancelled: 'Cancel PR', draft: 'Back to draft' },
    po: { under_review: 'Send for approval', approved: 'Approve PO', po_issued: 'Issue PO',
      partially_delivered: 'Partially delivered', completed: 'Mark completed', cancelled: 'Cancel PO', draft: 'Back to draft' },
  };
  const PR_FLOW = ['draft', 'submitted', 'under_review', 'approved', 'rejected', 'cancelled'];
  const PO_FLOW = ['draft', 'under_review', 'approved', 'po_issued', 'partially_delivered', 'completed', 'cancelled'];
  const ITEM_STATUSES = ['pending', 'ordered', 'partially_delivered', 'delivered', 'cancelled'];
  const CATEGORIES = ['laptop', 'desktop', 'server', 'switch', 'router', 'firewall', 'storage', 'peripheral', 'mobile',
    'software', 'service', 'other'];
  const NEEDS_REASON = new Set(['rejected', 'cancelled']);
  const label = (s) => LABELS[s] || s || '';
  const tone = (s) => ({
    approved: 'ok', completed: 'ok', delivered: 'ok', po_issued: 'info', ordered: 'info', ready_to_issue: 'ok',
    rejected: 'bad', cancelled: 'bad', submitted: 'warn', under_review: 'warn', partially_delivered: 'warn',
    pr_pending_approval: 'warn', po_pending_approval: 'warn', awaiting_po: 'info',
  }[s] || 'muted');
  const pill = (s, text) => el('span', text || label(s), { class: `status-pill ${tone(s)}` });

  function showError(node, message) {
    if (!node) return;
    node.textContent = message || '';
    node.hidden = !message;
  }

  let toastTimer;
  function toast(message) {
    const t = $('proc-toast');
    t.textContent = message;
    t.hidden = false;
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => { t.hidden = true; }, 2600);
  }

  function fmtDate(iso) {
    if (!iso) return '';
    const d = new Date(`${iso}T00:00:00`);
    if (window.myStockDates) return window.myStockDates.formatIso(iso, 'date');
    return Number.isNaN(d.getTime()) ? iso : d.toLocaleDateString(undefined, { year: 'numeric', month: 'short', day: '2-digit' });
  }
  const money = (v, cur) => (v === null || v === undefined || v === '' ? '' : `${Number(v).toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}${cur ? ` ${cur}` : ''}`);

  // Collect a form into a JSON body: blanks are left out on create, sent as null on update.
  function formJson(form, { keepBlank = false } = {}) {
    const out = {};
    for (const field of form.elements) {
      if (!field.name || field.disabled || field.type === 'submit' || field.dataset.skip !== undefined) continue;
      if (field.type === 'checkbox') { out[field.name] = field.checked; continue; }
      const v = field.value.trim();
      if (v === '' && !keepBlank) continue;
      out[field.name] = v === '' ? null : v;
    }
    return out;
  }

  function validate(form) {
    for (const field of form.elements) {
      if (field.willValidate && !field.checkValidity()) {
        field.focus();
        const name = (field.closest('label') && field.closest('label').firstChild.textContent.trim()) || field.name;
        return field.validity.valueMissing ? `${name} is required` : `${name}: ${field.validationMessage}`;
      }
    }
    return null;
  }

  // ---- people picker ("raised by") ----
  let peoplePromise = null;
  function people() {
    if (!peoplePromise) peoplePromise = canWrite ? api(`${API}/people`).catch(() => []) : Promise.resolve([]);
    return peoplePromise;
  }
  async function fillPeople(select, selectedId) {
    const list = await people();
    const me = root.dataset.meId;
    const keep = select.options[0];
    select.replaceChildren(keep);
    for (const p of list) {
      if (p.user_id === me) { keep.textContent = `${p.name} (me)`; continue; }
      select.append(el('option', p.name, { value: p.user_id }));
    }
    if (selectedId && selectedId !== me && ![...select.options].some((o) => o.value === selectedId)) {
      select.append(el('option', 'Current person', { value: selectedId }));
    }
    select.value = selectedId && selectedId !== me ? selectedId : '';
  }

  // ---- status tracking ----
  const filters = { q: '', pr_status: '', po_status: '' };
  function pipeline(node, flow, counts, kind) {
    node.replaceChildren();
    for (const s of flow) {
      const n = counts[s] || 0;
      const b = el('button', null, { type: 'button', class: `stage ${tone(s)}${filters[`${kind}_status`] === s ? ' on' : ''}`, 'aria-pressed': String(filters[`${kind}_status`] === s) });
      b.append(el('b', n), el('span', label(s)));
      b.addEventListener('click', () => {
        const key = `${kind}_status`;
        filters[key] = filters[key] === s ? '' : s;
        $(kind === 'pr' ? 'f-pr' : 'f-po').value = filters[key];
        page = 1;
        load();
      });
      const li = el('li');
      li.append(b);
      node.append(li);
    }
  }
  async function loadTracking() {
    try {
      const s = await api(`${API}/status-summary`);
      pipeline($('track-pr'), PR_FLOW, s.pr, 'pr');
      pipeline($('track-po'), PO_FLOW, s.po, 'po');
      const totalPr = Object.values(s.pr).reduce((a, b) => a + b, 0);
      $('track-total').textContent = `${totalPr} PR · ${s.open_prs} open PR · ${s.open_pos} open PO`;
    } catch (err) { $('track-total').textContent = err.message; }
  }
  const track = $('proc-track');
  if (localStorage.getItem('proc-track-open') === 'false') track.open = false;
  track.addEventListener('toggle', () => localStorage.setItem('proc-track-open', String(track.open)));

  // ---- list ----
  let page = 1;
  let pages = 1;
  const prSelect = $('f-pr');
  const poSelect = $('f-po');
  for (const s of PR_FLOW) prSelect.append(el('option', label(s), { value: s }));
  for (const s of PO_FLOW) poSelect.append(el('option', label(s), { value: s }));

  function query() {
    const p = new URLSearchParams();
    for (const [k, v] of Object.entries(filters)) if (v) p.set(k, v);
    return p;
  }

  async function load() {
    showError($('module-error'));
    const p = query();
    p.set('page', page);
    p.set('limit', 25);
    try {
      const data = await api(`${API}/requisitions?${p}`);
      pages = Math.max(1, data.pages);
      $('proc-count').textContent = data.total;
      $('page-info').textContent = `Page ${data.page} of ${pages}`;
      const list = $('proc-items');
      list.replaceChildren(...data.items.map(row));
      $('proc-empty').hidden = data.items.length > 0;
      for (const b of root.querySelectorAll('.vault-pager button')) {
        b.disabled = b.dataset.action === 'prev' ? page <= 1 : page >= pages;
      }
      for (const s of [$('track-pr'), $('track-po')]) {
        for (const b of s.querySelectorAll('.stage')) b.classList.remove('on');
      }
      loadTracking();
    } catch (err) { showError($('module-error'), err.message); }
  }

  function row(r) {
    const li = el('li', null, { class: 'proc-item' });
    const subject = el('button', null, { type: 'button', class: 'vi-title pi-subject', title: r.subject });
    const badge = el('span', (r.subject || '?').trim().charAt(0).toUpperCase(), { class: 'vi-badge' });
    const text = el('span', null, { class: 'pi-text' });
    text.append(el('span', r.subject, { class: 'vi-text' }));
    const by = el('span', null, { class: 'pi-by' });
    by.append(icon('user'), el('span', r.raised_by_name || '—'));
    text.append(by);
    subject.append(badge, text);
    subject.addEventListener('click', () => openDetail(r.pr_id));
    const po = r.po_number ? el('span', r.po_number, { class: 'mono pi-cell' }) : el('span', 'No PO yet', { class: 'muted small pi-cell' });
    const poStatus = el('span', null, { class: 'pi-cell' });
    if (r.po_status) poStatus.append(pill(r.po_status));
    else poStatus.append(el('span', `PR ${label(r.pr_status)}`, { class: `status-pill ghost ${tone(r.pr_status)}`, title: `No PO yet · PR ${label(r.pr_status)}` }));
    const more = el('button', 'Details', { type: 'button', class: 'link vi-more' });
    more.addEventListener('click', () => openDetail(r.pr_id));
    li.append(subject, el('span', r.pr_number, { class: 'mono pi-cell' }), el('span', fmtDate(r.pr_date), { class: 'pi-cell' }), po, poStatus, more);
    return li;
  }

  let searchTimer;
  $('proc-q').addEventListener('input', (e) => {
    clearTimeout(searchTimer);
    searchTimer = setTimeout(() => { filters.q = e.target.value.trim(); page = 1; load(); }, 250);
  });
  prSelect.addEventListener('change', () => { filters.pr_status = prSelect.value; page = 1; load(); });
  poSelect.addEventListener('change', () => { filters.po_status = poSelect.value; page = 1; load(); });
  root.querySelector('.vault-pager').addEventListener('click', (e) => {
    const action = e.target.dataset.action;
    if (action === 'prev' && page > 1) page -= 1;
    else if (action === 'next' && page < pages) page += 1;
    else return;
    load();
  });

  // Exports: plain links (GET), so the browser downloads the file the service builds.
  const menu = $('export-menu');
  for (const a of menu.querySelectorAll('[data-export]')) {
    a.addEventListener('click', (e) => {
      const p = query();
      p.set('format', a.dataset.format);
      a.href = `${API}/reports/${a.dataset.export}?${p}`;
      a.setAttribute('download', '');
      setTimeout(() => { menu.open = false; }, 0);
      toast('Preparing your report…');
    });
  }
  document.addEventListener('click', (e) => { if (menu.open && !menu.contains(e.target)) menu.open = false; }, { signal: scope.signal });

  // ---- add panel (shared collapsible split layout, wired by app.js; collapsed by default) ----
  root.addEventListener('split:toggle', (e) => {
    if (!e.detail.open) return;
    for (const s of root.querySelectorAll('.split-add select[data-people]')) if (!s.dataset.filled) { s.dataset.filled = '1'; fillPeople(s); }
    if (!$('pr-create').querySelector('.item-row')) addItemRow();
    if (addTab === 'po') loadApprovedPrs();
  });
  let addTab = 'pr';
  function setAddTab(tab) {
    addTab = tab;
    for (const b of root.querySelectorAll('[data-add-tab]')) {
      b.classList.toggle('on', b.dataset.addTab === tab);
      b.setAttribute('aria-selected', String(b.dataset.addTab === tab));
    }
    for (const f of root.querySelectorAll('[data-add-pane]')) f.hidden = f.dataset.addPane !== tab;
    if (tab === 'po') loadApprovedPrs();
  }
  for (const b of root.querySelectorAll('[data-add-tab]')) b.addEventListener('click', () => setAddTab(b.dataset.addTab));

  function addItemRow() {
    const wrap = $('pr-create').querySelector('[data-item-rows]');
    const rowEl = el('div', null, { class: 'item-row' });
    const desc = el('input', null, { 'data-skip': '', 'data-k': 'description', maxlength: '1000', placeholder: 'Description', 'aria-label': 'Item description' });
    const qty = el('input', null, { 'data-skip': '', 'data-k': 'quantity', type: 'number', min: '1', value: '1', 'aria-label': 'Quantity' });
    const spec = el('input', null, { 'data-skip': '', 'data-k': 'specifications', maxlength: '4000', placeholder: 'Specifications (optional)', 'aria-label': 'Specifications' });
    const rm = el('button', null, { type: 'button', class: 'icon-btn', 'aria-label': 'Remove item', title: 'Remove item' });
    rm.append(icon('close'));
    rm.addEventListener('click', () => rowEl.remove());
    rowEl.append(desc, qty, rm, spec);
    wrap.append(rowEl);
    return desc;
  }

  function collectItems(form) {
    const items = [];
    for (const r of form.querySelectorAll('.item-row')) {
      const get = (k) => r.querySelector(`[data-k="${k}"]`).value.trim();
      if (!get('description') && !get('specifications')) continue;
      if (!get('description')) throw new Error('Each item needs a description');
      const q = Number(get('quantity'));
      if (!Number.isInteger(q) || q < 1) throw new Error(`Quantity for "${get('description')}" must be a whole number of 1 or more`);
      items.push({ description: get('description'), quantity: q, ...(get('specifications') ? { specifications: get('specifications') } : {}) });
    }
    return items;
  }

  async function submitForm(form, run) {
    const err = form.querySelector('[data-error]');
    const status = form.querySelector('[data-status]');
    showError(err);
    const problem = validate(form);
    if (problem) { showError(err, problem); return; }
    const btn = form.querySelector('button[type=submit]');
    btn.disabled = true;
    try {
      const msg = await run();
      if (status) { status.textContent = msg; setTimeout(() => { status.textContent = ''; }, 3000); }
      toast(msg);
    } catch (e) { showError(err, e.message); } finally { btn.disabled = false; }
  }

  const prForm = $('pr-create');
  if (prForm) {
    prForm.querySelector('[data-add-item-row]').addEventListener('click', () => addItemRow().focus());
    prForm.addEventListener('reset', () => setTimeout(() => {
      prForm.querySelector('[data-item-rows]').replaceChildren();
      addItemRow();
      showError(prForm.querySelector('[data-error]'));
    }, 0));
    prForm.addEventListener('submit', (e) => {
      e.preventDefault();
      submitForm(prForm, async () => {
        const body = formJson(prForm);
        body.items = collectItems(prForm);
        if (body.submit && !body.items.length) throw new Error('Add at least one item before submitting for approval');
        const created = await api(`${API}/requisitions`, { method: 'POST', json: body });
        prForm.reset();
        page = 1;
        await load();
        return `PR ${created.pr_number} saved${created.status === 'submitted' ? ' and submitted' : ''}`;
      });
    });
  }

  let approved = [];
  async function loadApprovedPrs() {
    const select = root.querySelector('[data-approved-prs]');
    if (!select) return;
    try {
      const data = await api(`${API}/requisitions?pr_status=approved&po_status=none&limit=100`);
      approved = data.items;
      const keep = select.options[0];
      select.replaceChildren(keep, ...approved.map((r) => el('option', `${r.pr_number} · ${r.subject}`, { value: r.pr_id })));
      keep.textContent = approved.length ? 'Select an approved PR…' : 'No approved PR is waiting for a PO';
    } catch (err) { showError($('po-create').querySelector('[data-error]'), err.message); }
  }
  const poForm = $('po-create');
  if (poForm) {
    const prPick = poForm.elements.pr_id;
    prPick.addEventListener('change', () => {
      const r = approved.find((x) => x.pr_id === prPick.value);
      const hint = poForm.querySelector('[data-pr-hint]');
      poForm.elements.po_date.min = r ? r.pr_date : '2000-01-01';
      hint.textContent = r ? `PR raised ${fmtDate(r.pr_date)}: the PO date cannot be earlier.` : 'Only approved PRs without a PO are listed.';
    });
    poForm.addEventListener('submit', (e) => {
      e.preventDefault();
      submitForm(poForm, async () => {
        const body = formJson(poForm);
        const prId = body.pr_id;
        delete body.pr_id;
        const r = approved.find((x) => x.pr_id === prId);
        if (r && body.po_date < r.pr_date) throw new Error(`PO raising date cannot be earlier than the PR raising date (${fmtDate(r.pr_date)})`);
        const saved = await api(`${API}/requisitions/${encodeURIComponent(prId)}/purchase-order`, { method: 'POST', json: body });
        poForm.reset();
        await Promise.all([load(), loadApprovedPrs()]);
        return `PO ${saved.po.po_number} raised for ${saved.pr_number}`;
      });
    });
  }

  // ---- reason dialog ----
  function askReason(text) {
    const dlg = $('proc-reason');
    const form = $('reason-form');
    form.reset();
    $('reason-text').textContent = text;
    showError(form.querySelector('[data-error]'));
    return new Promise((resolve) => {
      const done = (v) => {
        form.removeEventListener('submit', onSubmit);
        $('reason-cancel').removeEventListener('click', onCancel);
        dlg.removeEventListener('cancel', onCancel);
        if (dlg.open) dlg.close();
        resolve(v);
      };
      const onSubmit = (e) => {
        e.preventDefault();
        const v = form.elements.note.value.trim();
        if (v.length < 3) { showError(form.querySelector('[data-error]'), 'Give a short reason (3 characters or more)'); return; }
        done(v);
      };
      const onCancel = (e) => { if (e) e.preventDefault(); done(null); };
      form.addEventListener('submit', onSubmit);
      $('reason-cancel').addEventListener('click', onCancel);
      dlg.addEventListener('cancel', onCancel);
      dlg.showModal();
      form.elements.note.focus();
    });
  }

  // ---- details dialog ----
  const dialog = $('proc-detail');
  let current = null;
  let tab = 'info';

  function setTab(name) {
    tab = name;
    for (const b of dialog.querySelectorAll('[data-tab]')) {
      b.classList.toggle('on', b.dataset.tab === name);
      b.setAttribute('aria-selected', String(b.dataset.tab === name));
    }
    for (const p of dialog.querySelectorAll('[data-pane]')) p.hidden = p.dataset.pane !== name;
    if (name === 'history') loadHistory();
  }
  for (const b of dialog.querySelectorAll('[data-tab]')) b.addEventListener('click', () => setTab(b.dataset.tab));

  async function openDetail(id) {
    showError($('pd-error'));
    try {
      current = await api(`${API}/requisitions/${encodeURIComponent(id)}`);
    } catch (err) { showError($('module-error'), err.message); return; }
    setTab('info');
    render();
    if (!dialog.open) dialog.showModal();
  }
  dialog.addEventListener('close', () => { current = null; });

  function fields(dl, pairs) {
    dl.replaceChildren();
    for (const [k, v, cls] of pairs) {
      dl.append(el('dt', k));
      const dd = el('dd');
      if (v instanceof Node) dd.append(v);
      else dd.append(el('span', v === null || v === undefined || v === '' ? '—' : v, { class: `vd-value${v ? '' : ' is-empty'}${cls ? ` ${cls}` : ''}` }));
      dl.append(dd);
    }
  }

  function stepper(r) {
    const node = $('pd-stepper');
    node.replaceChildren();
    const po = r.po;
    const prDone = ['approved'].includes(r.status);
    const steps = [
      ['PR raised', true],
      ['PR submitted', ['submitted', 'under_review', 'approved'].includes(r.status)],
      ['PR approved', prDone],
      ['PO raised', Boolean(po)],
      ['PO approved', po && ['approved', 'po_issued', 'partially_delivered', 'completed'].includes(po.status)],
      ['PO issued', po && ['po_issued', 'partially_delivered', 'completed'].includes(po.status)],
      ['Delivered', po && po.status === 'completed'],
    ];
    const stopped = ['rejected', 'cancelled'].includes(r.status) || (po && po.status === 'cancelled');
    let currentMarked = false;
    for (const [name, done] of steps) {
      const li = el('li', null, { class: done ? 'done' : '' });
      if (!done && !currentMarked) { li.classList.add(stopped ? 'stopped' : 'current'); currentMarked = true; }
      const dot = el('span', null, { class: 'dot' });
      if (done) dot.append(icon('check'));
      li.append(dot, el('span', name));
      node.append(li);
    }
  }

  function render() {
    const r = current;
    const po = r.po;
    $('pd-title').textContent = `${r.pr_number}${po ? ` / ${po.po_number}` : ''} · ${r.subject}`;
    const overall = $('pd-overall');
    overall.className = `status-pill ${tone(r.overall_status)}`;
    overall.textContent = label(r.overall_status);
    $('pd-pdf').href = `${API}/requisitions/${r.pr_id}/report?format=pdf`;
    $('pd-xlsx').href = `${API}/requisitions/${r.pr_id}/report?format=xlsx`;
    stepper(r);

    const prPill = dialog.querySelector('[data-pr-status]');
    prPill.className = `status-pill ${tone(r.status)}`;
    prPill.textContent = label(r.status);
    fields(dialog.querySelector('[data-view="pr"]'), [
      ['Subject name', r.subject], ['PR number', r.pr_number, 'mono'], ['PR raising date', fmtDate(r.pr_date)],
      ['PR raised by', r.raised_by_name], ['Proposed vendor', r.vendor_name],
      ['Price', money(r.price, r.currency)], ['Currency', r.currency],
      ['Overall procurement status', pill(r.overall_status)], ['Remarks', r.remarks, 'notes'],
    ]);
    const poPill = dialog.querySelector('[data-po-status]');
    poPill.className = `status-pill ${po ? tone(po.status) : 'muted'}`;
    poPill.textContent = po ? label(po.status) : 'Not raised';
    const poView = dialog.querySelector('[data-view="po"]');
    const noPo = dialog.querySelector('[data-no-po]');
    if (po) {
      fields(poView, [
        ['PO number', po.po_number, 'mono'], ['PO raising date', fmtDate(po.po_date)], ['PO raised by', po.raised_by_name],
        ['Vendor name', po.vendor_name], ['Price', money(po.price, po.currency)], ['Currency', po.currency],
        ['Remarks', po.remarks, 'notes'],
      ]);
      if (po.converted_at) poView.append(el('dt', 'Inventory'), el('dd', `Added to inventory ${fmtDate(po.converted_at)}`));
    } else poView.replaceChildren();
    poView.hidden = !po;
    noPo.hidden = Boolean(po);
    noPo.textContent = r.status === 'approved' ? 'This PR is approved and waiting for a purchase order.'
      : 'A purchase order can be raised once this PR is approved.';
    const raise = $('pd-raise-po');
    if (raise) raise.hidden = Boolean(po) || r.status !== 'approved';
    const editPr = $('pd-edit-pr');
    if (editPr) editPr.hidden = ['rejected', 'cancelled'].includes(r.status) || (po && ['completed', 'cancelled'].includes(po.status));
    const editPo = $('pd-edit-po');
    if (editPo) editPo.hidden = !po || ['completed', 'cancelled'].includes(po.status);
    for (const f of dialog.querySelectorAll('.pd-form')) f.hidden = true;
    dialog.querySelector('[data-view="pr"]').hidden = false;

    statusButtons('pr', r.next_pr_statuses);
    statusButtons('po', po ? r.next_po_statuses : []);
    renderQuotes();
    renderItems();
  }

  function statusButtons(kind, next) {
    const box = dialog.querySelector(`[data-actions="${kind}"]`);
    box.replaceChildren();
    for (const s of next) {
      const danger = NEEDS_REASON.has(s);
      const b = el('button', ACTIONS[kind][s] || label(s), { type: 'button', class: danger ? 'danger small' : (['approved', 'submitted', 'po_issued', 'completed'].includes(s) ? 'primary small' : 'small') });
      b.addEventListener('click', () => changeStatus(kind, s, b));
      box.append(b);
    }
  }

  async function changeStatus(kind, status, button) {
    let note = null;
    if (NEEDS_REASON.has(status)) {
      note = await askReason(`${ACTIONS[kind][status] || label(status)}: the reason is kept in the audit trail.`);
      if (note === null) return;
    }
    button.disabled = true;
    showError($('pd-error'));
    const url = `${API}/requisitions/${current.pr_id}${kind === 'po' ? '/purchase-order' : ''}/status`;
    try {
      current = await api(url, { method: 'POST', json: { status, ...(note ? { note } : {}) } });
      render();
      toast(`${kind.toUpperCase()} ${label(status).toLowerCase()}`);
      load();
    } catch (err) { showError($('pd-error'), err.message); button.disabled = false; }
  }

  // Edit forms are built from a field list so PR and PO share one renderer.
  function buildForm(form, defs, values, submitLabel, onSave) {
    form.replaceChildren();
    const grid = el('div', null, { class: 'form-2col' });
    for (const d of defs) {
      const lab = el('label', d.label);
      if (d.required) lab.append(el('span', ' *', { class: 'req' }));
      let input;
      if (d.type === 'textarea') input = el('textarea', null, { name: d.name, rows: '2', maxlength: d.max || '4000' });
      else if (d.type === 'select') {
        input = el('select', null, { name: d.name });
        for (const [v, t] of d.options) input.append(el('option', t, { value: v }));
      } else input = el('input', null, { name: d.name, type: d.type || 'text', maxlength: d.max || '255', ...(d.attrs || {}) });
      if (d.required) input.required = true;
      if (d.disabled) input.disabled = true;
      if (d.type !== 'select') input.value = values[d.name] ?? '';
      lab.append(input);
      if (d.wide) lab.classList.add('wide');
      grid.append(lab);
      if (d.people) fillPeople(input, values[d.name]);
      else if (d.type === 'select') input.value = values[d.name] ?? '';
    }
    const err = el('p', null, { class: 'error', role: 'alert', hidden: '' });
    const actions = el('div', null, { class: 'vault-actions' });
    const save = el('button', submitLabel, { type: 'submit', class: 'primary small' });
    const cancel = el('button', 'Cancel', { type: 'button', class: 'link' });
    actions.append(save, cancel);
    form.append(grid, actions, err);
    form.hidden = false;
    cancel.addEventListener('click', () => render());
    form.onsubmit = async (e) => {
      e.preventDefault();
      showError(err);
      const problem = validate(form);
      if (problem) { showError(err, problem); return; }
      save.disabled = true;
      try {
        await onSave(formJson(form, { keepBlank: true }));
      } catch (ex) { showError(err, ex.message); save.disabled = false; }
    };
    const first = form.querySelector('input:not([disabled]), textarea, select:not([disabled])');
    if (first) first.focus();
  }

  const DATE = { type: 'date', attrs: { min: '2000-01-01' } };
  const NUMBER_PATTERN = { pattern: '[A-Za-z0-9][A-Za-z0-9 ._\\/\\-]*', spellcheck: 'false' };
  const PRICE = { type: 'number', attrs: { min: '0', step: '0.01' } };
  const CUR = { attrs: { pattern: '[A-Za-z]{3}', placeholder: 'USD', maxlength: '3' } };

  async function save(path, method, body, msg) {
    current = await api(`${API}/requisitions/${current.pr_id}${path}`, { method, json: body });
    render();
    toast(msg);
    load();
  }

  const prEditable = () => ['draft', 'submitted', 'under_review'].includes(current.status);
  if ($('pd-edit-pr')) {
    $('pd-edit-pr').addEventListener('click', () => {
      const locked = !prEditable();
      dialog.querySelector('[data-view="pr"]').hidden = true;
      buildForm($('pd-pr-form'), [
        { name: 'subject', label: 'Subject name', required: true, disabled: locked, wide: true },
        { name: 'pr_number', label: 'PR number', required: true, disabled: locked, max: '100', attrs: NUMBER_PATTERN },
        { name: 'pr_date', label: 'PR raising date', required: true, disabled: locked, ...DATE },
        { name: 'raised_by_id', label: 'PR raised by', type: 'select', options: [['', `${root.dataset.meEmail} (me)`]], people: true, disabled: locked || !canAssign },
        { name: 'vendor_name', label: 'Proposed vendor' },
        { name: 'price', label: 'Price', ...PRICE }, { name: 'currency', label: 'Currency', ...CUR },
        { name: 'remarks', label: 'Remarks', type: 'textarea', wide: true },
      ], current, 'Save PR', async (body) => {
        if (body.currency) body.currency = body.currency.toUpperCase();
        if (body.raised_by_id === null && current.raised_by_id && current.raised_by_id !== root.dataset.meId && canAssign && !locked) body.raised_by_id = root.dataset.meId;
        else if (body.raised_by_id === null) delete body.raised_by_id;
        await save('', 'PATCH', body, 'PR updated');
      });
    });
  }

  function openPoForm(values, creating) {
    const locked = !creating && !['draft', 'under_review'].includes(current.po.status);
    dialog.querySelector('[data-view="po"]').hidden = true;
    $('pd-raise-po').hidden = true;
    dialog.querySelector('[data-no-po]').hidden = true;
    buildForm($('pd-po-form'), [
      { name: 'po_number', label: 'PO number', required: true, disabled: locked, max: '100', attrs: NUMBER_PATTERN },
      { name: 'po_date', label: 'PO raising date', required: true, disabled: locked, type: 'date', attrs: { min: current.pr_date } },
      { name: 'vendor_name', label: 'Vendor name', required: true, disabled: locked, wide: true },
      { name: 'raised_by_id', label: 'PO raised by', type: 'select', options: [['', `${root.dataset.meEmail} (me)`]], people: true, disabled: locked || !canAssign },
      { name: 'price', label: 'Price', ...PRICE }, { name: 'currency', label: 'Currency', ...CUR },
      { name: 'remarks', label: 'Remarks', type: 'textarea', wide: true },
    ], values, creating ? 'Raise PO' : 'Save PO', async (body) => {
      if (body.po_date && body.po_date < current.pr_date) throw new Error(`PO raising date cannot be earlier than the PR raising date (${fmtDate(current.pr_date)})`);
      if (body.currency) body.currency = body.currency.toUpperCase();
      if (creating) {
        for (const k of Object.keys(body)) if (body[k] === null) delete body[k];
        await save('/purchase-order', 'POST', body, 'PO raised');
      } else {
        if (body.raised_by_id === null) delete body.raised_by_id;
        await save('/purchase-order', 'PATCH', body, 'PO updated');
      }
    });
  }
  if ($('pd-raise-po')) {
    $('pd-raise-po').addEventListener('click', () => openPoForm({ po_date: new Date().toISOString().slice(0, 10) < current.pr_date ? current.pr_date : new Date().toISOString().slice(0, 10), vendor_name: current.vendor_name || '' }, true));
    $('pd-edit-po').addEventListener('click', () => openPoForm(current.po, false));
  }

  // ---- quotes ----
  function renderQuotes() {
    const list = $('pd-quotes');
    list.replaceChildren();
    for (const q of current.quote_files) {
      const a = el('a', q.original_name, { href: `${API}/requisitions/${current.pr_id}/quotes/${q.file_id}`, target: '_blank', rel: 'noopener' });
      const li = el('li');
      li.append(icon('file'), a, el('span', ` · ${Math.max(1, Math.round(q.size_bytes / 1024))} KB`, { class: 'muted small' }));
      list.append(li);
    }
    if (!current.quote_files.length) list.append(el('li', 'No quotes attached.', { class: 'muted small' }));
  }
  const quoteInput = $('pd-quote-file');
  if (quoteInput) {
    quoteInput.addEventListener('change', async () => {
      const file = quoteInput.files[0];
      if (!file) return;
      showError($('pd-error'));
      const body = new FormData();
      body.append('file', file);
      try {
        await api(`${API}/requisitions/${current.pr_id}/upload-quote`, { method: 'POST', body });
        current = await api(`${API}/requisitions/${current.pr_id}`);
        render();
        toast('Quote attached');
      } catch (err) { showError($('pd-error'), err.message); }
      quoteInput.value = '';
    });
  }

  // ---- items ----
  function renderItems() {
    const body = $('pd-items');
    body.replaceChildren();
    $('pd-item-count').textContent = current.items.length ? `(${current.items.length})` : '';
    for (const i of current.items) {
      const tr = el('tr');
      const d = el('td');
      d.append(el('div', i.description, { class: 'it-desc' }));
      const sub = [i.manufacturer, i.model].filter(Boolean).join(' ');
      if (sub) d.append(el('div', sub, { class: 'muted small' }));
      if (i.specifications) d.append(el('div', i.specifications, { class: 'muted small it-spec' }));
      if (i.remarks) d.append(el('div', `Remarks: ${i.remarks}`, { class: 'muted small' }));
      const st = el('td');
      st.append(pill(i.status));
      const act = el('td');
      if (canWrite && !closed()) {
        const b = el('button', null, { type: 'button', class: 'icon-btn', title: 'Update item', 'aria-label': `Update item ${i.line_no}` });
        b.append(icon('edit'));
        b.addEventListener('click', () => itemForm(i));
        act.append(b);
      }
      tr.append(el('td', i.line_no, { class: 'muted' }), d, el('td', i.item_category), el('td', `${i.quantity}${i.unit ? ` ${i.unit}` : ''}`, { class: 'num' }),
        el('td', i.quantity_received, { class: 'num' }), el('td', money(i.unit_price, i.currency) || '—', { class: 'num' }), st, act);
      body.append(tr);
    }
    if (!current.items.length) {
      const tr = el('tr');
      tr.append(el('td', 'No items yet.', { colspan: '8', class: 'muted' }));
      body.append(tr);
    }
    $('pd-items-total').textContent = current.items_total ? `Items total: ${money(current.items_total, current.currency)}` : '';
    const add = $('pd-add-item');
    if (add) add.hidden = !prEditable();
    if ($('pd-item-form')) $('pd-item-form').hidden = true;
  }
  const closed = () => ['rejected', 'cancelled'].includes(current.status) || (current.po && ['completed', 'cancelled'].includes(current.po.status));

  function itemForm(item) {
    const creating = !item;
    const locked = !creating && !prEditable();
    $('pd-add-item').hidden = true;
    const statusOptions = ITEM_STATUSES.map((s) => [s, label(s)]);
    const defs = [
      { name: 'description', label: 'Description', required: true, disabled: locked, wide: true, max: '1000' },
      { name: 'item_category', label: 'Category', type: 'select', options: CATEGORIES.map((c) => [c, c]), disabled: locked },
      { name: 'quantity', label: 'Quantity', required: true, type: 'number', attrs: { min: '1', step: '1' }, disabled: locked },
      { name: 'unit', label: 'Unit', max: '30', disabled: locked, attrs: { placeholder: 'pcs' } },
      { name: 'manufacturer', label: 'Manufacturer', disabled: locked }, { name: 'model', label: 'Model', disabled: locked },
      { name: 'unit_price', label: 'Unit price', ...PRICE }, { name: 'currency', label: 'Currency', ...CUR },
      { name: 'specifications', label: 'Specifications', type: 'textarea', wide: true, disabled: locked },
    ];
    if (!creating) {
      defs.push({ name: 'status', label: 'Item status', type: 'select', options: statusOptions },
        { name: 'quantity_received', label: 'Quantity received', type: 'number', attrs: { min: '0', step: '1' } });
    }
    defs.push({ name: 'remarks', label: 'Remarks', type: 'textarea', wide: true, max: '2000' });
    buildForm($('pd-item-form'), defs, item || { item_category: 'other', quantity: 1, currency: current.currency }, creating ? 'Add item' : 'Save item', async (body) => {
      if (body.currency) body.currency = body.currency.toUpperCase();
      for (const k of ['quantity', 'quantity_received']) if (body[k] !== null && body[k] !== undefined) body[k] = Number(body[k]);
      if (creating) {
        for (const k of Object.keys(body)) if (body[k] === null) delete body[k];
        await save('/items', 'POST', body, 'Item added');
      } else {
        if (body.status === item.status) delete body.status;
        await save(`/items/${item.item_id}`, 'PATCH', body, 'Item updated');
      }
      setTab('items');
    });
  }
  if ($('pd-add-item')) $('pd-add-item').addEventListener('click', () => itemForm(null));

  // ---- history (audit trail) ----
  const HISTORY = {
    'pr.created': 'PR created', 'pr.updated': 'PR updated', 'pr.status_changed': 'PR status changed',
    'po.created': 'PO raised', 'po.updated': 'PO updated', 'po.status_changed': 'PO status changed',
    'item.added': 'Item added', 'item.updated': 'Item updated', 'item.status_changed': 'Item status changed',
    'quote.uploaded': 'Quote attached', 'po.converted': 'Added to inventory', 'report.exported': 'Report downloaded',
    'record.migrated': 'Moved to the new PR/PO format',
  };
  function describe(e) {
    const d = e.details || {};
    const parts = [];
    if (d.line_no) parts.push(`item ${d.line_no}${d.description ? ` (${d.description})` : ''}`);
    for (const [k, c] of Object.entries(d.changes || {})) {
      const f = (v) => (v === null || v === undefined || v === '' ? '∅' : (k === 'status' ? label(v) : v));
      parts.push(`${k.replace(/_/g, ' ')}: ${f(c.from)} → ${f(c.to)}`);
    }
    if (d.note) parts.push(`reason: ${d.note}`);
    if (e.action === 'report.exported') parts.push(`${d.format === 'pdf' ? 'PDF' : 'Excel'}`);
    if (e.action === 'quote.uploaded') parts.push(d.file);
    if (e.action === 'po.converted') parts.push(`${d.assets_created} asset(s)`);
    return parts.filter(Boolean).join(' · ');
  }
  async function loadHistory() {
    const list = $('pd-history');
    list.replaceChildren(el('li', 'Loading…', { class: 'muted' }));
    try {
      const data = await api(`${API}/requisitions/${current.pr_id}/audit?limit=100`);
      list.replaceChildren();
      for (const e of data.items) {
        const li = el('li');
        const head = el('div', null, { class: 'h-head' });
        head.append(el('strong', HISTORY[e.action] || e.action), el('span', `${e.actor_email || 'system'} · ${window.myStockDates ? window.myStockDates.formatIso(e.created_at) : new Date(e.created_at).toLocaleString()}`, { class: 'muted small' }));
        li.append(head);
        const text = describe(e);
        if (text) li.append(el('div', text, { class: 'small h-text' }));
        list.append(li);
      }
      if (!data.items.length) list.append(el('li', 'No history yet.', { class: 'muted' }));
    } catch (err) { list.replaceChildren(el('li', err.message, { class: 'error' })); }
  }

  // Deep link: /modules/procurement?open=<pr_id> (used by global search).
  const deep = new URLSearchParams(window.location.search).get('open');
  load().then(() => { if (deep && /^[0-9a-f-]{36}$/i.test(deep)) openDetail(deep); });
});
