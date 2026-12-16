-- Credential Vault Service schema (vault_db). Secrets are envelope-encrypted before insert.

CREATE TABLE IF NOT EXISTS credential_vault (
    tenant_id           UUID NOT NULL,
    vault_id            UUID NOT NULL,
    title               VARCHAR(255) NOT NULL,
    target_url          VARCHAR(2048),
    username            VARCHAR(255),
    encrypted_password  TEXT NOT NULL,
    encrypted_data_key  TEXT NOT NULL,
    encryption_key_id   VARCHAR(255) NOT NULL,
    linked_asset_type   VARCHAR(50),
    linked_asset_id     UUID,
    notes               TEXT,
    created_by          UUID NOT NULL,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (tenant_id, vault_id)
);
CREATE INDEX IF NOT EXISTS ix_vault_asset ON credential_vault (tenant_id, linked_asset_type, linked_asset_id);

CREATE TABLE IF NOT EXISTS vault_audit_logs (
    tenant_id       UUID NOT NULL,
    audit_event_id  UUID NOT NULL,
    vault_id        UUID NOT NULL,
    action          VARCHAR(20) NOT NULL CHECK (action IN ('create', 'reveal', 'rotate', 'update', 'delete')),
    actor_user_id   UUID NOT NULL,
    ip_address      VARCHAR(64),
    user_agent      VARCHAR(512),
    reason          TEXT,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (tenant_id, audit_event_id)
);
CREATE INDEX IF NOT EXISTS ix_vault_audit_vault ON vault_audit_logs (tenant_id, vault_id, created_at DESC);

-- Audit logs are append-only: block UPDATE and DELETE for every role, including the owner.
CREATE OR REPLACE FUNCTION vault_audit_immutable() RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION 'vault_audit_logs is append-only';
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trg_vault_audit_immutable ON vault_audit_logs;
CREATE TRIGGER trg_vault_audit_immutable BEFORE UPDATE OR DELETE ON vault_audit_logs
    FOR EACH ROW EXECUTE FUNCTION vault_audit_immutable();

-- Citus distribution (skipped gracefully on plain PostgreSQL or single-node setups without workers)
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_extension WHERE extname = 'citus') THEN
        PERFORM create_distributed_table('credential_vault', 'tenant_id');
        PERFORM create_distributed_table('vault_audit_logs', 'tenant_id', colocate_with => 'credential_vault');
    END IF;
EXCEPTION WHEN others THEN
    RAISE NOTICE 'citus distribution skipped: %', SQLERRM;
END $$;

DO $$
DECLARE t TEXT;
BEGIN
    FOREACH t IN ARRAY ARRAY['credential_vault', 'vault_audit_logs'] LOOP
        EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
        EXECUTE format('ALTER TABLE %I FORCE ROW LEVEL SECURITY', t);
        EXECUTE format($p$CREATE POLICY tenant_isolation ON %I
            USING (tenant_id = NULLIF(current_setting('app.current_tenant', true), '')::uuid)
            WITH CHECK (tenant_id = NULLIF(current_setting('app.current_tenant', true), '')::uuid)$p$, t);
    END LOOP;
END $$;
