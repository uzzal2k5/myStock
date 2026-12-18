'use strict';

// myStock date-time picker: one reusable component for every date, time and date-time field.
//
// Any <input type="date">, <input type="datetime-local">, <input type="time"> or <input data-dtp="date|datetime|time">
// is enhanced automatically, including inputs added later (dialogs, partial navigation). The original input keeps
// its name and stays the field's value holder, in the same format the browser would give
// (YYYY-MM-DD, YYYY-MM-DDTHH:mm, HH:mm), so existing form code, validation and the APIs are unchanged.
// A visible text box next to it shows the value in the app's date format and accepts typed dates.
//
// Open: double-click the field, click the calendar button, or press Alt+ArrowDown / F4.
// In the popup: click selects, double-click a day or a time confirms and closes; Enter confirms, Escape cancels.
// Times are local wall-clock time; the footer names the time zone they are in.
// Opt out with data-dtp="native". Read-only API: window.myStock.dates (format, parse).
(function () {
  const SVG = 'http://www.w3.org/2000/svg'; // hardcoding: allow (SVG XML namespace name, not an endpoint)
  const TYPE_MODE = { date: 'date', 'datetime-local': 'datetime', time: 'time' };
  const SELECTOR = 'input[type="date"], input[type="datetime-local"], input[type="time"], input[data-dtp]:not([data-dtp-ready])';
  const DEFAULT_TIME = { h: 9, mi: 0 };
  const pad = (n) => String(n).padStart(2, '0');
  const reduceMotion = () => window.matchMedia('(prefers-reduced-motion: reduce)').matches;

  // ---- locale-aware formatting (one format for the whole app) ----
  const NUM = { numberingSystem: 'latn' };
  const F = {
    date: new Intl.DateTimeFormat(undefined, { ...NUM, dateStyle: 'medium' }),
    datetime: new Intl.DateTimeFormat(undefined, { ...NUM, dateStyle: 'medium', timeStyle: 'short' }),
    time: new Intl.DateTimeFormat(undefined, { ...NUM, timeStyle: 'short' }),
    monthYear: new Intl.DateTimeFormat(undefined, { ...NUM, month: 'long', year: 'numeric' }),
    monthShort: new Intl.DateTimeFormat(undefined, { ...NUM, month: 'short' }),
    monthLong: new Intl.DateTimeFormat(undefined, { ...NUM, month: 'long' }),
    weekday: new Intl.DateTimeFormat(undefined, { weekday: 'short' }),
    dayLabel: new Intl.DateTimeFormat(undefined, { ...NUM, dateStyle: 'full' }),
  };
  const HOUR12 = /h1[12]/.test(F.time.resolvedOptions().hourCycle || '') || F.time.resolvedOptions().hour12 === true;
  const DAY_PERIODS = (() => {
    const get = (h) => (new Intl.DateTimeFormat(undefined, { hour: 'numeric', hour12: true })
      .formatToParts(new Date(2020, 0, 1, h)).find((p) => p.type === 'dayPeriod') || { value: h < 12 ? 'AM' : 'PM' }).value;
    return [get(9), get(15)];
  })();
  const MONTH_NAMES = Array.from({ length: 12 }, (_, m) => {
    const d = new Date(2020, m, 1);
    return [F.monthLong.format(d), F.monthShort.format(d), new Date(2020, m, 1).toLocaleString('en', { month: 'long' })]
      .map((s) => s.toLowerCase().replace(/\./g, ''));
  });
  // Day-month-year order of the locale's numeric dates, for typed dates such as 18/12/2026.
  const NUMERIC_ORDER = new Intl.DateTimeFormat(undefined, { ...NUM, year: 'numeric', month: 'numeric', day: 'numeric' })
    .formatToParts(new Date(2020, 10, 22)).map((p) => p.type).filter((t) => ['day', 'month', 'year'].includes(t));
  const WEEK_START = (() => {
    try {
      const loc = new Intl.Locale(navigator.language || 'en');
      const info = loc.getWeekInfo ? loc.getWeekInfo() : loc.weekInfo;
      if (info && info.firstDay) return info.firstDay % 7; // 1 = Monday … 7 = Sunday
    } catch (err) { /* older browsers */ }
    return 1;
  })();
  const TIME_ZONE = (() => {
    const zone = Intl.DateTimeFormat().resolvedOptions().timeZone || 'Local time';
    const off = -new Date().getTimezoneOffset();
    const sign = off >= 0 ? '+' : '−';
    const abs = Math.abs(off);
    return { zone, offset: `UTC${sign}${pad(Math.floor(abs / 60))}:${pad(abs % 60)}` };
  })();

  // parts: { y, m (0-11), d, h, mi }
  const toDate = (p) => new Date(p.y, p.m, p.d || 1, p.h || 0, p.mi || 0);
  function realDate(y, m, d) {
    const t = new Date(y, m, d);
    return y >= 1000 && y <= 9999 && t.getFullYear() === y && t.getMonth() === m && t.getDate() === d;
  }
  function canonical(mode, p) {
    if (!p) return '';
    const date = `${p.y}-${pad(p.m + 1)}-${pad(p.d)}`;
    const time = `${pad(p.h)}:${pad(p.mi)}`;
    return mode === 'date' ? date : mode === 'time' ? time : `${date}T${time}`;
  }
  function fromCanonical(mode, str) {
    if (!str) return null;
    const s = String(str);
    if (mode === 'time') {
      const t = /^(\d{2}):(\d{2})/.exec(s);
      return t && +t[1] < 24 && +t[2] < 60 ? { y: 2000, m: 0, d: 1, h: +t[1], mi: +t[2] } : null;
    }
    const m = /^(\d{4})-(\d{2})-(\d{2})(?:[T ](\d{2}):(\d{2}))?/.exec(s);
    if (!m || !realDate(+m[1], +m[2] - 1, +m[3])) return null;
    return { y: +m[1], m: +m[2] - 1, d: +m[3], h: m[4] ? +m[4] : 0, mi: m[5] ? +m[5] : 0 };
  }
  function format(mode, value) {
    const p = typeof value === 'string' ? fromCanonical(mode, value) : value;
    if (!p) return '';
    return F[mode].format(toDate(p));
  }

  // Typed text → parts. Accepts the display format, ISO dates, the locale's numeric dates, month names,
  // 12- or 24-hour times, and the words today / tomorrow / now.
  function parse(mode, text, fallbackTime) {
    let s = String(text || '').trim().toLowerCase();
    if (!s) return null;
    const now = new Date();
    const base = fallbackTime || DEFAULT_TIME;
    if (mode !== 'time' && /^\d{4}-\d{2}-\d{2}([t ]\d{2}:\d{2})?$/.test(s)) {
      const iso = fromCanonical('datetime', s.replace(' ', 'T'));
      if (iso && mode === 'datetime' && s.length === 10) Object.assign(iso, { h: base.h, mi: base.mi });
      return iso;
    }
    // The locale's own AM/PM words count as am/pm.
    DAY_PERIODS.forEach((word, i) => {
      const w = word.toLowerCase();
      if (w && !/^[ap]\.?\s?m\.?$/.test(w)) s = s.split(w).join(i ? ' pm' : ' am');
    });
    let h = null; let mi = 0;
    const tm = /(?<![\d.])(\d{1,2})[:.](\d{2})(?![.\d/-])(?:\s*([ap])\.?\s?m\.?)?|(?<![\d.])(\d{1,2})\s*([ap])\.?\s?m\b\.?/.exec(s);
    if (tm) {
      h = +(tm[1] || tm[4]);
      mi = tm[2] ? +tm[2] : 0;
      const ap = tm[3] || tm[5];
      if (ap) { if (h < 1 || h > 12) return null; h = (h % 12) + (ap === 'p' ? 12 : 0); }
      if (h > 23 || mi > 59) return null;
      s = s.replace(tm[0], ' ');
    } else if (mode === 'time' && /^\d{1,2}$/.test(s)) {
      h = +s;
      if (h > 23) return null;
    }
    if (mode === 'time') {
      if (h !== null) return { y: 2000, m: 0, d: 1, h, mi };
      return s === 'now' ? { y: 2000, m: 0, d: 1, h: now.getHours(), mi: now.getMinutes() } : null;
    }
    if (/\bnow\b/.test(s)) return { y: now.getFullYear(), m: now.getMonth(), d: now.getDate(), h: now.getHours(), mi: now.getMinutes() };
    const time = h === null ? { h: base.h, mi: base.mi } : { h, mi };
    const rel = [['today', 0], ['tomorrow', 1], ['yesterday', -1]].find(([word]) => s.includes(word));
    if (rel) {
      const d = new Date(now.getFullYear(), now.getMonth(), now.getDate() + rel[1]);
      return { y: d.getFullYear(), m: d.getMonth(), d: d.getDate(), ...(mode === 'datetime' ? time : { h: 0, mi: 0 }) };
    }
    const clean = s.replace(/\./g, '');
    const month = MONTH_NAMES.findIndex((names) => names.some((n) => clean.includes(n))
      || names.some((n) => n.length >= 3 && new RegExp(`(^|[^\\p{L}])${n.slice(0, 3)}`, 'u').test(clean)));
    const nums = (clean.match(/\d+/g) || []).map(Number);
    let y; let m; let d;
    if (month >= 0) {
      m = month;
      y = nums.find((n) => n >= 1000);
      d = nums.find((n) => n >= 1 && n <= 31);
      if (y === undefined) y = now.getFullYear();
    } else if (nums.length >= 3) {
      if (nums[0] >= 1000) [y, m, d] = [nums[0], nums[1] - 1, nums[2]];
      else {
        const v = {};
        NUMERIC_ORDER.forEach((k, i) => { v[k] = nums[i]; });
        [y, m, d] = [v.year < 100 ? 2000 + v.year : v.year, v.month - 1, v.day];
      }
    } else return null;
    if (d === undefined || !realDate(y, m, d)) return null;
    return { y, m, d, ...(mode === 'datetime' ? time : { h: 0, mi: 0 }) };
  }

  // ---- small DOM helpers ----
  function h(tag, cls, text, attrs) {
    const node = document.createElement(tag);
    if (cls) node.className = cls;
    if (text !== undefined && text !== null) node.textContent = text;
    for (const [k, v] of Object.entries(attrs || {})) node.setAttribute(k, v);
    return node;
  }
  const ICONS = {
    calendar: ['M3 7a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2v12a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z', 'M3 10h18', 'M8 3v4', 'M16 3v4'],
    clock: ['M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18z', 'M12 7v5l3 2'],
    left: ['M15 6l-6 6 6 6'],
    right: ['M9 6l6 6-6 6'],
    globe: ['M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18z', 'M3.6 9h16.8', 'M3.6 15h16.8', 'M12 3a14 14 0 0 1 0 18', 'M12 3a14 14 0 0 0 0 18'],
    down: ['M6 9l6 6 6-6'],
  };
  function icon(name) {
    const svg = document.createElementNS(SVG, 'svg');
    for (const [k, v] of Object.entries({ viewBox: '0 0 24 24', width: '16', height: '16', fill: 'none', stroke: 'currentColor',
      'stroke-width': '1.8', 'stroke-linecap': 'round', 'stroke-linejoin': 'round', 'aria-hidden': 'true', focusable: 'false' })) svg.setAttribute(k, v);
    for (const d of ICONS[name]) {
      const path = document.createElementNS(SVG, 'path');
      path.setAttribute('d', d);
      svg.append(path);
    }
    return svg;
  }

  // ---- the popup (one instance, reused by every field) ----
  const valueDesc = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value');
  const rawValue = (input) => valueDesc.get.call(input);
  const supportsPopover = typeof HTMLElement.prototype.showPopover === 'function';
  let pop = null; // the popup's DOM and state, built on first use
  let active = null; // the field the popup is open for

  function buildPopup() {
    const root = h('div', 'dtp-pop', null, { role: 'dialog', 'aria-modal': 'false', tabindex: '-1' });
    if (supportsPopover) root.setAttribute('popover', 'manual');
    const head = h('div', 'dtp-head');
    const prev = h('button', 'dtp-nav', null, { type: 'button', 'aria-label': 'Previous month' });
    prev.append(icon('left'));
    const title = h('button', 'dtp-title', null, { type: 'button', 'aria-live': 'polite' });
    const titleText = h('span');
    title.append(titleText, icon('down'));
    const next = h('button', 'dtp-nav', null, { type: 'button', 'aria-label': 'Next month' });
    next.append(icon('right'));
    head.append(prev, title, next);

    const cal = h('div', 'dtp-cal');
    const week = h('div', 'dtp-week', null, { 'aria-hidden': 'true' });
    for (let i = 0; i < 7; i += 1) week.append(h('span', null, F.weekday.format(new Date(2024, 0, 7 + ((WEEK_START + i) % 7))).slice(0, 2)));
    const grid = h('div', 'dtp-grid', null, { role: 'grid' });
    const days = [];
    for (let r = 0; r < 6; r += 1) {
      const row = h('div', 'dtp-row', null, { role: 'row' });
      for (let c = 0; c < 7; c += 1) {
        const b = h('button', 'dtp-day', null, { type: 'button', role: 'gridcell', tabindex: '-1' });
        row.append(b);
        days.push(b);
      }
      grid.append(row);
    }
    const tiles = h('div', 'dtp-tiles', null, { role: 'listbox', hidden: '' });
    const tileButtons = [];
    for (let i = 0; i < 12; i += 1) {
      const b = h('button', 'dtp-tile', null, { type: 'button', role: 'option', tabindex: '-1' });
      tiles.append(b);
      tileButtons.push(b);
    }
    const dateCol = h('div', 'dtp-datecol');
    cal.append(week, grid);
    dateCol.append(head, cal, tiles);

    const timeCol = h('div', 'dtp-timecol');
    const timeHead = h('div', 'dtp-time-head');
    timeHead.append(icon('clock'), h('span', 'dtp-time-label', 'Time'));
    const timeValue = h('output', 'dtp-time-value');
    timeHead.append(timeValue);
    const lists = h('div', 'dtp-lists');
    const hours = h('div', 'dtp-list', null, { role: 'listbox', 'aria-label': 'Hour', tabindex: '0' });
    const minutes = h('div', 'dtp-list', null, { role: 'listbox', 'aria-label': 'Minute', tabindex: '0' });
    const periods = h('div', 'dtp-list dtp-periods', null, { role: 'listbox', 'aria-label': 'AM or PM', tabindex: '0' });
    lists.append(hours, minutes);
    if (HOUR12) lists.append(periods);
    timeCol.append(timeHead, lists);

    const body = h('div', 'dtp-body');
    body.append(dateCol, timeCol);
    const foot = h('div', 'dtp-foot');
    const tz = h('span', 'dtp-tz', null, { title: 'Times are in this time zone and are saved with it' });
    tz.append(icon('globe'), h('span', null, `${TIME_ZONE.zone} · ${TIME_ZONE.offset}`));
    const today = h('button', 'link dtp-today', 'Today', { type: 'button' });
    const clear = h('button', 'link dtp-clear', 'Clear', { type: 'button' });
    const cancel = h('button', 'dtp-cancel', 'Cancel', { type: 'button' });
    const set = h('button', 'primary dtp-set', 'Set', { type: 'button' });
    const actions = h('div', 'dtp-actions');
    actions.append(today, clear, cancel, set);
    foot.append(tz, actions);
    const hint = h('p', 'dtp-hint', 'Double-click a day or time to confirm');
    root.append(body, hint, foot);

    pop = { root, prev, next, title, titleText, cal, grid, days, tiles, tileButtons, dateCol, timeCol, timeValue, hours, minutes, periods,
      today, clear, set, cancel, hint, view: 'days', viewY: 0, viewM: 0, draft: null, timeKey: '' };
    wirePopup();
    return pop;
  }

  // ---- popup state helpers ----
  function limits(field) {
    const { mode, input } = field;
    const parseLimit = (v) => {
      if (!v) return null;
      if (mode === 'time') return fromCanonical('time', v);
      const p = fromCanonical('datetime', v);
      if (p && !/T\d/.test(v)) { p.h = null; p.mi = null; }
      return p;
    };
    return { min: parseLimit(input.getAttribute('min')), max: parseLimit(input.getAttribute('max')) };
  }
  const dayKey = (p) => p.y * 10000 + p.m * 100 + p.d;
  const minuteKey = (p) => p.h * 60 + p.mi;
  function dayDisabled(field, y, m, d) {
    const { min, max } = field.limits;
    const k = y * 10000 + m * 100 + d;
    return (min && field.mode !== 'time' && k < dayKey(min)) || (max && field.mode !== 'time' && k > dayKey(max));
  }
  function timeDisabled(field, p, hh, mm) {
    const { min, max } = field.limits;
    const t = hh * 60 + mm;
    if (field.mode === 'time') return (min && t < minuteKey(min)) || (max && t > minuteKey(max));
    if (field.mode !== 'datetime' || !p) return false;
    if (min && min.h !== null && dayKey(p) === dayKey(min) && t < minuteKey(min)) return true;
    if (max && max.h !== null && dayKey(p) === dayKey(max) && t > minuteKey(max)) return true;
    return false;
  }
  // Is p allowed? Returns a message when it is not.
  function outOfRange(field, p) {
    if (!p) return '';
    const { min, max } = field.limits;
    const show = (l) => (field.mode === 'datetime' && l.h === null ? format('date', l) : format(field.mode, l));
    if (field.mode === 'time') {
      if (min && minuteKey(p) < minuteKey(min)) return `Choose ${show(min)} or later`;
      if (max && minuteKey(p) > minuteKey(max)) return `Choose ${show(max)} or earlier`;
      return '';
    }
    if (min && (dayKey(p) < dayKey(min) || (min.h !== null && dayKey(p) === dayKey(min) && minuteKey(p) < minuteKey(min)))) return `Choose ${show(min)} or later`;
    if (max && (dayKey(p) > dayKey(max) || (max.h !== null && dayKey(p) === dayKey(max) && minuteKey(p) > minuteKey(max)))) return `Choose ${show(max)} or earlier`;
    return '';
  }

  function renderDays() {
    const field = active;
    const { draft, viewY, viewM } = pop;
    pop.titleText.textContent = F.monthYear.format(new Date(viewY, viewM, 1));
    pop.prev.setAttribute('aria-label', 'Previous month');
    pop.next.setAttribute('aria-label', 'Next month');
    pop.grid.setAttribute('aria-label', F.monthYear.format(new Date(viewY, viewM, 1)));
    const first = new Date(viewY, viewM, 1);
    const lead = (first.getDay() - WEEK_START + 7) % 7;
    const now = new Date();
    const focusKey = pop.focus ? dayKey(pop.focus) : null;
    pop.days.forEach((b, i) => {
      const d = new Date(viewY, viewM, 1 - lead + i);
      const p = { y: d.getFullYear(), m: d.getMonth(), d: d.getDate() };
      const k = dayKey(p);
      b.textContent = String(p.d);
      b.dataset.key = String(k);
      b.dtp = p;
      const disabled = dayDisabled(field, p.y, p.m, p.d);
      b.classList.toggle('out', p.m !== viewM);
      b.classList.toggle('today', p.y === now.getFullYear() && p.m === now.getMonth() && p.d === now.getDate());
      b.classList.toggle('sel', Boolean(draft) && dayKey(draft) === k);
      b.classList.toggle('off', disabled);
      b.setAttribute('aria-selected', String(Boolean(draft) && dayKey(draft) === k));
      b.setAttribute('aria-disabled', String(disabled));
      if (b.classList.contains('today')) b.setAttribute('aria-current', 'date'); else b.removeAttribute('aria-current');
      b.setAttribute('aria-label', F.dayLabel.format(d) + (disabled ? ' (not available)' : ''));
      b.tabIndex = k === focusKey ? 0 : -1;
    });
    if (!pop.days.some((b) => b.tabIndex === 0)) {
      const fallback = pop.days.find((b) => !b.classList.contains('out')) || pop.days[0];
      fallback.tabIndex = 0;
    }
  }

  function renderTiles() {
    const { viewY, viewM, view } = pop;
    const now = new Date();
    if (view === 'months') {
      pop.titleText.textContent = String(viewY);
      pop.prev.setAttribute('aria-label', 'Previous year');
      pop.next.setAttribute('aria-label', 'Next year');
      pop.tileButtons.forEach((b, i) => {
        b.textContent = F.monthShort.format(new Date(viewY, i, 1));
        b.dtp = { y: viewY, m: i };
        const allOff = !Array.from({ length: 31 }, (_, k) => k + 1).some((d) => realDate(viewY, i, d) && !dayDisabled(active, viewY, i, d));
        b.classList.toggle('sel', i === viewM);
        b.classList.toggle('today', viewY === now.getFullYear() && i === now.getMonth());
        b.classList.toggle('off', Boolean(allOff));
        b.setAttribute('aria-selected', String(i === viewM));
        b.tabIndex = i === viewM ? 0 : -1;
      });
    } else {
      const start = viewY - (viewY % 12);
      pop.titleText.textContent = `${start} – ${start + 11}`;
      pop.prev.setAttribute('aria-label', 'Previous 12 years');
      pop.next.setAttribute('aria-label', 'Next 12 years');
      const { min, max } = active.limits;
      pop.tileButtons.forEach((b, i) => {
        const y = start + i;
        b.textContent = String(y);
        b.dtp = { y };
        b.classList.toggle('sel', y === viewY);
        b.classList.toggle('today', y === now.getFullYear());
        b.classList.toggle('off', Boolean((min && y < min.y) || (max && y > max.y)));
        b.setAttribute('aria-selected', String(y === viewY));
        b.tabIndex = y === viewY ? 0 : -1;
      });
    }
  }

  function renderView() {
    const days = pop.view === 'days';
    pop.cal.hidden = !days;
    pop.tiles.hidden = days;
    pop.title.setAttribute('aria-label', days ? 'Choose month and year' : pop.view === 'months' ? 'Choose year' : 'Years');
    if (days) renderDays(); else renderTiles();
  }

  function timeItem(list, value, label) {
    const b = h('button', 'dtp-opt', label, { type: 'button', role: 'option', tabindex: '-1' });
    b.dataset.v = String(value);
    list.append(b);
    return b;
  }
  function buildTimeLists(step) {
    const key = `${step}|${HOUR12}`;
    if (pop.timeKey === key) return;
    pop.timeKey = key;
    pop.hours.replaceChildren();
    pop.minutes.replaceChildren();
    pop.periods.replaceChildren();
    if (HOUR12) {
      for (let i = 0; i < 12; i += 1) timeItem(pop.hours, i === 0 ? 12 : i, pad(i === 0 ? 12 : i));
      timeItem(pop.periods, 0, DAY_PERIODS[0]);
      timeItem(pop.periods, 12, DAY_PERIODS[1]);
    } else for (let i = 0; i < 24; i += 1) timeItem(pop.hours, i, pad(i));
    for (let i = 0; i < 60; i += step) timeItem(pop.minutes, i, pad(i));
  }
  function ensureMinute(mi) {
    if (pop.minutes.querySelector(`[data-v="${mi}"]`)) return;
    const after = [...pop.minutes.children].find((b) => +b.dataset.v > mi);
    const b = h('button', 'dtp-opt extra', pad(mi), { type: 'button', role: 'option', tabindex: '-1' });
    b.dataset.v = String(mi);
    pop.minutes.insertBefore(b, after || null);
  }
  function renderTime(scroll) {
    const field = active;
    if (field.mode === 'date') return;
    const t = pop.draft || pop.timeDraft;
    pop.timeValue.textContent = t ? F.time.format(new Date(2000, 0, 1, t.h, t.mi)) : '--:--';
    if (t) ensureMinute(t.mi);
    const hourVal = t ? (HOUR12 ? (t.h % 12 === 0 ? 12 : t.h % 12) : t.h) : null;
    const pm = t ? (t.h >= 12 ? 12 : 0) : null;
    const dayP = field.mode === 'datetime' ? pop.draft : null;
    const mark = (list, val, isOff) => {
      for (const b of list.children) {
        const v = +b.dataset.v;
        const sel = v === val;
        b.classList.toggle('sel', sel);
        b.setAttribute('aria-selected', String(sel));
        const off = isOff ? isOff(v) : false;
        b.classList.toggle('off', off);
        b.setAttribute('aria-disabled', String(off));
      }
    };
    const to24 = (v) => (HOUR12 ? (v % 12) + (pm || 0) : v);
    mark(pop.hours, hourVal, (v) => {
      const hh = to24(v);
      return [...Array(60).keys()].every((mm) => timeDisabled(field, dayP || t, hh, mm));
    });
    mark(pop.minutes, t ? t.mi : null, (v) => (t ? timeDisabled(field, dayP || t, t.h, v) : false));
    if (HOUR12) mark(pop.periods, pm, null);
    if (scroll) {
      for (const list of [pop.hours, pop.minutes, pop.periods]) {
        const sel = list.querySelector('.sel');
        if (sel) list.scrollTop = sel.offsetTop - list.clientHeight / 2 + sel.offsetHeight / 2;
      }
    }
  }

  function render(scrollTime) {
    pop.set.disabled = Boolean(pop.draft && outOfRange(active, pop.draft));
    if (active.mode !== 'time') renderView();
    renderTime(scrollTime);
  }

  // ---- choosing ----
  function pickDay(p, commitNow) {
    if (dayDisabled(active, p.y, p.m, p.d)) return;
    const t = pop.draft || pop.timeDraft || DEFAULT_TIME;
    pop.draft = { y: p.y, m: p.m, d: p.d, h: t.h, mi: t.mi };
    pop.focus = { y: p.y, m: p.m, d: p.d };
    if (p.m !== pop.viewM || p.y !== pop.viewY) { pop.viewY = p.y; pop.viewM = p.m; }
    if (active.mode === 'datetime' && pop.draft) clampTime();
    render(false);
    if (commitNow) commit();
  }
  // In date-time mode, picking a day whose allowed times start later moves the time into range.
  function clampTime() {
    const { min, max } = active.limits;
    const p = pop.draft;
    if (min && min.h !== null && dayKey(p) === dayKey(min) && minuteKey(p) < minuteKey(min)) Object.assign(p, { h: min.h, mi: min.mi });
    if (max && max.h !== null && dayKey(p) === dayKey(max) && minuteKey(p) > minuteKey(max)) Object.assign(p, { h: max.h, mi: max.mi });
  }
  function pickTime(part, v, commitNow) {
    const now = new Date();
    const base = pop.draft || pop.timeDraft || (active.mode === 'time'
      ? { y: 2000, m: 0, d: 1, ...DEFAULT_TIME }
      : { y: now.getFullYear(), m: now.getMonth(), d: now.getDate(), ...DEFAULT_TIME });
    const next = { ...base };
    if (part === 'h') next.h = HOUR12 ? (v % 12) + (base.h >= 12 ? 12 : 0) : v;
    if (part === 'mi') next.mi = v;
    if (part === 'p') next.h = (base.h % 12) + v;
    pop.draft = next;
    if (active.mode === 'datetime' && !pop.focus) { pop.focus = { y: next.y, m: next.m, d: next.d }; }
    render(false);
    if (commitNow && !outOfRange(active, next)) commit();
  }

  function commit() {
    const field = active;
    if (!field) return;
    if (pop.draft && outOfRange(field, pop.draft)) return;
    setValue(field, canonical(field.mode, pop.draft));
    close(true);
  }

  function setValue(field, str) {
    const before = rawValue(field.input);
    field.input.value = str; // goes through the instance setter, which refreshes the visible box
    if (before !== str) {
      field.input.dispatchEvent(new Event('input', { bubbles: true }));
      field.input.dispatchEvent(new Event('change', { bubbles: true }));
    }
  }

  // ---- open / close / position ----
  function position() {
    if (!active) return;
    const { root } = pop;
    if (!active.box.isConnected) { close(false); return; }
    const narrow = window.innerWidth < 600;
    root.classList.toggle('sheet', narrow);
    if (narrow) {
      Object.assign(root.style, { left: '', top: '', right: '', bottom: '' });
      return;
    }
    const r = active.box.getBoundingClientRect();
    const w = root.offsetWidth;
    const hgt = root.offsetHeight;
    const gap = 8;
    const below = window.innerHeight - r.bottom;
    const top = below >= hgt + gap || below >= r.top ? r.bottom + gap : r.top - hgt - gap;
    const left = Math.min(Math.max(8, r.left), window.innerWidth - w - 8);
    root.classList.toggle('above', top < r.top);
    Object.assign(root.style, { left: `${Math.round(left)}px`, top: `${Math.round(Math.max(8, top))}px`, right: 'auto', bottom: 'auto' });
  }

  function open(field) {
    if (field.input.disabled || field.input.readOnly) return;
    if (active === field) return;
    if (active) close(false);
    if (!pop) buildPopup();
    active = field;
    field.limits = limits(field);
    const { root } = pop;
    // A popup outside an open modal dialog would be inert: keep it inside the field's dialog.
    const host = field.box.closest('dialog') || document.body;
    if (root.parentNode !== host) host.append(root);
    root.dataset.mode = field.mode;
    root.setAttribute('aria-label', { date: 'Choose a date', datetime: 'Choose a date and time', time: 'Choose a time' }[field.mode]);
    pop.dateCol.hidden = field.mode === 'time';
    pop.timeCol.hidden = field.mode === 'date';
    pop.today.textContent = field.mode === 'date' ? 'Today' : 'Now';
    pop.clear.hidden = field.required;
    pop.hint.textContent = field.mode === 'time' ? 'Double-click a time to confirm'
      : field.mode === 'date' ? 'Double-click a day to confirm' : 'Double-click a day or time to confirm';
    const typed = field.display.value.trim() ? parse(field.mode, field.display.value) : null;
    pop.draft = typed || fromCanonical(field.mode, rawValue(field.input));
    pop.timeDraft = null;
    const anchor = pop.draft || field.limits.min || (() => { const d = new Date(); return { y: d.getFullYear(), m: d.getMonth(), d: d.getDate() }; })();
    pop.viewY = anchor.y;
    pop.viewM = anchor.m;
    pop.focus = pop.draft ? { y: pop.draft.y, m: pop.draft.m, d: pop.draft.d } : (() => {
      const d = new Date();
      const today = { y: d.getFullYear(), m: d.getMonth(), d: d.getDate() };
      return dayDisabled(field, today.y, today.m, today.d) && field.limits.min ? { y: field.limits.min.y, m: field.limits.min.m, d: field.limits.min.d } : today;
    })();
    if (!pop.draft) { pop.viewY = pop.focus.y; pop.viewM = pop.focus.m; }
    pop.view = 'days';
    if (field.mode !== 'date') buildTimeLists(field.step);
    field.box.classList.add('open');
    field.display.setAttribute('aria-expanded', 'true');
    root.classList.remove('shown');
    if (supportsPopover) { try { root.showPopover(); } catch (err) { /* already open */ } } else root.classList.add('fallback');
    render(true);
    position();
    requestAnimationFrame(() => {
      root.classList.add('shown');
      const target = field.mode === 'time' ? pop.hours : pop.days.find((b) => b.tabIndex === 0);
      if (target) target.focus({ preventScroll: true });
    });
    window.addEventListener('resize', position);
    window.addEventListener('scroll', position, true);
  }

  function close(focusField) {
    if (!active) return;
    const field = active;
    active = null;
    const { root } = pop;
    field.box.classList.remove('open');
    field.display.setAttribute('aria-expanded', 'false');
    window.removeEventListener('resize', position);
    window.removeEventListener('scroll', position, true);
    root.classList.remove('shown');
    const finish = () => {
      if (active) return; // reopened meanwhile
      if (supportsPopover) { try { root.hidePopover(); } catch (err) { /* already hidden */ } }
      root.classList.remove('fallback');
    };
    if (reduceMotion()) finish(); else setTimeout(finish, 160);
    if (focusField && field.display.isConnected) field.display.focus({ preventScroll: true });
    validate(field);
  }

  // ---- popup events ----
  function moveFocus(p) {
    const d = new Date(p.y, p.m, p.d);
    pop.focus = { y: d.getFullYear(), m: d.getMonth(), d: d.getDate() };
    if (pop.focus.m !== pop.viewM || pop.focus.y !== pop.viewY) { pop.viewY = pop.focus.y; pop.viewM = pop.focus.m; }
    renderDays();
    const b = pop.days.find((x) => x.tabIndex === 0);
    if (b) b.focus({ preventScroll: true });
  }
  function shiftView(dir) {
    if (pop.view === 'days') {
      const d = new Date(pop.viewY, pop.viewM + dir, 1);
      pop.viewY = d.getFullYear();
      pop.viewM = d.getMonth();
      if (pop.focus) {
        const last = new Date(pop.viewY, pop.viewM + 1, 0).getDate();
        pop.focus = { y: pop.viewY, m: pop.viewM, d: Math.min(pop.focus.d, last) };
      }
    } else pop.viewY += dir * (pop.view === 'months' ? 1 : 12);
    renderView();
  }
  function listStep(list, part, dir) {
    const items = [...list.children].filter((b) => !b.classList.contains('off'));
    if (!items.length) return;
    const cur = items.findIndex((b) => b.classList.contains('sel'));
    const nextIdx = cur === -1 ? 0 : Math.min(Math.max(cur + dir, 0), items.length - 1);
    pickTime(part, +items[nextIdx].dataset.v, false);
    renderTime(true);
  }

  function wirePopup() {
    const { root } = pop;
    pop.prev.addEventListener('click', () => shiftView(-1));
    pop.next.addEventListener('click', () => shiftView(1));
    pop.title.addEventListener('click', () => {
      pop.view = pop.view === 'days' ? 'months' : pop.view === 'months' ? 'years' : 'days';
      renderView();
      const b = pop.view === 'days' ? pop.days.find((x) => x.tabIndex === 0) : pop.tileButtons.find((x) => x.tabIndex === 0);
      if (b) b.focus({ preventScroll: true });
    });
    pop.grid.addEventListener('click', (e) => {
      const b = e.target.closest('.dtp-day');
      if (b && !b.classList.contains('off')) pickDay(b.dtp, false);
    });
    pop.grid.addEventListener('dblclick', (e) => {
      const b = e.target.closest('.dtp-day');
      if (b && !b.classList.contains('off')) pickDay(b.dtp, true);
    });
    pop.tiles.addEventListener('click', (e) => {
      const b = e.target.closest('.dtp-tile');
      if (!b || b.classList.contains('off')) return;
      if (pop.view === 'years') { pop.viewY = b.dtp.y; pop.view = 'months'; } else { pop.viewY = b.dtp.y; pop.viewM = b.dtp.m; pop.view = 'days'; }
      const last = new Date(pop.viewY, pop.viewM + 1, 0).getDate();
      pop.focus = { y: pop.viewY, m: pop.viewM, d: Math.min(pop.focus ? pop.focus.d : 1, last) };
      renderView();
      const next = pop.view === 'days' ? pop.days.find((x) => x.tabIndex === 0) : pop.tileButtons.find((x) => x.tabIndex === 0);
      if (next) next.focus({ preventScroll: true });
    });
    for (const [list, part] of [[pop.hours, 'h'], [pop.minutes, 'mi'], [pop.periods, 'p']]) {
      list.addEventListener('click', (e) => {
        const b = e.target.closest('.dtp-opt');
        if (b && !b.classList.contains('off')) pickTime(part, +b.dataset.v, false);
      });
      list.addEventListener('dblclick', (e) => {
        const b = e.target.closest('.dtp-opt');
        if (b && !b.classList.contains('off')) pickTime(part, +b.dataset.v, true);
      });
      list.addEventListener('keydown', (e) => {
        if (e.key === 'ArrowDown') { e.preventDefault(); listStep(list, part, 1); }
        if (e.key === 'ArrowUp') { e.preventDefault(); listStep(list, part, -1); }
      });
    }
    pop.today.addEventListener('click', () => {
      const d = new Date();
      if (active.mode === 'date') pickDay({ y: d.getFullYear(), m: d.getMonth(), d: d.getDate() }, false);
      else {
        pop.draft = { y: d.getFullYear(), m: d.getMonth(), d: d.getDate(), h: d.getHours(), mi: d.getMinutes() };
        pop.focus = { y: pop.draft.y, m: pop.draft.m, d: pop.draft.d };
        pop.viewY = pop.draft.y; pop.viewM = pop.draft.m; pop.view = 'days';
        render(true);
      }
    });
    pop.clear.addEventListener('click', () => { setValue(active, ''); close(true); });
    pop.cancel.addEventListener('click', () => close(true));
    pop.set.addEventListener('click', () => { if (pop.draft) commit(); else close(true); });

    root.addEventListener('keydown', (e) => {
      if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); close(true); return; }
      const day = e.target.closest && e.target.closest('.dtp-day');
      if (e.key === 'Enter' && (day || e.target.closest('.dtp-list'))) {
        e.preventDefault();
        if (day && !day.classList.contains('off')) pickDay(day.dtp, true); else if (!day) commit();
        return;
      }
      if (day) {
        const f = pop.focus || day.dtp;
        const moves = { ArrowLeft: -1, ArrowRight: 1, ArrowUp: -7, ArrowDown: 7 };
        if (moves[e.key] !== undefined) { e.preventDefault(); moveFocus({ ...f, d: f.d + moves[e.key] }); return; }
        if (e.key === 'Home' || e.key === 'End') {
          e.preventDefault();
          const dow = (new Date(f.y, f.m, f.d).getDay() - WEEK_START + 7) % 7;
          moveFocus({ ...f, d: f.d + (e.key === 'Home' ? -dow : 6 - dow) });
          return;
        }
        if (e.key === 'PageUp' || e.key === 'PageDown') {
          e.preventDefault();
          const dir = e.key === 'PageUp' ? -1 : 1;
          const n = new Date(f.y + (e.shiftKey ? dir : 0), f.m + (e.shiftKey ? 0 : dir), 1);
          const last = new Date(n.getFullYear(), n.getMonth() + 1, 0).getDate();
          moveFocus({ y: n.getFullYear(), m: n.getMonth(), d: Math.min(f.d, last) });
          return;
        }
        if (e.key === ' ') { e.preventDefault(); if (!day.classList.contains('off')) pickDay(day.dtp, false); }
      }
      const tile = e.target.closest && e.target.closest('.dtp-tile');
      if (tile) {
        const i = pop.tileButtons.indexOf(tile);
        const moves = { ArrowLeft: -1, ArrowRight: 1, ArrowUp: -3, ArrowDown: 3 };
        if (moves[e.key] !== undefined) {
          e.preventDefault();
          const n = pop.tileButtons[Math.min(Math.max(i + moves[e.key], 0), 11)];
          pop.tileButtons.forEach((b) => { b.tabIndex = b === n ? 0 : -1; });
          n.focus();
        }
      }
    });
    // Leaving the popup (Tab out, click elsewhere) cancels without changing the field.
    root.addEventListener('focusout', (e) => {
      if (!active) return;
      const to = e.relatedTarget;
      if (to && (root.contains(to) || active.box.contains(to))) return;
      if (to) close(false);
    });
    document.addEventListener('pointerdown', (e) => {
      if (!active) return;
      if (root.contains(e.target) || active.box.contains(e.target)) return;
      close(false);
    }, true);
    // Escape inside a modal dialog closes the popup, not the dialog.
    document.addEventListener('cancel', (e) => {
      if (active && e.target.contains(root)) { e.preventDefault(); close(true); }
    }, true);
  }

  // ---- the field ----
  function validate(field) {
    const text = field.display.value.trim();
    let msg = '';
    if (text) {
      const p = parse(field.mode, text);
      if (!p) msg = `Enter a valid ${field.mode === 'time' ? 'time' : 'date'}, for example ${field.display.placeholder}`;
      else msg = outOfRange({ ...field, limits: limits(field) }, p);
    }
    field.display.setCustomValidity(msg);
    field.box.classList.toggle('invalid', Boolean(msg));
    return !msg;
  }

  function sync(field) {
    const p = fromCanonical(field.mode, rawValue(field.input));
    field.display.value = p ? format(field.mode, p) : rawValue(field.input);
    field.display.disabled = field.input.disabled;
    field.display.readOnly = field.input.readOnly;
    field.button.disabled = field.input.disabled || field.input.readOnly;
    validate(field);
  }

  // Typed text: keep the value holder in step (blank clears; something unreadable leaves it and flags the box).
  function applyTyped(field) {
    const text = field.display.value.trim();
    if (!text) { if (rawValue(field.input)) setValue(field, ''); else validate(field); return; }
    const p = parse(field.mode, text, fromCanonical(field.mode, rawValue(field.input)) || undefined);
    if (p && !outOfRange({ ...field, limits: limits(field) }, p)) setValue(field, canonical(field.mode, p));
    validate(field);
    if (p && field.display.validity.valid) field.display.value = format(field.mode, p);
  }

  function enhance(input) {
    if (input.dataset.dtpReady || input.dataset.dtp === 'native' || input.type === 'hidden') return null;
    const mode = input.dataset.dtp && ['date', 'datetime', 'time'].includes(input.dataset.dtp) ? input.dataset.dtp : TYPE_MODE[input.type] || 'date';
    const stepSec = Number(input.getAttribute('step'));
    const step = stepSec >= 60 && stepSec % 60 === 0 && 60 % (stepSec / 60) === 0 ? stepSec / 60 : 5;
    const initial = rawValue(input);
    input.dataset.dtpReady = mode;
    input.dataset.dtp = mode;

    const box = h('span', 'dtp-field');
    const display = h('input', 'dtp-input', null, {
      type: 'text', autocomplete: 'off', spellcheck: 'false', inputmode: 'text', role: 'combobox', 'aria-haspopup': 'dialog', 'aria-expanded': 'false',
      'aria-keyshortcuts': 'Alt+ArrowDown',
      placeholder: format(mode, mode === 'time' ? { y: 2000, m: 0, d: 1, h: 14, mi: 30 } : { y: 2026, m: 11, d: 18, h: 14, mi: 30 }),
      title: 'Double-click to open the picker, or type a date',
    });
    if (input.className) display.className += ` ${input.className}`;
    for (const a of ['aria-label', 'aria-describedby', 'aria-labelledby']) if (input.hasAttribute(a)) display.setAttribute(a, input.getAttribute(a));
    if (input.placeholder) display.placeholder = input.placeholder;
    const button = h('button', 'dtp-btn', null, { type: 'button', 'aria-label': mode === 'time' ? 'Open time picker' : 'Open calendar', tabindex: '-1' });
    button.append(icon(mode === 'time' ? 'clock' : 'calendar'));
    box.append(display, button);

    // The field's own label must point at the visible box: put the box first, the value holder after it.
    input.before(box);
    const required = input.required;
    input.required = false;
    display.required = required;
    input.type = 'text';
    input.hidden = true;
    input.tabIndex = -1;
    input.setAttribute('aria-hidden', 'true');
    if (input.id && document.querySelector(`label[for="${CSS.escape(input.id)}"]`)) {
      const id = input.id;
      input.id = `${id}-value`;
      display.id = id;
    }
    valueDesc.set.call(input, initial);

    const field = { input, display, box, button, mode, step, required, limits: { min: null, max: null } };
    input.dtpField = field;
    // Code that sets input.value (forms being filled, reset to a default) refreshes the visible box.
    Object.defineProperty(input, 'value', {
      configurable: true,
      get() { return valueDesc.get.call(this); },
      set(v) { valueDesc.set.call(this, v); sync(field); },
    });
    new MutationObserver(() => {
      if (input.hasAttribute('required')) { input.required = false; display.required = true; field.required = true; }
      sync(field);
    }).observe(input, { attributes: true, attributeFilter: ['disabled', 'readonly', 'min', 'max', 'required'] });
    const form = input.form;
    if (form && !form.dtpResetWired) {
      form.dtpResetWired = true;
      form.addEventListener('reset', () => setTimeout(() => {
        for (const el of form.querySelectorAll('[data-dtp-ready]')) if (el.dtpField) sync(el.dtpField);
      }, 0));
    }

    display.addEventListener('dblclick', (e) => { e.preventDefault(); open(field); });
    button.addEventListener('click', () => { if (active === field) close(true); else open(field); });
    display.addEventListener('keydown', (e) => {
      if ((e.altKey && e.key === 'ArrowDown') || e.key === 'F4') { e.preventDefault(); open(field); }
      else if (e.key === 'Escape' && active === field) { e.preventDefault(); close(true); }
      else if (e.key === 'Enter') applyTyped(field);
    });
    display.addEventListener('input', () => { field.box.classList.remove('invalid'); display.setCustomValidity(''); });
    display.addEventListener('change', () => applyTyped(field));
    sync(field);
    return field;
  }

  function enhanceAll(scope) {
    const root = scope || document;
    if (root.matches && root.matches(SELECTOR)) enhance(root);
    if (root.querySelectorAll) for (const input of root.querySelectorAll(SELECTOR)) enhance(input);
  }

  function start() {
    enhanceAll(document);
    new MutationObserver((records) => {
      for (const r of records) for (const n of r.addedNodes) if (n.nodeType === 1) enhanceAll(n);
      if (active && !active.box.isConnected) close(false); // the field went away (page change, dialog rebuilt)
    }).observe(document.documentElement, { childList: true, subtree: true });
  }

  // Any stored date or timestamp (YYYY-MM-DD, ISO 8601 with or without a zone) in the app's format.
  function formatIso(iso, mode) {
    if (!iso) return '';
    const s = String(iso);
    if (/^\d{4}-\d{2}-\d{2}$/.test(s)) return format('date', s);
    const d = new Date(s);
    if (Number.isNaN(d.getTime())) return s;
    return F[mode === 'date' ? 'date' : 'datetime'].format(d);
  }

  const api = {
    format, formatIso, parse, canonical, fromCanonical, enhance, enhanceAll,
    open: (input) => input.dtpField && open(input.dtpField),
    close: () => close(false),
    timeZone: TIME_ZONE,
  };
  window.myStockDates = api;
  if (window.myStock) window.myStock.dates = api;
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', start, { once: true }); else start();
}());
