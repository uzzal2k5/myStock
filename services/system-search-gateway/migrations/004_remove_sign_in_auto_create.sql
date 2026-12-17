-- Sign-in methods no longer create users on first sign-in: drop the stored option and its role.
-- (Directory group rules still create accounts for members of the configured groups.)
ALTER TABLE tenant_settings NO FORCE ROW LEVEL SECURITY;
DELETE FROM tenant_settings
WHERE category IN ('auth_ad', 'auth_ldap', 'auth_sso') AND config_key IN ('jit_provision', 'default_role_id');
ALTER TABLE tenant_settings FORCE ROW LEVEL SECURITY;
