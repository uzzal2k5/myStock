-- PR/PO redesign: a Purchase Order can only exist for a Purchase Requisition.
--
--   purchase_requisitions  1 ── 0..1  purchase_orders      (FK + UNIQUE pr_id)
--   purchase_requisitions  1 ── n     procurement_items    (FK)
--   procurement_audit_log  every create / change / status change / item change / export
--
-- "PO date not before PR date" is enforced in the database too: each PO row carries its PR's date
-- through a composite foreign key (tenant_id, pr_id, pr_date) and a CHECK compares the two.
--
-- (Searched CASE only: Citus 12 mis-plans simple "CASE col WHEN ..." in distributed INSERT ... SELECT.)
--
-- Existing rows in procurement_records are migrated (PRs keep their id, every old PO gets a
-- generated "MIG-" requisition so it is never left without a PR) and the old table is renamed to
-- procurement_records_legacy, not dropped.

CREATE TABLE IF NOT EXISTS purchase_requisitions (
    tenant_id        UUID NOT NULL,
    pr_id            UUID NOT NULL,
    pr_number        VARCHAR(100) NOT NULL,
    subject          VARCHAR(255) NOT NULL,
    pr_date          DATE NOT NULL,
    status           VARCHAR(20) NOT NULL DEFAULT 'draft',
    vendor_name      VARCHAR(255),
    price            NUMERIC(14, 2),
    currency         VARCHAR(3),
    remarks          TEXT,
    raised_by_id     UUID,
    raised_by_name   VARCHAR(255),
    quote_files      JSONB NOT NULL DEFAULT '[]'::jsonb,
    created_by       UUID NOT NULL,
    created_at       TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at       TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT pk_purchase_requisitions PRIMARY KEY (tenant_id, pr_id)
);

CREATE TABLE IF NOT EXISTS purchase_orders (
    tenant_id           UUID NOT NULL,
    po_id               UUID NOT NULL,
    pr_id               UUID NOT NULL,
    pr_date             DATE NOT NULL,
    po_number           VARCHAR(100) NOT NULL,
    po_date             DATE NOT NULL,
    status              VARCHAR(25) NOT NULL DEFAULT 'draft',
    vendor_name         VARCHAR(255) NOT NULL,
    price               NUMERIC(14, 2),
    currency            VARCHAR(3),
    remarks             TEXT,
    raised_by_id        UUID,
    raised_by_name      VARCHAR(255),
    converted_at        TIMESTAMPTZ,
    converted_asset_ids JSONB NOT NULL DEFAULT '[]'::jsonb,
    created_by          UUID NOT NULL,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT pk_purchase_orders PRIMARY KEY (tenant_id, po_id)
);

CREATE TABLE IF NOT EXISTS procurement_items (
    tenant_id          UUID NOT NULL,
    item_id            UUID NOT NULL,
    pr_id              UUID NOT NULL,
    line_no            INTEGER NOT NULL,
    item_category      VARCHAR(20) NOT NULL DEFAULT 'other',
    description        VARCHAR(1000) NOT NULL,
    specifications     TEXT,
    manufacturer       VARCHAR(255),
    model              VARCHAR(255),
    quantity           INTEGER NOT NULL,
    unit               VARCHAR(30),
    unit_price         NUMERIC(14, 2),
    currency           VARCHAR(3),
    quantity_received  INTEGER NOT NULL DEFAULT 0,
    status             VARCHAR(25) NOT NULL DEFAULT 'pending',
    remarks            TEXT,
    created_at         TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at         TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT pk_procurement_items PRIMARY KEY (tenant_id, item_id)
);

CREATE TABLE IF NOT EXISTS procurement_audit_log (
    tenant_id    UUID NOT NULL,
    audit_id     UUID NOT NULL,
    pr_id        UUID,
    action       VARCHAR(50) NOT NULL,
    target_type  VARCHAR(20) NOT NULL,
    target_id    VARCHAR(100),
    actor_id     UUID,
    actor_email  VARCHAR(255),
    details      JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at   TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT pk_procurement_audit_log PRIMARY KEY (tenant_id, audit_id)
);

-- Citus: distribute and co-locate on tenant_id before adding foreign keys between the tables.
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_extension WHERE extname = 'citus') THEN
        PERFORM create_distributed_table('purchase_requisitions', 'tenant_id');
        PERFORM create_distributed_table('purchase_orders', 'tenant_id', colocate_with => 'purchase_requisitions');
        PERFORM create_distributed_table('procurement_items', 'tenant_id', colocate_with => 'purchase_requisitions');
        PERFORM create_distributed_table('procurement_audit_log', 'tenant_id', colocate_with => 'purchase_requisitions');
    END IF;
EXCEPTION WHEN others THEN
    RAISE NOTICE 'citus distribution skipped: %', SQLERRM;
END $$;

-- Named constraints, added separately (Citus refuses unnamed inline constraints on distributed tables).
ALTER TABLE purchase_requisitions ADD CONSTRAINT uq_pr_number UNIQUE (tenant_id, pr_number);
ALTER TABLE purchase_requisitions ADD CONSTRAINT uq_pr_id_date UNIQUE (tenant_id, pr_id, pr_date);
ALTER TABLE purchase_requisitions ADD CONSTRAINT ck_pr_status
    CHECK (status IN ('draft', 'submitted', 'under_review', 'approved', 'rejected', 'cancelled'));
ALTER TABLE purchase_requisitions ADD CONSTRAINT ck_pr_price CHECK (price IS NULL OR price >= 0);
ALTER TABLE purchase_requisitions ADD CONSTRAINT ck_pr_currency CHECK (currency IS NULL OR currency ~ '^[A-Z]{3}$');

ALTER TABLE purchase_orders ADD CONSTRAINT uq_po_number UNIQUE (tenant_id, po_number);
ALTER TABLE purchase_orders ADD CONSTRAINT uq_po_one_per_pr UNIQUE (tenant_id, pr_id);
ALTER TABLE purchase_orders ADD CONSTRAINT fk_po_requisition FOREIGN KEY (tenant_id, pr_id, pr_date)
    REFERENCES purchase_requisitions (tenant_id, pr_id, pr_date) ON DELETE RESTRICT;
ALTER TABLE purchase_orders ADD CONSTRAINT ck_po_date_not_before_pr CHECK (po_date >= pr_date);
ALTER TABLE purchase_orders ADD CONSTRAINT ck_po_status
    CHECK (status IN ('draft', 'under_review', 'approved', 'po_issued', 'partially_delivered', 'completed',
                      'cancelled'));
ALTER TABLE purchase_orders ADD CONSTRAINT ck_po_price CHECK (price IS NULL OR price >= 0);
ALTER TABLE purchase_orders ADD CONSTRAINT ck_po_currency CHECK (currency IS NULL OR currency ~ '^[A-Z]{3}$');

ALTER TABLE procurement_items ADD CONSTRAINT fk_item_requisition FOREIGN KEY (tenant_id, pr_id)
    REFERENCES purchase_requisitions (tenant_id, pr_id) ON DELETE RESTRICT;
ALTER TABLE procurement_items ADD CONSTRAINT uq_item_line UNIQUE (tenant_id, pr_id, line_no);
ALTER TABLE procurement_items ADD CONSTRAINT ck_item_quantity CHECK (quantity > 0);
ALTER TABLE procurement_items ADD CONSTRAINT ck_item_received CHECK (quantity_received >= 0 AND quantity_received <= quantity);
ALTER TABLE procurement_items ADD CONSTRAINT ck_item_price CHECK (unit_price IS NULL OR unit_price >= 0);
ALTER TABLE procurement_items ADD CONSTRAINT ck_item_status
    CHECK (status IN ('pending', 'ordered', 'partially_delivered', 'delivered', 'cancelled'));

CREATE INDEX IF NOT EXISTS ix_pr_status ON purchase_requisitions (tenant_id, status);
CREATE INDEX IF NOT EXISTS ix_pr_date ON purchase_requisitions (tenant_id, pr_date DESC);
CREATE INDEX IF NOT EXISTS ix_po_status ON purchase_orders (tenant_id, status);
CREATE INDEX IF NOT EXISTS ix_audit_pr ON procurement_audit_log (tenant_id, pr_id, created_at DESC);
CREATE INDEX IF NOT EXISTS ix_audit_time ON procurement_audit_log (tenant_id, created_at DESC);

-- ---- migrate existing records -------------------------------------------------------------------
-- The migration role owns these tables; lift FORCE RLS on the old table for the copy (all tenants),
-- then force it again. Everything runs in one transaction, so a failure leaves the old table as it was.
ALTER TABLE procurement_records NO FORCE ROW LEVEL SECURITY;

-- 1. Old PRs become requisitions with the same id (search index links keep working).
INSERT INTO purchase_requisitions (tenant_id, pr_id, pr_number, subject, pr_date, status, vendor_name, price,
                                   currency, remarks, raised_by_id, quote_files, created_by, created_at, updated_at)
SELECT tenant_id, pr_po_id, reference_number, LEFT(reference_number || ' · ' || vendor_name, 255),
       created_at::date,
       CASE WHEN status IN ('ordered', 'received') THEN 'approved' ELSE status END,
       vendor_name, total_amount, currency, notes, created_by, quote_files, created_by, created_at, updated_at
FROM procurement_records WHERE record_type = 'PR';

-- 2. Old POs had no requisition: give each one an approved "MIG-" requisition dated the same day.
INSERT INTO purchase_requisitions (tenant_id, pr_id, pr_number, subject, pr_date, status, vendor_name, price,
                                   currency, remarks, raised_by_id, created_by, created_at, updated_at)
SELECT tenant_id, md5('mystock-migrated-pr:' || pr_po_id::text)::uuid,
       LEFT('MIG-' || LEFT(pr_po_id::text, 8) || '-' || reference_number, 100),
       LEFT(reference_number || ' · ' || vendor_name, 255), created_at::date, 'approved', vendor_name,
       total_amount, currency,
       'Created automatically during the PR/PO upgrade: purchase order ' || reference_number
           || ' had no purchase requisition.',
       created_by, created_by, created_at, updated_at
FROM procurement_records WHERE record_type = 'PO';

INSERT INTO purchase_orders (tenant_id, po_id, pr_id, pr_date, po_number, po_date, status, vendor_name, price,
                             currency, remarks, raised_by_id, converted_at, converted_asset_ids, created_by,
                             created_at, updated_at)
SELECT tenant_id, pr_po_id, md5('mystock-migrated-pr:' || pr_po_id::text)::uuid, created_at::date,
       reference_number, created_at::date,
       CASE WHEN status = 'ordered' THEN 'po_issued' WHEN status = 'received' THEN 'completed'
            WHEN status = 'rejected' THEN 'cancelled' ELSE status END,
       vendor_name, total_amount, currency, notes, created_by, converted_at, converted_asset_ids, created_by,
       created_at, updated_at
FROM procurement_records WHERE record_type = 'PO';

-- 3. JSON line items become item rows on the requisition.
INSERT INTO procurement_items (tenant_id, item_id, pr_id, line_no, item_category, description, manufacturer, model,
                               quantity, unit_price, currency, quantity_received, status, created_at, updated_at)
SELECT r.tenant_id,
       md5('mystock-migrated-item:' || r.pr_po_id::text || ':' || li.ord::text)::uuid,
       CASE WHEN r.record_type = 'PR' THEN r.pr_po_id ELSE md5('mystock-migrated-pr:' || r.pr_po_id::text)::uuid END,
       li.ord::int,
       COALESCE(NULLIF(li.item->>'item_category', ''), 'other'),
       LEFT(COALESCE(NULLIF(li.item->>'description', ''),
                     NULLIF(TRIM(CONCAT_WS(' ', li.item->>'manufacturer', li.item->>'model')), ''),
                     COALESCE(NULLIF(li.item->>'item_category', ''), 'Item')), 1000),
       li.item->>'manufacturer', li.item->>'model',
       GREATEST(COALESCE((li.item->>'quantity')::int, 1), 1),
       (li.item->>'unit_price')::numeric(14, 2), r.currency,
       CASE WHEN r.record_type = 'PO' AND r.status = 'received'
            THEN GREATEST(COALESCE((li.item->>'quantity')::int, 1), 1) ELSE 0 END,
       CASE WHEN r.status IN ('rejected', 'cancelled') THEN 'cancelled'
            WHEN r.record_type = 'PO' AND r.status = 'received' THEN 'delivered'
            WHEN r.record_type = 'PO' AND r.status = 'ordered' THEN 'ordered'
            ELSE 'pending' END,
       r.created_at, r.updated_at
FROM procurement_records r
CROSS JOIN LATERAL jsonb_array_elements(r.line_items) WITH ORDINALITY AS li(item, ord);

-- 4. The old status history becomes audit entries.
INSERT INTO procurement_audit_log (tenant_id, audit_id, pr_id, action, target_type, target_id, actor_id, details,
                                   created_at)
SELECT r.tenant_id,
       md5('mystock-migrated-audit:' || r.pr_po_id::text || ':' || h.ord::text)::uuid,
       CASE WHEN r.record_type = 'PR' THEN r.pr_po_id ELSE md5('mystock-migrated-pr:' || r.pr_po_id::text)::uuid END,
       CASE WHEN r.record_type = 'PR' THEN 'pr.status_changed' ELSE 'po.status_changed' END,
       LOWER(r.record_type), r.reference_number,
       CASE WHEN (h.entry->>'by') ~* '^[0-9a-f-]{36}$' THEN (h.entry->>'by')::uuid END,
       jsonb_build_object('changes', jsonb_build_object('status',
                          jsonb_build_object('from', h.entry->'from', 'to', h.entry->'to')),
                          'note', h.entry->'note', 'migrated', true),
       COALESCE((h.entry->>'at')::timestamptz, r.updated_at)
FROM procurement_records r
CROSS JOIN LATERAL jsonb_array_elements(r.status_history) WITH ORDINALITY AS h(entry, ord);

INSERT INTO procurement_audit_log (tenant_id, audit_id, pr_id, action, target_type, target_id, actor_id, details,
                                   created_at)
SELECT r.tenant_id, md5('mystock-migrated-upgrade:' || r.pr_po_id::text)::uuid,
       CASE WHEN r.record_type = 'PR' THEN r.pr_po_id ELSE md5('mystock-migrated-pr:' || r.pr_po_id::text)::uuid END,
       'record.migrated', LOWER(r.record_type), r.reference_number, NULL,
       jsonb_build_object('old_status', r.status, 'record_type', r.record_type), NOW()
FROM procurement_records r;

ALTER TABLE procurement_records FORCE ROW LEVEL SECURITY;
ALTER TABLE procurement_records RENAME TO procurement_records_legacy;

-- ---- tenant isolation on the new tables ---------------------------------------------------------
ALTER TABLE purchase_requisitions ENABLE ROW LEVEL SECURITY;
ALTER TABLE purchase_requisitions FORCE ROW LEVEL SECURITY;
CREATE POLICY tenant_isolation ON purchase_requisitions
    USING (tenant_id = NULLIF(current_setting('app.current_tenant', true), '')::uuid)
    WITH CHECK (tenant_id = NULLIF(current_setting('app.current_tenant', true), '')::uuid);

ALTER TABLE purchase_orders ENABLE ROW LEVEL SECURITY;
ALTER TABLE purchase_orders FORCE ROW LEVEL SECURITY;
CREATE POLICY tenant_isolation ON purchase_orders
    USING (tenant_id = NULLIF(current_setting('app.current_tenant', true), '')::uuid)
    WITH CHECK (tenant_id = NULLIF(current_setting('app.current_tenant', true), '')::uuid);

ALTER TABLE procurement_items ENABLE ROW LEVEL SECURITY;
ALTER TABLE procurement_items FORCE ROW LEVEL SECURITY;
CREATE POLICY tenant_isolation ON procurement_items
    USING (tenant_id = NULLIF(current_setting('app.current_tenant', true), '')::uuid)
    WITH CHECK (tenant_id = NULLIF(current_setting('app.current_tenant', true), '')::uuid);

ALTER TABLE procurement_audit_log ENABLE ROW LEVEL SECURITY;
ALTER TABLE procurement_audit_log FORCE ROW LEVEL SECURITY;
CREATE POLICY tenant_isolation ON procurement_audit_log
    USING (tenant_id = NULLIF(current_setting('app.current_tenant', true), '')::uuid)
    WITH CHECK (tenant_id = NULLIF(current_setting('app.current_tenant', true), '')::uuid);
