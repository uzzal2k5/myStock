"""SQLAlchemy Core tables (schema is owned by migrations/*.sql)."""

from __future__ import annotations

from sqlalchemy import (
    BigInteger,
    Boolean,
    Column,
    DateTime,
    Float,
    Integer,
    MetaData,
    String,
    Table,
    Text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID

metadata = MetaData()
TS = DateTime(timezone=True)

operators = Table(
    "operators", metadata,
    Column("id", UUID(as_uuid=True), primary_key=True),
    Column("username", String(64), nullable=False, unique=True),
    Column("display_name", String(128), nullable=False),
    Column("email", String(254)),
    Column("password_hash", String(100), nullable=False),
    Column("role", String(16), nullable=False),
    Column("active", Boolean, nullable=False),
    Column("token_version", Integer, nullable=False),
    Column("failed_attempts", Integer, nullable=False),
    Column("locked_until", TS),
    Column("last_login_at", TS),
    Column("created_at", TS, nullable=False),
    Column("updated_at", TS, nullable=False),
)

component_state = Table(
    "component_state", metadata,
    Column("component", String(64), primary_key=True),
    Column("status", String(16), nullable=False),
    Column("since", TS, nullable=False),
    Column("last_checked_at", TS, nullable=False),
    Column("last_latency_ms", Float),
    Column("last_detail", Text),
    Column("consecutive_failures", Integer, nullable=False),
    Column("consecutive_successes", Integer, nullable=False),
)

component_checks = Table(
    "component_checks", metadata,
    Column("id", BigInteger, primary_key=True, autoincrement=True),
    Column("component", String(64), nullable=False),
    Column("checked_at", TS, nullable=False),
    Column("status", String(16), nullable=False),
    Column("latency_ms", Float),
    Column("detail", Text),
    Column("source", String(16), nullable=False),
)

incidents = Table(
    "incidents", metadata,
    Column("id", UUID(as_uuid=True), primary_key=True),
    Column("title", String(300), nullable=False),
    Column("severity", String(16), nullable=False),
    Column("status", String(16), nullable=False),
    Column("source", String(16), nullable=False),
    Column("component", String(64)),
    Column("fingerprint", String(200)),
    Column("summary", Text),
    Column("labels", JSONB, nullable=False),
    Column("opened_at", TS, nullable=False),
    Column("acknowledged_at", TS),
    Column("acknowledged_by", String(64)),
    Column("resolved_at", TS),
    Column("resolved_by", String(64)),
)

incident_events = Table(
    "incident_events", metadata,
    Column("id", BigInteger, primary_key=True, autoincrement=True),
    Column("incident_id", UUID(as_uuid=True), nullable=False),
    Column("at", TS, nullable=False),
    Column("actor", String(64), nullable=False),
    Column("kind", String(32), nullable=False),
    Column("note", Text),
)

downtimes = Table(
    "downtimes", metadata,
    Column("id", UUID(as_uuid=True), primary_key=True),
    Column("component", String(64), nullable=False),
    Column("started_at", TS, nullable=False),
    Column("ended_at", TS),
    Column("reason", Text),
    Column("incident_id", UUID(as_uuid=True)),
)

maintenance_windows = Table(
    "maintenance_windows", metadata,
    Column("id", UUID(as_uuid=True), primary_key=True),
    Column("component", String(64)),
    Column("starts_at", TS, nullable=False),
    Column("ends_at", TS, nullable=False),
    Column("reason", Text, nullable=False),
    Column("created_by", String(64), nullable=False),
    Column("created_at", TS, nullable=False),
)

thresholds = Table(
    "thresholds", metadata,
    Column("key", String(64), primary_key=True),
    Column("value", Float, nullable=False),
    Column("updated_at", TS, nullable=False),
    Column("updated_by", String(64), nullable=False),
)

notification_channels = Table(
    "notification_channels", metadata,
    Column("id", UUID(as_uuid=True), primary_key=True),
    Column("name", String(100), nullable=False, unique=True),
    Column("kind", String(16), nullable=False),
    Column("target_enc", Text, nullable=False),
    Column("min_severity", String(16), nullable=False),
    Column("enabled", Boolean, nullable=False),
    Column("created_at", TS, nullable=False),
    Column("updated_at", TS, nullable=False),
)

service_actions = Table(
    "service_actions", metadata,
    Column("id", UUID(as_uuid=True), primary_key=True),
    Column("component", String(64), nullable=False),
    Column("action", String(32), nullable=False),
    Column("params", JSONB, nullable=False),
    Column("reason", Text, nullable=False),
    Column("requested_by", String(64), nullable=False),
    Column("requested_at", TS, nullable=False),
    Column("status", String(16), nullable=False),
    Column("result", Text),
)

audit_log = Table(
    "audit_log", metadata,
    Column("id", BigInteger, primary_key=True, autoincrement=True),
    Column("at", TS, nullable=False),
    Column("actor", String(64), nullable=False),
    Column("actor_role", String(16)),
    Column("action", String(64), nullable=False),
    Column("target", String(200)),
    Column("outcome", String(16), nullable=False),
    Column("detail", JSONB, nullable=False),
    Column("client_ip", String(64)),
    Column("user_agent", String(512)),
    Column("correlation_id", String(64)),
)
