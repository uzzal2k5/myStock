-- Where each audited PR/PO change came from (browser IP, user agent, correlation ID), shown in the
-- audit log's Details view.
ALTER TABLE procurement_audit_log ADD COLUMN IF NOT EXISTS source_ip VARCHAR(64);
ALTER TABLE procurement_audit_log ADD COLUMN IF NOT EXISTS user_agent VARCHAR(512);
ALTER TABLE procurement_audit_log ADD COLUMN IF NOT EXISTS correlation_id VARCHAR(64);
