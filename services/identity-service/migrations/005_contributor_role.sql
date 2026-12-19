-- Contributor tenant role: data entry in every module, without tenant administration.
ALTER TABLE users DROP CONSTRAINT IF EXISTS users_tenant_role_check;
ALTER TABLE users ADD CONSTRAINT users_tenant_role_check
    CHECK (tenant_role IN ('tenant_admin', 'contributor', 'tenant_user'));
