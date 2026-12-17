import io
import os
import uuid
from datetime import date

import asyncpg
from openpyxl import load_workbook

from ..conftest import API, headers_with

PDF = b"%PDF-1.7\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF"
ITEM = {"description": "MacBook Pro 16 M3 Pro", "item_category": "laptop", "manufacturer": "Apple",
        "model": "MacBook Pro 16", "quantity": 2, "unit": "pcs", "specifications": "36GB / 1TB"}


def pr_body(number: str, **kw) -> dict:
    return {"subject": "Laptops for new hires", "pr_number": number, "pr_date": "2026-12-01",
            "items": [ITEM], **kw}


async def counts(env, tid):
    return {m: int(await env.redis.get(f"tenant:{tid}:counts:{m}") or 0) for m in ("open_prs", "open_pos")}


async def approved_pr(client, h, number: str) -> dict:
    pr = (await client.post(f"{API}/requisitions", headers=h, json=pr_body(number, submit=True))).json()
    for status in ("under_review", "approved"):
        r = await client.post(f"{API}/requisitions/{pr['pr_id']}/status", headers=h, json={"status": status})
        assert r.status_code == 200, r.text
    return r.json()


async def test_full_lifecycle_pr_to_po_to_assets(client, env, tenant):
    h, tid = tenant["headers"], tenant["tenant_id"]
    resp = await client.post(f"{API}/requisitions", headers=h, json=pr_body("PR-2026-001", vendor_name="CDW"))
    assert resp.status_code == 201, resp.text
    pr = resp.json()
    assert pr["status"] == "draft" and pr["overall_status"] == "pr_draft" and pr["po"] is None
    assert pr["raised_by_name"] == "tester@example.com"  # defaults to the signed-in user
    assert pr["items"][0]["line_no"] == 1 and pr["items"][0]["unit_price"] is None and pr["items_total"] is None
    assert "submitted" in pr["next_pr_statuses"]
    assert await counts(env, tid) == {"open_prs": 1, "open_pos": 0}

    # A PO cannot be raised until the PR is approved.
    early = await client.post(f"{API}/requisitions/{pr['pr_id']}/purchase-order", headers=h,
                              json={"po_number": "PO-1", "po_date": "2026-12-05", "vendor_name": "CDW"})
    assert early.status_code == 409 and "approved PR" in early.json()["detail"]

    for status in ("submitted", "under_review", "approved"):
        r = await client.post(f"{API}/requisitions/{pr['pr_id']}/status", headers=h, json={"status": status})
        assert r.status_code == 200 and r.json()["status"] == status
    assert r.json()["overall_status"] == "awaiting_po"

    # PO date must not be earlier than the PR date.
    before = await client.post(f"{API}/requisitions/{pr['pr_id']}/purchase-order", headers=h,
                               json={"po_number": "PO-1", "po_date": "2026-11-30", "vendor_name": "CDW"})
    assert before.status_code == 409 and "earlier than the PR date" in before.json()["detail"]
    po = await client.post(f"{API}/requisitions/{pr['pr_id']}/purchase-order", headers=h,
                           json={"po_number": "PO-1", "po_date": "2026-12-01", "vendor_name": "CDW Enterprise",
                                 "price": "4998.00", "currency": "usd"})
    assert po.status_code == 201, po.text
    body = po.json()
    assert body["po"]["status"] == "draft" and body["po"]["currency"] == "USD" and body["vendor"] == "CDW Enterprise"
    second = await client.post(f"{API}/requisitions/{pr['pr_id']}/purchase-order", headers=h,
                               json={"po_number": "PO-2", "po_date": "2026-12-02", "vendor_name": "X"})
    assert second.status_code == 409
    moved = await client.patch(f"{API}/requisitions/{pr['pr_id']}/purchase-order", headers=h,
                               json={"po_date": "2026-11-01"})
    assert moved.status_code == 409

    up = await client.post(f"{API}/requisitions/{pr['pr_id']}/upload-quote", headers=h,
                           files={"file": ("../../../etc/passwd", PDF, "application/pdf")})
    assert up.status_code == 201, up.text
    meta = up.json()
    stored = os.listdir(os.path.join(env.root, str(tid), pr["pr_id"]))
    assert meta["original_name"] == "passwd" and len(stored) == 1 and uuid.UUID(stored[0][:-4])
    dl = await client.get(f"{API}/requisitions/{pr['pr_id']}/quotes/{meta['file_id']}", headers=h)
    assert dl.status_code == 200 and dl.content == PDF

    for status in ("under_review", "approved", "po_issued"):
        r = await client.post(f"{API}/requisitions/{pr['pr_id']}/purchase-order/status", headers=h,
                              json={"status": status})
        assert r.status_code == 200, r.text
    detail = r.json()
    assert detail["overall_status"] == "ordered" and detail["items"][0]["status"] == "ordered"
    early_conv = await client.post(f"{API}/requisitions/{pr['pr_id']}/convert-assets", headers=h, json={})
    assert early_conv.status_code == 409

    item_id = detail["items"][0]["item_id"]
    partial = await client.patch(f"{API}/requisitions/{pr['pr_id']}/items/{item_id}", headers=h,
                                 json={"status": "partially_delivered", "quantity_received": 1, "unit_price": "2499"})
    assert partial.status_code == 200 and partial.json()["items"][0]["line_total"] == "4998.00"
    locked = await client.patch(f"{API}/requisitions/{pr['pr_id']}/items/{item_id}", headers=h, json={"quantity": 5})
    assert locked.status_code == 409
    too_many = await client.patch(f"{API}/requisitions/{pr['pr_id']}/items/{item_id}", headers=h,
                                  json={"quantity_received": 3})
    assert too_many.status_code == 409

    done = await client.post(f"{API}/requisitions/{pr['pr_id']}/purchase-order/status", headers=h,
                             json={"status": "completed"})
    assert done.json()["overall_status"] == "completed"
    assert done.json()["items"][0]["status"] == "delivered"
    assert done.json()["items"][0]["quantity_received"] == 2
    assert await counts(env, tid) == {"open_prs": 0, "open_pos": 0}

    bad = await client.post(f"{API}/requisitions/{pr['pr_id']}/convert-assets", headers=h,
                            json={"serial_numbers": ["only-one"]})
    assert bad.status_code == 400
    conv = await client.post(f"{API}/requisitions/{pr['pr_id']}/convert-assets", headers=h,
                             json={"serial_numbers": ["C02X1001", "C02X1002"], "asset_tag_prefix": "ACME-MBP-"})
    assert conv.status_code == 201 and conv.json()["created_assets_count"] == 2
    _, po_id, items = env.inventory.calls[-1]
    assert str(po_id) == body["po"]["po_id"] and items[0]["asset_tag"] == "ACME-MBP-C02X1001"
    assert (await client.post(f"{API}/requisitions/{pr['pr_id']}/convert-assets", headers=h, json={})).status_code == 409

    audit = (await client.get(f"{API}/requisitions/{pr['pr_id']}/audit?limit=100", headers=h)).json()
    actions = [e["action"] for e in audit["items"]]
    for expected in ("pr.created", "pr.status_changed", "po.created", "po.status_changed", "item.status_changed",
                     "quote.uploaded", "po.converted"):
        assert expected in actions
    assert all(e["actor_email"] == "tester@example.com" for e in audit["items"])
    latest_po = next(e for e in audit["items"] if e["action"] == "po.status_changed")  # newest first
    assert latest_po["details"]["changes"]["status"] == {"from": "po_issued", "to": "completed"}


async def test_pr_validation_and_editing_rules(client, tenant):
    h = tenant["headers"]
    missing = await client.post(f"{API}/requisitions", headers=h, json={"subject": "", "pr_number": "X"})
    assert missing.status_code == 422
    bad_number = await client.post(f"{API}/requisitions", headers=h, json=pr_body("PR 1;drop"))
    assert bad_number.status_code == 422
    empty_submit = await client.post(f"{API}/requisitions", headers=h, json={**pr_body("PR-E"), "items": [],
                                                                             "submit": True})
    assert empty_submit.status_code == 400
    pr = (await client.post(f"{API}/requisitions", headers=h, json=pr_body("PR-V1"))).json()
    dup = await client.post(f"{API}/requisitions", headers=h, json=pr_body("pr-v1"))
    assert dup.status_code == 409  # numbers are unique regardless of case

    edit = await client.patch(f"{API}/requisitions/{pr['pr_id']}", headers=h,
                              json={"subject": "Updated", "remarks": "Urgent", "price": "100.5", "currency": "EUR"})
    assert edit.status_code == 200 and edit.json()["subject"] == "Updated" and edit.json()["price"] == "100.50"
    added = await client.post(f"{API}/requisitions/{pr['pr_id']}/items", headers=h,
                              json={"description": "Dock", "quantity": 3, "unit_price": "10"})
    assert added.status_code == 201 and [i["line_no"] for i in added.json()["items"]] == [1, 2]
    assert added.json()["items"][1]["currency"] == "EUR"
    bad_move = await client.post(f"{API}/requisitions/{pr['pr_id']}/status", headers=h, json={"status": "approved"})
    assert bad_move.status_code == 409
    no_reason = await client.post(f"{API}/requisitions/{pr['pr_id']}/status", headers=h, json={"status": "cancelled"})
    assert no_reason.status_code == 400
    cancel = await client.post(f"{API}/requisitions/{pr['pr_id']}/status", headers=h,
                               json={"status": "cancelled", "note": "Budget moved"})
    assert cancel.status_code == 200 and cancel.json()["overall_status"] == "cancelled"
    assert all(i["status"] == "cancelled" for i in cancel.json()["items"])
    closed = await client.patch(f"{API}/requisitions/{pr['pr_id']}", headers=h, json={"remarks": "x"})
    assert closed.status_code == 409


async def test_rejection_rework_and_cancel_with_po(client, tenant):
    h = tenant["headers"]
    pr = (await client.post(f"{API}/requisitions", headers=h, json=pr_body("PR-R1", submit=True))).json()
    await client.post(f"{API}/requisitions/{pr['pr_id']}/status", headers=h, json={"status": "under_review"})
    rej = await client.post(f"{API}/requisitions/{pr['pr_id']}/status", headers=h,
                            json={"status": "rejected", "note": "Too expensive"})
    assert rej.json()["overall_status"] == "rejected" and rej.json()["items"][0]["status"] == "cancelled"
    rework = await client.post(f"{API}/requisitions/{pr['pr_id']}/status", headers=h, json={"status": "draft"})
    assert rework.json()["items"][0]["status"] == "pending"

    ok = await approved_pr(client, h, "PR-R2")
    with_po = await client.post(f"{API}/requisitions/{ok['pr_id']}/purchase-order", headers=h,
                                json={"po_number": "PO-R2", "po_date": "2026-12-03", "vendor_name": "Dell"})
    assert "cancelled" not in with_po.json()["next_pr_statuses"]  # the UI never offers a move the API refuses
    blocked = await client.post(f"{API}/requisitions/{ok['pr_id']}/status", headers=h,
                                json={"status": "cancelled", "note": "n/a"})
    assert blocked.status_code == 409 and "Cancel the purchase order first" in blocked.json()["detail"]
    po_cancel = await client.post(f"{API}/requisitions/{ok['pr_id']}/purchase-order/status", headers=h,
                                  json={"status": "cancelled", "note": "Vendor out of stock"})
    assert po_cancel.json()["overall_status"] == "cancelled"
    reopen = await client.post(f"{API}/requisitions/{ok['pr_id']}/purchase-order/status", headers=h,
                               json={"status": "draft"})
    assert reopen.status_code == 200 and reopen.json()["overall_status"] == "po_draft"


async def test_raised_by_defaults_and_selection(client, env, tenant):
    tid = tenant["tenant_id"]
    me, someone = uuid.uuid4(), env.people.add("Rahima Akter")
    env.people.people[me] = "Kamal Hossain"
    writer = await headers_with(env, tid, ["procurement:read", "procurement:write"], user_id=me)
    own = await client.post(f"{API}/requisitions", headers=writer, json=pr_body("PR-RB1"))
    assert own.json()["raised_by_name"] == "Kamal Hossain" and own.json()["raised_by_id"] == str(me)
    other = await client.post(f"{API}/requisitions", headers=writer, json=pr_body("PR-RB2", raised_by_id=str(someone)))
    assert other.status_code == 403

    h = tenant["headers"]
    chosen = await client.post(f"{API}/requisitions", headers=h, json=pr_body("PR-RB3", raised_by_id=str(someone)))
    assert chosen.status_code == 201 and chosen.json()["raised_by_name"] == "Rahima Akter"
    ghost = await client.post(f"{API}/requisitions", headers=h, json=pr_body("PR-RB4", raised_by_id=str(uuid.uuid4())))
    assert ghost.status_code == 400
    people = (await client.get(f"{API}/people?q=rahima", headers=h)).json()
    assert [p["name"] for p in people] == ["Rahima Akter"]
    listing = (await client.get(f"{API}/requisitions?q=PR-RB3", headers=h)).json()
    assert listing["items"][0]["raised_by_name"] == "Rahima Akter"


async def test_rbac_for_status_changes(client, env, tenant):
    tid = tenant["tenant_id"]
    writer = await headers_with(env, tid, ["procurement:read", "procurement:write"])
    reviewer = await headers_with(env, tid, ["procurement:read", "procurement:review"])
    approver = await headers_with(env, tid, ["procurement:read", "procurement:approve"])
    reader = await headers_with(env, tid, ["procurement:read"])

    pr = (await client.post(f"{API}/requisitions", headers=writer, json=pr_body("PR-AC1", submit=True))).json()
    assert pr["next_pr_statuses"] == ["draft", "cancelled"]  # writer can withdraw or cancel, not review
    assert (await client.post(f"{API}/requisitions", headers=reader, json=pr_body("PR-AC2"))).status_code == 403
    url = f"{API}/requisitions/{pr['pr_id']}/status"
    assert (await client.post(url, headers=writer, json={"status": "under_review"})).status_code == 403
    assert (await client.post(url, headers=reviewer, json={"status": "under_review"})).status_code == 200
    assert (await client.post(url, headers=reviewer, json={"status": "approved"})).status_code == 403
    assert (await client.post(url, headers=approver, json={"status": "approved"})).status_code == 200
    assert (await client.get(f"{API}/requisitions/{pr['pr_id']}", headers=reader)).status_code == 200
    assert (await client.get(f"{API}/audit", headers=writer)).status_code == 403
    assert (await client.get(f"{API}/audit", headers=tenant["headers"])).status_code == 200
    other = await headers_with(env, uuid.uuid4(), ["procurement:read"])
    assert (await client.get(f"{API}/requisitions/{pr['pr_id']}", headers=other)).status_code == 404


async def test_list_filters_and_summary(client, tenant):
    h = tenant["headers"]
    await client.post(f"{API}/requisitions", headers=h, json=pr_body("FL-1", subject="Switches"))
    ok = await approved_pr(client, h, "FL-2")
    await client.post(f"{API}/requisitions/{ok['pr_id']}/purchase-order", headers=h,
                      json={"po_number": "FL-PO-2", "po_date": "2026-12-04", "vendor_name": "Cisco"})
    rows = (await client.get(f"{API}/requisitions?q=FL-", headers=h)).json()
    assert rows["total"] == 2 and set(rows["items"][0]) == {
        "pr_id", "subject", "pr_number", "pr_date", "pr_status", "po_number", "po_status", "overall_status",
        "raised_by_name", "po_raised_by_name"}  # no prices in the list
    assert (await client.get(f"{API}/requisitions?q=FL-PO-2", headers=h)).json()["total"] == 1
    assert (await client.get(f"{API}/requisitions?q=FL-&po_status=none", headers=h)).json()["total"] == 1
    assert (await client.get(f"{API}/requisitions?q=FL-&po_status=draft", headers=h)).json()["total"] == 1
    assert (await client.get(f"{API}/requisitions?q=switches&pr_status=draft", headers=h)).json()["total"] == 1
    assert (await client.get(f"{API}/requisitions?date_from=2027-01-01", headers=h)).json()["total"] == 0
    summary = (await client.get(f"{API}/status-summary", headers=h)).json()
    assert summary["pr"]["draft"] >= 1 and summary["po"]["draft"] >= 1


async def test_reports_xlsx_and_pdf(client, tenant):
    h = tenant["headers"]
    ok = await approved_pr(client, h, "RP-1")
    await client.post(f"{API}/requisitions/{ok['pr_id']}/purchase-order", headers=h,
                      json={"po_number": "RP-PO-1", "po_date": "2026-12-04", "vendor_name": "Lenovo",
                            "remarks": "Deliver to HQ"})
    xlsx = await client.get(f"{API}/reports/detailed?format=xlsx&q=RP-", headers=h)
    assert xlsx.status_code == 200 and "spreadsheetml" in xlsx.headers["content-type"]
    assert "attachment" in xlsx.headers["content-disposition"]
    wb = load_workbook(io.BytesIO(xlsx.content))
    assert wb.sheetnames == ["PR-PO Summary", "Items"]
    summary = list(wb["PR-PO Summary"].values)
    assert summary[0][:2] == ("Subject", "PR Number") and summary[1][1] == "RP-1" and summary[1][5] == "RP-PO-1"
    assert "Deliver to HQ" in summary[1][-1]
    assert list(wb["Items"].values)[1][3] == ITEM["description"]
    pdf = await client.get(f"{API}/reports/summary?format=pdf&q=RP-", headers=h)
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF")
    one = await client.get(f"{API}/requisitions/{ok['pr_id']}/report?format=pdf", headers=h)
    assert one.status_code == 200 and one.content.startswith(b"%PDF") and "RP-1-details.pdf" in \
        one.headers["content-disposition"]
    one_x = await client.get(f"{API}/requisitions/{ok['pr_id']}/report?format=xlsx", headers=h)
    assert one_x.status_code == 200
    bad = await client.get(f"{API}/reports/everything?format=xlsx", headers=h)
    assert bad.status_code == 422
    audit = (await client.get(f"{API}/audit?limit=100", headers=h)).json()
    assert any(e["action"] == "report.exported" for e in audit["items"])


async def test_upload_rejects_non_pdf_and_oversize(client, tenant):
    h = tenant["headers"]
    pr = (await client.post(f"{API}/requisitions", headers=h, json=pr_body("PR-UP"))).json()
    url = f"{API}/requisitions/{pr['pr_id']}/upload-quote"
    assert (await client.post(url, headers=h, files={"file": ("q.pdf", b"<script>", "application/pdf")})).status_code == 400
    big = PDF + b"0" * (1024 * 1024)
    assert (await client.post(url, headers=h, files={"file": ("b.pdf", big, "application/pdf")})).status_code == 400
    assert (await client.post(url, headers=h, files={"file": ("e.pdf", b"", "application/pdf")})).status_code == 400


async def test_database_enforces_po_rules(client, env, tenant):
    """Referential integrity and the date rule hold even if the application is bypassed."""
    h, tid = tenant["headers"], tenant["tenant_id"]
    ok = await approved_pr(client, h, "DB-1")
    conn = await asyncpg.connect(env.db.app_dsn)
    try:
        async with conn.transaction():
            await conn.execute("SELECT set_config('app.current_tenant', $1, true)", str(tid))
            insert = ("INSERT INTO purchase_orders (tenant_id, po_id, pr_id, pr_date, po_number, po_date, vendor_name,"
                      " created_by) VALUES ($1, $2, $3, $4::date, $5, $6::date, 'V', $2)")
            for args, error in [((uuid.uuid4(), "2026-12-01", "X1", "2026-12-02"), asyncpg.ForeignKeyViolationError),
                                ((uuid.UUID(ok["pr_id"]), "2026-12-01", "X2", "2026-11-01"),
                                 asyncpg.CheckViolationError)]:
                try:
                    async with conn.transaction():
                        await conn.execute(insert, tid, uuid.uuid4(), args[0], date.fromisoformat(args[1]),
                                           args[2], date.fromisoformat(args[3]))
                    raise AssertionError("insert should have failed")
                except error:
                    pass
    finally:
        await conn.close()
