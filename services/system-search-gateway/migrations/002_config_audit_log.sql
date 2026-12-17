-- Append-only audit log of tenant configuration changes (settings, AD/LDAP/SSO, SMTP/IMAP,
-- personal SMTP overrides). Secret values are never written here: only the fact that they changed.

CREATE TABLE IF NOT EXISTS config_audit_log (
    audit_id     UUID NOT NULL,
    tenant_id    UUID NOT NULL,
    actor_id     UUID,
    actor_email  VARCHAR(255),
    action       VARCHAR(100) NOT NULL,
    category     VARCHAR(100) NOT NULL,
    changes      JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at   TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (tenant_id, audit_id)
);
CREATE INDEX IF NOT EXISTS ix_config_audit_tenant_time ON config_audit_log (tenant_id, created_at DESC);

DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_extension WHERE extname = 'citus') THEN
        PERFORM create_distributed_table('config_audit_log', 'tenant_id', colocate_with => 'tenant_settings');
    END IF;
EXCEPTION WHEN others THEN
    RAISE NOTICE 'citus distribution skipped: %', SQLERRM;
END $$;

ALTER TABLE config_audit_log ENABLE ROW LEVEL SECURITY;
ALTER TABLE config_audit_log FORCE ROW LEVEL SECURITY;
CREATE POLICY tenant_isolation ON config_audit_log
    USING (tenant_id = NULLIF(current_setting('app.current_tenant', true), '')::uuid)
    WITH CHECK (tenant_id = NULLIF(current_setting('app.current_tenant', true), '')::uuid);
