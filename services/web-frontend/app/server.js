'use strict';

const { loadConfig } = require('./core/config');
const { createApp } = require('./app');

const config = loadConfig();
if (process.env.NODE_ENV === 'production' && !process.env.ALLOW_MEMORY_SESSION_STORE) {
  // The default MemoryStore does not scale past one replica; run a single replica
  // or plug a shared store (e.g. connect-redis) into createApp({ sessionStore }).
  console.warn(JSON.stringify({ level: 'warning', msg: 'Using in-memory session store' }));
}
const server = createApp(config).listen(config.port, () => {
  console.log(JSON.stringify({ level: 'info', msg: `web-frontend listening on ${config.port}` }));
});

process.on('SIGTERM', () => server.close(() => process.exit(0)));
