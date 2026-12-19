-- Global / Private credentials, sharing with selected people, and richer Vault audit actions.
--
-- * credential_type: 'global' (every tenant member sees the record; Tenant Users with the username and
--   password masked) or 'private' (owner, people it is shared with, Tenant Administrators).
--   Existing credentials were visible to everyone with vault:read, so they become 'global'.
-- * credential_shares: who a Private credential is shared with.
-- * vault_audit_logs: copy/share/unshare/denied actions, the person a share was about, who acted
--   (email) and the credential's title (never its username or password), and denied attempts that
--   name no credential (e.g. a Tenant User trying to add one).

ALTER TABLE credential_vault ADD COLUMN IF NOT EXISTS credential_type VARCHAR(10) NOT NULL DEFAULT 'global';
ALTER TABLE credential_vault ADD CONSTRAINT credential_vault_type_check CHECK (credential_type IN ('global', 'private'));
CREATE INDEX IF NOT EXISTS ix_vault_type_owner ON credential_vault (tenant_id, credential_type, created_by);

CREATE TABLE IF NOT EXISTS credential_shares (
    tenant_id   UUID NOT NULL,
    vault_id    UUID NOT NULL,
    user_id     UUID NOT NULL,
    shared_by   UUID NOT NULL,
    user_label  VARCHAR(255),
    created_at  TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (tenant_id, vault_id, user_id)
);
CREATE INDEX IF NOT EXISTS ix_credential_shares_user ON credential_shares (tenant_id, user_id);

ALTER TABLE vault_audit_logs DROP CONSTRAINT IF EXISTS vault_audit_logs_action_check;
ALTER TABLE vault_audit_logs ADD CONSTRAINT vault_audit_logs_action_check CHECK (
    action IN ('create', 'reveal', 'copy', 'rotate', 'update', 'delete', 'share', 'unshare', 'denied'));
ALTER TABLE vault_audit_logs ALTER COLUMN vault_id DROP NOT NULL;
ALTER TABLE vault_audit_logs ADD COLUMN IF NOT EXISTS subject_user_id UUID;
ALTER TABLE vault_audit_logs ADD COLUMN IF NOT EXISTS actor_email VARCHAR(255);
ALTER TABLE vault_audit_logs ADD COLUMN IF NOT EXISTS credential_title VARCHAR(255);
CREATE INDEX IF NOT EXISTS ix_vault_audit_action ON vault_audit_logs (tenant_id, action, created_at DESC);

DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_extension WHERE extname = 'citus') THEN
        PERFORM create_distributed_table('credential_shares', 'tenant_id', colocate_with => 'credential_vault');
    END IF;
EXCEPTION WHEN others THEN
    RAISE NOTICE 'citus distribution skipped: %', SQLERRM;
END $$;

ALTER TABLE credential_shares ENABLE ROW LEVEL SECURITY;
ALTER TABLE credential_shares FORCE ROW LEVEL SECURITY;
CREATE POLICY tenant_isolation ON credential_shares
    USING (tenant_id = NULLIF(current_setting('app.current_tenant', true), '')::uuid)
    WITH CHECK (tenant_id = NULLIF(current_setting('app.current_tenant', true), '')::uuid);
