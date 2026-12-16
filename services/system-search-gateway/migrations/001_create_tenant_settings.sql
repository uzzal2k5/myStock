-- System & Search Gateway schema (system_db): dynamic tenant runtime settings.
-- Secret values (is_secret = true) are Fernet ciphertext; plaintext never reaches the database.

CREATE TABLE IF NOT EXISTS tenant_settings (
    tenant_id     UUID NOT NULL,
    setting_id    UUID NOT NULL,
    category      VARCHAR(100) NOT NULL,
    config_key    VARCHAR(100) NOT NULL,
    config_value  TEXT NOT NULL,
    is_secret     BOOLEAN NOT NULL DEFAULT FALSE,
    updated_by    UUID,
    created_at    TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at    TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (tenant_id, setting_id),
    UNIQUE (tenant_id, category, config_key)
);

-- Citus distribution (skipped gracefully on plain PostgreSQL or single-node setups without workers)
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_extension WHERE extname = 'citus') THEN
        PERFORM create_distributed_table('tenant_settings', 'tenant_id');
    END IF;
EXCEPTION WHEN others THEN
    RAISE NOTICE 'citus distribution skipped: %', SQLERRM;
END $$;

ALTER TABLE tenant_settings ENABLE ROW LEVEL SECURITY;
ALTER TABLE tenant_settings FORCE ROW LEVEL SECURITY;
CREATE POLICY tenant_isolation ON tenant_settings
    USING (tenant_id = NULLIF(current_setting('app.current_tenant', true), '')::uuid)
    WITH CHECK (tenant_id = NULLIF(current_setting('app.current_tenant', true), '')::uuid);
