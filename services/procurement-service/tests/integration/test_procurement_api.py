import os
import uuid

from ..conftest import API, headers_with

PO = {"record_type": "PO", "reference_number": "PO-2026-0891", "vendor_name": "CDW Enterprise Solutions",
      "currency": "USD", "status": "approved",
      "line_items": [{"item_category": "laptop", "manufacturer": "Apple", "model": "MacBook Pro 16 M3 Pro",
                      "quantity": 2, "unit_price": 2499.00}]}
PDF = b"%PDF-1.7\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF"


async def counts(env, tid):
    return {m: int(await env.redis.get(f"tenant:{tid}:counts:{m}") or 0) for m in ("open_prs", "open_pos")}


async def test_po_full_lifecycle_to_assets(client, env, tenant):
    """TC-FUNC-05: create PO, upload quote, receive, convert -> assets provisioned in inventory."""
    h, tid = tenant["headers"], tenant["tenant_id"]
    resp = await client.post(f"{API}/records", headers=h, json=PO)
    assert resp.status_code == 201, resp.text
    po = resp.json()
    assert po["total_amount"] == "4998.00" and po["status"] == "approved"
    assert await counts(env, tid) == {"open_prs": 0, "open_pos": 1}

    up = await client.post(f"{API}/records/{po['pr_po_id']}/upload-quote", headers=h,
                           files={"file": ("../../../etc/passwd", PDF, "application/pdf")})
    assert up.status_code == 201, up.text
    meta = up.json()
    assert meta["original_name"] == "passwd" and meta["content_type"] == "application/pdf"
    stored = os.listdir(os.path.join(env.root, str(tid), po["pr_po_id"]))
    assert len(stored) == 1 and stored[0].endswith(".pdf") and uuid.UUID(stored[0][:-4])  # UUID name (TC-SEC-06)
    dl = await client.get(f"{API}/records/{po['pr_po_id']}/quotes/{meta['file_id']}", headers=h)
    assert dl.status_code == 200 and dl.content == PDF

    early = await client.post(f"{API}/records/{po['pr_po_id']}/convert-assets", headers=h,
                              json={"serial_numbers": ["C02X1001", "C02X1002"], "asset_tag_prefix": "ACME-MBP-"})
    assert early.status_code == 409 and early.json()["error_code"] == "INVALID_STATE_TRANSITION"

    for status in ("ordered", "received"):
        r = await client.patch(f"{API}/records/{po['pr_po_id']}/status", headers=h, json={"status": status})
        assert r.status_code == 200 and r.json()["status"] == status
    assert await counts(env, tid) == {"open_prs": 0, "open_pos": 0}

    bad = await client.post(f"{API}/records/{po['pr_po_id']}/convert-assets", headers=h,
                            json={"serial_numbers": ["only-one"], "asset_tag_prefix": "ACME-MBP-"})
    assert bad.status_code == 400
    conv = await client.post(f"{API}/records/{po['pr_po_id']}/convert-assets", headers=h,
                             json={"serial_numbers": ["C02X1001", "C02X1002"], "asset_tag_prefix": "ACME-MBP-"})
    assert conv.status_code == 201 and conv.json() == {"po_id": po["pr_po_id"], "created_assets_count": 2}
    _, po_id, items = env.inventory.calls[-1]
    assert str(po_id) == po["pr_po_id"] and [i["asset_tag"] for i in items] == ["ACME-MBP-C02X1001", "ACME-MBP-C02X1002"]
    again = await client.post(f"{API}/records/{po['pr_po_id']}/convert-assets", headers=h, json={})
    assert again.status_code == 409
    detail = (await client.get(f"{API}/records/{po['pr_po_id']}", headers=h)).json()
    assert detail["converted_at"] and [s["to"] for s in detail["status_history"]] == ["approved", "ordered", "received"]


async def test_invalid_transitions_and_draft_editing(client, tenant):
    h = tenant["headers"]
    pr = (await client.post(f"{API}/records", headers=h, json={
        **PO, "record_type": "PR", "reference_number": "PR-1", "status": "draft"})).json()
    edited = await client.patch(f"{API}/records/{pr['pr_po_id']}", headers=h, json={
        "vendor_name": "Dell", "line_items": [{"item_category": "server", "quantity": 1, "unit_price": 100.5}]})
    assert edited.status_code == 200 and edited.json()["total_amount"] == "100.50"
    bad = await client.patch(f"{API}/records/{pr['pr_po_id']}/status", headers=h, json={"status": "received"})
    assert bad.status_code == 409
    await client.patch(f"{API}/records/{pr['pr_po_id']}/status", headers=h, json={"status": "approved"})
    locked = await client.patch(f"{API}/records/{pr['pr_po_id']}", headers=h, json={"vendor_name": "HP"})
    assert locked.status_code == 409
    conv = await client.post(f"{API}/records/{pr['pr_po_id']}/convert-assets", headers=h, json={})
    assert conv.status_code == 409  # PRs are never converted
    dup = await client.post(f"{API}/records", headers=h, json={**PO, "reference_number": "PR-1"})
    assert dup.status_code == 409
    listing = (await client.get(f"{API}/records?record_type=PR&q=PR-", headers=h)).json()
    assert listing["total"] == 1


async def test_upload_rejects_non_pdf_and_oversize(client, tenant):
    h = tenant["headers"]
    po = (await client.post(f"{API}/records", headers=h, json={**PO, "reference_number": "PO-up"})).json()
    script = await client.post(f"{API}/records/{po['pr_po_id']}/upload-quote", headers=h,
                               files={"file": ("quote.pdf", b"<script>alert(1)</script>", "application/pdf")})
    assert script.status_code == 400
    big = await client.post(f"{API}/records/{po['pr_po_id']}/upload-quote", headers=h,
                            files={"file": ("big.pdf", PDF + b"0" * (1024 * 1024), "application/pdf")})
    assert big.status_code == 400
    empty = await client.post(f"{API}/records/{po['pr_po_id']}/upload-quote", headers=h,
                              files={"file": ("e.pdf", b"", "application/pdf")})
    assert empty.status_code == 400


async def test_rbac(client, env, tenant):
    tid = tenant["tenant_id"]
    writer = await headers_with(env, tid, ["procurement:read", "procurement:write"])
    pre_approved = await client.post(f"{API}/records", headers=writer, json={**PO, "reference_number": "PO-rbac"})
    assert pre_approved.status_code == 403
    draft = await client.post(f"{API}/records", headers=writer,
                              json={**PO, "reference_number": "PO-rbac", "status": "draft"})
    assert draft.status_code == 201
    approve = await client.patch(f"{API}/records/{draft.json()['pr_po_id']}/status", headers=writer,
                                 json={"status": "approved"})
    assert approve.status_code == 403
    other = await headers_with(env, uuid.uuid4(), ["procurement:read"])
    assert (await client.get(f"{API}/records/{draft.json()['pr_po_id']}", headers=other)).status_code == 404
