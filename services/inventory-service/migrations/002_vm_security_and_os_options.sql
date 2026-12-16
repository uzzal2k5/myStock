-- VM security posture (EDR, antivirus, SIEM), mount points, and the per-tenant OS picker list.

-- Citus needs every constraint named, so columns and CHECKs are added separately.
ALTER TABLE virtual_machines ADD COLUMN IF NOT EXISTS edr_product VARCHAR(255);
ALTER TABLE virtual_machines ADD COLUMN IF NOT EXISTS edr_status VARCHAR(20);
ALTER TABLE virtual_machines ADD COLUMN IF NOT EXISTS av_product VARCHAR(255);
ALTER TABLE virtual_machines ADD COLUMN IF NOT EXISTS av_status VARCHAR(20);
ALTER TABLE virtual_machines ADD COLUMN IF NOT EXISTS siem_integrated BOOLEAN NOT NULL DEFAULT FALSE;
ALTER TABLE virtual_machines ADD COLUMN IF NOT EXISTS siem_platform VARCHAR(255);
ALTER TABLE virtual_machines ADD COLUMN IF NOT EXISTS mount_points JSONB NOT NULL DEFAULT '[]'::jsonb;

ALTER TABLE virtual_machines ADD CONSTRAINT ck_vm_edr_status
    CHECK (edr_status IS NULL OR edr_status IN ('active', 'inactive', 'not_installed'));
ALTER TABLE virtual_machines ADD CONSTRAINT ck_vm_av_status
    CHECK (av_status IS NULL OR av_status IN ('active', 'inactive', 'not_installed'));
ALTER TABLE virtual_machines ADD CONSTRAINT ck_vm_mount_points_array
    CHECK (jsonb_typeof(mount_points) = 'array');

CREATE TABLE IF NOT EXISTS vm_os_options (
    tenant_id   UUID NOT NULL,
    option_id   UUID NOT NULL,
    name        VARCHAR(255) NOT NULL,
    sort_order  INTEGER NOT NULL DEFAULT 0,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (tenant_id, option_id),
    UNIQUE (tenant_id, name)
);

DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_extension WHERE extname = 'citus') THEN
        PERFORM create_distributed_table('vm_os_options', 'tenant_id', colocate_with => 'virtual_machines');
    END IF;
EXCEPTION WHEN others THEN
    RAISE NOTICE 'citus distribution skipped: %', SQLERRM;
END $$;

ALTER TABLE vm_os_options ENABLE ROW LEVEL SECURITY;
ALTER TABLE vm_os_options FORCE ROW LEVEL SECURITY;
CREATE POLICY tenant_isolation ON vm_os_options
    USING (tenant_id = NULLIF(current_setting('app.current_tenant', true), '')::uuid)
    WITH CHECK (tenant_id = NULLIF(current_setting('app.current_tenant', true), '')::uuid);
