'use strict';

// Prometheus metrics for the BFF, in the same shape as the Python services
// (http_requests_total / http_request_duration_seconds with service, method, route, status), so the
// myEye dashboards and alert rules cover the frontend too. Served on a separate METRICS_PORT that the
// ingress never exposes. Dependency-free: plain text exposition format.

const http = require('node:http');

const BUCKETS = [0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10];

function createMetrics(service = 'web-frontend') {
  const counts = new Map(); // key -> {labels, value}
  const hist = new Map(); // key -> {labels, buckets[], sum, count}
  const started = Date.now() / 1000;

  const esc = (v) => String(v).replace(/\\/g, '\\\\').replace(/"/g, '\\"').replace(/\n/g, '\\n');
  const fmt = (labels) => Object.entries(labels).map(([k, v]) => `${k}="${esc(v)}"`).join(',');

  function routeOf(req) {
    // Use the matched Express route template, never the raw URL (unbounded label values).
    if (req.route && req.route.path) return `${req.baseUrl || ''}${req.route.path}`;
    if (req.originalUrl && req.originalUrl.startsWith('/api/')) return '/api/*';
    if (req.originalUrl && req.originalUrl.startsWith('/static/')) return '/static/*';
    return 'unmatched';
  }

  function middleware(req, res, next) {
    const start = process.hrtime.bigint();
    res.on('finish', () => {
      const seconds = Number(process.hrtime.bigint() - start) / 1e9;
      const route = routeOf(req);
      const cLabels = { service, method: req.method, route, status: String(res.statusCode) };
      const cKey = fmt(cLabels);
      const c = counts.get(cKey) || { labels: cLabels, value: 0 };
      c.value += 1;
      counts.set(cKey, c);
      const hLabels = { service, method: req.method, route };
      const hKey = fmt(hLabels);
      const h = hist.get(hKey) || { labels: hLabels, buckets: BUCKETS.map(() => 0), sum: 0, count: 0 };
      BUCKETS.forEach((b, i) => { if (seconds <= b) h.buckets[i] += 1; });
      h.sum += seconds;
      h.count += 1;
      hist.set(hKey, h);
    });
    next();
  }

  function render() {
    const lines = [
      '# HELP http_requests_total HTTP requests', '# TYPE http_requests_total counter',
    ];
    for (const c of counts.values()) lines.push(`http_requests_total{${fmt(c.labels)}} ${c.value}`);
    lines.push('# HELP http_request_duration_seconds HTTP request latency',
      '# TYPE http_request_duration_seconds histogram');
    for (const h of hist.values()) {
      const base = fmt(h.labels);
      BUCKETS.forEach((b, i) => lines.push(`http_request_duration_seconds_bucket{${base},le="${b}"} ${h.buckets[i]}`));
      lines.push(`http_request_duration_seconds_bucket{${base},le="+Inf"} ${h.count}`);
      lines.push(`http_request_duration_seconds_sum{${base}} ${h.sum}`);
      lines.push(`http_request_duration_seconds_count{${base}} ${h.count}`);
    }
    const mem = process.memoryUsage();
    const cpu = process.cpuUsage();
    lines.push('# TYPE process_resident_memory_bytes gauge', `process_resident_memory_bytes ${mem.rss}`,
      '# TYPE nodejs_heap_used_bytes gauge', `nodejs_heap_used_bytes ${mem.heapUsed}`,
      '# TYPE process_cpu_seconds_total counter', `process_cpu_seconds_total ${(cpu.user + cpu.system) / 1e6}`,
      '# TYPE process_start_time_seconds gauge', `process_start_time_seconds ${started}`);
    return `${lines.join('\n')}\n`;
  }

  function listen(port, host) {
    const server = http.createServer((req, res) => {
      if (req.url === '/metrics') {
        res.writeHead(200, { 'content-type': 'text/plain; version=0.0.4; charset=utf-8' });
        return res.end(render());
      }
      res.writeHead(404);
      return res.end();
    });
    return server.listen(port, host);
  }

  return { middleware, render, listen };
}

module.exports = { createMetrics };
