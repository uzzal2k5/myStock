from enum import StrEnum


class Direction(StrEnum):
    INBOUND = "inbound"
    OUTBOUND = "outbound"


class EmailStatus(StrEnum):
    QUEUED = "queued"
    SENT = "sent"
    FAILED = "failed"
    RECEIVED = "received"


class LinkedModule(StrEnum):
    PROCUREMENT = "procurement"
    LICENSE = "license"
    TASK = "tasks"
    HARDWARE = "hardware"
    VM = "vm"
    DOMAIN = "domain"
    MEETING = "meetings"
    ALERTS = "alerts"


class EmailCategory(StrEnum):
    MANUAL = "manual"
    TASK_NOTIFICATION = "task_notification"
    EXPIRY_ALERT = "expiry_alert"
    INBOX = "inbox"
    VENDOR_INQUIRY = "vendor_inquiry"
