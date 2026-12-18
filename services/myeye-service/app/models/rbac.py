"""myEye roles and the permissions each one grants.

myEye is a platform console: its operators are not myStock tenant users, and it keeps working while
the identity service is down. Three roles, each a superset of the one before:

* viewer   - dashboards, component status, incidents, alerts, SLA reports
* operator - + logs, incident handling, silences, health checks, maintenance windows, service actions
* admin    - + thresholds, notification channels, operator accounts and the audit log
"""

from __future__ import annotations

from enum import StrEnum


class Role(StrEnum):
    VIEWER = "viewer"
    OPERATOR = "operator"
    ADMIN = "admin"


class Perm(StrEnum):
    STATUS_READ = "status:read"
    INCIDENT_READ = "incident:read"
    INCIDENT_MANAGE = "incident:manage"
    SLA_READ = "sla:read"
    ALERT_READ = "alert:read"
    ALERT_SILENCE = "alert:silence"
    LOG_READ = "log:read"
    HEALTHCHECK_RUN = "healthcheck:run"
    ACTION_EXECUTE = "action:execute"
    MAINTENANCE_MANAGE = "maintenance:manage"
    THRESHOLD_MANAGE = "threshold:manage"
    CHANNEL_MANAGE = "channel:manage"
    OPERATOR_MANAGE = "operator:manage"
    AUDIT_READ = "audit:read"


_VIEWER = {Perm.STATUS_READ, Perm.INCIDENT_READ, Perm.SLA_READ, Perm.ALERT_READ}
_OPERATOR = _VIEWER | {Perm.INCIDENT_MANAGE, Perm.ALERT_SILENCE, Perm.LOG_READ, Perm.HEALTHCHECK_RUN,
                       Perm.ACTION_EXECUTE, Perm.MAINTENANCE_MANAGE}
_ADMIN = _OPERATOR | {Perm.THRESHOLD_MANAGE, Perm.CHANNEL_MANAGE, Perm.OPERATOR_MANAGE, Perm.AUDIT_READ}

ROLE_PERMISSIONS: dict[Role, frozenset[Perm]] = {
    Role.VIEWER: frozenset(_VIEWER),
    Role.OPERATOR: frozenset(_OPERATOR),
    Role.ADMIN: frozenset(_ADMIN),
}


def permissions_for(role: str) -> frozenset[Perm]:
    try:
        return ROLE_PERMISSIONS[Role(role)]
    except ValueError:
        return frozenset()
