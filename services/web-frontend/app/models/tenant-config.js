'use strict';

// Tenant configuration forms on the Settings page. Each form saves one settings category in a
// single request (PUT /api/v1/system/settings/<category>); the System gateway validates every key,
// encrypts secrets and writes the audit log. AD, LDAP, SSO and SMTP are Tenant Administrator only.

const DIRECTORY_FIELDS = [
  { key: 'enabled', label: 'Allow sign-in with this directory', type: 'checkbox' },
  { key: 'server_uri', label: 'Server URI', type: 'url', placeholder: 'ldaps://dc01.corp.example.com:636', required: true }, // hardcoding: allow (form placeholder)
  { key: 'bind_dn_template', label: 'User bind DN template', placeholder: '{username}@corp.example.com',
    help: 'Direct bind. Use {username}, for example uid={username},ou=people,dc=example,dc=com. Leave empty to search with a service account instead.' },
  { key: 'bind_dn', label: 'Service account DN', placeholder: 'CN=svc-mystock,OU=Service,DC=corp,DC=example,DC=com',
    help: 'Search then bind: a read-only account used to find the user.' },
  { key: 'bind_password', label: 'Service account password', type: 'password', secret: true },
  { key: 'user_search_base', label: 'User search base', placeholder: 'OU=Staff,DC=corp,DC=example,DC=com' },
  { key: 'user_search_filter', label: 'User search filter', placeholder: '(userPrincipalName={username})' },
  { key: 'username_source', label: 'Username is', type: 'select',
    options: [['local_part', 'the part of the email before @'], ['email', 'the whole email address']] },
  { key: 'connect_timeout', label: 'Connect timeout (seconds)', type: 'number', min: 1, max: 60, placeholder: '5' },
  { key: 'jit_provision', label: 'Create users on first sign-in', type: 'checkbox' },
  { key: 'default_role_id', label: 'Role for new users', type: 'role' },
];

const SSO_FIELDS = [
  { key: 'enabled', label: 'Allow sign-in with this provider', type: 'checkbox' },
  { key: 'display_name', label: 'Button label', placeholder: 'Microsoft Entra ID' },
  { key: 'client_id', label: 'Client ID', required: true },
  { key: 'client_secret', label: 'Client secret', type: 'password', secret: true },
  { key: 'authorization_endpoint', label: 'Authorization endpoint', type: 'url', required: true },
  { key: 'token_endpoint', label: 'Token endpoint', type: 'url', required: true },
  { key: 'userinfo_endpoint', label: 'User info endpoint', type: 'url', required: true },
  { key: 'redirect_uri', label: 'Redirect URI', type: 'url', required: true },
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
  { id: 'okta', name: 'Okta / other OpenID Connect', preset: { scopes: 'openid email profile' } },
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

const DIRECTORY_FORMS = [
  { category: 'auth_ad', title: 'Microsoft Active Directory', fields: DIRECTORY_FIELDS },
  { category: 'auth_ldap', title: 'LDAP', fields: DIRECTORY_FIELDS },
];

module.exports = { DIRECTORY_FORMS, SSO_FIELDS, SSO_PROVIDERS, SMTP_FIELDS, USER_SMTP_FIELDS };
