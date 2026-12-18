'use strict';

// Parsing and formatting of the shared date-time picker (app/static/js/datetime-picker.js), run outside a browser.
const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

function loadPicker() {
  class HTMLElement {}
  class HTMLInputElement extends HTMLElement {}
  let stored = '';
  Object.defineProperty(HTMLInputElement.prototype, 'value', { get() { return stored; }, set(v) { stored = v; }, configurable: true });
  const document = { readyState: 'complete', documentElement: {}, querySelectorAll: () => [], addEventListener() {} };
  const window = { matchMedia: () => ({ matches: false }), addEventListener() {} };
  const context = vm.createContext({
    window, document, HTMLElement, HTMLInputElement, Intl, Date, navigator: { language: 'en-US' },
    MutationObserver: class { observe() {} }, requestAnimationFrame: (fn) => fn(), setTimeout, CSS: { escape: (s) => s },
  });
  vm.runInContext(fs.readFileSync(path.join(__dirname, '../app/static/js/datetime-picker.js'), 'utf8'), context);
  return window.myStockDates;
}

const dates = loadPicker();
const pick = (p) => p && { y: p.y, m: p.m, d: p.d, h: p.h, mi: p.mi };

test('values round-trip in the browser input formats', () => {
  assert.equal(dates.canonical('date', { y: 2026, m: 11, d: 5, h: 0, mi: 0 }), '2026-12-05');
  assert.equal(dates.canonical('datetime', { y: 2026, m: 11, d: 5, h: 7, mi: 3 }), '2026-12-05T07:03');
  assert.equal(dates.canonical('time', { y: 2000, m: 0, d: 1, h: 23, mi: 59 }), '23:59');
  assert.deepEqual(pick(dates.fromCanonical('datetime', '2026-12-05T07:03')), { y: 2026, m: 11, d: 5, h: 7, mi: 3 });
  assert.equal(dates.fromCanonical('date', '2026-02-30'), null, 'impossible dates are refused');
  assert.equal(dates.fromCanonical('time', '24:00'), null);
});

test('typed dates are understood in several forms', () => {
  assert.deepEqual(pick(dates.parse('date', '2026-12-31')), { y: 2026, m: 11, d: 31, h: 0, mi: 0 });
  assert.deepEqual(pick(dates.parse('datetime', 'Dec 31, 2026, 5:45 PM')), { y: 2026, m: 11, d: 31, h: 17, mi: 45 });
  assert.deepEqual(pick(dates.parse('datetime', '31 December 2026 17:45')), { y: 2026, m: 11, d: 31, h: 17, mi: 45 });
  assert.deepEqual(pick(dates.parse('datetime', '2026-12-31 08:05')), { y: 2026, m: 11, d: 31, h: 8, mi: 5 });
  // no time typed: the field's current time is kept
  assert.deepEqual(pick(dates.parse('datetime', '2026-12-31', { h: 14, mi: 30 })), { y: 2026, m: 11, d: 31, h: 14, mi: 30 });
  assert.deepEqual(pick(dates.parse('time', '9:30 pm')), { y: 2000, m: 0, d: 1, h: 21, mi: 30 });
  assert.deepEqual(pick(dates.parse('time', '07:15')), { y: 2000, m: 0, d: 1, h: 7, mi: 15 });
  const today = new Date();
  const t = dates.parse('date', 'today');
  assert.deepEqual([t.y, t.m, t.d], [today.getFullYear(), today.getMonth(), today.getDate()]);
});

test('invalid input is refused, not guessed', () => {
  for (const bad of ['garbage', 'Feb 30, 2026', '2026-13-01', '25:00', '13:00 pm']) {
    assert.equal(dates.parse(bad.includes(':') && !bad.includes('20') ? 'time' : 'datetime', bad), null, bad);
  }
});

test('the display format is the one used for lists and details', () => {
  const shown = dates.format('datetime', '2026-12-31T17:45');
  assert.equal(shown, new Intl.DateTimeFormat(undefined, { numberingSystem: 'latn', dateStyle: 'medium', timeStyle: 'short' }).format(new Date(2026, 11, 31, 17, 45)));
  // what the field shows can be typed back in
  assert.deepEqual(pick(dates.parse('datetime', shown)), { y: 2026, m: 11, d: 31, h: 17, mi: 45 });
  assert.equal(dates.formatIso('2026-12-31'), dates.format('date', '2026-12-31'));
  assert.equal(dates.formatIso(''), '');
});
