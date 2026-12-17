'use strict';

// Schema-driven module registry: the UI renders list tables and create forms
// from these definitions, so adding a module needs no new templates.
const MODULES = {
  vms: {
    title: 'Virtual Machines', service: 'inventory', path: '/vms', idField: 'vm_id', permission: 'vm:read',
    // Each row links to /modules/vms/<id>, where EDR, AV, SIEM and mount points are edited.
    detail: true,
    columns: ['hostname', 'ip_address', 'os_name', 'vcpu', 'ram_gb', 'status', 'edr_status', 'av_status'],
    fields: [
      { name: 'hostname', type: 'text', required: true },
      { name: 'ip_address', type: 'text' },
      // Options come from the tenant's list (GET /api/v1/inventory/vm-os-options) plus "Other".
      { name: 'os_name', type: 'os-select' },
      { name: 'vcpu', type: 'number' },
      { name: 'ram_gb', type: 'number' },
      { name: 'storage_gb', type: 'number' },
      { name: 'host_node', type: 'text' },
      { name: 'status', type: 'select', options: ['running', 'stopped', 'suspended', 'provisioning', 'decommissioned'] },
    ],
  },
  hardware: {
    title: 'Hardware & Laptops', service: 'inventory', path: '/hardware', idField: 'hardware_id', permission: 'hardware:read',
    columns: ['asset_tag', 'category', 'manufacturer', 'model', 'serial_number', 'status', 'warranty_expiry'],
    fields: [
      { name: 'asset_tag', type: 'text', required: true },
      { name: 'category', type: 'select', required: true,
        options: ['laptop', 'desktop', 'server', 'switch', 'router', 'firewall', 'storage', 'peripheral', 'other'] },
      { name: 'manufacturer', type: 'text' },
      { name: 'model', type: 'text' },
      { name: 'serial_number', type: 'text' },
      { name: 'location', type: 'text' },
      { name: 'purchase_date', type: 'date' },
      { name: 'warranty_expiry', type: 'date' },
    ],
  },
  licenses: {
    title: 'Licenses & Subscriptions', service: 'inventory', path: '/licenses', idField: 'item_id', permission: 'license:read',
    columns: ['product_name', 'item_type', 'vendor', 'total_seats', 'used_seats', 'expiry_date', 'cost'],
    fields: [
      { name: 'item_type', type: 'select', required: true, options: ['license', 'subscription'] },
      { name: 'product_name', type: 'text', required: true },
      { name: 'vendor', type: 'text' },
      { name: 'license_key', type: 'password' },
      { name: 'total_seats', type: 'number' },
      { name: 'used_seats', type: 'number' },
      { name: 'billing_cycle', type: 'select', options: ['', 'monthly', 'yearly', 'perpetual'] },
      { name: 'cost', type: 'text' },
      { name: 'currency', type: 'text' },
      { name: 'expiry_date', type: 'date' },
      { name: 'auto_renew', type: 'checkbox' },
    ],
  },
  'domains-certs': {
    title: 'Domains & SSL', service: 'inventory', path: '/domains-certs', idField: 'record_id', permission: 'domain:read',
    columns: ['domain_name', 'record_type', 'registrar_or_ca', 'expiry_date', 'auto_renew'],
    fields: [
      { name: 'record_type', type: 'select', required: true, options: ['domain', 'ssl_tls'] },
      { name: 'domain_name', type: 'text', required: true },
      { name: 'registrar_or_ca', type: 'text' },
      { name: 'issued_date', type: 'date' },
      { name: 'expiry_date', type: 'date' },
      { name: 'auto_renew', type: 'checkbox' },
    ],
  },
  credentials: {
    title: 'Credential Vault', service: 'vault', path: '/credentials', idField: 'vault_id', permission: 'vault:read',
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
  procurement: {
    title: 'Procurement (PR/PO)', service: 'procurement', path: '/records', idField: 'pr_po_id', permission: 'procurement:read',
    columns: ['reference_number', 'record_type', 'vendor_name', 'status', 'total_amount', 'currency'],
    fields: [
      { name: 'record_type', type: 'select', required: true, options: ['PR', 'PO'] },
      { name: 'reference_number', type: 'text', required: true },
      { name: 'vendor_name', type: 'text', required: true },
      { name: 'currency', type: 'text' },
      { name: 'notes', type: 'textarea' },
      { name: 'line_items', type: 'json', required: true,
        placeholder: '[{"item_category":"laptop","quantity":1,"unit_price":"1200.00"}]' },
    ],
  },
  tasks: {
    title: 'Tasks', service: 'operations', path: '/tasks', idField: 'task_id', permission: 'tasks:read',
    columns: ['title', 'priority', 'status', 'assigned_to', 'due_date'],
    fields: [
      { name: 'title', type: 'text', required: true },
      { name: 'description', type: 'textarea' },
      { name: 'priority', type: 'select', options: ['low', 'medium', 'high', 'critical'] },
      { name: 'due_date', type: 'datetime-local' },
    ],
  },
  meetings: {
    title: 'Meetings', service: 'operations', path: '/meetings', idField: 'meeting_id', permission: 'meetings:read',
    columns: ['title', 'scheduled_at', 'duration_minutes', 'location'],
    fields: [
      { name: 'title', type: 'text', required: true },
      { name: 'scheduled_at', type: 'datetime-local', required: true },
      { name: 'duration_minutes', type: 'number' },
      { name: 'location', type: 'text' },
      { name: 'agenda', type: 'textarea' },
    ],
  },
  users: {
    title: 'Users', service: 'identity', path: '/users', idField: 'user_id', permission: 'users:read',
    columns: ['email', 'full_name', 'auth_provider', 'is_active'],
    fields: [
      { name: 'email', type: 'email', required: true },
      { name: 'full_name', type: 'text' },
      { name: 'auth_provider', type: 'select', options: ['local', 'ad', 'ldap', 'sso'] },
      { name: 'password', type: 'password' },
      { name: 'role_id', type: 'text' },
    ],
  },
};

const SECURITY_AGENT_STATUSES = ['active', 'inactive', 'not_installed'];
const OS_OPTIONS_API = '/api/v1/inventory/vm-os-options';

function apiBase(mod) {
  return `/api/v1/${mod.service}${mod.path}`;
}

module.exports = { MODULES, apiBase, SECURITY_AGENT_STATUSES, OS_OPTIONS_API };
