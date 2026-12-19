'use strict';

// Settings is a group of dedicated pages, listed under Settings in the sidebar.
// permission: who may open the page (null = everyone signed in).
const SETTINGS_SECTIONS = [
  { key: 'general', path: '/settings', title: 'General', icon: 'sliders', permission: null,
    summary: 'Organisation name and the Tenant ID people sign in with.' },
  { key: 'sign-in', path: '/settings/sign-in', title: 'Sign-in configuration', icon: 'login', permission: 'tenant:admin',
    summary: 'Active Directory, LDAP or single sign-on, and who may sign in.' },
  { key: 'smtp', path: '/settings/smtp', title: 'SMTP configuration', icon: 'send', permission: null,
    summary: 'The mail server for alerts, task notifications and the mailbox.' },
  // Everyone can see the portal domain; only a Tenant Administrator can change it (the API enforces it too).
  { key: 'domain', path: '/settings/domain', title: 'Personalize Tenant Domain', icon: 'globe', permission: null,
    summary: 'Your own web address for the portal, such as inventory.your-company.com.' },
  { key: 'meeting-clients', path: '/settings/meeting-clients', title: 'Meeting clients', icon: 'video', permission: 'tenant:admin',
    summary: 'Microsoft Teams, Google Meet, Zoom, Slack and calendar connections.' },
  { key: 'configuration-data', path: '/settings/configuration-data', title: 'Configuration data', icon: 'database', permission: 'vm:read',
    summary: 'Lists offered in forms, such as VM operating systems.' },
  { key: 'audit', path: '/settings/audit', title: 'Audit log', icon: 'history', permission: 'tenant:admin',
    summary: 'Every change to users, roles, sign-in, settings, procurement, tasks and the Vault.' },
  { key: 'advanced', path: '/settings/advanced', title: 'Advanced settings', icon: 'code', permission: 'settings:read',
    summary: 'Other tenant settings, stored as category / key / value.' },
];

module.exports = { SETTINGS_SECTIONS };
