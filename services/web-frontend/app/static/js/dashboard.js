'use strict';

// myStock Command Center. Every figure comes from the tenant-scoped service APIs
// (operations dashboard counters, inventory analytics, inventory expiring) through
// the BFF proxy. All text is written with textContent; charts are plain SVG.
// Runs on every visit to the page, also after partial navigation (nav.js); `scope` ends with the page.
window.myStock.page(function (scope) {
  const root = document.getElementById('dashboard');
  if (!root || !window.myStock) return;
  const { api } = window.myStock;
  const SVG = 'http://www.w3.org/2000/svg'; // hardcoding: allow (SVG XML namespace name, not an endpoint)
  const reduceMotion = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  // Entry animations play once, on the first paint. Later refreshes update in place.
  let intro = !reduceMotion;
  const tooltip = document.getElementById('tooltip');

  const PALETTE = ['#22d3ee', '#a855f7', '#f472b6', '#a3e635', '#fbbf24', '#60a5fa', '#2dd4bf', '#fb923c', '#f87171', '#94a3b8'];
  const KIND = {
    license: { label: 'Licences', color: '#22d3ee' },
    subscription: { label: 'Subscriptions', color: '#a855f7' },
    domain: { label: 'Domains', color: '#2dd4bf' },
    ssl_tls: { label: 'SSL/TLS', color: '#f472b6' },
    warranty: { label: 'Warranties', color: '#fbbf24' },
  };
  const ACTIVITY = {
    assign: { label: 'Assigned', color: '#22d3ee' },
    unassign: { label: 'Returned', color: '#f472b6' },
  };

  const state = {
    summary: null,
    analytics: null,
    expiring: [],
    composition: 'category',
    hiddenSlices: new Set(),
    hiddenKinds: new Set(),
    hiddenActivity: new Set(),
    upcomingDays: 30,
    upcomingKind: 'all',
  };

  // ---------- helpers ----------
  function svg(tag, attrs, parent) {
    const node = document.createElementNS(SVG, tag);
    for (const [k, v] of Object.entries(attrs || {})) node.setAttribute(k, v);
    if (parent) parent.append(node);
    return node;
  }
  function h(tag, cls, text) {
    const node = document.createElement(tag);
    if (cls) node.className = cls;
    if (text !== undefined && text !== null) node.textContent = String(text);
    return node;
  }
  const pretty = (key) => String(key).replace(/_/g, ' ').replace(/\b\w/g, (c) => c.toUpperCase());
  const nf = new Intl.NumberFormat();
  const fmt = (n) => nf.format(Math.round(n));

  function countUp(node, target, suffix = '') {
    const from = Number(node.dataset.value || 0);
    node.dataset.value = String(target);
    if (reduceMotion || from === target) { node.textContent = fmt(target) + suffix; return; }
    const start = performance.now();
    const dur = 450;
    const step = (now) => {
      const t = Math.min(1, (now - start) / dur);
      const eased = 1 - Math.pow(1 - t, 3);
      const v = from + (target - from) * eased;
      node.textContent = (suffix === '%' ? v.toFixed(1) : fmt(v)) + suffix;
      if (t < 1) requestAnimationFrame(step);
    };
    requestAnimationFrame(step);
  }

  function showTip(event, title, rows) {
    tooltip.replaceChildren(h('strong', null, title));
    for (const [label, value, color] of rows) {
      const line = h('div', 'tip-row');
      const sw = h('i', 'sw');
      if (color) sw.style.setProperty('background', color);
      line.append(sw, h('span', null, label), h('b', null, value));
      tooltip.append(line);
    }
    tooltip.hidden = false;
    const pad = 14;
    const { innerWidth: w } = window;
    const rect = tooltip.getBoundingClientRect();
    let x = event.clientX + pad;
    if (x + rect.width > w - 8) x = event.clientX - rect.width - pad;
    tooltip.style.setProperty('left', `${x}px`);
    tooltip.style.setProperty('top', `${event.clientY + pad}px`);
  }
  const hideTip = () => { tooltip.hidden = true; };

  function legend(list, entries, hidden, onToggle) {
    list.replaceChildren();
    for (const { key, label, color, value } of entries) {
      const li = h('li');
      const btn = h('button', hidden.has(key) ? 'off' : '');
      btn.type = 'button';
      btn.setAttribute('aria-pressed', String(!hidden.has(key)));
      const sw = h('i', 'sw');
      sw.style.setProperty('background', color);
      btn.append(sw, h('span', null, label));
      if (value !== undefined) btn.append(h('b', null, fmt(value)));
      btn.addEventListener('click', () => {
        if (hidden.has(key)) hidden.delete(key); else hidden.add(key);
        onToggle();
      });
      li.append(btn);
      list.append(li);
    }
  }

  function empty(container, message) {
    const node = h('p', 'empty', message);
    container.replaceChildren(node);
  }

  // ---------- KPI cards ----------
  function kpi(name, value, sub, suffix) {
    const card = root.querySelector(`[data-kpi="${name}"]`);
    if (!card) return;
    const strong = card.querySelector('[data-count]');
    const subNode = card.querySelector('[data-sub]');
    if (value === null || value === undefined) {
      strong.textContent = '–';
      subNode.textContent = 'No access';
      card.classList.add('dim');
      return;
    }
    card.classList.remove('dim');
    countUp(strong, value, suffix || '');
    subNode.textContent = sub || '';
  }

  function sparkline(node, values) {
    node.replaceChildren();
    if (!values.length) return;
    const max = Math.max(1, ...values);
    const step = 100 / Math.max(1, values.length - 1);
    const pts = values.map((v, i) => [i * step, 26 - (v / max) * 22]);
    const line = pts.map((p, i) => `${i ? 'L' : 'M'}${p[0].toFixed(1)},${p[1].toFixed(1)}`).join(' ');
    svg('path', { d: `${line} L100,28 L0,28 Z`, class: 'spark-area' }, node);
    svg('path', { d: line, class: 'spark-line' }, node);
  }

  function renderKpis() {
    const s = state.summary;
    const a = state.analytics;
    if (a) {
      kpi('assets', a.hardware.total + a.vms.total, `${fmt(a.hardware.total)} hardware · ${fmt(a.vms.total)} VMs`);
      kpi('seats', a.licenses.utilization_pct, `${fmt(a.licenses.seats_used)} of ${fmt(a.licenses.seats_total)} seats in use`, '%');
      const meter = root.querySelector('[data-meter]');
      meter.style.setProperty('--w', `${Math.min(100, a.licenses.utilization_pct)}%`);
      meter.classList.toggle('hot', a.licenses.utilization_pct >= 90);
      kpi('expiring', a.expiring_next_30_days, 'licences, certificates & warranties');
      const running = a.vms.by_status.running || 0;
      kpi('vms', a.vms.total, `${fmt(running)} running`);
      sparkline(root.querySelector('[data-spark]'), a.assignment_activity.map((d) => d.assign + d.unassign));
    } else if (s) {
      kpi('assets', s.hardware + s.laptops + s.vms, `${fmt(s.hardware + s.laptops)} hardware · ${fmt(s.vms)} VMs`);
      kpi('seats', null);
      kpi('expiring', s.expiring_within_30_days, 'licences, certificates & warranties');
      kpi('vms', s.vms, 'tracked');
    } else {
      ['assets', 'seats', 'expiring', 'vms'].forEach((k) => kpi(k, null));
    }
    if (s) {
      kpi('procurement', s.open_prs + s.open_pos, `${fmt(s.open_prs)} PR · ${fmt(s.open_pos)} PO`);
      kpi('tasks', s.pending_tasks, `${fmt(s.upcoming_meetings)} meetings coming up`);
    } else {
      kpi('procurement', null);
      kpi('tasks', null);
    }
    const expCard = root.querySelector('[data-kpi="expiring"]');
    const expCount = a ? a.expiring_next_30_days : s && s.expiring_within_30_days;
    expCard.classList.toggle('alert', Boolean(expCount));
  }

  // ---------- Donut ----------
  function compositionData() {
    const a = state.analytics;
    if (!a) return [];
    const source = { category: a.hardware.by_category, status: a.hardware.by_status, vms: a.vms.by_status }[state.composition];
    return Object.entries(source || {})
      .sort((x, y) => y[1] - x[1])
      .map(([key, value], i) => ({ key, label: pretty(key), value, color: PALETTE[i % PALETTE.length] }));
  }

  function renderDonut() {
    const chart = document.getElementById('donut');
    const list = document.getElementById('donut-legend');
    chart.replaceChildren();
    const data = compositionData();
    const visible = data.filter((d) => !state.hiddenSlices.has(d.key));
    const total = visible.reduce((t, d) => t + d.value, 0);
    svg('circle', { cx: 100, cy: 100, r: 70, class: 'donut-track' }, chart);
    const center = svg('text', { x: 100, y: 96, class: 'donut-value' }, chart);
    const caption = svg('text', { x: 100, y: 118, class: 'donut-caption' }, chart);
    const setCenter = (value, label) => { center.textContent = fmt(value); caption.textContent = label; };
    const unit = state.composition === 'vms' ? 'virtual machines' : 'hardware assets';
    setCenter(total, unit);
    let offset = 25; // start at 12 o'clock (pathLength 100)
    const gap = visible.length > 1 ? 0.8 : 0;
    for (const d of visible) {
      const pct = total ? (d.value / total) * 100 : 0;
      const seg = svg('circle', {
        cx: 100, cy: 100, r: 70, pathLength: 100, class: 'donut-seg', stroke: d.color,
        'stroke-dasharray': intro ? '0 100' : `${Math.max(0, pct - gap)} ${100 - pct + gap}`,
        'stroke-dashoffset': String(offset), tabindex: '0',
      }, chart);
      if (intro) {
        requestAnimationFrame(() => requestAnimationFrame(() =>
          seg.setAttribute('stroke-dasharray', `${Math.max(0, pct - gap)} ${100 - pct + gap}`)));
      }
      const enter = (ev) => {
        seg.classList.add('hover');
        setCenter(d.value, `${d.label} · ${pct.toFixed(0)}%`);
        if (ev.clientX) showTip(ev, d.label, [['Count', fmt(d.value), d.color], ['Share', `${pct.toFixed(1)}%`]]);
      };
      const leave = () => { seg.classList.remove('hover'); setCenter(total, unit); hideTip(); };
      seg.addEventListener('mousemove', enter);
      seg.addEventListener('focus', enter);
      seg.addEventListener('mouseleave', leave);
      seg.addEventListener('blur', leave);
      offset -= pct;
    }
    if (!data.length) setCenter(0, state.analytics ? 'nothing tracked yet' : 'no inventory access');
    legend(list, data, state.hiddenSlices, renderDonut);
  }

  // ---------- Licence bars ----------
  function renderLicenses() {
    const box = document.getElementById('license-bars');
    const a = state.analytics;
    const totalNode = document.getElementById('license-total');
    if (!a) { empty(box, 'No inventory access.'); totalNode.textContent = ''; return; }
    totalNode.textContent = `${fmt(a.licenses.total)} licences & subscriptions`;
    const rows = a.licenses.top;
    if (!rows.length) { empty(box, 'Add licences with seat counts to see utilisation.'); return; }
    box.replaceChildren();
    rows.forEach((r, i) => {
      const row = h('div', 'bar-row');
      const head = h('div', 'bar-head');
      head.append(h('span', 'bar-name', r.product_name), h('span', 'bar-val', `${fmt(r.used_seats)} / ${fmt(r.total_seats)}`));
      const track = h('div', 'bar-track');
      const fill = h('i', `bar-fill ${r.utilization_pct >= 95 ? 'crit' : r.utilization_pct >= 80 ? 'hot' : ''}`);
      fill.style.setProperty('--w', intro ? '0%' : `${Math.min(100, r.utilization_pct)}%`);
      fill.style.setProperty('--delay', `${i * 70}ms`);
      track.append(fill, h('b', 'bar-pct', `${r.utilization_pct.toFixed(0)}%`));
      row.append(head, track);
      row.addEventListener('mousemove', (ev) => showTip(ev, r.product_name, [
        ['Vendor', r.vendor || '—'], ['Type', pretty(r.item_type)], ['Seats used', `${fmt(r.used_seats)} of ${fmt(r.total_seats)}`],
        ['Free seats', fmt(Math.max(0, r.total_seats - r.used_seats))], ['Expires', r.expiry_date || 'No expiry'],
      ]));
      row.addEventListener('mouseleave', hideTip);
      box.append(row);
      if (intro) requestAnimationFrame(() => requestAnimationFrame(() =>
        fill.style.setProperty('--w', `${Math.min(100, r.utilization_pct)}%`)));
    });
  }

  // ---------- Axis helper ----------
  // Axis maximum that splits into 4 whole, round ticks (4, 8, 12, 20, 40, 60, 80, 100, 200...).
  function niceMax(v) {
    const raw = Math.max(1, Math.ceil(v / 4));
    const p = Math.pow(10, Math.floor(Math.log10(raw)));
    const step = [1, 2, 3, 5, 10].find((x) => x * p >= raw) * p;
    return step * 4;
  }
  function yGrid(chart, box, max, ticks = 4) {
    for (let i = 0; i <= ticks; i += 1) {
      const y = box.y + box.h - (box.h * i) / ticks;
      svg('line', { x1: box.x, x2: box.x + box.w, y1: y, y2: y, class: 'grid-line' }, chart);
      const t = svg('text', { x: box.x - 8, y: y + 4, class: 'axis-label end' }, chart);
      t.textContent = fmt((max * i) / ticks);
    }
  }

  // ---------- Expiry timeline (stacked columns) ----------
  function renderTimeline() {
    const chart = document.getElementById('timeline');
    chart.replaceChildren();
    const a = state.analytics;
    const kinds = Object.keys(KIND);
    const months = a ? a.expiry_timeline : [];
    const totals = kinds.map((k) => months.reduce((t, m) => t + m[k], 0));
    legend(document.getElementById('timeline-legend'),
      kinds.map((k, i) => ({ key: k, label: KIND[k].label, color: KIND[k].color, value: totals[i] })),
      state.hiddenKinds, renderTimeline);
    const shown = kinds.filter((k) => !state.hiddenKinds.has(k));
    const box = { x: 40, y: 14, w: 664, h: 190 };
    const max = niceMax(Math.max(0, ...months.map((m) => shown.reduce((t, k) => t + m[k], 0))));
    yGrid(chart, box, max);
    if (!months.length) {
      const t = svg('text', { x: 372, y: 115, class: 'axis-label mid' }, chart);
      t.textContent = a ? 'Nothing expires in the next 12 months' : 'No inventory access';
      return;
    }
    const slot = box.w / months.length;
    const bw = Math.min(34, slot * 0.56);
    months.forEach((m, i) => {
      const x = box.x + i * slot + (slot - bw) / 2;
      const g = svg('g', { class: 'col', tabindex: '0' }, chart);
      svg('rect', { x: box.x + i * slot, y: box.y, width: slot, height: box.h, class: 'col-hit' }, g);
      let y = box.y + box.h;
      shown.forEach((k, j) => {
        if (!m[k]) return;
        const hgt = (m[k] / max) * box.h;
        y -= hgt;
        const r = svg('rect', { x, y, width: bw, height: Math.max(hgt - 1.5, 1), rx: 3, fill: KIND[k].color, class: 'col-seg' }, g);
        r.style.setProperty('--delay', `${i * 40 + j * 20}ms`);
      });
      const label = svg('text', { x: x + bw / 2, y: box.y + box.h + 22, class: 'axis-label mid' }, chart);
      const [yr, mo] = m.month.split('-').map(Number);
      label.textContent = new Date(yr, mo - 1, 1).toLocaleString(undefined, { month: 'short' }) + (mo === 1 || i === 0 ? ` ’${String(yr).slice(2)}` : '');
      const total = shown.reduce((t, k) => t + m[k], 0);
      const tip = (ev) => showTip(ev, new Date(yr, mo - 1, 1).toLocaleString(undefined, { month: 'long', year: 'numeric' }),
        [...shown.filter((k) => m[k]).map((k) => [KIND[k].label, fmt(m[k]), KIND[k].color]), ['Total', fmt(total)]]);
      g.addEventListener('mousemove', tip);
      g.addEventListener('mouseleave', hideTip);
    });
  }

  // ---------- Capacity orbits ----------
  function renderCapacity() {
    const box = document.getElementById('capacity');
    const a = state.analytics;
    if (!a) { empty(box, 'No inventory access.'); return; }
    const items = [
      { label: 'vCPU', value: a.vms.vcpu, unit: 'cores', color: '#22d3ee' },
      { label: 'Memory', value: a.vms.ram_gb, unit: 'GB', color: '#a855f7' },
      { label: 'Storage', value: a.vms.storage_gb >= 1024 ? a.vms.storage_gb / 1024 : a.vms.storage_gb,
        unit: a.vms.storage_gb >= 1024 ? 'TB' : 'GB', color: '#f472b6' },
    ];
    if (box.childElementCount !== items.length) {
      box.replaceChildren();
      items.forEach((it, i) => {
        const cell = h('div', 'orbit');
        cell.style.setProperty('--c', it.color);
        cell.style.setProperty('--spin', `${14 + i * 5}s`);
        const ring = svg('svg', { viewBox: '0 0 100 100', 'aria-hidden': 'true', class: 'spin' });
        svg('circle', { cx: 50, cy: 50, r: 44, class: 'orbit-a' }, ring);
        svg('circle', { cx: 50, cy: 50, r: 36, class: 'orbit-b' }, ring);
        const val = h('strong', null, '0');
        val.dataset.count = '';
        cell.append(ring, val, h('span', 'orbit-unit', it.unit), h('span', 'orbit-label', it.label));
        box.append(cell);
      });
    }
    items.forEach((it, i) => countUp(box.children[i].querySelector('strong'), it.value));
  }

  // ---------- Activity area chart ----------
  function smooth(points) {
    if (points.length < 2) return points.length ? `M${points[0][0]},${points[0][1]}` : '';
    let d = `M${points[0][0]},${points[0][1]}`;
    for (let i = 0; i < points.length - 1; i += 1) {
      const [x0, y0] = points[i];
      const [x1, y1] = points[i + 1];
      const cx = (x0 + x1) / 2;
      d += ` C${cx},${y0} ${cx},${y1} ${x1},${y1}`;
    }
    return d;
  }

  function renderActivity() {
    const chart = document.getElementById('activity');
    chart.replaceChildren();
    const a = state.analytics;
    const days = a ? a.assignment_activity : [];
    const keys = Object.keys(ACTIVITY);
    legend(document.getElementById('activity-legend'),
      keys.map((k) => ({ key: k, label: ACTIVITY[k].label, color: ACTIVITY[k].color, value: days.reduce((t, d) => t + d[k], 0) })),
      state.hiddenActivity, renderActivity);
    const box = { x: 36, y: 12, w: 590, h: 170 };
    const shown = keys.filter((k) => !state.hiddenActivity.has(k));
    const max = niceMax(Math.max(0, ...days.flatMap((d) => shown.map((k) => d[k]))));
    yGrid(chart, box, max);
    if (!days.length) {
      const t = svg('text', { x: 331, y: 100, class: 'axis-label mid' }, chart);
      t.textContent = 'No inventory access';
      return;
    }
    const step = box.w / Math.max(1, days.length - 1);
    const X = (i) => box.x + i * step;
    const Y = (v) => box.y + box.h - (v / max) * box.h;
    const defs = svg('defs', {}, chart);
    for (const k of shown) {
      const id = `grad-${k}`;
      const lg = svg('linearGradient', { id, x1: 0, y1: 0, x2: 0, y2: 1 }, defs);
      svg('stop', { offset: '0', 'stop-color': ACTIVITY[k].color, 'stop-opacity': '0.45' }, lg);
      svg('stop', { offset: '1', 'stop-color': ACTIVITY[k].color, 'stop-opacity': '0' }, lg);
      const pts = days.map((d, i) => [X(i), Y(d[k])]);
      const line = smooth(pts);
      svg('path', { d: `${line} L${X(days.length - 1)},${box.y + box.h} L${box.x},${box.y + box.h} Z`, fill: `url(#${id})`, class: 'area' }, chart);
      svg('path', { d: line, stroke: ACTIVITY[k].color, class: 'area-line', pathLength: 100 }, chart);
    }
    days.forEach((d, i) => {
      if (i % 5 !== (days.length - 1) % 5) return;
      const t = svg('text', { x: X(i), y: box.y + box.h + 22, class: 'axis-label mid' }, chart);
      t.textContent = new Date(`${d.day}T00:00:00`).toLocaleDateString(undefined, { month: 'short', day: 'numeric' });
    });
    const cross = svg('line', { y1: box.y, y2: box.y + box.h, class: 'crosshair', visibility: 'hidden' }, chart);
    const dots = shown.map((k) => svg('circle', { r: 4.5, fill: ACTIVITY[k].color, class: 'dot', visibility: 'hidden' }, chart));
    const hit = svg('rect', { x: box.x, y: box.y, width: box.w, height: box.h, class: 'col-hit' }, chart);
    hit.addEventListener('mousemove', (ev) => {
      const rect = chart.getBoundingClientRect();
      const vx = ((ev.clientX - rect.left) / rect.width) * 640;
      const i = Math.max(0, Math.min(days.length - 1, Math.round((vx - box.x) / step)));
      const d = days[i];
      cross.setAttribute('x1', X(i)); cross.setAttribute('x2', X(i)); cross.setAttribute('visibility', 'visible');
      shown.forEach((k, j) => { dots[j].setAttribute('cx', X(i)); dots[j].setAttribute('cy', Y(d[k])); dots[j].setAttribute('visibility', 'visible'); });
      showTip(ev, new Date(`${d.day}T00:00:00`).toLocaleDateString(undefined, { weekday: 'short', month: 'short', day: 'numeric' }),
        shown.map((k) => [ACTIVITY[k].label, fmt(d[k]), ACTIVITY[k].color]));
    });
    hit.addEventListener('mouseleave', () => {
      cross.setAttribute('visibility', 'hidden');
      dots.forEach((dot) => dot.setAttribute('visibility', 'hidden'));
      hideTip();
    });
  }

  // ---------- Upcoming renewals ----------
  function renderUpcoming() {
    const list = document.getElementById('upcoming');
    const chips = document.getElementById('upcoming-filter');
    if (!root.dataset.expiring) { empty(list, 'No inventory access.'); chips.replaceChildren(); return; }
    const inWindow = state.expiring.filter((i) => i.days_remaining <= state.upcomingDays);
    const counts = {};
    for (const i of inWindow) counts[i.kind] = (counts[i.kind] || 0) + 1;
    chips.replaceChildren();
    for (const key of ['all', ...Object.keys(KIND)]) {
      const n = key === 'all' ? inWindow.length : counts[key] || 0;
      if (key !== 'all' && !n) continue;
      const chip = h('button', `chip ${state.upcomingKind === key ? 'on' : ''}`);
      chip.type = 'button';
      if (key !== 'all') chip.style.setProperty('--c', KIND[key].color);
      chip.append(h('span', null, key === 'all' ? 'All' : KIND[key].label), h('b', null, n));
      chip.addEventListener('click', () => { state.upcomingKind = key; renderUpcoming(); });
      chips.append(chip);
    }
    const items = inWindow.filter((i) => state.upcomingKind === 'all' || i.kind === state.upcomingKind);
    if (!items.length) { empty(list, `Nothing expires in the next ${state.upcomingDays} days.`); return; }
    list.replaceChildren();
    items.slice(0, 12).forEach((item, idx) => {
      const li = h('li', item.days_remaining <= 7 ? 'urgent' : item.days_remaining <= 30 ? 'soon' : '');
      li.style.setProperty('--delay', `${idx * 40}ms`);
      const kind = KIND[item.kind] || { label: pretty(item.kind), color: '#94a3b8' };
      const sw = h('i', 'sw');
      sw.style.setProperty('background', kind.color);
      const text = h('div', 'up-text');
      text.append(h('span', 'up-title', item.title), h('span', 'up-meta', `${kind.label} · ${item.expiry_date}`));
      const badge = h('span', 'days', item.days_remaining === 0 ? 'today' : `${item.days_remaining} d`);
      li.append(sw, text, badge);
      list.append(li);
    });
  }

  // Each panel re-renders only when its own data changed, so a 30-second poll that
  // returns the same numbers leaves the page untouched (no rebuilt or re-animated charts).
  const signatures = {};
  function changed(key, data) {
    const sig = JSON.stringify(data === undefined ? null : data);
    if (signatures[key] === sig) return false;
    signatures[key] = sig;
    return true;
  }

  function renderAll() {
    const a = state.analytics;
    const stable = a ? { ...a, generated_at: null } : null;
    if (changed('kpis', [state.summary, stable])) renderKpis();
    if (changed('donut', a && [a.hardware, a.vms.by_status])) renderDonut();
    if (changed('licenses', a && a.licenses)) renderLicenses();
    if (changed('timeline', a && a.expiry_timeline)) renderTimeline();
    if (changed('capacity', a && a.vms)) renderCapacity();
    if (changed('activity', a && a.assignment_activity)) renderActivity();
    if (changed('upcoming', [Boolean(root.dataset.expiring), state.expiring])) renderUpcoming();
    if (intro) {
      intro = false;
      // Let the first-paint animations finish before switching them off for updates.
      setTimeout(() => root.classList.add('settled'), 2000);
    }
  }

  // ---------- data ----------
  const status = document.getElementById('dash-status');
  async function load(url) {
    if (!url) return null;
    try { return await api(url); } catch (err) { return { __error: err.message }; }
  }
  async function refresh() {
    const [summary, analytics, expiring] = await Promise.all([
      load(root.dataset.summary), load(root.dataset.analytics), load(root.dataset.expiring),
    ]);
    const errors = [summary, analytics, expiring].filter((r) => r && r.__error).map((r) => r.__error);
    // A failed poll keeps the last good data on screen instead of blanking the panels.
    if (!summary || !summary.__error) state.summary = summary;
    if (!analytics || !analytics.__error) state.analytics = analytics;
    if (!expiring || !expiring.__error) state.expiring = expiring ? expiring.items : [];
    renderAll();
    root.classList.add('ready');
    status.textContent = errors.length
      ? `Partial data: ${errors[0]}`
      : `Live · updated ${new Date().toLocaleTimeString()}`;
    root.classList.toggle('degraded', errors.length > 0);
  }

  // ---------- interactions ----------
  for (const seg of root.querySelectorAll('[data-seg]')) {
    seg.addEventListener('click', (ev) => {
      const btn = ev.target.closest('button');
      if (!btn) return;
      seg.querySelectorAll('button').forEach((b) => b.classList.toggle('on', b === btn));
      if (seg.dataset.seg === 'composition') {
        state.composition = btn.dataset.value;
        state.hiddenSlices.clear();
        renderDonut();
      } else {
        state.upcomingDays = Number(btn.dataset.value);
        state.upcomingKind = 'all';
        renderUpcoming();
      }
    });
  }

  // Subtle 3D tilt on KPI cards.
  if (!reduceMotion) {
    for (const card of root.querySelectorAll('.kpi')) {
      card.addEventListener('mousemove', (ev) => {
        const r = card.getBoundingClientRect();
        const px = (ev.clientX - r.left) / r.width - 0.5;
        const py = (ev.clientY - r.top) / r.height - 0.5;
        card.style.setProperty('--rx', `${(-py * 8).toFixed(2)}deg`);
        card.style.setProperty('--ry', `${(px * 10).toFixed(2)}deg`);
        card.style.setProperty('--mx', `${((px + 0.5) * 100).toFixed(1)}%`);
        card.style.setProperty('--my', `${((py + 0.5) * 100).toFixed(1)}%`);
      });
      card.addEventListener('mouseleave', () => {
        card.style.setProperty('--rx', '0deg');
        card.style.setProperty('--ry', '0deg');
      });
    }
  }

  const clock = document.getElementById('dash-clock');
  const tickClock = () => {
    const now = new Date();
    clock.replaceChildren(h('b', null, now.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })),
      h('span', null, now.toLocaleDateString(undefined, { weekday: 'long', month: 'long', day: 'numeric' })));
  };
  tickClock();
  scope.every(tickClock, 15000);

  const seconds = Number(root.dataset.pollSeconds) || 30;
  const ring = document.getElementById('dash-ring');
  let left = seconds;
  const tick = () => {
    if (document.hidden) return;
    left -= 1;
    if (left <= 0) { left = seconds; refresh(); }
    ring.style.setProperty('stroke-dashoffset', String(100 - (left / seconds) * 100));
  };
  document.getElementById('dash-refresh').addEventListener('click', () => { left = seconds; refresh(); tick(); });
  window.addEventListener('scroll', hideTip, { passive: true, signal: scope.signal });
  refresh();
  scope.every(tick, 1000);
});
