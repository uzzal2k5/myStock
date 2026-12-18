-- PipaOps Contact page inquiries (sales, demo, pricing, licensing, implementation support).
-- Each inquiry belongs to the tenant of the person who sent it; it is always stored here and, when the
-- service has PIPAOPS_INQUIRY_EMAIL, also mailed through the tenant's SMTP (status says which happened).

CREATE TABLE IF NOT EXISTS vendor_inquiries (
    tenant_id      UUID NOT NULL,
    inquiry_id     UUID NOT NULL,
    user_id        UUID,
    full_name      VARCHAR(120) NOT NULL,
    organization   VARCHAR(160) NOT NULL,
    email          VARCHAR(254) NOT NULL,
    mobile         VARCHAR(40),
    service        VARCHAR(40) NOT NULL,
    subject        VARCHAR(200) NOT NULL,
    message        TEXT NOT NULL,
    status         VARCHAR(20) NOT NULL DEFAULT 'received',
    email_error    TEXT,
    created_at     TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (tenant_id, inquiry_id)
);
ALTER TABLE vendor_inquiries ADD CONSTRAINT vendor_inquiries_status_check
    CHECK (status IN ('received', 'emailed', 'email_failed'));
CREATE INDEX IF NOT EXISTS ix_vendor_inquiries_time ON vendor_inquiries (tenant_id, created_at DESC);

DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_extension WHERE extname = 'citus') THEN
        PERFORM create_distributed_table('vendor_inquiries', 'tenant_id', colocate_with => 'email_communications');
    END IF;
EXCEPTION WHEN others THEN
    RAISE NOTICE 'citus distribution skipped: %', SQLERRM;
END $$;

ALTER TABLE vendor_inquiries ENABLE ROW LEVEL SECURITY;
ALTER TABLE vendor_inquiries FORCE ROW LEVEL SECURITY;
CREATE POLICY tenant_isolation ON vendor_inquiries
    USING (tenant_id = NULLIF(current_setting('app.current_tenant', true), '')::uuid)
    WITH CHECK (tenant_id = NULLIF(current_setting('app.current_tenant', true), '')::uuid);
