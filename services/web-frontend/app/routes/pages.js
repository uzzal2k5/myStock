'use strict';

const express = require('express');
const { MODULES, apiBase, SECURITY_AGENT_STATUSES, OS_OPTIONS_API } = require('../models/modules');
const {
  SIGNIN_METHODS, DIRECTORY_FIELDS, GROUP_FIELDS, SSO_FIELDS, SSO_PROVIDERS, SMTP_FIELDS, USER_SMTP_FIELDS,
  MEETING_CLIENTS, MEETING_ACCESS_FIELDS,
} = require('../models/tenant-config');
const { hasPermission } = require('../core/session-auth');
const { SETTINGS_SECTIONS } = require('../models/settings-sections');
const PIPAOPS = require('../models/pipaops');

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
      // Display only: the Vault Service masks usernames and refuses reveals for Tenant Users itself.
      seesSecrets: ['tenant_admin', 'contributor'].includes(req.session.auth.tenantRole),
      recipientsApi: `/api/v1/${mod.service}/share-recipients`,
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
    const deletePermission = mod.permission.replace(/:read$/, ':delete');
    return res.render('module', {
      key: req.params.module,
      mod,
      api: apiBase(mod),
      canWrite: hasPermission(req.session, writePermission),
      canDelete: Boolean(mod.deletable) && hasPermission(req.session, deletePermission),
      canReveal: Boolean(mod.reveal) && hasPermission(req.session, 'vault:reveal'),
      // Person pickers (task assignee) list the tenant's active members; any member may read this
      // directory (names and emails only), so Contributors can assign without user management.
      peopleApi: '/api/v1/identity/directory',
      osApi: OS_OPTIONS_API,
    });
  });

  router.get('/mailbox', (req, res) => {
    if (!hasPermission(req.session, 'email:read')) {
      return res.status(403).render('error', { message: 'You do not have access to the mailbox' });
    }
    return res.render('mailbox', { canSend: hasPermission(req.session, 'email:write') });
  });
  // PipaOps Contact page (footer link on every signed-in page). Contact details come from configuration
  // and are hidden when not set; the inquiry form is prefilled from the signed-in person.
  router.get('/pipaops', (req, res) => {
    const { auth } = req.session;
    res.render('pipaops', {
      ...PIPAOPS,
      contact: (config.developer && config.developer.contact) || {},
      prefill: { full_name: auth.fullName || '', email: auth.email || '', organization: auth.tenantName || '' },
    });
  });
  router.get('/search', (req, res) => res.render('search', { q: String(req.query.q || '').slice(0, 200) }));
  // ---- Settings: one dedicated page per section (models/settings-sections.js) ----
  const section = (key) => SETTINGS_SECTIONS.find((sec) => sec.key === key);
  function settingsPage(key, view, locals) {
    const sec = section(key);
    router.get(sec.path, (req, res) => {
      if (sec.permission && !hasPermission(req.session, sec.permission)) {
        return res.status(403).render('error', { message: 'You do not have access to this settings page' });
      }
      const isTenantAdmin = hasPermission(req.session, 'tenant:admin');
      return res.render(view, {
        section: sec,
        isTenantAdmin,
        canWrite: hasPermission(req.session, 'settings:write'),
        ...locals(req, isTenantAdmin),
      });
    });
  }

  // Everyone can open General (Tenant ID) and SMTP (their own server); other pages by role.
  settingsPage('general', 'settings', () => ({}));
  settingsPage('sign-in', 'settings-sign-in', () => ({
    signInMethods: SIGNIN_METHODS,
    directoryFields: DIRECTORY_FIELDS,
    groupFields: GROUP_FIELDS,
    ssoFields: SSO_FIELDS,
    ssoProviders: SSO_PROVIDERS,
  }));
  settingsPage('smtp', 'settings-smtp', () => ({ smtpFields: SMTP_FIELDS, userSmtpFields: USER_SMTP_FIELDS }));
  // Personalize Tenant Domain: everyone sees it; only Tenant Administrators change it (identity API enforces it).
  settingsPage('domain', 'settings-domain', () => ({}));
  // Meeting clients: Tenant Administrators only (the integrations API enforces tenant:admin as well).
  settingsPage('meeting-clients', 'settings-meeting-clients', () => ({
    meetingClients: MEETING_CLIENTS,
    meetingAccessFields: MEETING_ACCESS_FIELDS,
  }));
  settingsPage('configuration-data', 'settings-config-data', () => ({ osApi: OS_OPTIONS_API }));
  // Audit log: Tenant Administrators only (the audit APIs enforce tenant:admin as well).
  settingsPage('audit', 'settings-audit', () => ({
    auditEndpoints: '/api/v1/identity/audit,/api/v1/system/audit,/api/v1/procurement/audit,/api/v1/operations/audit,'
      + '/api/v1/vault/audit-logs',
  }));
  settingsPage('advanced', 'settings-advanced', () => ({}));

  return router;
}

module.exports = { createPagesRouter };
