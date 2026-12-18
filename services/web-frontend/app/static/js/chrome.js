'use strict';

// Application chrome on every signed-in page: collapsible Settings menu, About myStock dialog,
// profile panel and notification centre. Text from APIs is rendered with textContent only.
(function () {
  const { api, el } = window.myStock;
  const SVG_NS = 'http://www.w3.org/2000/svg'; // hardcoding: allow (SVG XML namespace name, not an endpoint)

  // Small inline stroke icons built with DOM APIs (no innerHTML), matching models/icons.js.
  const PATHS = {
    check: ['M5 12l5 5L20 7'],
    close: ['M6 6l12 12M18 6L6 18'],
    undo: ['M9 14L4 9l5-5', 'M4 9h10a6 6 0 0 1 0 12h-3'],
  };
  function svgIcon(name) {
    const svg = document.createElementNS(SVG_NS, 'svg');
    svg.setAttribute('class', 'ico');
    svg.setAttribute('viewBox', '0 0 24 24');
    svg.setAttribute('aria-hidden', 'true');
    for (const d of PATHS[name] || []) {
      const p = document.createElementNS(SVG_NS, 'path');
      p.setAttribute('d', d);
      svg.append(p);
    }
    return svg;
  }

  // ---- Settings menu: expand / collapse, remembered per browser ----
  function initNavToggles() {
    for (const btn of document.querySelectorAll('[data-nav-toggle]')) {
      const panel = document.getElementById(btn.getAttribute('aria-controls'));
      if (!panel) continue;
      const key = `mystock.nav.${btn.dataset.navToggle}`;
      const set = (open) => {
        btn.setAttribute('aria-expanded', String(open));
        panel.hidden = !open;
      };
      // On a Settings page the server renders it open; elsewhere the last choice wins.
      if (!btn.classList.contains('current')) {
        try { if (localStorage.getItem(key) === 'open') set(true); } catch { /* storage blocked */ }
      }
      btn.addEventListener('click', () => {
        const open = btn.getAttribute('aria-expanded') !== 'true';
        set(open);
        try { localStorage.setItem(key, open ? 'open' : 'closed'); } catch { /* storage blocked */ }
      });
    }
  }

  // ---- About myStock ----
  function initAbout() {
    const dialog = document.getElementById('about-dialog');
    if (!dialog) return;
    for (const b of document.querySelectorAll('[data-about-open]')) b.addEventListener('click', () => dialog.showModal());
    for (const b of dialog.querySelectorAll('[data-about-close]')) b.addEventListener('click', () => dialog.close());
    // a click on the dimmed backdrop closes it too
    dialog.addEventListener('click', (event) => { if (event.target === dialog) dialog.close(); });
  }

  // ---- Top-right drop-down panels (one open at a time; Escape or a click outside closes) ----
  const menus = [];
  function closeAll(except) {
    for (const m of menus) if (m !== except) m.close();
  }
  function initMenus() {
    for (const wrap of document.querySelectorAll('[data-menu]')) {
      const button = wrap.querySelector('[data-menu-button]');
      const panel = wrap.querySelector('[data-menu-panel]');
      const menu = {
        wrap,
        open() {
          closeAll(menu);
          panel.hidden = false;
          button.setAttribute('aria-expanded', 'true');
          wrap.dispatchEvent(new CustomEvent('menu:open'));
        },
        close() {
          if (panel.hidden) return;
          panel.hidden = true;
          button.setAttribute('aria-expanded', 'false');
        },
      };
      menus.push(menu);
      button.addEventListener('click', () => (panel.hidden ? menu.open() : menu.close()));
    }
    document.addEventListener('click', (event) => {
      for (const m of menus) if (!m.wrap.contains(event.target)) m.close();
    });
    // Partial navigation (nav.js) keeps the header: close its panels when another page is shown.
    document.addEventListener('mystock:navigate', () => closeAll());
    document.addEventListener('keydown', (event) => {
      if (event.key !== 'Escape') return;
      const open = menus.find((m) => !m.wrap.querySelector('[data-menu-panel]').hidden);
      if (open) {
        open.close();
        open.wrap.querySelector('[data-menu-button]').focus();
      }
    });
  }

  // ---- Profile: refreshed from the identity service whenever the panel opens ----
  const METHOD = { local: 'Local (portal password)', ad: 'Microsoft Active Directory', ldap: 'LDAP', sso: 'Single sign-on' };
  function initProfile() {
    const wrap = document.querySelector('[data-menu="profile"]');
    if (!wrap) return;
    const panel = wrap.querySelector('[data-profile-api]');
    wrap.addEventListener('menu:open', async () => {
      try {
        const me = await api(panel.dataset.profileApi);
        const values = {
          full_name: me.full_name || '—',
          username: me.username,
          email: me.email,
          role_label: { tenant_admin: 'Tenant Administrator', contributor: 'Contributor' }[me.tenant_role] || me.role || 'Tenant User',
          auth_label: METHOD[me.auth_provider] || me.auth_provider,
        };
        for (const node of panel.querySelectorAll('[data-me]')) {
          if (values[node.dataset.me] !== undefined) node.textContent = values[node.dataset.me];
        }
      } catch { /* keep what the page was rendered with */ }
    });
  }

  // ---- Notification centre ----
  function relativeTime(iso) {
    const then = new Date(iso);
    const secs = Math.round((Date.now() - then.getTime()) / 1000);
    if (secs < 60) return 'just now';
    const mins = Math.round(secs / 60);
    if (mins < 60) return `${mins} min ago`;
    const hours = Math.round(mins / 60);
    if (hours < 24) return `${hours} h ago`;
    const days = Math.round(hours / 24);
    if (days < 7) return `${days} d ago`;
    return then.toLocaleDateString(undefined, { day: 'numeric', month: 'short', year: 'numeric' });
  }

  function initNotifications() {
    const wrap = document.querySelector('[data-menu="notifications"]');
    if (!wrap) return;
    const base = '/api/v1/communications/notifications';
    const badge = wrap.querySelector('[data-notif-badge]');
    const list = wrap.querySelector('[data-notif-list]');
    const empty = wrap.querySelector('[data-notif-empty]');
    const error = wrap.querySelector('[data-notif-error]');
    const summary = wrap.querySelector('[data-notif-summary]');
    const more = wrap.querySelector('[data-notif-more]');
    const bell = wrap.querySelector('[data-menu-button]');
    const pollSeconds = Number(document.querySelector('[data-poll-seconds]').dataset.pollSeconds) || 60;
    const state = { filter: 'all', page: 1, items: [], unread: 0 };

    function setUnread(n) {
      state.unread = n;
      badge.hidden = !n;
      badge.textContent = n > 99 ? '99+' : String(n);
      bell.setAttribute('aria-label', n ? `Notifications, ${n} unread` : 'Notifications');
      summary.textContent = n ? `${n} unread` : '';
    }
    function showError(message) {
      error.hidden = !message;
      error.textContent = message || '';
    }

    function row(n) {
      const li = el('li', null, { class: `notif ${n.is_read ? 'read' : 'unread'} sev-${n.severity}` });
      const main = el(n.link ? 'a' : 'div', null, { class: 'notif-main' });
      if (n.link) main.href = n.link;
      main.append(el('span', null, { class: 'notif-dot', 'aria-hidden': 'true' }));
      const text = el('span', null, { class: 'notif-text' });
      text.append(el('strong', n.title));
      if (n.body) text.append(el('span', n.body, { class: 'notif-body' }));
      const when = el('time', relativeTime(n.created_at), { datetime: n.created_at, title: new Date(n.created_at).toLocaleString() });
      const meta = el('span', null, { class: 'notif-meta' });
      meta.append(el('span', n.category, { class: 'notif-cat' }), when);
      if (!n.is_read) meta.append(el('span', 'Unread', { class: 'sr-only' }));
      text.append(meta);
      main.append(text);
      main.addEventListener('click', () => { if (!n.is_read) change('read', [n.notification_id], true); });
      const actions = el('span', null, { class: 'notif-actions' });
      const toggle = el('button', null, { type: 'button', class: 'icon-btn', title: n.is_read ? 'Mark as unread' : 'Mark as read',
        'aria-label': n.is_read ? `Mark "${n.title}" as unread` : `Mark "${n.title}" as read` });
      toggle.append(svgIcon(n.is_read ? 'undo' : 'check'));
      toggle.addEventListener('click', () => change(n.is_read ? 'unread' : 'read', [n.notification_id]));
      const hide = el('button', null, { type: 'button', class: 'icon-btn bad', title: 'Dismiss', 'aria-label': `Dismiss "${n.title}"` });
      hide.append(svgIcon('close'));
      hide.addEventListener('click', async () => {
        try {
          const r = await api(`${base}/${encodeURIComponent(n.notification_id)}`, { method: 'DELETE' });
          setUnread(r.unread);
          load(true);
        } catch (err) { showError(err.message); }
      });
      actions.append(toggle, hide);
      li.append(main, actions);
      return li;
    }

    function render() {
      list.replaceChildren(...state.items.map(row));
      empty.hidden = state.items.length > 0;
      empty.textContent = state.filter === 'unread' ? 'No unread notifications.' : "You're all caught up.";
    }

    async function load(reset) {
      if (reset) { state.page = 1; state.items = []; }
      showError('');
      try {
        const qs = new URLSearchParams({ page: String(state.page), limit: '10' });
        if (state.filter === 'unread') qs.set('unread_only', 'true');
        const data = await api(`${base}?${qs}`);
        state.items = reset ? data.items : state.items.concat(data.items);
        more.hidden = state.page >= data.pages;
        setUnread(data.unread);
        render();
      } catch (err) {
        showError(err.message);
      }
    }

    async function change(action, ids, quiet) {
      try {
        const body = ids ? { ids } : {};
        const r = await api(`${base}/${action}`, { method: 'POST', json: body });
        setUnread(r.unread);
        if (!quiet) load(true);
      } catch (err) { showError(err.message); }
    }

    async function poll() {
      if (document.hidden) return;
      try {
        const r = await api(`${base}/unread-count`);
        if (r.unread !== state.unread && !wrap.querySelector('[data-menu-panel]').hidden) load(true);
        setUnread(r.unread);
      } catch { /* the bell is optional: keep the page working when communications is down */ }
    }

    wrap.addEventListener('menu:open', () => load(true));
    wrap.querySelector('[data-notif-read-all]').addEventListener('click', () => change('read', null));
    wrap.querySelector('[data-notif-clear]').addEventListener('click', async () => {
      try {
        const r = await api(`${base}/dismiss`, { method: 'POST', json: { read_only: true } });
        setUnread(r.unread);
        load(true);
      } catch (err) { showError(err.message); }
    });
    more.addEventListener('click', () => { state.page += 1; load(false); });
    for (const tab of wrap.querySelectorAll('[data-notif-filter]')) {
      tab.addEventListener('click', () => {
        state.filter = tab.dataset.notifFilter;
        for (const t of wrap.querySelectorAll('[data-notif-filter]')) t.setAttribute('aria-selected', String(t === tab));
        load(true);
      });
    }
    poll();
    setInterval(poll, pollSeconds * 1000);
    document.addEventListener('visibilitychange', () => { if (!document.hidden) poll(); });
  }

  document.addEventListener('DOMContentLoaded', () => {
    initNavToggles();
    initAbout();
    initMenus();
    initProfile();
    initNotifications();
  });
})();
