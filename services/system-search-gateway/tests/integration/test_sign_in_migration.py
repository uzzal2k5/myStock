"""Migrations 003/004: one SSO provider per tenant (plain keys) and at most one enabled sign-in method."""

import shutil
import uuid

import asyncpg
from tenant_db.migrate import apply_migrations
from tenant_db.testing import create_test_database, drop_test_database

from ..conftest import MIGRATIONS


async def _rows(conn, tid):
    async with conn.transaction():
        await conn.execute("SELECT set_config('app.current_tenant', $1, true)", str(tid))
        rows = await conn.fetch("SELECT category, config_key, config_value FROM tenant_settings")
    return {(r["category"], r["config_key"]): r["config_value"] for r in rows}


async def test_migration_keeps_one_sso_provider_and_one_enabled_method(tmp_path):
    for name in ("001_create_tenant_settings.sql", "002_config_audit_log.sql"):
        shutil.copy(MIGRATIONS / name, tmp_path)
    db = await create_test_database("sysmig", str(tmp_path))
    a, b = uuid.uuid4(), uuid.uuid4()
    legacy = {
        a: [("auth_sso", "azure.client_id", "az"), ("auth_sso", "azure.enabled", "false"),
            ("auth_sso", "okta.client_id", "ok"), ("auth_sso", "okta.enabled", "true"),
            ("auth_sso", "okta.token_endpoint", "https://ok/token"), ("auth_ad", "enabled", "true"),
            ("auth_ldap", "enabled", "true")],
        b: [("auth_sso", "google.client_id", "g"), ("auth_ldap", "enabled", "true"),
            ("auth_ldap", "jit_provision", "true"), ("auth_sso", "google.default_role_id", str(uuid.uuid4()))],
    }
    try:
        conn = await asyncpg.connect(db.app_dsn)
        try:
            for tid, rows in legacy.items():
                async with conn.transaction():
                    await conn.execute("SELECT set_config('app.current_tenant', $1, true)", str(tid))
                    for cat, key, value in rows:
                        await conn.execute(
                            "INSERT INTO tenant_settings(tenant_id, setting_id, category, config_key, config_value) "
                            "VALUES ($1, $2, $3, $4, $5)", tid, uuid.uuid4(), cat, key, value)
        finally:
            await conn.close()

        shutil.copy(MIGRATIONS / "003_single_sign_in_method.sql", tmp_path)
        # 004: the "create users on first sign-in" option and its role are gone
        shutil.copy(MIGRATIONS / "004_remove_sign_in_auto_create.sql", tmp_path)
        await apply_migrations(db.app_dsn, str(tmp_path))

        conn = await asyncpg.connect(db.app_dsn)
        try:
            ra, rb = await _rows(conn, a), await _rows(conn, b)
            assert await conn.fetchval("SELECT count(*) FROM tenant_settings") == 0  # RLS forced again
        finally:
            await conn.close()
        assert {k: v for k, v in ra.items() if k[0] == "auth_sso"} == {
            ("auth_sso", "provider"): "okta", ("auth_sso", "client_id"): "ok",
            ("auth_sso", "enabled"): "false", ("auth_sso", "token_endpoint"): "https://ok/token"}
        # AD wins over LDAP and SSO
        assert ra[("auth_ad", "enabled")] == "true" and ra[("auth_ldap", "enabled")] == "false"
        assert rb == {("auth_sso", "provider"): "google", ("auth_sso", "client_id"): "g",
                      ("auth_ldap", "enabled"): "true"}
    finally:
        await drop_test_database(db)
