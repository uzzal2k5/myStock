"""VM security posture fields, mount points and the per-tenant OS picker list."""

import uuid

from app.models.vm_os_catalog import DEFAULT_VM_OS_OPTIONS

from ..conftest import API, headers_with

VM = {"hostname": "app-01.acme.internal", "os_name": "Oracle Enterprise Linux 9.x", "status": "running"}
SECURE = {"edr_product": "CrowdStrike Falcon", "edr_status": "active",
          "av_product": "Microsoft Defender", "av_status": "inactive",
          "siem_integrated": True, "siem_platform": "Splunk Enterprise",
          "mount_points": [{"path": "/", "size_gb": 50, "filesystem": "xfs"},
                           {"path": "/data", "size_gb": 500, "filesystem": "xfs"}]}


async def test_vm_defaults_have_empty_security_posture(client, tenant):
    vm = (await client.post(f"{API}/vms", headers=tenant["headers"], json=VM)).json()
    assert vm["edr_product"] is None and vm["edr_status"] is None
    assert vm["av_status"] is None and vm["siem_integrated"] is False and vm["mount_points"] == []


async def test_security_fields_and_mount_points_round_trip(client, tenant):
    h = tenant["headers"]
    created = await client.post(f"{API}/vms", headers=h, json={**VM, **SECURE})
    assert created.status_code == 201, created.text
    vm = created.json()
    assert vm["edr_status"] == "active" and vm["siem_platform"] == "Splunk Enterprise"
    assert [m["path"] for m in vm["mount_points"]] == ["/", "/data"]

    url = f"{API}/vms/{vm['vm_id']}"
    upd = await client.patch(url, headers=h, json={
        "av_status": "active", "siem_integrated": False,
        "mount_points": [{"path": "D:\\", "size_gb": 200, "filesystem": "NTFS"}]})
    assert upd.status_code == 200, upd.text
    got = (await client.get(url, headers=h)).json()
    assert got["av_status"] == "active" and got["edr_product"] == "CrowdStrike Falcon"
    assert got["siem_integrated"] is False
    assert got["mount_points"] == [{"path": "D:\\", "size_gb": 200, "filesystem": "NTFS"}]

    # Explicit nulls fall back to the safe defaults instead of breaking NOT NULL columns.
    cleared = (await client.patch(url, headers=h, json={"siem_integrated": None, "mount_points": None})).json()
    assert cleared["siem_integrated"] is False and cleared["mount_points"] == []

    # Security products are searchable.
    assert (await client.get(f"{API}/vms?q=app-01", headers=h)).json()["total"] == 1


async def test_security_field_validation(client, tenant):
    h = tenant["headers"]
    bad_status = await client.post(f"{API}/vms", headers=h, json={**VM, "edr_status": "maybe"})
    assert bad_status.status_code == 422
    dup = await client.post(f"{API}/vms", headers=h, json={
        **VM, "mount_points": [{"path": "/data"}, {"path": "/data", "size_gb": 1}]})
    assert dup.status_code == 400 and "duplicate" in dup.text
    negative = await client.post(f"{API}/vms", headers=h, json={**VM, "mount_points": [{"path": "/x", "size_gb": -1}]})
    assert negative.status_code == 422
    unknown = await client.post(f"{API}/vms", headers=h, json={**VM, "mount_points": [{"path": "/x", "owner": "a"}]})
    assert unknown.status_code == 422


async def test_os_options_default_then_tenant_specific(client, env, tenant):
    h, tid = tenant["headers"], tenant["tenant_id"]
    first = (await client.get(f"{API}/vm-os-options", headers=h)).json()
    assert first == {"items": list(DEFAULT_VM_OS_OPTIONS), "is_default": True}

    saved = await client.put(f"{API}/vm-os-options", headers=h, json={
        "items": ["  Windows Server 2025 ", "Oracle Enterprise Linux 9.x", "windows server 2025", ""]})
    assert saved.status_code == 200, saved.text
    assert saved.json() == {"items": ["Windows Server 2025", "Oracle Enterprise Linux 9.x"], "is_default": False}
    assert (await client.get(f"{API}/vm-os-options", headers=h)).json()["items"][0] == "Windows Server 2025"

    # Another tenant still sees the defaults (RLS + tenant filter).
    other = await headers_with(env, uuid.uuid4(), ["vm:read"])
    assert (await client.get(f"{API}/vm-os-options", headers=other)).json()["is_default"] is True

    # An empty list restores the defaults.
    reset = (await client.put(f"{API}/vm-os-options", headers=h, json={"items": []})).json()
    assert reset["is_default"] is True and reset["items"] == list(DEFAULT_VM_OS_OPTIONS)
    assert tid  # tenant fixture used


async def test_os_options_permissions_and_validation(client, env, tenant):
    tid = tenant["tenant_id"]
    vm_editor = await headers_with(env, tid, ["vm:read", "vm:write"])
    assert (await client.get(f"{API}/vm-os-options", headers=vm_editor)).status_code == 200
    denied = await client.put(f"{API}/vm-os-options", headers=vm_editor, json={"items": ["X"]})
    assert denied.status_code == 403
    no_vm = await headers_with(env, tid, ["settings:write"])
    assert (await client.get(f"{API}/vm-os-options", headers=no_vm)).status_code == 403

    h = tenant["headers"]
    too_long = await client.put(f"{API}/vm-os-options", headers=h, json={"items": ["x" * 256]})
    assert too_long.status_code == 400
    too_many = await client.put(f"{API}/vm-os-options", headers=h, json={"items": [f"OS {i}" for i in range(201)]})
    assert too_many.status_code == 422
