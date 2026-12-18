"""Operator bootstrap from the command line (password read from stdin / prompt, never argv).

    python -m app.cli create-operator --username alice --role admin --display-name "Alice"
"""

from __future__ import annotations

import argparse
import asyncio
import getpass
import sys

from sqlalchemy.ext.asyncio import create_async_engine

from app.core.settings import get_settings
from app.services.operators import OperatorService


async def _create(args: argparse.Namespace) -> int:
    settings = get_settings()
    password = sys.stdin.readline().rstrip("\n") if not sys.stdin.isatty() else getpass.getpass("Password: ")
    engine = create_async_engine(settings.database_url)
    try:
        svc = OperatorService(engine, max_failed=settings.max_failed_logins, lockout_minutes=settings.lockout_minutes)
        op = await svc.create(None, username=args.username, display_name=args.display_name or args.username,
                              email=args.email, role=args.role, password=password)
        print(f"Created {op['role']} '{op['username']}'")
        return 0
    finally:
        await engine.dispose()


def main() -> int:
    parser = argparse.ArgumentParser(prog="myeye")
    sub = parser.add_subparsers(dest="cmd", required=True)
    create = sub.add_parser("create-operator")
    create.add_argument("--username", required=True)
    create.add_argument("--role", choices=["viewer", "operator", "admin"], required=True)
    create.add_argument("--display-name")
    create.add_argument("--email")
    args = parser.parse_args()
    return asyncio.run(_create(args))


if __name__ == "__main__":
    sys.exit(main())
