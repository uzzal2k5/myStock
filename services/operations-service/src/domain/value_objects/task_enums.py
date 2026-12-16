from enum import StrEnum


class TaskPriority(StrEnum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


class TaskStatus(StrEnum):
    OPEN = "open"
    IN_PROGRESS = "in_progress"
    BLOCKED = "blocked"
    DONE = "done"
    CANCELLED = "cancelled"


PENDING_STATUSES = {TaskStatus.OPEN, TaskStatus.IN_PROGRESS, TaskStatus.BLOCKED}

# Dashboard metric keys (Redis tenant:{tid}:counts:{metric}); order matches the ICD response.
DASHBOARD_METRICS = (
    "vms", "hardware", "laptops", "licenses", "subscriptions", "domains", "ssl_certificates", "credentials",
    "open_prs", "open_pos", "pending_tasks", "upcoming_meetings", "expiring_within_30_days",
)
# Metric -> Redis counter name where they differ.
COUNTER_KEYS = {"expiring_within_30_days": "expiring_30d"}
