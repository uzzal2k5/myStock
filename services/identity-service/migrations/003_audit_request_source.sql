-- Where each audited change came from, for investigation from the audit log's Details view:
-- the browser's IP address and user agent (as seen by the web frontend) and the request's correlation ID.
ALTER TABLE admin_audit_log ADD COLUMN IF NOT EXISTS source_ip VARCHAR(64);
ALTER TABLE admin_audit_log ADD COLUMN IF NOT EXISTS user_agent VARCHAR(512);
ALTER TABLE admin_audit_log ADD COLUMN IF NOT EXISTS correlation_id VARCHAR(64);
