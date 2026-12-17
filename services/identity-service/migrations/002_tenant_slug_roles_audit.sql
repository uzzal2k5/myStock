-- Human-readable Tenant ID, tenant roles (Tenant Administrator / Tenant User) and the admin audit log.
--
-- * tenants.subdomain becomes tenants.slug: the plain-text Tenant ID people type at sign-in
--   (e.g. "acme-corp"). tenant_id (UUID) stays as the internal key every service already uses.
-- * users.tenant_role decides who may manage tenant-wide configuration. Existing users holding the
--   built-in full-access role become Tenant Administrators; everyone else becomes a Tenant User.
-- * Built-in roles are renamed to match: Tenant_Admin -> Tenant Administrator, Read_Only -> Tenant User.

ALTER TABLE tenants RENAME COLUMN subdomain TO slug;

ALTER TABLE users ADD COLUMN IF NOT EXISTS tenant_role VARCHAR(20) NOT NULL DEFAULT 'tenant_user';
ALTER TABLE users ADD CONSTRAINT users_tenant_role_check CHECK (tenant_role IN ('tenant_admin', 'tenant_user'));

-- Backfill across every tenant: RLS is FORCEd for the owner, so lift it only for these statements.
ALTER TABLE users NO FORCE ROW LEVEL SECURITY;
ALTER TABLE roles NO FORCE ROW LEVEL SECURITY;

UPDATE users u SET tenant_role = 'tenant_admin'
FROM roles r
WHERE r.tenant_id = u.tenant_id AND r.role_id = u.role_id AND r.is_system AND r.name = 'Tenant_Admin';

UPDATE roles r SET name = 'Tenant Administrator'
WHERE r.is_system AND r.name = 'Tenant_Admin'
  AND NOT EXISTS (SELECT 1 FROM roles o WHERE o.tenant_id = r.tenant_id AND o.name = 'Tenant Administrator');

UPDATE roles r SET name = 'Tenant User'
WHERE r.is_system AND r.name = 'Read_Only'
  AND NOT EXISTS (SELECT 1 FROM roles o WHERE o.tenant_id = r.tenant_id AND o.name = 'Tenant User');

ALTER TABLE users FORCE ROW LEVEL SECURITY;
ALTER TABLE roles FORCE ROW LEVEL SECURITY;

CREATE INDEX IF NOT EXISTS ix_users_tenant_role_kind ON users (tenant_id, tenant_role);

-- Append-only record of administrative changes made in this service (users, roles, tenant profile).
CREATE TABLE IF NOT EXISTS admin_audit_log (
    audit_id     UUID NOT NULL,
    tenant_id    UUID NOT NULL,
    actor_id     UUID,
    actor_email  VARCHAR(255),
    action       VARCHAR(100) NOT NULL,
    target_type  VARCHAR(50) NOT NULL,
    target_id    VARCHAR(255),
    details      JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at   TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (tenant_id, audit_id)
);
CREATE INDEX IF NOT EXISTS ix_admin_audit_tenant_time ON admin_audit_log (tenant_id, created_at DESC);

DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_extension WHERE extname = 'citus') THEN
        PERFORM create_distributed_table('admin_audit_log', 'tenant_id', colocate_with => 'users');
    END IF;
EXCEPTION WHEN others THEN
    RAISE NOTICE 'citus distribution skipped: %', SQLERRM;
END $$;

ALTER TABLE admin_audit_log ENABLE ROW LEVEL SECURITY;
ALTER TABLE admin_audit_log FORCE ROW LEVEL SECURITY;
CREATE POLICY tenant_isolation ON admin_audit_log
    USING (tenant_id = NULLIF(current_setting('app.current_tenant', true), '')::uuid)
    WITH CHECK (tenant_id = NULLIF(current_setting('app.current_tenant', true), '')::uuid);
