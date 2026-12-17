'use strict';

const express = require('express');
const { MODULES, apiBase, SECURITY_AGENT_STATUSES, OS_OPTIONS_API } = require('../models/modules');
const {
  SIGNIN_METHODS, DIRECTORY_FIELDS, GROUP_FIELDS, SSO_FIELDS, SSO_PROVIDERS, SMTP_FIELDS, USER_SMTP_FIELDS,
} = require('../models/tenant-config');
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

  // Users moved to their own page (tenant roles need inline editing).
  router.get('/modules/users', (req, res) => res.redirect(301, '/users'));
  router.get('/users', (req, res) => {
    if (!hasPermission(req.session, 'users:read')) {
      return res.status(403).render('error', { message: 'You do not have access to users' });
    }
    return res.render('users', {
      canWrite: hasPermission(req.session, 'users:write'),
      isTenantAdmin: hasPermission(req.session, 'tenant:admin'),
    });
  });

  // Vault Service has its own two-column screen (add form + saved credentials, details dialog).
  router.get('/modules/credentials', (req, res) => {
    const mod = MODULES.credentials;
    if (!hasPermission(req.session, mod.permission)) {
      return res.status(403).render('error', { message: 'You do not have access to this module' });
    }
    return res.render('vault', {
      mod,
      api: apiBase(mod),
      canWrite: hasPermission(req.session, 'vault:write'),
      canReveal: hasPermission(req.session, 'vault:reveal'),
      canDelete: hasPermission(req.session, 'vault:delete'),
    });
  });

  // Procurement has its own screen: status tracking, collapsible "new PR/PO" panel, records list,
  // details dialog with items, history and Excel/PDF exports.
  router.get('/modules/procurement', (req, res) => {
    const mod = MODULES.procurement;
    if (!hasPermission(req.session, mod.permission)) {
      return res.status(403).render('error', { message: 'You do not have access to this module' });
    }
    const canReview = hasPermission(req.session, 'procurement:review');
    const canApprove = hasPermission(req.session, 'procurement:approve');
    return res.render('procurement', {
      mod,
      api: apiBase(mod),
      canWrite: hasPermission(req.session, 'procurement:write'),
      canReview,
      canApprove,
      canAssign: canReview || canApprove || hasPermission(req.session, 'tenant:admin'),
      me: { id: req.session.auth.userId, email: req.session.auth.email },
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
  // Everyone can open Settings (their own SMTP server, the Tenant ID); sections are shown by role.
  router.get('/settings', (req, res) => {
    const isTenantAdmin = hasPermission(req.session, 'tenant:admin');
    return res.render('settings', {
      isTenantAdmin,
      canRead: hasPermission(req.session, 'settings:read'),
      signInMethods: SIGNIN_METHODS,
      directoryFields: DIRECTORY_FIELDS,
      groupFields: GROUP_FIELDS,
      ssoFields: SSO_FIELDS,
      ssoProviders: SSO_PROVIDERS,
      smtpFields: SMTP_FIELDS,
      userSmtpFields: USER_SMTP_FIELDS,
      canWrite: hasPermission(req.session, 'settings:write'),
      canVmOs: hasPermission(req.session, 'vm:read'),
      osApi: OS_OPTIONS_API,
    });
  });

  return router;
}

module.exports = { createPagesRouter };
