import uuid
from datetime import date

import pytest

from app.models.assets import (
    DomainCertificate,
    DomainRuleViolation,
    HardwareAsset,
    LicenseSubscription,
    VirtualMachine,
)


def test_counter_metrics():
    t = uuid.uuid4()
    assert VirtualMachine(tenant_id=t, hostname="a").counter_metric() == "vms"
    assert HardwareAsset(tenant_id=t, asset_tag="x", category="laptop").counter_metric() == "laptops"
    assert HardwareAsset(tenant_id=t, asset_tag="x", category="router").counter_metric() == "hardware"
    assert LicenseSubscription(tenant_id=t, item_type="license", product_name="x").counter_metric() == "licenses"
    assert DomainCertificate(tenant_id=t, record_type="ssl_tls", domain_name="a").counter_metric() == "ssl_certificates"


def test_assignment_rules():
    hw = HardwareAsset(tenant_id=uuid.uuid4(), asset_tag="x", category="laptop")
    assert hw.assign_to(uuid.uuid4()) == "assign" and hw.status == "assigned"
    assert hw.assign_to(None) == "unassign" and hw.status == "in_stock"
    hw.status = "disposed"
    with pytest.raises(DomainRuleViolation):
        hw.assign_to(uuid.uuid4())


def test_invariants():
    with pytest.raises(DomainRuleViolation):
        LicenseSubscription(tenant_id=uuid.uuid4(), item_type="license", product_name="x",
                            total_seats=1, used_seats=2).validate()
    with pytest.raises(DomainRuleViolation):
        DomainCertificate(tenant_id=uuid.uuid4(), record_type="domain", domain_name="a",
                          issued_date=date(2026, 1, 2), expiry_date=date(2026, 1, 1)).validate()
    with pytest.raises(ValueError):
        VirtualMachine(tenant_id=uuid.uuid4(), hostname="a", status="exploded").validate()


def test_apply_protects_identity_fields():
    t = uuid.uuid4()
    vm = VirtualMachine(tenant_id=t, hostname="a")
    vm_id = vm.vm_id
    vm.apply({"tenant_id": uuid.uuid4(), "vm_id": uuid.uuid4(), "hostname": "b"})
    assert vm.tenant_id == t and vm.vm_id == vm_id and vm.hostname == "b"


def test_search_documents():
    cert = DomainCertificate(tenant_id=uuid.uuid4(), record_type="ssl_tls", domain_name="*.acme.com",
                             registrar_or_ca="DigiCert Inc.", expiry_date=date(2027, 1, 5))
    doc = cert.search_document()
    assert doc["title"] == "*.acme.com (SSL/TLS)" and doc["highlight"] == "Expires 2027-01-05 • DigiCert Inc."
    vm = VirtualMachine(tenant_id=uuid.uuid4(), hostname="prod-db", ip_address="10.0.0.1", os_name="Ubuntu")
    assert vm.search_document()["highlight"] == "10.0.0.1 • Ubuntu"


def test_add_months_wraps_years():
    from datetime import date

    from app.services.inventory_analytics import _add_months, _pct
    assert _add_months(date(2026, 12, 16), 1) == date(2027, 1, 1)
    assert _add_months(date(2026, 1, 31), 0) == date(2026, 1, 1)
    assert _add_months(date(2026, 3, 1), 23) == date(2028, 2, 1)
    assert _pct(1, 3) == 33.3 and _pct(5, 0) == 0.0


def test_vm_security_rules():
    vm = VirtualMachine(tenant_id=uuid.uuid4(), hostname="h", edr_status="active",
                        mount_points=[{"path": "/"}, {"path": "/var"}])
    vm.validate()
    with pytest.raises(ValueError):
        VirtualMachine(tenant_id=uuid.uuid4(), hostname="h", av_status="unknown").validate()
    with pytest.raises(DomainRuleViolation, match="needs a path"):
        VirtualMachine(tenant_id=uuid.uuid4(), hostname="h", mount_points=[{"size_gb": 1}]).validate()
    vm.apply({"siem_integrated": None, "mount_points": None})
    assert vm.siem_integrated is False and vm.mount_points == []
    vm.apply({"edr_product": "SentinelOne", "siem_platform": "QRadar"})
    assert "SentinelOne" in vm.search_document()["text"] and "QRadar" in vm.search_document()["text"]
