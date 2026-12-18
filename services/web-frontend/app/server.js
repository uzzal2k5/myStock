'use strict';

const { loadConfig } = require('./core/config');
const { createApp } = require('./app');

const config = loadConfig();
if (process.env.NODE_ENV === 'production' && !process.env.ALLOW_MEMORY_SESSION_STORE) {
  // The default MemoryStore does not scale past one replica; run a single replica
  // or plug a shared store (e.g. connect-redis) into createApp({ sessionStore }).
  console.warn(JSON.stringify({ level: 'warning', msg: 'Using in-memory session store' }));
}
const app = createApp(config);
const server = app.listen(config.port, () => {
  console.log(JSON.stringify({ level: 'info', msg: `web-frontend listening on ${config.port}` }));
});
// Prometheus metrics on a separate port that the ingress / published port never exposes.
const metricsServer = process.env.METRICS_PORT
  ? app.locals.metrics.listen(Number(process.env.METRICS_PORT), process.env.METRICS_BIND_HOST || '0.0.0.0') // hardcoding: allow - bind all interfaces in the container
  : null;

process.on('SIGTERM', () => {
  if (metricsServer) metricsServer.close();
  server.close(() => process.exit(0));
});
