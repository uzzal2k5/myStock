'use strict';

const express = require('express');
const { MODULES, apiBase, SECURITY_AGENT_STATUSES, OS_OPTIONS_API } = require('../models/modules');
const { hasPermission } = require('../core/session-auth');

const UUID_RE = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

function createPagesRouter(config) {
  const router = express.Router();

  router.get('/', (req, res) => {
    res.render('dashboard', {
      pollSeconds: config.dashboardPollSeconds,
      canInventory: hasPermission(req.session, 'inventory:read'),
      canSummary: hasPermission(req.session, 'dashboard:read'),
    });
  });

  router.get('/modules/vms/:id', (req, res) => {
    const mod = MODULES.vms;
    if (!UUID_RE.test(req.params.id)) return res.status(404).render('error', { message: 'Virtual machine not found' });
    if (!hasPermission(req.session, mod.permission)) {
      return res.status(403).render('error', { message: 'You do not have access to this module' });
    }
    return res.render('vm-detail', {
      vmId: req.params.id.toLowerCase(),
      api: apiBase(mod),
      osApi: OS_OPTIONS_API,
      statuses: mod.fields.find((f) => f.name === 'status').options,
      agentStatuses: SECURITY_AGENT_STATUSES,
      canWrite: hasPermission(req.session, 'vm:write'),
    });
  });

  router.get('/modules/:module', (req, res) => {
    const mod = MODULES[req.params.module];
    if (!mod) return res.status(404).render('error', { message: 'Module not found' });
    if (!hasPermission(req.session, mod.permission)) {
      return res.status(403).render('error', { message: 'You do not have access to this module' });
    }
    const writePermission = mod.permission.replace(/:read$/, ':write');
    return res.render('module', {
      key: req.params.module,
      mod,
      api: apiBase(mod),
      canWrite: hasPermission(req.session, writePermission),
      canReveal: Boolean(mod.reveal) && hasPermission(req.session, 'vault:reveal'),
      osApi: OS_OPTIONS_API,
    });
  });

  router.get('/mailbox', (req, res) => res.render('mailbox'));
  router.get('/search', (req, res) => res.render('search', { q: String(req.query.q || '').slice(0, 200) }));
  router.get('/settings', (req, res) => {
    if (!hasPermission(req.session, 'settings:read')) {
      return res.status(403).render('error', { message: 'You do not have access to settings' });
    }
    return res.render('settings', {
      canWrite: hasPermission(req.session, 'settings:write'),
      canVmOs: hasPermission(req.session, 'vm:read'),
      osApi: OS_OPTIONS_API,
    });
  });

  return router;
}

module.exports = { createPagesRouter };
