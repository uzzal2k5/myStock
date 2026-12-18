-- myEye schema: operators (RBAC), component health history, downtime, incidents, maintenance,
-- thresholds, notification channels, service actions and an append-only audit log.
-- myEye is platform-scoped (not per tenant), so these tables carry no tenant_id.

CREATE TABLE operators (
    id              uuid PRIMARY KEY,
    username        varchar(64)  NOT NULL UNIQUE,
    display_name    varchar(128) NOT NULL,
    email           varchar(254),
    password_hash   varchar(100) NOT NULL,
    role            varchar(16)  NOT NULL,
    active          boolean      NOT NULL DEFAULT true,
    token_version   integer      NOT NULL DEFAULT 1,
    failed_attempts integer      NOT NULL DEFAULT 0,
    locked_until    timestamptz,
    last_login_at   timestamptz,
    created_at      timestamptz  NOT NULL DEFAULT now(),
    updated_at      timestamptz  NOT NULL DEFAULT now(),
    CONSTRAINT operators_role_ck CHECK (role IN ('viewer', 'operator', 'admin'))
);

CREATE TABLE component_state (
    component            varchar(64) PRIMARY KEY,
    status               varchar(16) NOT NULL,
    since                timestamptz NOT NULL,
    last_checked_at      timestamptz NOT NULL,
    last_latency_ms      double precision,
    last_detail          text,
    consecutive_failures integer NOT NULL DEFAULT 0,
    consecutive_successes integer NOT NULL DEFAULT 0,
    CONSTRAINT component_state_status_ck CHECK (status IN ('up', 'degraded', 'down', 'unknown'))
);

CREATE TABLE component_checks (
    id          bigserial PRIMARY KEY,
    component   varchar(64) NOT NULL,
    checked_at  timestamptz NOT NULL,
    status      varchar(16) NOT NULL,
    latency_ms  double precision,
    detail      text,
    source      varchar(16) NOT NULL DEFAULT 'monitor',
    CONSTRAINT component_checks_status_ck CHECK (status IN ('up', 'degraded', 'down'))
);
CREATE INDEX component_checks_component_at_ix ON component_checks (component, checked_at DESC);
CREATE INDEX component_checks_at_ix ON component_checks (checked_at);

CREATE TABLE incidents (
    id               uuid PRIMARY KEY,
    title            varchar(300) NOT NULL,
    severity         varchar(16)  NOT NULL,
    status           varchar(16)  NOT NULL,
    source           varchar(16)  NOT NULL,
    component        varchar(64),
    fingerprint      varchar(200),
    summary          text,
    labels           jsonb NOT NULL DEFAULT '{}'::jsonb,
    opened_at        timestamptz NOT NULL,
    acknowledged_at  timestamptz,
    acknowledged_by  varchar(64),
    resolved_at      timestamptz,
    resolved_by      varchar(64),
    CONSTRAINT incidents_severity_ck CHECK (severity IN ('critical', 'warning', 'info')),
    CONSTRAINT incidents_status_ck CHECK (status IN ('open', 'acknowledged', 'resolved')),
    CONSTRAINT incidents_source_ck CHECK (source IN ('probe', 'alert', 'manual'))
);
CREATE INDEX incidents_status_ix ON incidents (status, opened_at DESC);
CREATE INDEX incidents_component_ix ON incidents (component, opened_at DESC);
-- At most one unresolved incident per fingerprint (alert or probe identity).
CREATE UNIQUE INDEX incidents_open_fingerprint_ux ON incidents (fingerprint) WHERE status <> 'resolved';

CREATE TABLE incident_events (
    id          bigserial PRIMARY KEY,
    incident_id uuid NOT NULL REFERENCES incidents (id) ON DELETE CASCADE,
    at          timestamptz NOT NULL DEFAULT now(),
    actor       varchar(64) NOT NULL,
    kind        varchar(32) NOT NULL,
    note        text
);
CREATE INDEX incident_events_incident_ix ON incident_events (incident_id, at);

CREATE TABLE downtimes (
    id          uuid PRIMARY KEY,
    component   varchar(64) NOT NULL,
    started_at  timestamptz NOT NULL,
    ended_at    timestamptz,
    reason      text,
    incident_id uuid REFERENCES incidents (id) ON DELETE SET NULL
);
CREATE INDEX downtimes_component_ix ON downtimes (component, started_at DESC);
CREATE UNIQUE INDEX downtimes_open_ux ON downtimes (component) WHERE ended_at IS NULL;

CREATE TABLE maintenance_windows (
    id          uuid PRIMARY KEY,
    component   varchar(64),           -- NULL = every component
    starts_at   timestamptz NOT NULL,
    ends_at     timestamptz NOT NULL,
    reason      text NOT NULL,
    created_by  varchar(64) NOT NULL,
    created_at  timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT maintenance_windows_range_ck CHECK (ends_at > starts_at)
);
CREATE INDEX maintenance_windows_range_ix ON maintenance_windows (starts_at, ends_at);

CREATE TABLE thresholds (
    key         varchar(64) PRIMARY KEY,
    value       double precision NOT NULL,
    updated_at  timestamptz NOT NULL DEFAULT now(),
    updated_by  varchar(64) NOT NULL DEFAULT 'system'
);

CREATE TABLE notification_channels (
    id            uuid PRIMARY KEY,
    name          varchar(100) NOT NULL UNIQUE,
    kind          varchar(16)  NOT NULL,
    target_enc    text NOT NULL,
    min_severity  varchar(16) NOT NULL DEFAULT 'warning',
    enabled       boolean NOT NULL DEFAULT true,
    created_at    timestamptz NOT NULL DEFAULT now(),
    updated_at    timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT notification_channels_kind_ck CHECK (kind IN ('email', 'webhook', 'slack', 'teams')),
    CONSTRAINT notification_channels_sev_ck CHECK (min_severity IN ('critical', 'warning', 'info'))
);

CREATE TABLE service_actions (
    id            uuid PRIMARY KEY,
    component     varchar(64) NOT NULL,
    action        varchar(32) NOT NULL,
    params        jsonb NOT NULL DEFAULT '{}'::jsonb,
    reason        text NOT NULL,
    requested_by  varchar(64) NOT NULL,
    requested_at  timestamptz NOT NULL DEFAULT now(),
    status        varchar(16) NOT NULL,
    result        text,
    CONSTRAINT service_actions_status_ck CHECK (status IN ('succeeded', 'failed', 'rejected'))
);
CREATE INDEX service_actions_component_ix ON service_actions (component, requested_at DESC);

CREATE TABLE audit_log (
    id          bigserial PRIMARY KEY,
    at          timestamptz NOT NULL DEFAULT now(),
    actor       varchar(64) NOT NULL,
    actor_role  varchar(16),
    action      varchar(64) NOT NULL,
    target      varchar(200),
    outcome     varchar(16) NOT NULL DEFAULT 'success',
    detail      jsonb NOT NULL DEFAULT '{}'::jsonb,
    client_ip   varchar(64),
    user_agent  varchar(512),
    correlation_id varchar(64)
);
CREATE INDEX audit_log_at_ix ON audit_log (at DESC);
CREATE INDEX audit_log_actor_ix ON audit_log (actor, at DESC);

-- The audit log is append-only: rows can be added, never changed or removed.
CREATE FUNCTION audit_log_append_only() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'audit_log is append-only';
END;
$$;
CREATE TRIGGER audit_log_no_update BEFORE UPDATE OR DELETE ON audit_log
    FOR EACH ROW EXECUTE FUNCTION audit_log_append_only();
CREATE TRIGGER audit_log_no_truncate BEFORE TRUNCATE ON audit_log
    FOR EACH STATEMENT EXECUTE FUNCTION audit_log_append_only();
