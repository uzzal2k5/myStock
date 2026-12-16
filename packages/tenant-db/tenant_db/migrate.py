"""Minimal forward-only SQL migration runner.

    python -m tenant_db.migrate --dir services/inventory-service/migrations

Reads DATABASE_URL from the environment unless ``--dsn`` is given. Applies ``*.sql`` files in
lexical order, each in its own transaction, recording them in ``schema_migrations``.
"""

from __future__ import annotations

import argparse
import asyncio
import os
from pathlib import Path

import asyncpg


def to_asyncpg_dsn(url: str) -> str:
    return url.replace("postgresql+asyncpg://", "postgresql://", 1)


async def apply_migrations(dsn: str, directory: str | Path) -> list[str]:
    conn = await asyncpg.connect(to_asyncpg_dsn(dsn))
    applied: list[str] = []
    try:
        await conn.execute(
            "CREATE TABLE IF NOT EXISTS schema_migrations ("
            " version TEXT PRIMARY KEY, applied_at TIMESTAMPTZ NOT NULL DEFAULT NOW())"
        )
        done = {r["version"] for r in await conn.fetch("SELECT version FROM schema_migrations")}
        for path in sorted(Path(directory).glob("*.sql")):
            if path.name in done:
                continue
            async with conn.transaction():
                await conn.execute(path.read_text())
                await conn.execute("INSERT INTO schema_migrations(version) VALUES ($1)", path.name)
            applied.append(path.name)
    finally:
        await conn.close()
    return applied


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dir", required=True)
    parser.add_argument("--dsn", default=os.environ.get("MIGRATIONS_DATABASE_URL") or os.environ.get("DATABASE_URL"))
    args = parser.parse_args()
    if not args.dsn:
        raise SystemExit("DATABASE_URL (or --dsn) is required")
    applied = asyncio.run(apply_migrations(args.dsn, args.dir))
    print(f"applied {len(applied)} migration(s): {', '.join(applied) or '-'}")


if __name__ == "__main__":
    main()
