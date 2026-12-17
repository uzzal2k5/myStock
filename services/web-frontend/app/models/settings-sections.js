'use strict';

// Settings is a group of dedicated pages, listed under Settings in the sidebar.
// permission: who may open the page (null = everyone signed in).
const SETTINGS_SECTIONS = [
  { key: 'general', path: '/settings', title: 'General', permission: null,
    summary: 'Organisation name and the Tenant ID people sign in with.' },
  { key: 'sign-in', path: '/settings/sign-in', title: 'Sign-in configuration', permission: 'tenant:admin',
    summary: 'Active Directory, LDAP or single sign-on, and who may sign in.' },
  { key: 'smtp', path: '/settings/smtp', title: 'SMTP configuration', permission: null,
    summary: 'The mail server for alerts, task notifications and the mailbox.' },
  { key: 'meeting-clients', path: '/settings/meeting-clients', title: 'Meeting clients', permission: 'tenant:admin',
    summary: 'Microsoft Teams, Google Meet, Zoom, Slack and calendar connections.' },
  { key: 'configuration-data', path: '/settings/configuration-data', title: 'Configuration data', permission: 'vm:read',
    summary: 'Lists offered in forms, such as VM operating systems.' },
  { key: 'audit', path: '/settings/audit', title: 'Audit log', permission: 'tenant:admin',
    summary: 'Every change to users, roles, sign-in, settings and procurement.' },
  { key: 'advanced', path: '/settings/advanced', title: 'Advanced settings', permission: 'settings:read',
    summary: 'Other tenant settings, stored as category / key / value.' },
];

module.exports = { SETTINGS_SECTIONS };
