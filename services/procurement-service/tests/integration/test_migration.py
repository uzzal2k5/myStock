"""Migration 002 moves existing PR/PO records into the new tables without losing anything."""

import json
import os
import secrets
import shutil
import tempfile
import uuid
from pathlib import Path

import asyncpg
from tenant_db.migrate import apply_migrations, to_asyncpg_dsn
from tenant_db.testing import ADMIN_URL_ENV, DEFAULT_ADMIN_URL, TestDatabase, drop_test_database

from ..conftest import MIGRATIONS


async def _empty_db() -> TestDatabase:
    suffix = secrets.token_hex(4)
    db = TestDatabase(name=f"procmig_test_{suffix}", role=f"procmig_app_{suffix}", password=secrets.token_urlsafe(16),
                      admin_url=os.environ.get(ADMIN_URL_ENV, DEFAULT_ADMIN_URL))
    conn = await asyncpg.connect(to_asyncpg_dsn(db.admin_url))
    try:
        await conn.execute(f'CREATE ROLE "{db.role}" LOGIN NOSUPERUSER NOBYPASSRLS PASSWORD $${db.password}$$')
        await conn.execute(f'CREATE DATABASE "{db.name}" OWNER "{db.role}"')
    finally:
        await conn.close()
    return db


OLD = ("INSERT INTO procurement_records (tenant_id, pr_po_id, record_type, reference_number, vendor_name, currency,"
       " total_amount, status, line_items, status_history, notes, created_by, converted_at, converted_asset_ids,"
       " created_at) VALUES ($1,$2,$3,$4,$5,'USD',$6,$7,$8::jsonb,$9::jsonb,$10,$11,$12,$13::jsonb,"
       " '2026-11-20T09:00:00Z')")


async def test_existing_records_are_migrated():
    db = await _empty_db()
    first_only = Path(tempfile.mkdtemp())
    shutil.copy(MIGRATIONS / "001_create_procurement_tables.sql", first_only)
    t1, t2, actor = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    pr_id, po_id, po2_id = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    items = json.dumps([{"item_category": "laptop", "manufacturer": "Dell", "model": "Latitude 7450", "quantity": 3,
                         "unit_price": "1200.00"}, {"item_category": "service", "description": "Imaging", "quantity": 1,
                                                    "unit_price": "50.00"}])
    history = json.dumps([{"from": "draft", "to": "approved", "by": str(actor), "note": None,
                           "at": "2026-11-21T10:00:00+00:00"}])
    try:
        await apply_migrations(db.app_dsn, first_only)
        conn = await asyncpg.connect(db.app_dsn)
        try:
            for tid, rid, kind, ref, status, conv in [
                    (t1, pr_id, "PR", "PR-OLD-1", "approved", None),
                    (t1, po_id, "PO", "PO-OLD-1", "received", ["a1", "a2", "a3"]),
                    (t2, po2_id, "PO", "PO-OLD-1", "ordered", None)]:
                async with conn.transaction():
                    await conn.execute("SELECT set_config('app.current_tenant', $1, true)", str(tid))
                    await conn.execute(OLD, tid, rid, kind, ref, "Dell", 3650, status, items, history, "old note",
                                       actor, None, json.dumps(conv or []))
        finally:
            await conn.close()

        assert await apply_migrations(db.app_dsn, MIGRATIONS) == ["002_pr_po_redesign.sql", "003_audit_request_source.sql"]

        conn = await asyncpg.connect(db.app_dsn)
        try:
            assert await conn.fetchval("SELECT count(*) FROM purchase_requisitions") == 0  # RLS still forced
            async with conn.transaction():
                await conn.execute("SELECT set_config('app.current_tenant', $1, true)", str(t1))
                prs = {r["pr_number"]: r for r in await conn.fetch("SELECT * FROM purchase_requisitions")}
                assert set(prs) == {"PR-OLD-1", f"MIG-{str(po_id)[:8]}-PO-OLD-1"}
                assert prs["PR-OLD-1"]["pr_id"] == pr_id and prs["PR-OLD-1"]["status"] == "approved"
                assert prs["PR-OLD-1"]["remarks"] == "old note" and prs["PR-OLD-1"]["raised_by_id"] == actor
                po = await conn.fetchrow("SELECT * FROM purchase_orders")
                assert po["po_id"] == po_id and po["po_number"] == "PO-OLD-1" and po["status"] == "completed"
                assert po["pr_id"] == prs[f"MIG-{str(po_id)[:8]}-PO-OLD-1"]["pr_id"]
                assert json.loads(po["converted_asset_ids"]) == ["a1", "a2", "a3"]
                rows = await conn.fetch("SELECT * FROM procurement_items WHERE pr_id = $1 ORDER BY line_no", po["pr_id"])
                assert [(r["description"], r["quantity"], r["status"], r["quantity_received"]) for r in rows] == [
                    ("Dell Latitude 7450", 3, "delivered", 3), ("Imaging", 1, "delivered", 1)]
                assert await conn.fetchval("SELECT count(*) FROM procurement_items WHERE pr_id = $1", pr_id) == 2
                audit = await conn.fetch("SELECT action FROM procurement_audit_log")
                assert sorted(a["action"] for a in audit).count("record.migrated") == 2
            async with conn.transaction():
                await conn.execute("SELECT set_config('app.current_tenant', $1, true)", str(t2))
                po2 = await conn.fetchrow("SELECT status, po_number FROM purchase_orders")
                assert dict(po2) == {"status": "po_issued", "po_number": "PO-OLD-1"}
                assert await conn.fetchval("SELECT count(*) FROM procurement_records_legacy") == 1
        finally:
            await conn.close()
    finally:
        shutil.rmtree(first_only, ignore_errors=True)
        await drop_test_database(db)
