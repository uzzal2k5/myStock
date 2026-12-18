/* myEye console: single page, no dependencies, no innerHTML for data (XSS-safe DOM building). */
(() => {
  'use strict';

  const API = '/api/v1/myeye';
  const REFRESH_MS = 15000;
  const state = { me: null, timer: null, overview: null };
  const $ = (sel) => document.querySelector(sel);

  // ---------- DOM helpers ----------
  function h(tag, attrs, ...children) {
    const el = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs || {})) {
      if (v === undefined || v === null || v === false) continue;
      if (k === 'class') el.className = v;
      else if (k.startsWith('on')) el.addEventListener(k.slice(2), v);
      else if (k === 'dataset') Object.assign(el.dataset, v);
      else el.setAttribute(k, v === true ? '' : v);
    }
    for (const c of children.flat(Infinity)) {
      if (c === null || c === undefined || c === false) continue;
      el.append(c instanceof Node ? c : document.createTextNode(String(c)));
    }
    return el;
  }
  const svgNs = 'http://www.w3.org/2000/svg';
  function s(tag, attrs, ...children) {
    const el = document.createElementNS(svgNs, tag);
    for (const [k, v] of Object.entries(attrs || {})) el.setAttribute(k, v);
    children.forEach((c) => el.append(c instanceof Node ? c : document.createTextNode(String(c))));
    return el;
  }

  // ---------- formatting ----------
  const fmt = {
    dt: (v) => (v ? new Date(v).toLocaleString() : '-'),
    ago(v) {
      if (!v) return '-';
      const sec = Math.max(0, (Date.now() - new Date(v).getTime()) / 1000);
      if (sec < 60) return `${Math.round(sec)}s ago`;
      if (sec < 3600) return `${Math.round(sec / 60)}m ago`;
      if (sec < 86400) return `${Math.round(sec / 3600)}h ago`;
      return `${Math.round(sec / 86400)}d ago`;
    },
    dur(sec) {
      if (sec === null || sec === undefined) return '-';
      sec = Math.round(sec);
      if (sec < 60) return `${sec}s`;
      if (sec < 3600) return `${Math.floor(sec / 60)}m ${sec % 60}s`;
      if (sec < 86400) return `${Math.floor(sec / 3600)}h ${Math.floor((sec % 3600) / 60)}m`;
      return `${Math.floor(sec / 86400)}d ${Math.floor((sec % 86400) / 3600)}h`;
    },
    bytes(b) {
      if (b === null || b === undefined) return '-';
      const u = ['B', 'KiB', 'MiB', 'GiB', 'TiB'];
      let i = 0;
      while (b >= 1024 && i < u.length - 1) { b /= 1024; i += 1; }
      return `${b.toFixed(b < 10 && i ? 1 : 0)} ${u[i]}`;
    },
    pct: (v, d = 2) => (v === null || v === undefined ? '-' : `${Number(v).toFixed(d)}%`),
    ms: (v) => (v === null || v === undefined ? '-' : `${Math.round(v)} ms`),
    num: (v, d = 2) => (v === null || v === undefined ? '-' : Number(v).toFixed(d)),
  };
  const statusPill = (st) => h('span', { class: `pill s-${st}` }, st);

  // ---------- API ----------
  class ApiError extends Error {}
  async function api(path, { method = 'GET', body, query } = {}) {
    const url = new URL(API + path, window.location.origin);
    for (const [k, v] of Object.entries(query || {})) {
      if (Array.isArray(v)) v.forEach((x) => url.searchParams.append(k, x));
      else if (v !== undefined && v !== null && v !== '') url.searchParams.set(k, v);
    }
    const res = await fetch(url, {
      method, credentials: 'same-origin',
      headers: { 'X-Requested-With': 'myeye', ...(body ? { 'Content-Type': 'application/json' } : {}) },
      body: body ? JSON.stringify(body) : undefined,
    });
    if (res.status === 401 && path !== '/auth/login') {
      showLogin();
      throw new ApiError('Signed out');
    }
    if (res.status === 204) return null;
    const data = res.headers.get('content-type')?.includes('json') ? await res.json() : await res.text();
    if (!res.ok) {
      let detail = data && data.detail ? data.detail : res.statusText;
      if (Array.isArray(detail)) detail = detail.map((d) => `${(d.loc || []).slice(-1)[0]}: ${d.msg}`).join('; ');
      throw new ApiError(detail);
    }
    return data;
  }
  const can = (perm) => !!state.me && state.me.permissions.includes(perm);

  function toast(msg, bad = false) {
    const t = $('#toast');
    t.textContent = msg;
    t.className = `toast${bad ? ' bad' : ''}`;
    t.hidden = false;
    clearTimeout(toast.timer);
    toast.timer = setTimeout(() => { t.hidden = true; }, 5000);
  }

  // Modal form: fields are DOM nodes; onOk(formData) may throw ApiError to keep the dialog open.
  function dialog({ title, body, okText = 'OK', danger = false, onOk }) {
    const dlg = $('#dialog');
    $('#dialog-title').textContent = title;
    $('#dialog-body').replaceChildren(...[].concat(body));
    const err = $('#dialog-error');
    err.hidden = true;
    const ok = $('#dialog-ok');
    ok.textContent = okText;
    ok.className = `btn ${danger ? 'danger' : 'primary'}`;
    const form = $('#dialog-form');
    form.onsubmit = async (ev) => {
      ev.preventDefault();
      ok.disabled = true;
      try {
        await onOk(new FormData(form));
        dlg.close();
      } catch (e) {
        err.textContent = e.message;
        err.hidden = false;
      } finally {
        ok.disabled = false;
      }
    };
    $('#dialog-cancel').onclick = () => dlg.close();
    dlg.showModal();
  }

  // ---------- charts (hand-rolled SVG; CSP allows no external libraries) ----------
  function chart(points, { key, label, unit = '', downKey } = {}) {
    const W = 600; const H = 160; const P = 26;
    const vals = points.map((p) => p[key]).filter((v) => v !== null && v !== undefined);
    if (!vals.length) return h('div', { class: 'empty-state' }, 'No data for this period');
    const t0 = new Date(points[0].t).getTime();
    const t1 = new Date(points[points.length - 1].t).getTime() || t0 + 1;
    const max = Math.max(...vals) * 1.1 || 1;
    const x = (t) => P + ((new Date(t).getTime() - t0) / Math.max(1, t1 - t0)) * (W - 2 * P);
    const y = (v) => H - P - (v / max) * (H - 2 * P);
    const pts = points.filter((p) => p[key] !== null && p[key] !== undefined);
    const line = pts.map((p, i) => `${i ? 'L' : 'M'}${x(p.t).toFixed(1)},${y(p[key]).toFixed(1)}`).join(' ');
    const area = `${line} L${x(pts[pts.length - 1].t).toFixed(1)},${H - P} L${x(pts[0].t).toFixed(1)},${H - P} Z`;
    const svg = s('svg', { viewBox: `0 0 ${W} ${H}`, preserveAspectRatio: 'none', role: 'img', 'aria-label': label || key },
      s('defs', {}, s('linearGradient', { id: 'myeye-grad', x1: 0, x2: 0, y1: 0, y2: 1 },
        s('stop', { offset: 0, 'stop-color': '#22d3ee' }), s('stop', { offset: 1, 'stop-color': '#a855f7', 'stop-opacity': 0 }))),
      s('line', { class: 'axis', x1: P, x2: W - P, y1: H - P, y2: H - P }));
    if (downKey) {
      const step = pts.length > 1 ? (x(pts[1].t) - x(pts[0].t)) : 4;
      pts.filter((p) => p[downKey] < 100).forEach((p) => svg.append(s('rect', {
        class: 'down', x: x(p.t) - step / 2, y: P, width: Math.max(2, step), height: H - 2 * P })));
    }
    svg.append(s('path', { class: 'area', d: area }), s('path', { class: 'line', d: line }),
      s('text', { x: P, y: 12 }, `max ${fmt.num(Math.max(...vals))}${unit}`),
      s('text', { x: P, y: H - 8 }, new Date(t0).toLocaleString()),
      s('text', { x: W - P, y: H - 8, 'text-anchor': 'end' }, new Date(t1).toLocaleString()));
    return h('div', { class: 'chart' }, svg);
  }

  function tableOf(cols, rows, { onRow, empty = 'Nothing to show' } = {}) {
    if (!rows.length) return h('div', { class: 'empty-state' }, empty);
    return h('div', { class: 'table-wrap' }, h('table', {},
      h('thead', {}, h('tr', {}, cols.map((c) => h('th', { class: c.num ? 'num' : '' }, c.label)))),
      h('tbody', {}, rows.map((r) => h('tr', { class: onRow ? 'clickable' : '', onclick: onRow ? () => onRow(r) : null },
        cols.map((c) => h('td', { class: c.num ? 'num' : '' }, c.render ? c.render(r) : (r[c.key] ?? '-'))))))));
  }
  const card = (title, ...children) => h('div', { class: 'card' }, title ? h('h2', {}, title) : null, ...children);
  const kpi = (label, value, cls = '') => h('div', { class: `card kpi ${cls}` }, h('span', { class: 'v' }, value),
    h('span', { class: 'l' }, label));
  const field = (label, input) => h('label', {}, label, input);

  // ---------- pages ----------
  const PAGES = [
    { id: 'overview', label: 'Overview', perm: 'status:read' },
    { id: 'incidents', label: 'Incidents', perm: 'incident:read' },
    { id: 'alerts', label: 'Alerts', perm: 'alert:read' },
    { id: 'logs', label: 'Logs', perm: 'log:read' },
    { id: 'sla', label: 'Availability & SLA', perm: 'sla:read' },
    { id: 'maintenance', label: 'Maintenance', perm: 'status:read' },
    { id: 'actions', label: 'Service actions', perm: 'status:read' },
    { id: 'admin', label: 'Administration', perm: 'operator:manage' },
  ];

  async function pageOverview(view) {
    const o = await api('/overview');
    state.overview = o;
    updateTopbar(o);
    const comps = o.components;
    const count = (f) => comps.filter(f).length;
    const crit = o.open_incidents.critical || 0;
    view.append(h('div', { class: 'grid kpis' },
      kpi('Components', comps.length),
      kpi('Down', count((c) => c.status === 'down'), count((c) => c.status === 'down') ? 'bad' : 'good'),
      kpi('Degraded / impacted', count((c) => ['degraded', 'impacted'].includes(c.status)),
        count((c) => ['degraded', 'impacted'].includes(c.status)) ? 'warn' : 'good'),
      kpi('Open incidents', Object.values(o.open_incidents).reduce((a, b) => a + b, 0), crit ? 'bad' : ''),
      kpi('Firing alerts', o.firing_alerts, o.firing_alerts ? 'warn' : 'good')));
    const groups = {};
    comps.forEach((c) => { (groups[c.group] = groups[c.group] || []).push(c); });
    for (const [group, items] of Object.entries(groups)) {
      view.append(h('div', {}, h('div', { class: 'group-title' }, group), h('div', { class: 'tiles' }, items.map((c) =>
        h('a', { class: `tile s-${c.status}`, href: `#/components/${encodeURIComponent(c.name)}` },
          h('div', { class: 'name' }, h('span', {}, c.display_name, c.critical ? ' ★' : ''), statusPill(c.status)),
          h('div', { class: 'meta' },
            h('span', {}, `24h ${fmt.pct(c.uptime_24h, 2)}`),
            c.latency_ms !== null ? h('span', {}, fmt.ms(c.latency_ms)) : null,
            c.resources.cpu_cores !== undefined ? h('span', {}, `CPU ${fmt.num(c.resources.cpu_cores, 2)}`) : null,
            c.resources.memory_bytes !== undefined ? h('span', {}, `RAM ${fmt.bytes(c.resources.memory_bytes)}`) : null,
            c.open_incidents ? h('span', { class: 'pill critical plain' }, `${c.open_incidents} incident(s)`) : null,
            c.firing_alerts ? h('span', { class: 'pill warning plain' }, `${c.firing_alerts} alert(s)`) : null),
          h('div', { class: 'detail', title: c.detail || '' },
            c.dependencies_down.length ? `Depends on ${c.dependencies_down.join(', ')} (down)` : (c.detail || 'No probe: status from alerts')))))));
    }
    const [incidents, alerts] = await Promise.all([
      api('/incidents', { query: { status: 'unresolved', size: 10 } }),
      api('/alerts').catch(() => ({ items: [] }))]);
    view.append(h('div', { class: 'grid two' },
      card('Open incidents', incidentTable(incidents.items)),
      card('Firing alerts', alertTable(alerts.items.slice(0, 10)))));
  }

  function incidentTable(items) {
    return tableOf([
      { label: 'Severity', render: (r) => h('span', { class: `pill ${r.severity}` }, r.severity) },
      { label: 'Title', key: 'title' },
      { label: 'Component', render: (r) => r.component || '-' },
      { label: 'Status', render: (r) => h('span', { class: `pill ${r.status}` }, r.status) },
      { label: 'Opened', render: (r) => fmt.ago(r.opened_at) },
      { label: 'Duration', num: true, render: (r) => fmt.dur(r.duration_seconds) },
    ], items, { onRow: (r) => { window.location.hash = `#/incidents/${r.id}`; }, empty: 'No incidents' });
  }

  function alertTable(items) {
    return tableOf([
      { label: 'Severity', render: (r) => h('span', { class: `pill ${r.severity}` }, r.severity) },
      { label: 'Alert', render: (r) => h('div', {}, h('b', {}, r.alertname), h('div', { class: 'muted small' }, r.summary || '')) },
      { label: 'Component', render: (r) => r.component || '-' },
      { label: 'Since', render: (r) => fmt.ago(r.starts_at) },
      { label: 'State', render: (r) => (r.silenced_by && r.silenced_by.length ? 'silenced' : r.state) },
    ], items, { empty: 'No alerts firing' });
  }

  async function pageComponent(view, name) {
    const c = await api(`/components/${encodeURIComponent(name)}`);
    $('#title').textContent = c.display_name;
    const rt = c.runtime_status || {};
    const head = card(null, h('div', { class: 'row' },
      h('div', {}, h('h2', {}, c.display_name, ' ', statusPill(c.status)), h('div', { class: 'muted' }, c.description || '')),
      h('div', { class: 'actions' },
        can('healthcheck:run') ? h('button', { class: 'btn', onclick: () => runCheck(c.name) }, 'Run health check') : null,
        can('action:execute') ? c.available_actions.map((a) => h('button', {
          class: `btn ${a === 'restart' ? 'danger' : ''}`, onclick: () => actionDialog(c, a) }, a[0].toUpperCase() + a.slice(1))) : null,
        can('log:read') ? h('a', { class: 'btn ghost', href: `#/logs?service=${encodeURIComponent(c.name)}` }, 'Logs') : null)),
      h('dl', { class: 'kv' },
        h('dt', {}, 'Health check'), h('dd', {}, `${c.probe_type}: ${c.detail || '-'} (${fmt.ago(c.last_checked_at)})`),
        h('dt', {}, 'Status since'), h('dd', {}, fmt.dt(c.since)),
        h('dt', {}, 'Availability'), h('dd', {}, `24h ${fmt.pct(c.uptime_24h)} · 7d ${fmt.pct(c.uptime_7d)} · SLA target ${c.sla_target}%`),
        h('dt', {}, 'Depends on'), h('dd', {}, c.depends_on.length ? c.depends_on.map((d) => h('a', { href: `#/components/${d}` }, d, ' ')) : '-'),
        h('dt', {}, 'Used by'), h('dd', {}, c.dependents.length ? c.dependents.map((d) => h('a', { href: `#/components/${d}` }, d, ' ')) : '-'),
        h('dt', {}, 'Resources'), h('dd', {}, Object.keys(c.resources).length
          ? `CPU ${fmt.num(c.resources.cpu_cores, 3)} cores · memory ${fmt.bytes(c.resources.memory_bytes)} · rx ${fmt.bytes(c.resources.network_rx_bytes)}/s · tx ${fmt.bytes(c.resources.network_tx_bytes)}/s${c.resources.restarts !== undefined ? ` · restarts 1h ${fmt.num(c.resources.restarts, 0)}` : ''}`
          : 'No resource metrics')));
    view.append(head);

    const windowSel = h('select', {}, ['1h', '6h', '24h', '7d', '30d'].map((w) => h('option', { value: w, selected: w === '24h' }, w)));
    const charts = h('div', { class: 'grid two' });
    const loadCharts = async () => {
      const w = windowSel.value;
      const [hist, cpu, mem] = await Promise.all([
        api(`/components/${name}/history`, { query: { window: w } }),
        api(`/components/${name}/resources`, { query: { metric: 'cpu_cores', window: w } }).catch(() => ({ points: [] })),
        api(`/components/${name}/resources`, { query: { metric: 'memory_bytes', window: w } }).catch(() => ({ points: [] }))]);
      charts.replaceChildren(
        card('Health-check latency (red = failed checks)', chart(hist.points, { key: 'latency_ms', unit: ' ms', downKey: 'availability' })),
        card('Availability per interval', chart(hist.points, { key: 'availability', unit: '%' })),
        card('CPU (cores)', chart(cpu.points, { key: 'value' })),
        card('Memory (bytes)', chart(mem.points.map((p) => ({ ...p, value: p.value / 1048576 })), { key: 'value', unit: ' MiB' })));
    };
    windowSel.onchange = loadCharts;
    view.append(h('div', { class: 'filters' }, field('Period', windowSel)), charts);
    await loadCharts();

    let runtime;
    if (rt.pods) {
      runtime = card(`Kubernetes ${rt.kind} ${rt.namespace}/${rt.workload}: ${rt.ready}/${rt.desired} ready`, tableOf([
        { label: 'Pod', key: 'name' }, { label: 'Phase', key: 'phase' },
        { label: 'Ready', render: (p) => (p.ready ? 'yes' : h('span', { class: 'pill bad' }, 'no')) },
        { label: 'Restarts', key: 'restarts', num: true },
        { label: 'Problems', render: (p) => p.reasons.join(', ') || '-' }, { label: 'Node', key: 'node' },
      ], rt.pods, { empty: 'No pods' }), h('div', { class: 'muted small' }, `Images: ${(rt.images || []).join(', ')}`));
    } else if (rt.runtime === 'podman') {
      runtime = card('Container', h('dl', { class: 'kv' },
        h('dt', {}, 'Name'), h('dd', {}, rt.container), h('dt', {}, 'State'), h('dd', {}, rt.state || '-'),
        h('dt', {}, 'Health'), h('dd', {}, rt.health || '-'), h('dt', {}, 'Restarts'), h('dd', {}, rt.restarts),
        h('dt', {}, 'Started'), h('dd', {}, fmt.dt(rt.started_at)), h('dt', {}, 'Image'), h('dd', {}, rt.image || '-')));
    } else {
      runtime = card('Runtime', h('div', { class: 'muted' }, rt.error || rt.detail || 'No runtime information'));
    }
    view.append(h('div', { class: 'grid two' }, runtime,
      card('Recent service actions', tableOf([
        { label: 'When', render: (r) => fmt.ago(r.requested_at) }, { label: 'Action', key: 'action' },
        { label: 'By', key: 'requested_by' }, { label: 'Result', render: (r) => h('span', { class: `pill ${r.status === 'succeeded' ? 'good' : 'bad'}` }, r.status) },
        { label: 'Reason', key: 'reason' }], c.recent_actions, { empty: 'No actions yet' }))));
    view.append(card('Latest health checks', tableOf([
      { label: 'Checked', render: (r) => fmt.dt(r.checked_at) }, { label: 'Status', render: (r) => statusPill(r.status) },
      { label: 'Latency', num: true, render: (r) => fmt.ms(r.latency_ms) }, { label: 'Detail', key: 'detail' },
      { label: 'Source', key: 'source' }], c.recent_checks)));
  }

  async function runCheck(name) {
    try {
      const r = await api(`/components/${encodeURIComponent(name)}/health-check`, { method: 'POST' });
      toast(r.result ? `${name}: ${r.result.status} (${r.result.detail})` : `${name} has no health check`, r.result && r.result.status === 'down');
      route();
    } catch (e) { toast(e.message, true); }
  }

  function actionDialog(c, action) {
    const reason = h('textarea', { name: 'reason', required: true, minlength: 10, placeholder: 'Why is this needed? (recorded in the audit log)' });
    const replicas = h('input', { name: 'replicas', type: 'number', min: c.scale ? c.scale.min : 0, max: c.scale ? c.scale.max : 1, required: true,
      value: (c.runtime_status && c.runtime_status.desired) || (c.scale ? c.scale.min : 1) });
    const confirm = h('input', { name: 'confirm', required: true, placeholder: c.name, autocomplete: 'off' });
    const explain = {
      restart: 'Restarts failed (not ready) pods, or the container on Podman.',
      redeploy: 'Rolling restart of every pod with zero downtime.',
      scale: `Sets the number of replicas (${c.scale ? `${c.scale.min} to ${c.scale.max}` : ''}).`,
    }[action];
    dialog({
      title: `${action[0].toUpperCase() + action.slice(1)} ${c.display_name}`, okText: action, danger: true,
      body: [h('div', { class: 'warnbox' }, explain, ' This is recorded with your name and reason.'),
        action === 'scale' ? field('Replicas', replicas) : null, field('Reason', reason),
        field(`Type ${c.name} to confirm`, confirm)].filter(Boolean),
      onOk: async (fd) => {
        if (fd.get('confirm') !== c.name) throw new ApiError('Type the component name exactly to confirm');
        const r = await api(`/components/${encodeURIComponent(c.name)}/actions`, { method: 'POST', body: {
          action, reason: fd.get('reason'), confirm: true, replicas: action === 'scale' ? Number(fd.get('replicas')) : undefined } });
        toast(r.result);
        route();
      },
    });
  }

  async function pageIncidents(view, params) {
    const status = h('select', { name: 'status' }, ['unresolved', 'open', 'acknowledged', 'resolved', ''].map((v) =>
      h('option', { value: v, selected: v === (params.get('status') ?? 'unresolved') }, v || 'all')));
    const severity = h('select', {}, ['', 'critical', 'warning', 'info'].map((v) => h('option', { value: v }, v || 'any')));
    const component = h('select', {}, h('option', { value: '' }, 'any'), (state.overview?.components || []).map((c) => h('option', { value: c.name }, c.display_name)));
    const list = h('div');
    const load = async () => {
      const r = await api('/incidents', { query: { status: status.value, severity: severity.value, component: component.value, size: 100 } });
      list.replaceChildren(h('div', { class: 'muted small' }, `${r.total} incident(s)`), incidentTable(r.items));
    };
    [status, severity, component].forEach((el) => { el.onchange = load; });
    view.append(card(null, h('div', { class: 'row' }, h('div', { class: 'filters' },
      field('Status', status), field('Severity', severity), field('Component', component)),
    can('incident:manage') ? h('button', { class: 'btn primary', onclick: newIncident }, 'Declare incident') : null), list));
    await load();
  }

  function newIncident() {
    dialog({
      title: 'Declare an incident', okText: 'Open incident',
      body: [field('Title', h('input', { name: 'title', required: true, minlength: 3 })),
        field('Severity', h('select', { name: 'severity' }, ['critical', 'warning', 'info'].map((v) => h('option', { value: v, selected: v === 'warning' }, v)))),
        field('Component', h('select', { name: 'component' }, h('option', { value: '' }, '(none)'),
          (state.overview?.components || []).map((c) => h('option', { value: c.name }, c.display_name)))),
        field('Summary', h('textarea', { name: 'summary' }))],
      onOk: async (fd) => {
        const r = await api('/incidents', { method: 'POST', body: { title: fd.get('title'), severity: fd.get('severity'),
          component: fd.get('component') || null, summary: fd.get('summary') || null } });
        window.location.hash = `#/incidents/${r.id}`;
      },
    });
  }

  async function pageIncident(view, id) {
    const i = await api(`/incidents/${id}`);
    $('#title').textContent = 'Incident';
    const act = (action, label, cls = '') => h('button', { class: `btn ${cls}`, onclick: () => incidentAction(i, action, label) }, label);
    view.append(card(null, h('div', { class: 'row' },
      h('div', {}, h('h2', {}, i.title), h('div', { class: 'actions' }, h('span', { class: `pill ${i.severity}` }, i.severity),
        h('span', { class: `pill ${i.status}` }, i.status), h('span', { class: 'pill plain' }, i.source))),
      can('incident:manage') ? h('div', { class: 'actions' },
        i.status === 'open' ? act('acknowledge', 'Acknowledge') : null,
        i.status !== 'resolved' ? act('resolve', 'Resolve', 'primary') : act('reopen', 'Reopen'),
        act('note', 'Add note')) : null),
    h('dl', { class: 'kv' },
      h('dt', {}, 'Component'), h('dd', {}, i.component ? h('a', { href: `#/components/${i.component}` }, i.component) : '-'),
      h('dt', {}, 'Opened'), h('dd', {}, fmt.dt(i.opened_at)),
      h('dt', {}, 'Acknowledged'), h('dd', {}, i.acknowledged_at ? `${fmt.dt(i.acknowledged_at)} by ${i.acknowledged_by}` : '-'),
      h('dt', {}, 'Resolved'), h('dd', {}, i.resolved_at ? `${fmt.dt(i.resolved_at)} by ${i.resolved_by}` : '-'),
      h('dt', {}, 'Duration'), h('dd', {}, fmt.dur(i.duration_seconds)),
      h('dt', {}, 'Summary'), h('dd', {}, i.summary || '-'),
      Object.keys(i.labels || {}).length ? [h('dt', {}, 'Labels'), h('dd', { class: 'mono' }, Object.entries(i.labels).map(([k, v]) => `${k}=${v}`).join('  '))] : null)));
    view.append(card('Timeline', h('ul', { class: 'timeline' }, i.events.map((e) => h('li', {},
      h('div', { class: 'when' }, `${fmt.dt(e.at)} · ${e.actor}`), h('b', {}, e.kind), e.note ? h('div', {}, e.note) : null)))));
  }

  function incidentAction(i, action, label) {
    dialog({
      title: `${label}: ${i.title}`, okText: label,
      body: [field(action === 'note' ? 'Note' : 'Note (optional)', h('textarea', { name: 'note', required: action === 'note' }))],
      onOk: async (fd) => {
        await api(`/incidents/${i.id}/events`, { method: 'POST', body: { action, note: fd.get('note') || null } });
        route();
      },
    });
  }

  async function pageAlerts(view) {
    const [alerts, silences, thresholds] = await Promise.all([
      api('/alerts').catch((e) => ({ items: [], error: e.message })), api('/silences').catch(() => ({ items: [] })), api('/thresholds')]);
    view.append(card(null, h('div', { class: 'row' }, h('h2', {}, `Firing alerts (${alerts.items.length})`),
      can('alert:silence') ? h('button', { class: 'btn', onclick: () => silenceDialog() }, 'Silence…') : null),
    alerts.error ? h('div', { class: 'error' }, alerts.error) : alertTable(alerts.items)));
    view.append(card('Active silences', tableOf([
      { label: 'Matchers', render: (r) => r.matchers.map((m) => `${m.name}=${m.value}`).join(', ') },
      { label: 'Comment', key: 'comment' }, { label: 'By', key: 'createdBy' },
      { label: 'Until', render: (r) => fmt.dt(r.endsAt) },
      { label: '', render: (r) => (can('alert:silence') ? h('button', { class: 'btn small', onclick: async () => {
        await api(`/silences/${r.id}`, { method: 'DELETE' }); route();
      } }, 'Expire') : '') }], silences.items, { empty: 'No silences' })));
    view.append(card('Alert thresholds', h('p', { class: 'muted small' },
      'Prometheus alert rules compare against these values. Changes apply within a minute and are audited.'),
    tableOf([
      { label: 'Threshold', render: (r) => h('div', {}, h('b', {}, r.description), h('div', { class: 'muted small mono' }, r.key)) },
      { label: 'Value', num: true, render: (r) => `${r.value} ${r.unit}` },
      { label: 'Default', num: true, render: (r) => `${r.default}` },
      { label: 'Changed', render: (r) => (r.updated_by ? `${fmt.ago(r.updated_at)} by ${r.updated_by}` : '-') },
      { label: '', render: (r) => (can('threshold:manage') ? h('button', { class: 'btn small', onclick: () => thresholdDialog(r) }, 'Edit') : '') },
    ], thresholds.items)));
  }

  function silenceDialog() {
    dialog({
      title: 'Silence alerts', okText: 'Silence',
      body: [field('Alert name (optional)', h('input', { name: 'alertname' })),
        field('Component (optional)', h('select', { name: 'component' }, h('option', { value: '' }, '(any)'),
          (state.overview?.components || []).map((c) => h('option', { value: c.name }, c.display_name)))),
        field('Hours', h('input', { name: 'hours', type: 'number', min: 0.25, max: 168, step: 0.25, value: 2, required: true })),
        field('Comment', h('input', { name: 'comment', required: true, minlength: 5 }))],
      onOk: async (fd) => {
        await api('/silences', { method: 'POST', body: { alertname: fd.get('alertname') || null, component: fd.get('component') || null,
          hours: Number(fd.get('hours')), comment: fd.get('comment') } });
        route();
      },
    });
  }

  function thresholdDialog(t) {
    dialog({
      title: t.description, okText: 'Save',
      body: [field(`Value (${t.unit}, ${t.min} to ${t.max}, default ${t.default})`,
        h('input', { name: 'value', type: 'number', step: 'any', min: t.min, max: t.max, value: t.value, required: true }))],
      onOk: async (fd) => { await api(`/thresholds/${t.key}`, { method: 'PUT', body: { value: Number(fd.get('value')) } }); route(); },
    });
  }

  async function pageLogs(view, params) {
    const services = await api('/logs/services').catch(() => ({ items: [] }));
    const svc = h('select', { multiple: true, size: 4 }, services.items.map((x) => h('option', { value: x, selected: params.getAll('service').includes(x) }, x)));
    const level = h('select', { multiple: true, size: 4 }, ['ERROR', 'CRITICAL', 'WARNING', 'INFO', 'DEBUG'].map((x) =>
      h('option', { value: x, selected: params.getAll('level').includes(x) }, x)));
    const text = h('input', { placeholder: 'contains…', value: params.get('q') || '' });
    const exclude = h('input', { placeholder: 'excluding…' });
    const cid = h('input', { placeholder: 'correlation ID', value: params.get('cid') || '' });
    const since = h('select', {}, [['15m', 0.25], ['1h', 1], ['6h', 6], ['24h', 24], ['7d', 168]].map(([l, v]) => h('option', { value: v, selected: l === '1h' }, l)));
    const out = h('div');
    const run = async () => {
      out.replaceChildren(h('div', { class: 'muted' }, 'Searching…'));
      const to = new Date();
      const from = new Date(to.getTime() - Number(since.value) * 3600e3);
      try {
        const r = await api('/logs', { query: { service: [...svc.selectedOptions].map((o) => o.value), level: [...level.selectedOptions].map((o) => o.value),
          contains: text.value, exclude: exclude.value, correlation_id: cid.value, from: from.toISOString(), to: to.toISOString(), limit: 500 } });
        out.replaceChildren(h('div', { class: 'muted small mono' }, `${r.count} line(s) · ${r.query}`),
          r.lines.length ? h('div', { class: 'logs' }, r.lines.map((l) => h('div', { class: 'line' },
            h('span', { class: 'muted' }, new Date(l.ts).toLocaleString()),
            h('span', {}, l.service || '-'),
            h('span', { class: `lvl-${(l.level || '').toUpperCase()}` }, l.level || '-'),
            h('span', { class: 'msg' }, l.message || l.line,
              l.correlation_id ? [' ', h('span', { class: 'cid', title: 'Show every log line of this request', onclick: () => { cid.value = l.correlation_id; svc.selectedIndex = -1; run(); } }, `#${l.correlation_id.slice(0, 8)}`)] : null)))) : h('div', { class: 'empty-state' }, 'No log lines match'));
      } catch (e) { out.replaceChildren(h('div', { class: 'error' }, e.message)); }
    };
    view.append(card(null, h('form', { class: 'filters', onsubmit: (e) => { e.preventDefault(); run(); } },
      field('Services', svc), field('Levels', level), h('label', { class: 'grow' }, 'Text', text), field('Exclude', exclude),
      field('Correlation ID', cid), field('Last', since), h('button', { class: 'btn primary', type: 'submit' }, 'Search'))), card(null, out));
    await run();
  }

  async function pageSla(view) {
    const today = new Date();
    const iso = (d) => d.toISOString().slice(0, 10);
    const from = h('input', { type: 'date', value: iso(new Date(today.getTime() - 30 * 864e5)) });
    const to = h('input', { type: 'date', value: iso(today) });
    const out = h('div', { class: 'grid' });
    const range = () => ({ from: `${from.value}T00:00:00Z`, to: `${to.value}T23:59:59Z` });
    const csv = h('a', { class: 'btn' }, 'Download CSV');
    const load = async () => {
      const q = range();
      csv.href = `${API}/sla?format=csv&from=${encodeURIComponent(q.from)}&to=${encodeURIComponent(q.to)}`;
      const [r, d] = await Promise.all([api('/sla', { query: q }), api('/downtimes', { query: { ...q, limit: 200 } })]);
      out.replaceChildren(
        h('div', { class: 'grid kpis' }, kpi('Components measured', r.summary.components), kpi('SLA met', r.summary.met, 'good'),
          kpi('SLA breached', r.summary.breached, r.summary.breached ? 'bad' : 'good'), kpi('Outages', r.summary.outages),
          kpi('Total downtime', fmt.dur(r.summary.total_downtime_seconds))),
        card('Availability by component (planned maintenance excluded)', tableOf([
          { label: 'Component', render: (x) => h('a', { href: `#/components/${x.component}` }, x.display_name) },
          { label: 'Availability', num: true, render: (x) => fmt.pct(x.availability, 3) },
          { label: 'Target', num: true, render: (x) => `${x.sla_target}%` },
          { label: 'SLA', render: (x) => (x.met === null ? '-' : h('span', { class: `pill ${x.met ? 'good' : 'bad'}` }, x.met ? 'met' : 'breached')) },
          { label: 'Error budget left', num: true, render: (x) => h('span', { class: x.error_budget_remaining_seconds < 0 ? 'error' : '' }, fmt.dur(x.error_budget_remaining_seconds)) },
          { label: 'Downtime', num: true, render: (x) => fmt.dur(x.downtime_seconds) },
          { label: 'Outages', num: true, key: 'outages' },
          { label: 'MTTR', num: true, render: (x) => fmt.dur(x.mttr_seconds) },
          { label: 'Incidents (crit/warn)', num: true, render: (x) => `${x.incidents.critical} / ${x.incidents.warning}` },
        ], r.components)),
        card('Downtime records', tableOf([
          { label: 'Component', key: 'component' }, { label: 'Started', render: (x) => fmt.dt(x.started_at) },
          { label: 'Ended', render: (x) => (x.ended_at ? fmt.dt(x.ended_at) : h('span', { class: 'pill bad' }, 'ongoing')) },
          { label: 'Duration', num: true, render: (x) => fmt.dur(x.duration_seconds) }, { label: 'Cause', key: 'reason' },
          { label: 'Incident', render: (x) => (x.incident_id ? h('a', { href: `#/incidents/${x.incident_id}` }, 'open') : '-') },
        ], d.items, { empty: 'No downtime in this period' })));
    };
    [from, to].forEach((el) => { el.onchange = load; });
    view.append(card(null, h('div', { class: 'row' }, h('div', { class: 'filters' }, field('From', from), field('To', to)), csv)), out);
    await load();
  }

  async function pageMaintenance(view) {
    const r = await api('/maintenance', { query: { include_past: true } });
    view.append(card(null, h('div', { class: 'row' }, h('p', { class: 'muted' },
      'During a maintenance window failed health checks do not open incidents, and the time is excluded from SLA reports.'),
    can('maintenance:manage') ? h('button', { class: 'btn primary', onclick: maintenanceDialog }, 'Schedule maintenance') : null),
    tableOf([
      { label: 'Component', render: (x) => x.component || 'All components' }, { label: 'Starts', render: (x) => fmt.dt(x.starts_at) },
      { label: 'Ends', render: (x) => fmt.dt(x.ends_at) }, { label: 'Reason', key: 'reason' }, { label: 'By', key: 'created_by' },
      { label: '', render: (x) => (can('maintenance:manage') && new Date(x.ends_at) > new Date()
        ? h('button', { class: 'btn small', onclick: async () => { await api(`/maintenance/${x.id}`, { method: 'DELETE' }); route(); } }, 'Cancel') : '') },
    ], r.items, { empty: 'No maintenance windows' })));
  }

  function maintenanceDialog() {
    const local = (d) => new Date(d.getTime() - d.getTimezoneOffset() * 6e4).toISOString().slice(0, 16);
    dialog({
      title: 'Schedule maintenance', okText: 'Schedule',
      body: [field('Component', h('select', { name: 'component' }, h('option', { value: '' }, 'All components'),
        (state.overview?.components || []).map((c) => h('option', { value: c.name }, c.display_name)))),
      field('Starts', h('input', { name: 'starts', type: 'datetime-local', required: true, value: local(new Date()) })),
      field('Ends', h('input', { name: 'ends', type: 'datetime-local', required: true, value: local(new Date(Date.now() + 3600e3)) })),
      field('Reason', h('input', { name: 'reason', required: true, minlength: 5 }))],
      onOk: async (fd) => {
        await api('/maintenance', { method: 'POST', body: { component: fd.get('component') || null,
          starts_at: new Date(fd.get('starts')).toISOString(), ends_at: new Date(fd.get('ends')).toISOString(), reason: fd.get('reason') } });
        route();
      },
    });
  }

  async function pageActions(view) {
    const r = await api('/actions', { query: { limit: 200 } });
    view.append(card('Service action history', tableOf([
      { label: 'When', render: (x) => fmt.dt(x.requested_at) },
      { label: 'Component', render: (x) => h('a', { href: `#/components/${x.component}` }, x.component) },
      { label: 'Action', render: (x) => `${x.action}${x.params && x.params.replicas !== undefined ? ` → ${x.params.replicas}` : ''}` },
      { label: 'By', key: 'requested_by' },
      { label: 'Outcome', render: (x) => h('span', { class: `pill ${x.status === 'succeeded' ? 'good' : 'bad'}` }, x.status) },
      { label: 'Reason', key: 'reason' }, { label: 'Result', key: 'result' },
    ], r.items, { empty: 'No service actions yet' })));
  }

  async function pageAdmin(view) {
    const [ops, channels, audit] = await Promise.all([api('/operators'), api('/channels'), api('/audit', { query: { size: 100 } })]);
    view.append(card(null, h('div', { class: 'row' }, h('h2', {}, 'Operators'),
      h('button', { class: 'btn primary', onclick: operatorDialog }, 'Add operator')),
    h('p', { class: 'muted small' }, 'viewer: dashboards, incidents, SLA · operator: + logs, incident handling, silences, health checks, service actions · admin: + thresholds, channels, operators, audit log'),
    tableOf([
      { label: 'Username', key: 'username' }, { label: 'Name', key: 'display_name' }, { label: 'Role', key: 'role' },
      { label: 'Status', render: (o) => (o.active ? (o.locked_until && new Date(o.locked_until) > new Date() ? h('span', { class: 'pill warn' }, 'locked') : h('span', { class: 'pill good' }, 'active')) : h('span', { class: 'pill bad' }, 'disabled')) },
      { label: 'Last sign-in', render: (o) => fmt.ago(o.last_login_at) },
      { label: '', render: (o) => h('button', { class: 'btn small', onclick: () => editOperator(o) }, 'Edit') }], ops.items)));
    view.append(card(null, h('div', { class: 'row' }, h('h2', {}, 'Notification channels'),
      h('button', { class: 'btn primary', onclick: channelDialog }, 'Add channel')),
    tableOf([
      { label: 'Name', key: 'name' }, { label: 'Type', key: 'kind' }, { label: 'Target', key: 'target_masked' },
      { label: 'Minimum severity', key: 'min_severity' }, { label: 'Enabled', render: (c) => (c.enabled ? 'yes' : 'no') },
      { label: '', render: (c) => h('div', { class: 'actions' },
        h('button', { class: 'btn small', onclick: async () => {
          const r = await api(`/channels/${c.id}/test`, { method: 'POST' });
          toast(r.results.map((x) => `${x.channel}: ${x.ok ? 'sent' : `failed (${x.error})`}`).join(', '), !r.results.every((x) => x.ok));
        } }, 'Test'),
        h('button', { class: 'btn small', onclick: async () => { await api(`/channels/${c.id}`, { method: 'PATCH', body: { enabled: !c.enabled } }); route(); } }, c.enabled ? 'Disable' : 'Enable'),
        h('button', { class: 'btn small danger', onclick: () => dialog({ title: `Delete ${c.name}?`, okText: 'Delete', danger: true, body: [h('p', {}, 'Notifications stop going to this channel.')],
          onOk: async () => { await api(`/channels/${c.id}`, { method: 'DELETE' }); route(); } }) }, 'Delete')) }],
    channels.items, { empty: 'No channels: incidents are only shown here' })));
    view.append(card(`Audit log (${audit.total})`, tableOf([
      { label: 'When', render: (a) => fmt.dt(a.at) }, { label: 'Who', render: (a) => `${a.actor}${a.actor_role ? ` (${a.actor_role})` : ''}` },
      { label: 'Action', key: 'action' }, { label: 'Target', render: (a) => a.target || '-' },
      { label: 'Outcome', render: (a) => h('span', { class: `pill ${a.outcome === 'success' ? 'good' : 'bad'}` }, a.outcome) },
      { label: 'Details', render: (a) => h('span', { class: 'mono' }, JSON.stringify(a.detail)) },
      { label: 'From', render: (a) => a.client_ip || '-' }], audit.items)));
  }

  const roleSelect = (value) => h('select', { name: 'role' }, ['viewer', 'operator', 'admin'].map((r) => h('option', { value: r, selected: r === value }, r)));
  function operatorDialog() {
    dialog({
      title: 'Add operator', okText: 'Create',
      body: [field('Username', h('input', { name: 'username', required: true, pattern: '[a-zA-Z0-9._\\-]{3,64}' })),
        field('Display name', h('input', { name: 'display_name', required: true })), field('Email', h('input', { name: 'email', type: 'email' })),
        field('Role', roleSelect('viewer')),
        field('Initial password (12+ characters, 3 of: lower, upper, digit, symbol)', h('input', { name: 'password', type: 'password', required: true, minlength: 12, autocomplete: 'new-password' }))],
      onOk: async (fd) => {
        await api('/operators', { method: 'POST', body: { username: fd.get('username'), display_name: fd.get('display_name'),
          email: fd.get('email') || null, role: fd.get('role'), password: fd.get('password') } });
        route();
      },
    });
  }
  function editOperator(o) {
    dialog({
      title: `Edit ${o.username}`, okText: 'Save',
      body: [field('Display name', h('input', { name: 'display_name', value: o.display_name, required: true })), field('Role', roleSelect(o.role)),
        field('Status', h('select', { name: 'active' }, h('option', { value: 'true', selected: o.active }, 'active'), h('option', { value: 'false', selected: !o.active }, 'disabled'))),
        field('New password (optional, signs the operator out)', h('input', { name: 'password', type: 'password', minlength: 12, autocomplete: 'new-password' })),
        h('label', {}, h('span', {}, h('input', { type: 'checkbox', name: 'unlock' }), ' Unlock after failed sign-ins'))],
      onOk: async (fd) => {
        const body = { display_name: fd.get('display_name'), role: fd.get('role'), active: fd.get('active') === 'true' };
        if (fd.get('password')) body.password = fd.get('password');
        if (fd.get('unlock')) body.unlock = true;
        await api(`/operators/${o.id}`, { method: 'PATCH', body });
        route();
      },
    });
  }
  function channelDialog() {
    dialog({
      title: 'Add notification channel', okText: 'Add',
      body: [field('Name', h('input', { name: 'name', required: true })),
        field('Type', h('select', { name: 'kind' }, ['email', 'slack', 'teams', 'webhook'].map((k) => h('option', { value: k }, k)))),
        field('Target (email addresses separated by commas, or an https:// webhook URL; stored encrypted)', h('input', { name: 'target', required: true })),
        field('Minimum severity', h('select', { name: 'min_severity' }, ['critical', 'warning', 'info'].map((k) => h('option', { value: k, selected: k === 'warning' }, k))))],
      onOk: async (fd) => {
        await api('/channels', { method: 'POST', body: { name: fd.get('name'), kind: fd.get('kind'), target: fd.get('target'), min_severity: fd.get('min_severity') } });
        route();
      },
    });
  }

  // ---------- shell ----------
  function updateTopbar(o) {
    const pill = $('#overall');
    pill.className = `pill s-${o.overall}`;
    pill.textContent = o.overall === 'up' ? 'all systems operational' : (o.overall === 'down' ? 'critical outage' : 'degraded');
    $('#updated').textContent = `updated ${new Date(o.generated_at).toLocaleTimeString()}`;
    const link = $('#grafana-link');
    if (o.links && o.links.grafana) { link.href = o.links.grafana; link.hidden = false; }
    const count = Object.values(o.open_incidents).reduce((a, b) => a + b, 0);
    const badge = document.querySelector('nav a[data-page="incidents"] .count');
    if (badge) { badge.textContent = count; badge.hidden = !count; }
  }

  function renderNav(active) {
    $('#nav').replaceChildren(...PAGES.filter((p) => can(p.perm)).map((p) => h('a', {
      href: `#/${p.id}`, class: p.id === active ? 'active' : '', dataset: { page: p.id } }, p.label,
    p.id === 'incidents' ? h('span', { class: 'count', hidden: true }, '0') : null)));
  }

  async function route() {
    clearTimeout(state.timer);
    const [path, qs] = (window.location.hash.slice(2) || 'overview').split('?');
    const params = new URLSearchParams(qs || '');
    const [page, arg] = path.split('/');
    const active = page === 'components' ? 'overview' : page;
    renderNav(active);
    const meta = PAGES.find((p) => p.id === active);
    $('#title').textContent = meta ? meta.label : 'myEye';
    const view = h('section', { id: 'view', class: 'view', 'aria-live': 'polite' });
    try {
      if (page === 'components' && arg) await pageComponent(view, decodeURIComponent(arg));
      else if (page === 'incidents' && arg) await pageIncident(view, arg);
      else if (page === 'incidents') await pageIncidents(view, params);
      else if (page === 'alerts') await pageAlerts(view);
      else if (page === 'logs') await pageLogs(view, params);
      else if (page === 'sla') await pageSla(view);
      else if (page === 'maintenance') await pageMaintenance(view);
      else if (page === 'actions') await pageActions(view);
      else if (page === 'admin' && can('operator:manage')) await pageAdmin(view);
      else await pageOverview(view);
    } catch (e) {
      if (!(e instanceof ApiError && e.message === 'Signed out')) view.append(card('Something went wrong', h('div', { class: 'error' }, e.message)));
    }
    $('#view').replaceWith(view);
    if (!state.overview || page !== 'overview') api('/overview').then(updateTopbar).catch(() => {});
    if (['overview', 'components', ''].includes(page) || !page) state.timer = setTimeout(() => { if (!$('#dialog').open) route(); }, REFRESH_MS);
  }

  function showLogin() {
    clearTimeout(state.timer);
    state.me = null;
    $('#shell').hidden = true;
    $('#login').hidden = false;
  }

  async function start() {
    try {
      state.me = await api('/auth/me');
    } catch { return; }
    $('#login').hidden = true;
    $('#shell').hidden = false;
    $('#who').replaceChildren(h('b', {}, state.me.display_name), `${state.me.username} · ${state.me.role}`);
    route();
  }

  document.addEventListener('DOMContentLoaded', () => {
    const theme = localStorage.getItem('myeye-theme') || 'dark';
    document.documentElement.dataset.theme = theme;
    $('#theme').textContent = theme === 'dark' ? 'Light theme' : 'Dark theme';
    $('#theme').onclick = () => {
      const next = document.documentElement.dataset.theme === 'dark' ? 'light' : 'dark';
      document.documentElement.dataset.theme = next;
      localStorage.setItem('myeye-theme', next);
      $('#theme').textContent = next === 'dark' ? 'Light theme' : 'Dark theme';
    };
    $('#login-form').addEventListener('submit', async (ev) => {
      ev.preventDefault();
      const fd = new FormData(ev.target);
      const err = $('#login-error');
      err.hidden = true;
      try {
        await api('/auth/login', { method: 'POST', body: { username: fd.get('username'), password: fd.get('password') } });
        ev.target.reset();
        await start();
      } catch (e) { err.textContent = e.message; err.hidden = false; }
    });
    $('#logout').onclick = async () => { try { await api('/auth/logout', { method: 'POST' }); } finally { showLogin(); } };
    window.addEventListener('hashchange', route);
    showLogin();
    start();
  });
})();
