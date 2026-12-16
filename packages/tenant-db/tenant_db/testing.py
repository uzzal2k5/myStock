"""Test helpers: throwaway PostgreSQL databases owned by a NON-superuser role.

Superusers bypass Row-Level Security, so integration tests connect as a dedicated
non-superuser application role that owns the tables (RLS is FORCEd for owners in migrations).
"""

from __future__ import annotations

import os
import secrets
from dataclasses import dataclass
from urllib.parse import urlparse, urlunparse

import asyncpg

from .migrate import apply_migrations, to_asyncpg_dsn

ADMIN_URL_ENV = "TEST_ADMIN_DATABASE_URL"
DEFAULT_ADMIN_URL = "postgresql://postgres:postgres@localhost:5432/postgres"


@dataclass
class TestDatabase:
    name: str
    role: str
    password: str
    admin_url: str

    def _with(self, user: str, password: str, db: str) -> urlparse:
        parsed = urlparse(to_asyncpg_dsn(self.admin_url))
        netloc = f"{user}:{password}@{parsed.hostname}:{parsed.port or 5432}"
        return parsed._replace(netloc=netloc, path=f"/{db}")

    @property
    def app_dsn(self) -> str:
        return urlunparse(self._with(self.role, self.password, self.name))

    @property
    def app_sqlalchemy_url(self) -> str:
        return self.app_dsn.replace("postgresql://", "postgresql+asyncpg://", 1)


async def create_test_database(prefix: str, migrations_dir: str) -> TestDatabase:
    admin_url = os.environ.get(ADMIN_URL_ENV, DEFAULT_ADMIN_URL)
    suffix = secrets.token_hex(4)
    db = TestDatabase(
        name=f"{prefix}_test_{suffix}",
        role=f"{prefix}_app_{suffix}",
        password=secrets.token_urlsafe(16),
        admin_url=admin_url,
    )
    conn = await asyncpg.connect(to_asyncpg_dsn(admin_url))
    try:
        await conn.execute(f'CREATE ROLE "{db.role}" LOGIN NOSUPERUSER NOBYPASSRLS PASSWORD $${db.password}$$')
        await conn.execute(f'CREATE DATABASE "{db.name}" OWNER "{db.role}"')
    finally:
        await conn.close()
    await apply_migrations(db.app_dsn, migrations_dir)
    return db


async def drop_test_database(db: TestDatabase) -> None:
    conn = await asyncpg.connect(to_asyncpg_dsn(db.admin_url))
    try:
        await conn.execute(f'DROP DATABASE IF EXISTS "{db.name}" WITH (FORCE)')
        await conn.execute(f'DROP ROLE IF EXISTS "{db.role}"')
    finally:
        await conn.close()
