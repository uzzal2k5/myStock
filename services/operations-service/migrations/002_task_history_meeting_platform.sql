-- Task status history and comments (one row per create / update / comment, never updated or deleted),
-- and the meeting platform (Teams, Google Meet, Zoom, Slack...) with its join link.

CREATE TABLE IF NOT EXISTS task_history (
    tenant_id       UUID NOT NULL,
    history_id      UUID NOT NULL,
    task_id         UUID NOT NULL,
    action          VARCHAR(30) NOT NULL,
    from_status     VARCHAR(20),
    to_status       VARCHAR(20),
    comment         TEXT,
    changes         JSONB NOT NULL DEFAULT '{}'::jsonb,
    actor_id        UUID,
    actor_email     VARCHAR(255),
    source_ip       VARCHAR(64),
    user_agent      VARCHAR(512),
    correlation_id  VARCHAR(64),
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT pk_task_history PRIMARY KEY (tenant_id, history_id)
);
CREATE INDEX IF NOT EXISTS ix_task_history_task ON task_history (tenant_id, task_id, created_at);
CREATE INDEX IF NOT EXISTS ix_task_history_time ON task_history (tenant_id, created_at DESC);

ALTER TABLE meetings ADD COLUMN IF NOT EXISTS platform VARCHAR(30);
ALTER TABLE meetings ADD COLUMN IF NOT EXISTS join_url VARCHAR(2048);
DO $$
BEGIN
    ALTER TABLE meetings ADD CONSTRAINT ck_meetings_platform
        CHECK (platform IS NULL OR platform IN ('in_person', 'teams', 'google_meet', 'zoom', 'slack', 'other'));
EXCEPTION WHEN duplicate_object THEN NULL;
END $$;

DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_extension WHERE extname = 'citus') THEN
        PERFORM create_distributed_table('task_history', 'tenant_id', colocate_with => 'tasks');
    END IF;
EXCEPTION WHEN others THEN
    RAISE NOTICE 'citus distribution skipped: %', SQLERRM;
END $$;

ALTER TABLE task_history ENABLE ROW LEVEL SECURITY;
ALTER TABLE task_history FORCE ROW LEVEL SECURITY;
DO $$
BEGIN
    CREATE POLICY tenant_isolation ON task_history
        USING (tenant_id = NULLIF(current_setting('app.current_tenant', true), '')::uuid)
        WITH CHECK (tenant_id = NULLIF(current_setting('app.current_tenant', true), '')::uuid);
EXCEPTION WHEN duplicate_object THEN NULL;
END $$;
