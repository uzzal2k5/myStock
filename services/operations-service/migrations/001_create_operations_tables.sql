-- Operations Service schema (operations_db): IT task tracker and meeting tracker.

CREATE TABLE IF NOT EXISTS tasks (
    tenant_id          UUID NOT NULL,
    task_id            UUID NOT NULL,
    title              VARCHAR(255) NOT NULL,
    description        TEXT,
    assigned_to        UUID,
    priority           VARCHAR(20) NOT NULL DEFAULT 'medium'
                       CHECK (priority IN ('low', 'medium', 'high', 'critical')),
    status             VARCHAR(20) NOT NULL DEFAULT 'open'
                       CHECK (status IN ('open', 'in_progress', 'blocked', 'done', 'cancelled')),
    due_date           TIMESTAMPTZ,
    source_meeting_id  UUID,
    created_by         UUID NOT NULL,
    completed_at       TIMESTAMPTZ,
    created_at         TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at         TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (tenant_id, task_id)
);
CREATE INDEX IF NOT EXISTS ix_tasks_status ON tasks (tenant_id, status, due_date);
CREATE INDEX IF NOT EXISTS ix_tasks_assignee ON tasks (tenant_id, assigned_to);

CREATE TABLE IF NOT EXISTS meetings (
    tenant_id         UUID NOT NULL,
    meeting_id        UUID NOT NULL,
    title             VARCHAR(255) NOT NULL,
    scheduled_at      TIMESTAMPTZ NOT NULL,
    duration_minutes  INTEGER NOT NULL DEFAULT 30 CHECK (duration_minutes > 0),
    location          VARCHAR(500),
    attendees         JSONB NOT NULL DEFAULT '[]'::jsonb,
    agenda            TEXT,
    notes             TEXT,
    action_items      JSONB NOT NULL DEFAULT '[]'::jsonb,
    created_by        UUID NOT NULL,
    created_at        TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at        TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (tenant_id, meeting_id)
);
CREATE INDEX IF NOT EXISTS ix_meetings_time ON meetings (tenant_id, scheduled_at);

-- Citus distribution (skipped gracefully on plain PostgreSQL or single-node setups without workers)
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_extension WHERE extname = 'citus') THEN
        PERFORM create_distributed_table('tasks', 'tenant_id');
        PERFORM create_distributed_table('meetings', 'tenant_id', colocate_with => 'tasks');
    END IF;
EXCEPTION WHEN others THEN
    RAISE NOTICE 'citus distribution skipped: %', SQLERRM;
END $$;

DO $$
DECLARE t TEXT;
BEGIN
    FOREACH t IN ARRAY ARRAY['tasks', 'meetings'] LOOP
        EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
        EXECUTE format('ALTER TABLE %I FORCE ROW LEVEL SECURITY', t);
        EXECUTE format($p$CREATE POLICY tenant_isolation ON %I
            USING (tenant_id = NULLIF(current_setting('app.current_tenant', true), '')::uuid)
            WITH CHECK (tenant_id = NULLIF(current_setting('app.current_tenant', true), '')::uuid)$p$, t);
    END LOOP;
END $$;
