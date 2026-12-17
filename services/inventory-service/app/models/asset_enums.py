from enum import StrEnum


class VmStatus(StrEnum):
    RUNNING = "running"
    STOPPED = "stopped"
    SUSPENDED = "suspended"
    PROVISIONING = "provisioning"
    DECOMMISSIONED = "decommissioned"


class HardwareCategory(StrEnum):
    LAPTOP = "laptop"
    DESKTOP = "desktop"
    SERVER = "server"
    SWITCH = "switch"
    ROUTER = "router"
    FIREWALL = "firewall"
    STORAGE = "storage"
    PERIPHERAL = "peripheral"
    MOBILE = "mobile"
    OTHER = "other"


class HardwareStatus(StrEnum):
    IN_STOCK = "in_stock"
    ASSIGNED = "assigned"
    IN_REPAIR = "in_repair"
    RETIRED = "retired"
    DISPOSED = "disposed"


class LicenseItemType(StrEnum):
    LICENSE = "license"
    SUBSCRIPTION = "subscription"


class BillingCycle(StrEnum):
    MONTHLY = "monthly"
    YEARLY = "yearly"
    PERPETUAL = "perpetual"


class RecordType(StrEnum):
    DOMAIN = "domain"
    SSL_TLS = "ssl_tls"


class SecurityAgentStatus(StrEnum):
    """State of an endpoint security agent (EDR / antivirus) on a VM."""

    ACTIVE = "active"
    INACTIVE = "inactive"
    NOT_INSTALLED = "not_installed"
