from enum import StrEnum


class AuditAction(StrEnum):
    CREATE = "create"
    REVEAL = "reveal"
    ROTATE = "rotate"
    UPDATE = "update"
    DELETE = "delete"


class LinkedAssetType(StrEnum):
    VM = "vm"
    HARDWARE = "hardware"
    LICENSE = "license"
    DOMAIN = "domain"
    SERVICE = "service"
    OTHER = "other"
