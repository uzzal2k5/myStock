import os

import asyncpg
from sqlalchemy import text

from tenant_db import Database, PageParams, page_envelope
from tenant_db.testing import create_test_database, drop_test_database


async def test_tenant_session_sets_rls_context(tmp_path):
    (tmp_path / "001.sql").write_text("CREATE TABLE t (id int)")
    db = await create_test_database("pkg", str(tmp_path))
    try:
        database = Database(db.app_sqlalchemy_url)
        tid = "98a2f1c0-1234-4abc-9def-001122334455"
        async with database.tenant_session(tid) as s:
            assert (await s.execute(text("SELECT current_setting('app.current_tenant', true)"))).scalar() == tid
        async with database.system_session() as s:
            assert (await s.execute(text("SELECT current_setting('app.current_tenant', true)"))).scalar() in ("", None)
        assert await database.ping()
        await database.dispose()
        conn = await asyncpg.connect(db.app_dsn)
        assert await conn.fetchval("SELECT count(*) FROM schema_migrations") == 1
        await conn.close()
    finally:
        await drop_test_database(db)


def test_page_envelope():
    p = PageParams(page=2, limit=10)
    assert p.offset == 10
    assert page_envelope([1], 21, p) == {"items": [1], "total": 21, "page": 2, "limit": 10, "pages": 3}


def test_split_sql_statements_respects_quotes_and_dollar_bodies():
    from tenant_db.migrate import split_sql_statements

    sql = """
    -- comment; not a split
    CREATE TABLE a (v TEXT DEFAULT 'x;y');
    /* block; comment */
    DO $$ BEGIN PERFORM 1; PERFORM 2; END $$;
    CREATE FUNCTION f() RETURNS int AS $fn$ SELECT 1; $fn$ LANGUAGE sql;
    COMMENT ON TABLE a IS 'it''s; fine';
    """
    parts = split_sql_statements(sql)
    assert len(parts) == 4
    assert parts[0].endswith("DEFAULT 'x;y')")
    assert "DO $$ BEGIN PERFORM 1; PERFORM 2; END $$" in parts[1]
    assert "$fn$ SELECT 1; $fn$" in parts[2]
    assert parts[3] == "COMMENT ON TABLE a IS 'it''s; fine'"


def test_every_service_migration_splits_cleanly():
    from pathlib import Path

    from tenant_db.migrate import split_sql_statements

    root = Path(__file__).resolve().parents[3] / "services"
    files = sorted(root.glob("*/migrations/*.sql"))
    assert files
    for path in files:
        for statement in split_sql_statements(path.read_text()):
            assert statement.count("$$") % 2 == 0, (path, statement[:80])
