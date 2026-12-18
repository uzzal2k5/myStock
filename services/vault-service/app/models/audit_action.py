from enum import StrEnum


class AuditAction(StrEnum):
    CREATE = "create"
    REVEAL = "reveal"
    COPY = "copy"
    ROTATE = "rotate"
    UPDATE = "update"
    DELETE = "delete"
    SHARE = "share"
    UNSHARE = "unshare"
    DENIED = "denied"  # an unauthorized attempt (wrong role, not the owner, not shared, missing permission)


class CredentialType(StrEnum):
    GLOBAL = "global"  # every member of the tenant sees the record (Tenant Users with values masked)
    PRIVATE = "private"  # the owner, the people it is shared with, and Tenant Administrators


class LinkedAssetType(StrEnum):
    VM = "vm"
    HARDWARE = "hardware"
    LICENSE = "license"
    DOMAIN = "domain"
    SERVICE = "service"
    OTHER = "other"
