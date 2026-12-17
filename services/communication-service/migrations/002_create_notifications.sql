-- In-app notifications for the notification bell: one row per recipient user.
-- Read state and visibility (dismissed) belong to that user; nothing here is shared between users.

CREATE TABLE IF NOT EXISTS notifications (
    tenant_id        UUID NOT NULL,
    notification_id  UUID NOT NULL,
    user_id          UUID NOT NULL,
    category         VARCHAR(30) NOT NULL DEFAULT 'general',
    severity         VARCHAR(10) NOT NULL DEFAULT 'info',
    title            VARCHAR(250) NOT NULL,
    body             TEXT,
    link             VARCHAR(500),
    is_read          BOOLEAN NOT NULL DEFAULT FALSE,
    read_at          TIMESTAMPTZ,
    dismissed_at     TIMESTAMPTZ,
    created_at       TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (tenant_id, notification_id)
);
ALTER TABLE notifications ADD CONSTRAINT notifications_severity_check CHECK (severity IN ('info', 'warning', 'critical'));
CREATE INDEX IF NOT EXISTS ix_notifications_user_time ON notifications (tenant_id, user_id, created_at DESC);
CREATE INDEX IF NOT EXISTS ix_notifications_user_unread ON notifications (tenant_id, user_id)
    WHERE NOT is_read AND dismissed_at IS NULL;

DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_extension WHERE extname = 'citus') THEN
        PERFORM create_distributed_table('notifications', 'tenant_id', colocate_with => 'email_communications');
    END IF;
EXCEPTION WHEN others THEN
    RAISE NOTICE 'citus distribution skipped: %', SQLERRM;
END $$;

ALTER TABLE notifications ENABLE ROW LEVEL SECURITY;
ALTER TABLE notifications FORCE ROW LEVEL SECURITY;
CREATE POLICY tenant_isolation ON notifications
    USING (tenant_id = NULLIF(current_setting('app.current_tenant', true), '')::uuid)
    WITH CHECK (tenant_id = NULLIF(current_setting('app.current_tenant', true), '')::uuid);
