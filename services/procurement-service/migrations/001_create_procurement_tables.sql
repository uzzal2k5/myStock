-- Procurement Service schema (procurement_db): purchase requisitions (PR) and purchase orders (PO).

CREATE TABLE IF NOT EXISTS procurement_records (
    tenant_id          UUID NOT NULL,
    pr_po_id           UUID NOT NULL,
    record_type        VARCHAR(2) NOT NULL CHECK (record_type IN ('PR', 'PO')),
    reference_number   VARCHAR(100) NOT NULL,
    vendor_name        VARCHAR(255) NOT NULL,
    currency           VARCHAR(3) NOT NULL DEFAULT 'USD',
    total_amount       NUMERIC(14, 2) NOT NULL DEFAULT 0,
    status             VARCHAR(20) NOT NULL DEFAULT 'draft'
                       CHECK (status IN ('draft', 'approved', 'rejected', 'ordered', 'received', 'cancelled')),
    line_items         JSONB NOT NULL DEFAULT '[]'::jsonb,
    quote_files        JSONB NOT NULL DEFAULT '[]'::jsonb,
    status_history     JSONB NOT NULL DEFAULT '[]'::jsonb,
    notes              TEXT,
    created_by         UUID NOT NULL,
    converted_at       TIMESTAMPTZ,
    converted_asset_ids JSONB NOT NULL DEFAULT '[]'::jsonb,
    created_at         TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at         TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (tenant_id, pr_po_id),
    UNIQUE (tenant_id, reference_number)
);
CREATE INDEX IF NOT EXISTS ix_proc_status ON procurement_records (tenant_id, record_type, status);

-- Citus distribution (skipped gracefully on plain PostgreSQL or single-node setups without workers)
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_extension WHERE extname = 'citus') THEN
        PERFORM create_distributed_table('procurement_records', 'tenant_id');
    END IF;
EXCEPTION WHEN others THEN
    RAISE NOTICE 'citus distribution skipped: %', SQLERRM;
END $$;

ALTER TABLE procurement_records ENABLE ROW LEVEL SECURITY;
ALTER TABLE procurement_records FORCE ROW LEVEL SECURITY;
CREATE POLICY tenant_isolation ON procurement_records
    USING (tenant_id = NULLIF(current_setting('app.current_tenant', true), '')::uuid)
    WITH CHECK (tenant_id = NULLIF(current_setting('app.current_tenant', true), '')::uuid);
