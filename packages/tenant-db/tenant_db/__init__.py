"""Tenant-scoped database access for PostgreSQL / Citus with Row-Level Security.

Every request transaction runs ``SELECT set_config('app.current_tenant', :tid, true)``
(the parameterised form of ``SET LOCAL``) before any query, so RLS policies of the form::

    USING (tenant_id = NULLIF(current_setting('app.current_tenant', true), '')::uuid)

restrict every statement to the caller's tenant even if application code forgets a filter.
"""

from __future__ import annotations

import math
import uuid
from contextlib import asynccontextmanager
from typing import Any, AsyncIterator

from fastapi import Query
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.sql import Select

SET_TENANT_SQL = text("SELECT set_config('app.current_tenant', :tenant_id, true)")


class Database:
    def __init__(self, url: str, *, pool_size: int = 10, max_overflow: int = 10, echo: bool = False):
        kwargs: dict[str, Any] = {"echo": echo, "pool_pre_ping": True}
        if not url.startswith("sqlite"):
            kwargs.update(pool_size=pool_size, max_overflow=max_overflow)
        self.engine: AsyncEngine = create_async_engine(url, **kwargs)
        self.sessionmaker = async_sessionmaker(self.engine, expire_on_commit=False, class_=AsyncSession)

    @asynccontextmanager
    async def tenant_session(self, tenant_id: uuid.UUID | str) -> AsyncIterator[AsyncSession]:
        """Open a transaction bound to one tenant. Commits on success, rolls back on error."""
        tid = str(uuid.UUID(str(tenant_id)))  # validate; never interpolate raw input
        async with self.sessionmaker() as session:
            async with session.begin():
                await session.execute(SET_TENANT_SQL, {"tenant_id": tid})
                yield session

    @asynccontextmanager
    async def system_session(self) -> AsyncIterator[AsyncSession]:
        """Transaction without a tenant (RLS returns zero tenant rows). Only for reference tables."""
        async with self.sessionmaker() as session:
            async with session.begin():
                yield session

    async def ping(self) -> bool:
        async with self.sessionmaker() as session:
            await session.execute(text("SELECT 1"))
        return True

    async def dispose(self) -> None:
        await self.engine.dispose()


class PageParams:
    def __init__(
        self,
        page: int = Query(1, ge=1, description="1-based page number"),
        limit: int = Query(25, ge=1, le=200, description="Page size"),
    ):
        self.page = page
        self.limit = limit

    @property
    def offset(self) -> int:
        return (self.page - 1) * self.limit


async def paginate(session: AsyncSession, stmt: Select, params: PageParams) -> tuple[list[Any], int]:
    total = await session.scalar(select(func.count()).select_from(stmt.order_by(None).subquery()))
    rows = (await session.scalars(stmt.offset(params.offset).limit(params.limit))).all()
    return list(rows), int(total or 0)


def page_envelope(items: list[Any], total: int, params: PageParams) -> dict[str, Any]:
    return {
        "items": items,
        "total": total,
        "page": params.page,
        "limit": params.limit,
        "pages": math.ceil(total / params.limit) if total else 0,
    }


__all__ = ["Database", "PageParams", "SET_TENANT_SQL", "page_envelope", "paginate"]
