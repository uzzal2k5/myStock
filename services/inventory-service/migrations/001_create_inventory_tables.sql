-- Core Inventory Service schema (inventory_db). All tables distributed by tenant_id with RLS forced.

CREATE TABLE IF NOT EXISTS virtual_machines (
    tenant_id    UUID NOT NULL,
    vm_id        UUID NOT NULL,
    hostname     VARCHAR(255) NOT NULL,
    ip_address   VARCHAR(45),
    os_name      VARCHAR(255),
    vcpu         INTEGER CHECK (vcpu IS NULL OR vcpu > 0),
    ram_gb       INTEGER CHECK (ram_gb IS NULL OR ram_gb >= 0),
    storage_gb   INTEGER CHECK (storage_gb IS NULL OR storage_gb >= 0),
    host_node    VARCHAR(255),
    status       VARCHAR(50) NOT NULL DEFAULT 'running',
    metadata     JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at   TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at   TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (tenant_id, vm_id)
);
CREATE INDEX IF NOT EXISTS ix_vm_hostname ON virtual_machines (tenant_id, hostname);

CREATE TABLE IF NOT EXISTS hardware_assets (
    tenant_id         UUID NOT NULL,
    hardware_id       UUID NOT NULL,
    asset_tag         VARCHAR(100) NOT NULL,
    category          VARCHAR(50) NOT NULL,
    manufacturer      VARCHAR(255),
    model             VARCHAR(255),
    serial_number     VARCHAR(255),
    specs             JSONB NOT NULL DEFAULT '{}'::jsonb,
    location          VARCHAR(255),
    assigned_user_id  UUID,
    purchase_date     DATE,
    warranty_expiry   DATE,
    po_id             UUID,
    status            VARCHAR(50) NOT NULL DEFAULT 'in_stock',
    created_at        TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at        TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (tenant_id, hardware_id),
    UNIQUE (tenant_id, asset_tag)
);
CREATE INDEX IF NOT EXISTS ix_hw_serial ON hardware_assets (tenant_id, serial_number);
CREATE INDEX IF NOT EXISTS ix_hw_warranty ON hardware_assets (tenant_id, warranty_expiry);

CREATE TABLE IF NOT EXISTS hardware_assignments (
    tenant_id      UUID NOT NULL,
    assignment_id  UUID NOT NULL,
    hardware_id    UUID NOT NULL,
    user_id        UUID,
    action         VARCHAR(20) NOT NULL CHECK (action IN ('assign', 'unassign')),
    performed_by   UUID NOT NULL,
    notes          TEXT,
    created_at     TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (tenant_id, assignment_id)
);
CREATE INDEX IF NOT EXISTS ix_hw_assign_hw ON hardware_assignments (tenant_id, hardware_id, created_at DESC);

CREATE TABLE IF NOT EXISTS licenses_subscriptions (
    tenant_id              UUID NOT NULL,
    item_id                UUID NOT NULL,
    item_type              VARCHAR(20) NOT NULL CHECK (item_type IN ('license', 'subscription')),
    product_name           VARCHAR(255) NOT NULL,
    vendor                 VARCHAR(255),
    license_key_encrypted  TEXT,
    total_seats            INTEGER NOT NULL DEFAULT 0 CHECK (total_seats >= 0),
    used_seats             INTEGER NOT NULL DEFAULT 0 CHECK (used_seats >= 0),
    billing_cycle          VARCHAR(20),
    cost                   NUMERIC(14, 2),
    currency               VARCHAR(3) NOT NULL DEFAULT 'USD',
    cost_center            VARCHAR(100),
    owner_user_id          UUID,
    expiry_date            DATE,
    auto_renew             BOOLEAN NOT NULL DEFAULT FALSE,
    created_at             TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at             TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (tenant_id, item_id),
    CHECK (used_seats <= total_seats OR total_seats = 0)
);
CREATE INDEX IF NOT EXISTS ix_lic_expiry ON licenses_subscriptions (tenant_id, expiry_date);

CREATE TABLE IF NOT EXISTS domains_certificates (
    tenant_id            UUID NOT NULL,
    record_id            UUID NOT NULL,
    record_type          VARCHAR(20) NOT NULL CHECK (record_type IN ('domain', 'ssl_tls')),
    domain_name          VARCHAR(255) NOT NULL,
    registrar_or_ca      VARCHAR(255),
    issued_date          DATE,
    expiry_date          DATE,
    auto_renew           BOOLEAN NOT NULL DEFAULT FALSE,
    dns_or_cert_details  JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at           TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at           TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (tenant_id, record_id)
);
CREATE INDEX IF NOT EXISTS ix_dc_expiry ON domains_certificates (tenant_id, expiry_date);

-- Citus distribution (skipped gracefully on plain PostgreSQL or single-node setups without workers)
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_extension WHERE extname = 'citus') THEN
        PERFORM create_distributed_table('virtual_machines', 'tenant_id');
        PERFORM create_distributed_table('hardware_assets', 'tenant_id', colocate_with => 'virtual_machines');
        PERFORM create_distributed_table('hardware_assignments', 'tenant_id', colocate_with => 'virtual_machines');
        PERFORM create_distributed_table('licenses_subscriptions', 'tenant_id', colocate_with => 'virtual_machines');
        PERFORM create_distributed_table('domains_certificates', 'tenant_id', colocate_with => 'virtual_machines');
    END IF;
EXCEPTION WHEN others THEN
    RAISE NOTICE 'citus distribution skipped: %', SQLERRM;
END $$;

DO $$
DECLARE t TEXT;
BEGIN
    FOREACH t IN ARRAY ARRAY['virtual_machines', 'hardware_assets', 'hardware_assignments',
                             'licenses_subscriptions', 'domains_certificates'] LOOP
        EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
        EXECUTE format('ALTER TABLE %I FORCE ROW LEVEL SECURITY', t);
        EXECUTE format($p$CREATE POLICY tenant_isolation ON %I
            USING (tenant_id = NULLIF(current_setting('app.current_tenant', true), '')::uuid)
            WITH CHECK (tenant_id = NULLIF(current_setting('app.current_tenant', true), '')::uuid)$p$, t);
    END LOOP;
END $$;
