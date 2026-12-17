'use strict';

// Schema-driven module registry: the UI renders list tables and create forms
// from these definitions, so adding a module needs no new templates.
const VM_STATUSES = ['running', 'stopped', 'suspended', 'provisioning', 'decommissioned'];
const HARDWARE_CATEGORIES = ['laptop', 'desktop', 'server', 'switch', 'router', 'firewall', 'storage', 'peripheral', 'other'];
const HARDWARE_STATUSES = ['in_stock', 'assigned', 'in_repair', 'retired', 'disposed'];
const TASK_STATUSES = ['open', 'in_progress', 'blocked', 'done', 'cancelled'];
const TASK_PRIORITIES = ['low', 'medium', 'high', 'critical'];
const MEETING_PLATFORMS = ['in_person', 'teams', 'google_meet', 'zoom', 'slack', 'other'];

// Every list module shares one screen (templates/module.ejs): a collapsible "Add new" panel on the
// left, the records list on the right, and a details dialog with Update and Delete.
//   columns  list columns (the first opens the record)    filters  list filter dropdowns (API query params)
//   fields   form fields; fixed = shown but not editable after creation (not in the API's update schema),
//            editOnly = only in the Update form, wide = full form width
//   detail   rows open a dedicated page instead of the dialog    deletable  API has DELETE
//   chips    status counters above the list (one API call per value)
//   optional columns hidden while the add panel is open, so the list keeps a readable width
const MODULES = {
  vms: {
    icon: 'server', title: 'Virtual Machines', service: 'inventory', path: '/vms', idField: 'vm_id', permission: 'vm:read',
    singular: 'virtual machine', addTitle: 'Add new VM', listTitle: 'Virtual machines',
    description: 'Servers and virtual machines with their resources and security posture. Open a VM to edit EDR, antivirus, SIEM and mount points.',
    search: 'Search hostname, IP, OS…',
    // Each row links to /modules/vms/<id>, where EDR, AV, SIEM and mount points are edited.
    detail: true,
    deletable: true,
    columns: ['hostname', 'ip_address', 'os_name', 'vcpu', 'ram_gb', 'status', 'edr_status', 'av_status'],
    optional: ['vcpu', 'ram_gb', 'edr_status', 'av_status'],
    filters: [{ name: 'status', label: 'All statuses', options: VM_STATUSES }],
    fields: [
      { name: 'hostname', type: 'text', required: true, placeholder: 'e.g. app-server-01' },
      { name: 'ip_address', label: 'IP address', type: 'text', placeholder: '10.0.0.10' }, // hardcoding: allow (form placeholder)
      // Options come from the tenant's list (GET /api/v1/inventory/vm-os-options) plus "Other".
      { name: 'os_name', label: 'OS name', type: 'os-select', wide: true },
      { name: 'vcpu', label: 'vCPU', type: 'number', min: 0 },
      { name: 'ram_gb', label: 'RAM (GB)', type: 'number', min: 0 },
      { name: 'storage_gb', label: 'Storage (GB)', type: 'number', min: 0 },
      { name: 'host_node', type: 'text' },
      { name: 'status', type: 'select', options: VM_STATUSES, wide: true },
    ],
  },
  hardware: {
    icon: 'laptop', title: 'Hardware & Laptops', service: 'inventory', path: '/hardware', idField: 'hardware_id', permission: 'hardware:read',
    singular: 'hardware asset', addTitle: 'Add new hardware asset', listTitle: 'Hardware assets',
    description: 'Laptops, desktops, servers and network gear with their warranty dates.',
    search: 'Search asset tag, model, serial…',
    deletable: true,
    columns: ['asset_tag', 'category', 'manufacturer', 'model', 'serial_number', 'status', 'warranty_expiry'],
    optional: ['manufacturer', 'serial_number'],
    filters: [{ name: 'category', label: 'All categories', options: HARDWARE_CATEGORIES },
      { name: 'status', label: 'All statuses', options: HARDWARE_STATUSES }],
    fields: [
      { name: 'asset_tag', type: 'text', required: true, placeholder: 'e.g. LT-0042' },
      { name: 'category', type: 'select', required: true, options: HARDWARE_CATEGORIES },
      { name: 'manufacturer', type: 'text' },
      { name: 'model', type: 'text' },
      { name: 'serial_number', type: 'text' },
      { name: 'location', type: 'text' },
      { name: 'purchase_date', type: 'date' },
      { name: 'warranty_expiry', type: 'date' },
      { name: 'status', type: 'select', options: HARDWARE_STATUSES, editOnly: true },
    ],
  },
  licenses: {
    icon: 'key', title: 'Licenses & Subscriptions', service: 'inventory', path: '/licenses', idField: 'item_id', permission: 'license:read',
    singular: 'license', addTitle: 'Add new license', listTitle: 'Licenses & subscriptions',
    description: 'Software licenses and subscriptions with seats, cost and renewal dates. License keys are encrypted and never shown again.',
    search: 'Search product, vendor…',
    deletable: true,
    columns: ['product_name', 'item_type', 'vendor', 'total_seats', 'used_seats', 'expiry_date', 'cost'],
    optional: ['vendor', 'used_seats', 'cost'],
    filters: [{ name: 'item_type', label: 'All types', options: ['license', 'subscription'] }],
    fields: [
      { name: 'item_type', label: 'Type', type: 'select', required: true, options: ['license', 'subscription'], fixed: true },
      { name: 'product_name', type: 'text', required: true },
      { name: 'vendor', type: 'text' },
      { name: 'license_key', type: 'password' },
      { name: 'total_seats', type: 'number', min: 0 },
      { name: 'used_seats', type: 'number', min: 0 },
      { name: 'billing_cycle', type: 'select', options: ['', 'monthly', 'yearly', 'perpetual'] },
      { name: 'cost', type: 'text', placeholder: '0.00' },
      { name: 'currency', type: 'text', placeholder: 'USD' },
      { name: 'expiry_date', type: 'date' },
      { name: 'auto_renew', type: 'checkbox' },
    ],
  },
  'domains-certs': {
    icon: 'globe', title: 'Domains & SSL', service: 'inventory', path: '/domains-certs', idField: 'record_id', permission: 'domain:read',
    singular: 'record', addTitle: 'Add new domain / SSL', listTitle: 'Domains & certificates',
    description: 'Domain registrations and SSL/TLS certificates with their expiry dates.',
    search: 'Search domain, registrar or CA…',
    deletable: true,
    columns: ['domain_name', 'record_type', 'registrar_or_ca', 'expiry_date', 'auto_renew'],
    optional: ['registrar_or_ca'],
    filters: [{ name: 'record_type', label: 'All types', options: ['domain', 'ssl_tls'] }],
    fields: [
      { name: 'record_type', label: 'Type', type: 'select', required: true, options: ['domain', 'ssl_tls'], fixed: true },
      { name: 'domain_name', type: 'text', required: true, placeholder: 'example.com', fixed: true },
      { name: 'registrar_or_ca', label: 'Registrar or CA', type: 'text', wide: true },
      { name: 'issued_date', type: 'date' },
      { name: 'expiry_date', type: 'date' },
      { name: 'auto_renew', type: 'checkbox' },
    ],
  },
  credentials: {
    icon: 'vault', title: 'Vault Service', service: 'vault', path: '/credentials', idField: 'vault_id', permission: 'vault:read',
    columns: ['title', 'target_url', 'username', 'password_masked', 'linked_asset_type'],
    reveal: true,
    fields: [
      { name: 'title', type: 'text', required: true },
      { name: 'target_url', type: 'text' },
      { name: 'username', type: 'text' },
      { name: 'password', type: 'password', required: true },
      { name: 'notes', type: 'textarea' },
    ],
  },
  // Own screen (templates/procurement.ejs); path is the API collection under /api/v1/procurement.
  procurement: {
    icon: 'cart', title: 'Procurement (PR/PO)', service: 'procurement', path: '/requisitions', idField: 'pr_id', permission: 'procurement:read',
    columns: ['subject', 'pr_number', 'pr_date', 'po_number', 'po_status'],
    fields: [],
  },
  tasks: {
    icon: 'tasks', title: 'Tasks', service: 'operations', path: '/tasks', idField: 'task_id', permission: 'tasks:read',
    singular: 'task', addTitle: 'Add new task', listTitle: 'Tasks',
    description: 'Work items for the team. Assign a task to notify the person, and move it through open, in progress and done. Every status change and comment is kept in the task history.',
    search: 'Search tasks…',
    deletable: false,
    // Details dialog lists GET <api>/<id>/history (status changes and comments).
    history: true,
    columns: ['title', 'priority', 'status', 'assigned_to', 'due_date'],
    chips: { name: 'status', options: TASK_STATUSES },
    filters: [{ name: 'priority', label: 'All priorities', options: TASK_PRIORITIES }],
    fields: [
      { name: 'title', type: 'text', required: true, wide: true, placeholder: 'What needs doing?' },
      { name: 'description', type: 'textarea' },
      { name: 'priority', type: 'select', options: TASK_PRIORITIES },
      { name: 'status', type: 'select', options: TASK_STATUSES, editOnly: true },
      // transient: sent with the update and kept in the history, never stored on the task or shown as a field
      { name: 'comment', label: 'Comment', type: 'textarea', editOnly: true, transient: true, wide: true, maxlength: 4000,
        placeholder: 'What changed and why? Saved in the task history.' },
      { name: 'due_date', type: 'datetime-local' },
      { name: 'assigned_to', label: 'Assigned to', type: 'person', wide: true },
    ],
  },
  meetings: {
    icon: 'calendar', title: 'Meetings', service: 'operations', path: '/meetings', idField: 'meeting_id', permission: 'meetings:read',
    singular: 'meeting', addTitle: 'Add new meeting', listTitle: 'Meetings',
    description: 'Meetings with their agenda, location and online meeting link (Teams, Google Meet, Zoom or Slack).',
    search: 'Search meetings…',
    deletable: false,
    columns: ['title', 'scheduled_at', 'duration_minutes', 'platform', 'location'],
    optional: ['duration_minutes', 'location'],
    filters: [],
    fields: [
      { name: 'title', type: 'text', required: true, wide: true },
      { name: 'scheduled_at', type: 'datetime-local', required: true },
      { name: 'duration_minutes', label: 'Duration (minutes)', type: 'number', min: 1 },
      // Online meeting service (connected under Settings → Meeting clients) and its join link.
      { name: 'platform', label: 'Meeting service', type: 'select', options: ['', ...MEETING_PLATFORMS],
        labels: { in_person: 'In person', teams: 'Microsoft Teams', google_meet: 'Google Meet', zoom: 'Zoom', slack: 'Slack huddle', other: 'Other' } },
      { name: 'join_url', label: 'Join link', type: 'url', wide: true, placeholder: 'Teams, Meet, Zoom or Slack huddle link (https)' },
      { name: 'location', type: 'text', wide: true },
      { name: 'agenda', type: 'textarea' },
    ],
  },
};

const SECURITY_AGENT_STATUSES = ['active', 'inactive', 'not_installed'];
const OS_OPTIONS_API = '/api/v1/inventory/vm-os-options';

function apiBase(mod) {
  return `/api/v1/${mod.service}${mod.path}`;
}

module.exports = { MODULES, apiBase, SECURITY_AGENT_STATUSES, OS_OPTIONS_API };
