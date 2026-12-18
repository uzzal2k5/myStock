'use strict';

// Partial navigation for signed-in pages. Header, sidebar, footer and their state (open menus, the
// Settings group, the notification bell's polling) stay as they are; only main .page-body is fetched
// and swapped. The server renders just that body when asked with X-myStock-Nav: partial
// (partials/header.ejs). Page scripts re-run through myStock.page (app.js), and anything this cannot
// handle safely (another deploy, a sign-in redirect, a network error) falls back to a normal page load.
(function () {
  const my = window.myStock;
  if (!my || !my.lifecycle || !window.fetch || !window.DOMParser || !window.history.pushState) return;
  const main = document.getElementById('main');
  if (!main) return;

  const VERSION = document.documentElement.dataset.assetVersion;
  const NOT_PAGES = /^\/(api|static|login|logout|healthz|favicon\.ico)(\/|$)/;
  const SKELETON_DELAY_MS = 140; // fast pages swap with no skeleton at all, so nothing flashes
  const progress = main.querySelector('[data-nav-progress]');
  const status = main.querySelector('[data-nav-status]');
  const reduceMotion = window.matchMedia('(prefers-reduced-motion: reduce)');

  let inflight = null;
  let skeletonTimer = null;
  let shownPath = window.location.pathname + window.location.search;

  const body = () => main.querySelector('.page-body');

  function pageUrl(href) {
    let url;
    try { url = new URL(href, window.location.href); } catch { return null; }
    if (url.origin !== window.location.origin || NOT_PAGES.test(url.pathname)) return null;
    return url;
  }

  // ---- sidebar state: active item, Settings group open when a settings page is shown ----
  function setActive(key) {
    for (const link of document.querySelectorAll('.sidebar [data-nav-key]')) {
      const on = link.dataset.navKey === key;
      link.classList.toggle('active', on);
      if (on) link.setAttribute('aria-current', 'page');
      else link.removeAttribute('aria-current');
    }
    const onSettings = key.startsWith('settings');
    for (const btn of document.querySelectorAll('.sidebar [data-nav-toggle="settings"]')) {
      btn.classList.toggle('current', onSettings);
      // open it for a settings page; otherwise leave it as the person last had it
      if (onSettings && btn.getAttribute('aria-expanded') !== 'true') {
        btn.setAttribute('aria-expanded', 'true');
        const panel = document.getElementById(btn.getAttribute('aria-controls'));
        if (panel) panel.hidden = false;
      }
    }
  }

  // ---- loading state (inside the content area only) ----
  function skeleton() {
    const wrap = my.el('div', null, { class: 'nav-skeleton', 'aria-hidden': 'true' });
    wrap.append(my.el('div', null, { class: 'sk sk-title' }), my.el('div', null, { class: 'sk sk-line' }));
    const grid = my.el('div', null, { class: 'sk-grid' });
    for (let i = 0; i < 3; i += 1) grid.append(my.el('div', null, { class: 'sk sk-card' }));
    wrap.append(grid, my.el('div', null, { class: 'sk sk-table' }));
    return wrap;
  }

  function startLoading() {
    clearTimeout(skeletonTimer);
    main.setAttribute('aria-busy', 'true');
    progress.classList.remove('done');
    progress.classList.add('active');
    skeletonTimer = setTimeout(() => {
      // Still waiting: stop the old page and show where the new one will appear.
      my.lifecycle.leave();
      const current = body();
      current.classList.add('is-loading');
      current.replaceChildren(skeleton());
    }, SKELETON_DELAY_MS);
  }

  function stopLoading() {
    clearTimeout(skeletonTimer);
    main.removeAttribute('aria-busy');
    progress.classList.remove('active');
    progress.classList.add('done');
  }

  function rememberScroll() {
    const state = Object.assign({}, window.history.state, { nav: true, scrollY: window.scrollY });
    window.history.replaceState(state, '');
  }

  function hardLoad(url) { window.location.assign(url); }

  async function navigate(url, { push = true, scrollY = 0, navKey = '' } = {}) {
    if (inflight) inflight.abort();
    const request = new AbortController();
    inflight = request;
    document.dispatchEvent(new CustomEvent('mystock:navigate', { detail: { url: url.href } }));
    if (push) rememberScroll();
    if (navKey) setActive(navKey); // highlight the menu item at once; the page confirms it when it arrives
    startLoading();

    let res;
    let html;
    try {
      res = await fetch(url.href, {
        headers: { 'x-mystock-nav': 'partial', accept: 'text/html' },
        credentials: 'same-origin',
        signal: request.signal,
      });
      html = await res.text();
    } catch (err) {
      if (err.name === 'AbortError') return;
      hardLoad(url.href);
      return;
    }
    if (inflight !== request) return;
    inflight = null;

    const finalUrl = new URL(res.url || url.href);
    const doc = new DOMParser().parseFromString(html, 'text/html');
    const fresh = doc.querySelector('.page-body[data-partial]');
    // Signed out (login page), a new deploy (other CSS/JS) or not a page: load it the normal way.
    if (!fresh || fresh.dataset.assetVersion !== VERSION || finalUrl.origin !== window.location.origin) {
      hardLoad(finalUrl.href + (finalUrl.hash ? '' : url.hash));
      return;
    }

    stopLoading();
    my.lifecycle.leave();
    const node = document.importNode(fresh, true);
    delete node.dataset.partial;
    const scripts = JSON.parse(node.dataset.scripts || '[]');
    for (const attr of ['scripts', 'title', 'active', 'assetVersion']) delete node.dataset[attr];
    if (!reduceMotion.matches) node.classList.add('nav-enter');
    body().replaceWith(node);

    const path = finalUrl.pathname + finalUrl.search;
    if (push) window.history.pushState({ nav: true, scrollY: 0 }, '', path + url.hash);
    else if (path !== shownPath) window.history.replaceState({ nav: true, scrollY }, '', path + url.hash);
    shownPath = path;
    document.title = fresh.dataset.title || document.title;
    setActive(fresh.dataset.active || '');

    const target = url.hash ? document.getElementById(decodeURIComponent(url.hash.slice(1))) : null;
    if (target) target.scrollIntoView();
    else window.scrollTo(0, scrollY);
    main.scrollTop = 0;
    node.focus({ preventScroll: true });
    status.textContent = `${fresh.dataset.title || 'Page'} loaded`;

    await my.lifecycle.enter(scripts);
  }

  // ---- links ----
  document.addEventListener('click', (event) => {
    if (event.defaultPrevented || event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
    const link = event.target.closest('a[href]');
    if (!link || link.hasAttribute('download') || 'fullNav' in link.dataset) return;
    if (link.target && link.target !== '_self') return;
    const url = pageUrl(link.getAttribute('href'));
    if (!url) return;
    const samePage = url.pathname + url.search === window.location.pathname + window.location.search;
    if (samePage && url.hash) return; // in-page anchor: let the browser scroll
    event.preventDefault();
    navigate(url, { navKey: link.closest('.sidebar') ? link.dataset.navKey || '' : '' });
  });

  // ---- GET forms (the header search) ----
  document.addEventListener('submit', (event) => {
    const form = event.target;
    if (event.defaultPrevented || (form.method || 'get').toLowerCase() !== 'get' || 'fullNav' in form.dataset) return;
    if (form.target && form.target !== '_self') return;
    const url = pageUrl(form.getAttribute('action') || window.location.pathname);
    if (!url) return;
    event.preventDefault();
    url.search = new URLSearchParams(new FormData(form)).toString();
    navigate(url);
  });

  // ---- back / forward ----
  window.addEventListener('popstate', (event) => {
    const path = window.location.pathname + window.location.search;
    if (path === shownPath) return; // only the #hash changed
    const url = pageUrl(window.location.href);
    if (!url) { window.location.reload(); return; }
    navigate(url, { push: false, scrollY: (event.state && event.state.scrollY) || 0 });
  });

  // Browsers restore scroll themselves on a full load; we do it for swapped pages.
  if ('scrollRestoration' in window.history) window.history.scrollRestoration = 'manual';
  window.history.replaceState(Object.assign({}, window.history.state, { nav: true }), '');
}());
