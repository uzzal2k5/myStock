-- Identity & RBAC Service schema (identity_db)
-- tenants is a Citus reference table; roles/users are distributed by tenant_id with RLS forced.

CREATE TABLE IF NOT EXISTS tenants (
    tenant_id   UUID PRIMARY KEY,
    name        VARCHAR(255) NOT NULL,
    subdomain   VARCHAR(100) UNIQUE NOT NULL,
    status      VARCHAR(50)  NOT NULL DEFAULT 'active',
    created_at  TIMESTAMPTZ  NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS roles (
    role_id      UUID NOT NULL,
    tenant_id    UUID NOT NULL REFERENCES tenants(tenant_id),
    name         VARCHAR(100) NOT NULL,
    permissions  JSONB NOT NULL DEFAULT '{}'::jsonb,
    is_system    BOOLEAN NOT NULL DEFAULT FALSE,
    created_at   TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (tenant_id, role_id),
    UNIQUE (tenant_id, name)
);

CREATE TABLE IF NOT EXISTS users (
    user_id        UUID NOT NULL,
    tenant_id      UUID NOT NULL REFERENCES tenants(tenant_id),
    email          VARCHAR(255) NOT NULL,
    full_name      VARCHAR(255),
    auth_provider  VARCHAR(50) NOT NULL CHECK (auth_provider IN ('local', 'ad', 'ldap', 'sso')),
    password_hash  TEXT,
    role_id        UUID,
    is_active      BOOLEAN NOT NULL DEFAULT TRUE,
    created_at     TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at     TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (tenant_id, user_id),
    UNIQUE (tenant_id, email)
);
CREATE INDEX IF NOT EXISTS ix_users_tenant_role ON users (tenant_id, role_id);

-- Citus distribution (skipped gracefully on plain PostgreSQL or single-node setups without workers)
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_extension WHERE extname = 'citus') THEN
        PERFORM create_reference_table('tenants');
        PERFORM create_distributed_table('roles', 'tenant_id');
        PERFORM create_distributed_table('users', 'tenant_id', colocate_with => 'roles');
    END IF;
EXCEPTION WHEN others THEN
    RAISE NOTICE 'citus distribution skipped: %', SQLERRM;
END $$;

ALTER TABLE roles ENABLE ROW LEVEL SECURITY;
ALTER TABLE roles FORCE ROW LEVEL SECURITY;
CREATE POLICY tenant_isolation ON roles
    USING (tenant_id = NULLIF(current_setting('app.current_tenant', true), '')::uuid)
    WITH CHECK (tenant_id = NULLIF(current_setting('app.current_tenant', true), '')::uuid);

ALTER TABLE users ENABLE ROW LEVEL SECURITY;
ALTER TABLE users FORCE ROW LEVEL SECURITY;
CREATE POLICY tenant_isolation ON users
    USING (tenant_id = NULLIF(current_setting('app.current_tenant', true), '')::uuid)
    WITH CHECK (tenant_id = NULLIF(current_setting('app.current_tenant', true), '')::uuid);
