"""Dashboard counter names (Redis ``tenant:{tid}:counts:{metric}``) owned by this service."""

VMS = "vms"
HARDWARE = "hardware"
LAPTOPS = "laptops"
LICENSES = "licenses"
SUBSCRIPTIONS = "subscriptions"
DOMAINS = "domains"
SSL_CERTIFICATES = "ssl_certificates"

ALL = (VMS, HARDWARE, LAPTOPS, LICENSES, SUBSCRIPTIONS, DOMAINS, SSL_CERTIFICATES)


def counter_key(tenant_id, metric: str) -> str:
    return f"tenant:{tenant_id}:counts:{metric}"
