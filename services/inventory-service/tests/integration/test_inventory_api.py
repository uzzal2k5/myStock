import uuid
from datetime import date, timedelta

import asyncpg

from ..conftest import API, INTERNAL_TOKEN, headers_with

VM = {"hostname": "prod-db-node-01.acme.internal", "ip_address": "10.24.10.15", "os_name": "Ubuntu 24.04 LTS",
      "vcpu": 16, "ram_gb": 64, "storage_gb": 1000, "host_node": "esxi-cluster-02", "status": "running",
      "metadata": {"environment": "production", "backup_policy": "daily_snapshot"}}
LAPTOP = {"asset_tag": "ACME-LTP-0492", "category": "laptop", "manufacturer": "Lenovo",
          "model": "ThinkPad X1 Carbon Gen 12", "serial_number": "PF4X992K",
          "specs": {"cpu": "Intel Core Ultra 7 155H", "ram": "32GB LPDDR5", "storage": "1TB NVMe SSD"},
          "assigned_user_id": "22222222-3333-4444-5555-666666666666", "purchase_date": "2026-06-15",
          "warranty_expiry": "2029-06-15", "po_id": "ff999999-8888-7777-6666-555555555555", "status": "assigned"}
LICENSE = {"item_type": "subscription", "product_name": "Microsoft 365 E3", "vendor": "Microsoft",
           "license_key": None, "total_seats": 250, "used_seats": 218, "billing_cycle": "yearly",
           "cost": 90000.00, "expiry_date": "2027-01-10", "auto_renew": True}
CERT = {"record_type": "ssl_tls", "domain_name": "*.acme.com", "registrar_or_ca": "DigiCert Inc.",
        "issued_date": "2026-01-05", "expiry_date": "2027-01-05",
        "dns_or_cert_details": {"key_algorithm": "RSA-4096", "san_list": ["acme.com", "*.acme.com"]}}


async def count(env, tenant_id, metric):
    v = await env.redis.get(f"tenant:{tenant_id}:counts:{metric}")
    return int(v or 0)


async def test_vm_crud_updates_counters_and_events(client, env, tenant):
    h, tid = tenant["headers"], tenant["tenant_id"]
    resp = await client.post(f"{API}/vms", headers=h, json=VM)
    assert resp.status_code == 201, resp.text
    vm = resp.json()
    assert vm["tenant_id"] == str(tid) and vm["metadata"]["environment"] == "production"
    assert await count(env, tid, "vms") == 1

    listing = (await client.get(f"{API}/vms?q=prod-db", headers=h)).json()
    assert listing["total"] == 1 and listing["pages"] == 1 and listing["limit"] == 25

    upd = await client.patch(f"{API}/vms/{vm['vm_id']}", headers=h, json={"status": "stopped", "vcpu": 8})
    assert upd.status_code == 200 and upd.json()["status"] == "stopped" and upd.json()["vcpu"] == 8
    assert (await client.get(f"{API}/vms?status=stopped", headers=h)).json()["total"] == 1

    assert (await client.delete(f"{API}/vms/{vm['vm_id']}", headers=h)).status_code == 204
    assert await count(env, tid, "vms") == 0
    assert (await client.get(f"{API}/vms/{vm['vm_id']}", headers=h)).status_code == 404
    events = await env.redis.xrange("events:asset.changed")
    actions = [e[1][b"payload"] for e in events if e[1][b"tenant_id"] == str(tid).encode()]
    assert len(actions) == 3 and b'"delete"' in actions[-1]


async def test_vm_validation(client, tenant):
    bad = await client.post(f"{API}/vms", headers=tenant["headers"], json={**VM, "ip_address": "999.1.1.1"})
    assert bad.status_code == 422 and bad.json()["error_code"] == "VALIDATION_ERROR"
    extra = await client.post(f"{API}/vms", headers=tenant["headers"], json={**VM, "tenant_id": str(uuid.uuid4())})
    assert extra.status_code == 422  # tenant_id can never be injected through the body


async def test_hardware_laptop_counters_assignment_history(client, env, tenant):
    h, tid = tenant["headers"], tenant["tenant_id"]
    hw = (await client.post(f"{API}/hardware", headers=h, json=LAPTOP)).json()
    assert hw["status"] == "assigned" and hw["specs"]["cpu"].startswith("Intel")
    assert await count(env, tid, "laptops") == 1
    dup = await client.post(f"{API}/hardware", headers=h, json=LAPTOP)
    assert dup.status_code == 409

    server = (await client.post(f"{API}/hardware", headers=h, json={
        "asset_tag": "ACME-SRV-01", "category": "server", "serial_number": "SRV1"})).json()
    assert await count(env, tid, "hardware") == 1
    # recategorise server -> laptop moves the counter
    await client.patch(f"{API}/hardware/{server['hardware_id']}", headers=h, json={"category": "laptop"})
    assert await count(env, tid, "hardware") == 0 and await count(env, tid, "laptops") == 2

    user = str(uuid.uuid4())
    r = await client.patch(f"{API}/hardware/{server['hardware_id']}/assign", headers=h,
                           json={"assigned_user_id": user, "notes": "onboarding"})
    assert r.status_code == 200 and r.json()["assigned_user_id"] == user and r.json()["status"] == "assigned"
    again = await client.patch(f"{API}/hardware/{server['hardware_id']}/assign", headers=h,
                               json={"assigned_user_id": user})
    assert again.status_code == 409
    r = await client.patch(f"{API}/hardware/{server['hardware_id']}/assign", headers=h,
                           json={"assigned_user_id": None})
    assert r.json()["status"] == "in_stock" and r.json()["assigned_user_id"] is None
    history = (await client.get(f"{API}/hardware/{server['hardware_id']}/assignments", headers=h)).json()
    assert [x["action"] for x in history] == ["unassign", "assign"]

    await client.patch(f"{API}/hardware/{server['hardware_id']}", headers=h, json={"status": "retired"})
    blocked = await client.patch(f"{API}/hardware/{server['hardware_id']}/assign", headers=h,
                                 json={"assigned_user_id": user})
    assert blocked.status_code == 400
    assert (await client.get(f"{API}/hardware?category=laptop&q=PF4X", headers=h)).json()["total"] == 1
    bad_dates = await client.post(f"{API}/hardware", headers=h, json={
        "asset_tag": "X1", "category": "desktop", "purchase_date": "2026-01-01", "warranty_expiry": "2025-01-01"})
    assert bad_dates.status_code == 400


async def test_license_key_encrypted_and_seat_rules(client, env, tenant):
    h, tid = tenant["headers"], tenant["tenant_id"]
    resp = await client.post(f"{API}/licenses", headers=h, json=LICENSE)
    assert resp.status_code == 201
    body = resp.json()
    assert body["cost"] == "90000.00" and body["available_seats"] == 32 and body["has_license_key"] is False
    assert await count(env, tid, "subscriptions") == 1

    lic = (await client.post(f"{API}/licenses", headers=h, json={
        "item_type": "license", "product_name": "JetBrains All Products", "license_key": "SECRET-KEY-123",
        "total_seats": 10, "used_seats": 2})).json()
    assert lic["has_license_key"] is True and "license_key" not in lic
    conn = await asyncpg.connect(env.db.app_dsn)
    try:
        async with conn.transaction():
            await conn.execute("SELECT set_config('app.current_tenant', $1, true)", str(tid))
            stored = await conn.fetchval("SELECT license_key_encrypted FROM licenses_subscriptions WHERE item_id=$1",
                                         uuid.UUID(lic["item_id"]))
        assert stored and "SECRET-KEY-123" not in stored  # TC-SEC-05
    finally:
        await conn.close()

    over = await client.patch(f"{API}/licenses/{lic['item_id']}", headers=h, json={"used_seats": 11})
    assert over.status_code == 400
    ok = await client.patch(f"{API}/licenses/{lic['item_id']}", headers=h, json={"used_seats": 10, "license_key": None})
    assert ok.json()["available_seats"] == 0 and ok.json()["has_license_key"] is False
    assert (await client.get(f"{API}/licenses?item_type=license", headers=h)).json()["total"] == 1
    assert (await client.delete(f"{API}/licenses/{lic['item_id']}", headers=h)).status_code == 204
    assert await count(env, tid, "licenses") == 0


async def test_domains_certs_and_expiring(client, env, tenant):
    h, tid = tenant["headers"], tenant["tenant_id"]
    today = date.today()
    cert = await client.post(f"{API}/domains-certs", headers=h, json={
        **CERT, "issued_date": str(today - timedelta(days=300)), "expiry_date": str(today + timedelta(days=15))})
    assert cert.status_code == 201 and cert.json()["domain_name"] == "*.acme.com"
    await client.post(f"{API}/domains-certs", headers=h, json={
        "record_type": "domain", "domain_name": "acme.com", "expiry_date": str(today + timedelta(days=200))})
    await client.post(f"{API}/licenses", headers=h, json={**LICENSE, "expiry_date": str(today + timedelta(days=5))})
    await client.post(f"{API}/hardware", headers=h, json={
        "asset_tag": "W-1", "category": "server", "warranty_expiry": str(today + timedelta(days=20))})
    assert await count(env, tid, "ssl_certificates") == 1 and await count(env, tid, "domains") == 1

    exp = (await client.get(f"{API}/expiring?days=30", headers=h)).json()
    assert exp["total"] == 3
    assert [i["kind"] for i in exp["items"]] == ["subscription", "ssl_tls", "warranty"]
    assert exp["items"][1]["days_remaining"] == 15

    bad = await client.post(f"{API}/domains-certs", headers=h, json={"record_type": "domain",
                                                                     "domain_name": "evil domain"})
    assert bad.status_code == 422
    internal = await client.get("/internal/v1/expiring?days=30",
                                headers={"X-Internal-Token": INTERNAL_TOKEN, "X-Tenant-ID": str(tid)})
    assert internal.json()["total"] == 3
    rid = cert.json()["record_id"]
    upd = await client.patch(f"{API}/domains-certs/{rid}", headers=h, json={"auto_renew": True})
    assert upd.json()["auto_renew"] is True
    assert (await client.get(f"{API}/domains-certs?record_type=ssl_tls", headers=h)).json()["total"] == 1


async def test_rbac_and_tenant_isolation(client, env, tenant):
    h, tid = tenant["headers"], tenant["tenant_id"]
    vm = (await client.post(f"{API}/vms", headers=h, json=VM)).json()
    ro = await headers_with(env, tid, ["vm:read"])
    assert (await client.get(f"{API}/vms", headers=ro)).status_code == 200
    for method, url, body in [("POST", f"{API}/vms", VM), ("PATCH", f"{API}/vms/{vm['vm_id']}", {"vcpu": 2}),
                              ("DELETE", f"{API}/vms/{vm['vm_id']}", None),
                              ("GET", f"{API}/licenses", None)]:
        r = await client.request(method, url, headers=ro, json=body)
        assert r.status_code == 403, (method, url)
        assert r.json()["error_code"] == "PERMISSION_DENIED"

    other = await headers_with(env, uuid.uuid4(), ["vm:read", "vm:write", "vm:delete"])
    assert (await client.get(f"{API}/vms/{vm['vm_id']}", headers=other)).status_code == 404
    assert (await client.get(f"{API}/vms", headers=other)).json()["total"] == 0
    assert (await client.delete(f"{API}/vms/{vm['vm_id']}", headers=other)).status_code == 404
    spoof = {**other, "X-Tenant-ID": str(tid)}
    assert (await client.get(f"{API}/vms", headers=spoof)).status_code == 403
    assert (await client.get(f"{API}/vms")).status_code == 401


async def test_internal_bulk_provisioning_is_idempotent(client, env, tenant):
    tid, po = tenant["tenant_id"], str(uuid.uuid4())
    payload = {"po_id": po, "items": [
        {"asset_tag": "ACME-MBP-C02X1001", "category": "laptop", "manufacturer": "Apple",
         "model": "MacBook Pro 16 M3 Pro", "serial_number": "C02X1001"},
        {"asset_tag": "ACME-MBP-C02X1002", "category": "laptop", "manufacturer": "Apple",
         "model": "MacBook Pro 16 M3 Pro", "serial_number": "C02X1002"}]}
    ih = {"X-Internal-Token": INTERNAL_TOKEN, "X-Tenant-ID": str(tid)}
    assert (await client.post("/internal/v1/hardware/bulk", json=payload)).status_code == 401
    first = await client.post("/internal/v1/hardware/bulk", headers=ih, json=payload)
    assert first.status_code == 201 and first.json()["created_assets_count"] == 2
    second = await client.post("/internal/v1/hardware/bulk", headers=ih, json=payload)
    assert second.json()["created_assets_count"] == 0
    assert await count(env, tid, "laptops") == 2

    await env.redis.set(f"tenant:{tid}:counts:laptops", 99)  # simulate drift
    fixed = (await client.post("/internal/v1/counters/reconcile", headers=ih)).json()
    assert fixed["laptops"] == 2 and await count(env, tid, "laptops") == 2


async def test_health(client):
    assert (await client.get("/health/ready")).status_code == 200
