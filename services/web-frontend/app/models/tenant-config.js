'use strict';

// Tenant configuration forms on the Settings page. SMTP saves one settings category in a single
// request (PUT /api/v1/system/settings/<category>); sign-in methods save through the identity
// service (PUT /api/v1/identity/sign-in/<method>). Both are Tenant Administrator only.

// Sign-in configuration (Tenant Administrator only). One method per tenant can be enabled; the
// identity service tests a configuration before enabling it and the System gateway stores it.
// "enabled" is not a form field here: each panel has its own Enable checkbox.
const DIRECTORY_FIELDS = [
  { key: 'server_uri', label: 'Server URI', type: 'url', placeholder: 'ldaps://dc01.corp.example.com:636', required: true }, // hardcoding: allow (form placeholder)
  { key: 'bind_dn', label: 'Service account DN', placeholder: 'CN=svc-mystock,OU=Service,DC=corp,DC=example,DC=com',
    help: 'A read-only account used to find users and read their groups. Needed for group-based access.' },
  { key: 'bind_password', label: 'Service account password', type: 'password', secret: true },
  { key: 'user_search_base', label: 'User search base', placeholder: 'OU=Staff,DC=corp,DC=example,DC=com' },
  { key: 'user_search_filter', label: 'User search filter', placeholder: '(sAMAccountName={username})',
    help: '{username} is replaced by what the user types.' },
  { key: 'username_source', label: 'Username is', type: 'select',
    options: [['local_part', 'the part of the email before @'], ['email', 'the whole email address']] },
  { key: 'bind_dn_template', label: 'User bind DN template (no service account)', placeholder: '{username}@corp.example.com',
    help: 'Only if you have no service account: users bind directly, for example uid={username},ou=people,dc=example,dc=com. Group-based access needs the service account.' },
  { key: 'connect_timeout', label: 'Connect timeout (seconds)', type: 'number', min: 1, max: 60, placeholder: '5' },
];

// Group-based authorization (AD and LDAP), by the group's common name (CN).
const GROUP_FIELDS = [
  { key: 'allowed_group_cn', label: 'Permitted group (CN)', placeholder: 'IT-Portal-Users',
    help: 'Only members of this group can sign in to myStock.' },
  { key: 'admin_group_cn', label: 'Administrator group (CN)', placeholder: 'IT-Portal-Admins',
    help: 'Members become Tenant Administrators. Leave empty to manage administrators in myStock.' },
  { key: 'group_search_base', label: 'Group search base', placeholder: 'OU=Groups,DC=corp,DC=example,DC=com',
    help: 'Optional. Also finds nested groups (Active Directory) and groups that list members instead of memberOf.' },
];

const PROVISION_FIELDS = [
  { key: 'jit_provision', label: 'Create users on first sign-in (without group mapping)', type: 'checkbox' },
  { key: 'default_role_id', label: 'Role for new users', type: 'role' },
];

const SSO_FIELDS = [
  { key: 'display_name', label: 'Button label', placeholder: 'Microsoft Entra ID',
    help: 'Shown on the sign-in page as "Sign in with …".' },
  { key: 'client_id', label: 'Client ID', required: true },
  { key: 'client_secret', label: 'Client secret', type: 'password', secret: true, required: true },
  { key: 'authorization_endpoint', label: 'Authorization endpoint', type: 'url', required: true },
  { key: 'token_endpoint', label: 'Token endpoint', type: 'url', required: true },
  { key: 'userinfo_endpoint', label: 'User info endpoint', type: 'url', required: true },
  { key: 'redirect_uri', label: 'Redirect URI', type: 'url', required: true,
    help: 'Register this address with the provider. It is this site followed by /login/sso/callback.' },
  { key: 'scopes', label: 'Scopes', placeholder: 'openid email profile' },
];

// Endpoint presets fill the form; {tenant} is the identity provider's own tenant (directory) ID.
const SSO_PROVIDERS = [
  { id: 'azure', name: 'Microsoft Entra ID (Azure AD)', preset: {
    authorization_endpoint: 'https://login.microsoftonline.com/{tenant}/oauth2/v2.0/authorize', // hardcoding: allow (public OIDC preset the admin can edit)
    token_endpoint: 'https://login.microsoftonline.com/{tenant}/oauth2/v2.0/token', // hardcoding: allow (public OIDC preset the admin can edit)
    userinfo_endpoint: 'https://graph.microsoft.com/oidc/userinfo', scopes: 'openid email profile' } }, // hardcoding: allow (public OIDC preset the admin can edit)
  { id: 'google', name: 'Google Workspace', preset: {
    authorization_endpoint: 'https://accounts.google.com/o/oauth2/v2/auth', // hardcoding: allow (public OIDC preset the admin can edit)
    token_endpoint: 'https://oauth2.googleapis.com/token', // hardcoding: allow (public OIDC preset the admin can edit)
    userinfo_endpoint: 'https://openidconnect.googleapis.com/v1/userinfo', scopes: 'openid email profile' } }, // hardcoding: allow (public OIDC preset the admin can edit)
  { id: 'okta', name: 'Okta', preset: { scopes: 'openid email profile' } },
  { id: 'oidc', name: 'Other OpenID Connect provider', preset: { scopes: 'openid email profile' } },
];

const SIGNIN_METHODS = [
  { method: 'ad', title: 'Microsoft Active Directory', directory: true,
    summary: 'Users sign in with their Windows domain account; access follows AD group membership.' },
  { method: 'ldap', title: 'LDAP', directory: true,
    summary: 'Users sign in with an OpenLDAP, FreeIPA or other LDAP directory account.' },
  { method: 'sso', title: 'Single sign-on (OpenID Connect)', directory: false,
    summary: 'Users sign in through Microsoft Entra ID, Google, Okta or another OpenID Connect provider.' },
];

const SMTP_FIELDS = [
  { key: 'host', label: 'SMTP server', placeholder: 'smtp.office365.com', required: true },
  { key: 'port', label: 'Port', type: 'number', min: 1, max: 65535, placeholder: '587' },
  { key: 'security', label: 'Encryption', type: 'select',
    options: [['starttls', 'STARTTLS (587)'], ['ssl', 'SSL/TLS (465)'], ['none', 'None (not recommended)']] },
  { key: 'username', label: 'Username', autocomplete: 'off' },
  { key: 'password', label: 'Password', type: 'password', secret: true },
  { key: 'from_address', label: 'From address', type: 'email', placeholder: 'it-ops@example.com', required: true }, // hardcoding: allow (form placeholder)
  { key: 'from_name', label: 'From name', placeholder: 'IT Operations' },
  { key: 'reply_to', label: 'Reply-to address', type: 'email' },
  { key: 'allow_user_override', label: 'Let users send their own mail through their own SMTP server', type: 'checkbox' },
];

const USER_SMTP_FIELDS = SMTP_FIELDS.filter((f) => !['reply_to', 'allow_user_override'].includes(f.key));

module.exports = {
  SIGNIN_METHODS, DIRECTORY_FIELDS, GROUP_FIELDS, PROVISION_FIELDS, SSO_FIELDS, SSO_PROVIDERS, SMTP_FIELDS, USER_SMTP_FIELDS,
};
