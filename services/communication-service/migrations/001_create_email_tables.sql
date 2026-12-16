-- Communication Service schema (communication_db): SMTP/IMAP mailbox log with record links.

CREATE TABLE IF NOT EXISTS email_communications (
    tenant_id         UUID NOT NULL,
    email_id          UUID NOT NULL,
    direction         VARCHAR(10) NOT NULL CHECK (direction IN ('inbound', 'outbound')),
    message_id        VARCHAR(998),
    in_reply_to       VARCHAR(998),
    sender            VARCHAR(320) NOT NULL,
    recipients        JSONB NOT NULL DEFAULT '[]'::jsonb,
    cc                JSONB NOT NULL DEFAULT '[]'::jsonb,
    subject           VARCHAR(998) NOT NULL DEFAULT '',
    body_text         TEXT,
    body_html         TEXT,
    attachments       JSONB NOT NULL DEFAULT '[]'::jsonb,
    linked_module     VARCHAR(50),
    linked_record_id  UUID,
    status            VARCHAR(20) NOT NULL DEFAULT 'sent'
                      CHECK (status IN ('queued', 'sent', 'failed', 'received')),
    error             TEXT,
    category          VARCHAR(30) NOT NULL DEFAULT 'manual',
    created_by        UUID,
    sent_received_at  TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    created_at        TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (tenant_id, email_id)
);
CREATE UNIQUE INDEX IF NOT EXISTS ux_email_message_id ON email_communications (tenant_id, message_id)
    WHERE message_id IS NOT NULL;
CREATE INDEX IF NOT EXISTS ix_email_link ON email_communications (tenant_id, linked_module, linked_record_id);
CREATE INDEX IF NOT EXISTS ix_email_time ON email_communications (tenant_id, sent_received_at DESC);

-- Citus distribution (skipped gracefully on plain PostgreSQL or single-node setups without workers)
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_extension WHERE extname = 'citus') THEN
        PERFORM create_distributed_table('email_communications', 'tenant_id');
    END IF;
EXCEPTION WHEN others THEN
    RAISE NOTICE 'citus distribution skipped: %', SQLERRM;
END $$;

ALTER TABLE email_communications ENABLE ROW LEVEL SECURITY;
ALTER TABLE email_communications FORCE ROW LEVEL SECURITY;
CREATE POLICY tenant_isolation ON email_communications
    USING (tenant_id = NULLIF(current_setting('app.current_tenant', true), '')::uuid)
    WITH CHECK (tenant_id = NULLIF(current_setting('app.current_tenant', true), '')::uuid);
