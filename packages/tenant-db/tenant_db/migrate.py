"""Minimal forward-only SQL migration runner.

    python -m tenant_db.migrate --dir services/inventory-service/migrations

Reads DATABASE_URL from the environment unless ``--dsn`` is given. Applies ``*.sql`` files in
lexical order, each in its own transaction, recording them in ``schema_migrations``.
"""

from __future__ import annotations

import argparse
import asyncio
import os
import re
from pathlib import Path

import asyncpg


def to_asyncpg_dsn(url: str) -> str:
    return url.replace("postgresql+asyncpg://", "postgresql://", 1)


_DOLLAR_TAG = re.compile(r"\$[A-Za-z_][A-Za-z0-9_]*\$|\$\$")


def split_sql_statements(sql: str) -> list[str]:
    """Split a SQL script into single statements.

    Each statement is sent on its own because Citus refuses several utility (DDL)
    commands in one query string. Quotes, dollar-quoted bodies (DO blocks, functions)
    and comments are respected so semicolons inside them do not split.
    """
    statements: list[str] = []
    buf: list[str] = []
    i, n = 0, len(sql)
    while i < n:
        ch = sql[i]
        if sql.startswith("--", i):
            end = sql.find("\n", i)
            end = n if end == -1 else end
            buf.append(sql[i:end])
            i = end
        elif sql.startswith("/*", i):
            end = sql.find("*/", i + 2)
            end = n if end == -1 else end + 2
            buf.append(sql[i:end])
            i = end
        elif ch in ("'", '"'):
            end = i + 1
            while end < n:
                if sql[end] == ch:
                    if end + 1 < n and sql[end + 1] == ch:  # escaped '' or ""
                        end += 2
                        continue
                    break
                end += 1
            buf.append(sql[i:end + 1])
            i = end + 1
        elif ch == "$" and (m := _DOLLAR_TAG.match(sql, i)):
            tag = m.group(0)
            end = sql.find(tag, m.end())
            end = n if end == -1 else end + len(tag)
            buf.append(sql[i:end])
            i = end
        elif ch == ";":
            statements.append("".join(buf))
            buf = []
            i += 1
        else:
            buf.append(ch)
            i += 1
    statements.append("".join(buf))
    return [s.strip() for s in statements if _has_code(s)]


def _has_code(statement: str) -> bool:
    without_comments = re.sub(r"--[^\n]*|/\*.*?\*/", "", statement, flags=re.S)
    return bool(without_comments.strip())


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
                for statement in split_sql_statements(path.read_text()):
                    await conn.execute(statement)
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
