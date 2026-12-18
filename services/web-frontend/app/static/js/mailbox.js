'use strict';

// Mailbox: standard split layout (compose panel + messages list + details dialog).
// Mail is untrusted: everything is written with textContent; HTML bodies are never rendered.
// Runs on every visit to the page, also after partial navigation (nav.js); `scope` ends with the page.
window.myStock.page(function (scope) {
  const { api, el } = window.myStock;
  const TONE = { sent: 'ok', received: 'ok', queued: 'info', sending: 'info', failed: 'bad' };

  function initMailbox() {
    const root = document.getElementById('mailbox');
    if (!root) return;
    const list = root.querySelector('.split-list');
    const q = root.querySelector('[data-q]');
    const filters = [...root.querySelectorAll('[data-filter]')];
    const toastNode = document.querySelector('.toast');
    let page = 1;
    let pages = 1;
    let toastTimer = null;

    const toast = (text) => {
      toastNode.textContent = text;
      toastNode.hidden = false;
      clearTimeout(toastTimer);
      toastTimer = setTimeout(() => { toastNode.hidden = true; }, 2600);
    };
    const showError = (node, text) => { node.textContent = text || ''; node.hidden = !text; };
    const when = (iso) => (window.myStockDates ? window.myStockDates.formatIso(iso) : new Date(iso).toLocaleString(undefined, { dateStyle: 'medium', timeStyle: 'short' }));
    const words = (v) => String(v || '').replace(/_/g, ' ');

    async function load() {
      showError(list.querySelector('[data-error]'));
      const params = new URLSearchParams({ page: String(page), limit: '25' });
      if (q.value.trim()) params.set('q', q.value.trim());
      for (const f of filters) if (f.value) params.set(f.dataset.filter, f.value);
      try {
        const data = await api(`${root.dataset.api}?${params}`);
        pages = Math.max(data.pages, 1);
        list.querySelector('[data-count]').textContent = String(data.total);
        list.querySelector('[data-page-info]').textContent = `Page ${data.page} of ${pages}`;
        const body = list.querySelector('tbody');
        body.replaceChildren();
        for (const m of data.items) {
          const tr = el('tr', null, { class: m.direction === 'inbound' ? 'mail-in' : 'mail-out' });
          const subject = el('td');
          const open = el('button', m.subject || '(no subject)', { type: 'button', class: 'row-title' });
          open.addEventListener('click', () => openMessage(m));
          subject.append(open);
          if (m.attachments && m.attachments.length) {
            const clip = document.getElementById('icon-paperclip').content.firstElementChild.cloneNode(true);
            clip.setAttribute('aria-label', `${m.attachments.length} attachment(s)`);
            subject.append(clip);
          }
          if (m.body_text) subject.append(el('span', m.body_text.slice(0, 120), { class: 'row-sub' }));
          const party = m.direction === 'inbound' ? m.sender : `To ${(m.recipients || []).join(', ')}`;
          const status = el('td');
          status.append(el('span', words(m.status), { class: `status-pill ${TONE[m.status] || 'muted'}` }));
          const act = el('td', null, { class: 'act' });
          const more = el('button', 'Details', { type: 'button', class: 'link row-more' });
          more.addEventListener('click', () => openMessage(m));
          act.append(more);
          tr.append(subject, el('td', party, { class: 'wrap' }),
            el('td', m.direction === 'inbound' ? 'Inbox' : 'Sent', { class: 'col-opt muted' }), status,
            el('td', when(m.sent_received_at), { class: 'nowrap' }), act);
          body.append(tr);
        }
        const filtered = q.value.trim() || filters.some((f) => f.value);
        const empty = list.querySelector('[data-empty]');
        empty.textContent = filtered ? 'No messages match these filters.' : 'No messages yet.';
        empty.hidden = data.items.length > 0;
        list.querySelector('.list-pager').hidden = pages <= 1;
      } catch (err) { showError(list.querySelector('[data-error]'), err.message); }
    }

    let timer = null;
    q.addEventListener('input', () => { clearTimeout(timer); timer = setTimeout(() => { page = 1; load(); }, 250); });
    for (const f of filters) f.addEventListener('change', () => { page = 1; load(); });
    list.querySelector('[data-action="prev"]').addEventListener('click', () => { if (page > 1) { page -= 1; load(); } });
    list.querySelector('[data-action="next"]').addEventListener('click', () => { if (page < pages) { page += 1; load(); } });

    // ---- message details ----
    const dialog = document.getElementById('mail-dialog');
    function openMessage(m) {
      dialog.querySelector('#md-title').textContent = m.subject || '(no subject)';
      const dl = dialog.querySelector('[data-fields]');
      dl.replaceChildren();
      const rows = [['From', m.sender], ['To', (m.recipients || []).join(', ')], ['Cc', (m.cc || []).join(', ')],
        ['Date', when(m.sent_received_at)], ['Folder', m.direction === 'inbound' ? 'Inbox' : 'Sent'], ['Status', words(m.status)],
        ['Linked to', m.linked_module ? `${words(m.linked_module)} ${m.linked_record_id || ''}` : ''], ['Delivery error', m.error]];
      for (const [label, value] of rows) {
        if (!value && label !== 'Cc') continue;
        dl.append(el('dt', label));
        const dd = el('dd');
        dd.append(el('span', value || '—', { class: `vd-value${value ? '' : ' is-empty'}` }));
        dl.append(dd);
      }
      dialog.querySelector('[data-body]').textContent = m.body_text || (m.body_html ? 'This message only has an HTML body, which is not shown for safety.' : '(empty message)');
      const files = dialog.querySelector('[data-attachments]');
      files.replaceChildren();
      for (const a of m.attachments || []) {
        const li = el('li');
        li.append(el('a', a.original_name, {
          href: `${root.dataset.api}/${encodeURIComponent(m.email_id)}/attachments/${encodeURIComponent(a.file_id)}`, download: a.original_name,
        }), el('span', ` ${Math.max(1, Math.round(a.size_bytes / 1024))} KB`, { class: 'muted small' }));
        files.append(li);
      }
      showError(dialog.querySelector('[data-dialog-error]'));
      dialog.showModal();
    }

    // ---- compose + sync ----
    const form = document.getElementById('compose-form');
    if (form) {
      form.addEventListener('submit', async (event) => {
        event.preventDefault();
        showError(form.querySelector('[data-error]'));
        if (!form.reportValidity()) return;
        form.querySelector('[data-status]').textContent = 'Sending…';
        try {
          await api('/api/v1/communications/emails/send', { method: 'POST', body: new FormData(form) });
          form.reset();
          form.querySelector('[data-status]').textContent = `Sent ${new Date().toLocaleTimeString()}`;
          toast('Email queued for sending');
          page = 1;
          load();
        } catch (err) {
          form.querySelector('[data-status]').textContent = '';
          showError(form.querySelector('[data-error]'), err.message);
        }
      });
    }
    const sync = root.querySelector('[data-sync]');
    if (sync) {
      sync.addEventListener('click', async () => {
        const note = root.querySelector('[data-sync-status]');
        note.textContent = 'Syncing the inbox…';
        sync.disabled = true;
        try {
          const result = await api(root.dataset.syncApi, { method: 'POST' });
          note.textContent = `Fetched ${result.fetched}, stored ${result.stored}.`;
          load();
        } catch (err) { note.textContent = err.message; } finally { sync.disabled = false; }
      });
    }
    load();
  }

  initMailbox();
});
