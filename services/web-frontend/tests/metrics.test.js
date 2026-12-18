'use strict';

const { test } = require('node:test');
const assert = require('node:assert/strict');
const { createMetrics } = require('../app/core/metrics');

function fakeExchange(metrics, { method = 'GET', route, url = '/x', status = 200 }) {
  const handlers = {};
  const req = { method, originalUrl: url, baseUrl: '', route: route ? { path: route } : undefined };
  const res = { statusCode: status, on: (ev, fn) => { handlers[ev] = fn; } };
  metrics.middleware(req, res, () => {});
  handlers.finish();
}

test('records request counts and latency per route template', () => {
  const m = createMetrics('web-frontend');
  fakeExchange(m, { route: '/inventory/:id', url: '/inventory/123' });
  fakeExchange(m, { route: '/inventory/:id', url: '/inventory/456', status: 500 });
  fakeExchange(m, { url: '/api/v1/inventory/vms' });
  fakeExchange(m, { url: '/nope', status: 404 });
  const text = m.render();
  assert.match(text, /http_requests_total\{service="web-frontend",method="GET",route="\/inventory\/:id",status="200"\} 1/);
  assert.match(text, /route="\/inventory\/:id",status="500"\} 1/);
  assert.match(text, /route="\/api\/\*",status="200"\} 1/);
  assert.match(text, /route="unmatched",status="404"\} 1/);
  assert.match(text, /http_request_duration_seconds_count\{service="web-frontend",method="GET",route="\/inventory\/:id"\} 2/);
  assert.match(text, /le="\+Inf"\} 2/);
  // Raw IDs must never become label values (unbounded cardinality). Check only the label sets:
  // sample values such as latencies or memory sizes may contain any digits.
  const labelSets = text.split('\n').map((line) => (line.match(/\{[^}]*\}/) || [''])[0]).join('\n');
  assert.doesNotMatch(labelSets, /123|456/);
});

test('serves /metrics on its own port', async () => {
  const m = createMetrics();
  const server = m.listen(0, '127.0.0.1');
  await new Promise((r) => server.once('listening', r));
  const { port } = server.address();
  const ok = await fetch(`http://127.0.0.1:${port}/metrics`);
  assert.equal(ok.status, 200);
  assert.match(await ok.text(), /process_resident_memory_bytes/);
  assert.equal((await fetch(`http://127.0.0.1:${port}/other`)).status, 404);
  server.close();
});
