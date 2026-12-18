"""Operator accounts: sign-in with lockout, and admin-managed create / update / deactivate."""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from common_errors import BadRequestError, ConflictError, NotFoundError, UnauthorizedError
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from app.core.security import hash_password, validate_password_policy, verify_password
from app.models.db.tables import operators
from app.models.rbac import Role
from app.services import audit

PUBLIC_FIELDS = ("id", "username", "display_name", "email", "role", "active", "last_login_at", "created_at",
                 "locked_until")


def public(row: Any) -> dict[str, Any]:
    return {k: row[k] for k in PUBLIC_FIELDS}


class OperatorService:
    def __init__(self, engine: AsyncEngine, *, max_failed: int, lockout_minutes: int):
        self.engine = engine
        self.max_failed = max_failed
        self.lockout = timedelta(minutes=lockout_minutes)

    async def authenticate(self, username: str, password: str) -> dict[str, Any]:
        """Checks the password; failures are audited and counted (committed before raising)."""
        now = datetime.now(timezone.utc)
        username = username.strip().lower()
        error: str | None = None
        async with self.engine.begin() as conn:
            row = (await conn.execute(select(operators).where(operators.c.username == username)
                                      .with_for_update())).mappings().first()
            ok = await verify_password(password, row["password_hash"] if row else None)
            if row is None or not row["active"]:
                error = "Invalid username or password"
                reason = "unknown user" if row is None else "inactive"
                await audit.record(conn, actor=username or "-", action="auth.login", outcome="failure",
                                   detail={"reason": reason})
            elif row["locked_until"] and row["locked_until"] > now:
                error = "Account temporarily locked after repeated failed sign-ins"
                await audit.record(conn, actor=username, action="auth.login", outcome="failure",
                                   detail={"reason": "locked"})
            elif not ok:
                error = "Invalid username or password"
                failed = row["failed_attempts"] + 1
                locked = now + self.lockout if failed >= self.max_failed else None
                await conn.execute(update(operators).where(operators.c.id == row["id"]).values(
                    failed_attempts=0 if locked else failed, locked_until=locked))
                await audit.record(conn, actor=username, action="auth.login", outcome="failure",
                                   detail={"reason": "bad password", "locked": bool(locked)})
            else:
                await conn.execute(update(operators).where(operators.c.id == row["id"]).values(
                    failed_attempts=0, locked_until=None, last_login_at=now))
                await audit.record(conn, actor=username, actor_role=row["role"], action="auth.login")
        if error or row is None:
            raise UnauthorizedError(error or "Invalid username or password")
        return dict(row)

    async def get(self, operator_id: uuid.UUID) -> dict[str, Any] | None:
        async with self.engine.connect() as conn:
            row = (await conn.execute(select(operators).where(operators.c.id == operator_id))).mappings().first()
            return dict(row) if row else None

    async def list(self) -> list[dict[str, Any]]:
        async with self.engine.connect() as conn:
            rows = (await conn.execute(select(operators).order_by(operators.c.username))).mappings().all()
            return [public(r) for r in rows]

    async def count(self) -> int:
        async with self.engine.connect() as conn:
            return (await conn.execute(select(func.count()).select_from(operators))).scalar_one()

    async def create(self, actor: dict[str, Any] | None, *, username: str, display_name: str,
                     email: str | None, role: str, password: str) -> dict[str, Any]:
        validate_password_policy(password)
        Role(role)
        now = datetime.now(timezone.utc)
        values = dict(id=uuid.uuid4(), username=username.strip().lower(), display_name=display_name.strip(),
                      email=email, role=role, password_hash=await hash_password(password), active=True,
                      token_version=1, failed_attempts=0, created_at=now, updated_at=now)
        try:
            async with self.engine.begin() as conn:
                await conn.execute(operators.insert().values(**values))
                await audit.record(conn, actor=actor["username"] if actor else "bootstrap",
                                   actor_role=actor["role"] if actor else None, action="operator.create",
                                   target=values["username"], detail={"role": role})
        except IntegrityError as exc:
            raise ConflictError("An operator with this username already exists") from exc
        return public(values | {"last_login_at": None, "locked_until": None})

    async def update(self, actor: dict[str, Any], operator_id: uuid.UUID, changes: dict[str, Any]) -> dict[str, Any]:
        async with self.engine.begin() as conn:
            row = (await conn.execute(select(operators).where(operators.c.id == operator_id)
                                      .with_for_update())).mappings().first()
            if row is None:
                raise NotFoundError("Operator not found")
            values: dict[str, Any] = {}
            revoke = False
            for key in ("display_name", "email"):
                if changes.get(key) is not None:
                    values[key] = changes[key]
            if changes.get("role") is not None and changes["role"] != row["role"]:
                values["role"] = Role(changes["role"]).value
                revoke = True
            if changes.get("active") is not None and changes["active"] != row["active"]:
                if row["id"] == actor["id"] and not changes["active"]:
                    raise BadRequestError("You cannot deactivate your own account")
                values["active"] = bool(changes["active"])
                revoke = True
            if changes.get("password"):
                validate_password_policy(changes["password"])
                values["password_hash"] = await hash_password(changes["password"])
                values["failed_attempts"], values["locked_until"] = 0, None
                revoke = True
            if changes.get("unlock"):
                values["failed_attempts"], values["locked_until"] = 0, None
            if not values:
                return public(row)
            losing_admin = row["role"] == Role.ADMIN and row["active"] and (
                values.get("role", Role.ADMIN) != Role.ADMIN or values.get("active") is False)
            if losing_admin:
                admins = (await conn.execute(select(func.count()).select_from(operators).where(
                    operators.c.role == Role.ADMIN, operators.c.active.is_(True)))).scalar_one()
                if admins <= 1:
                    raise BadRequestError("myEye must keep at least one active admin")
            if revoke:
                values["token_version"] = row["token_version"] + 1
            values["updated_at"] = datetime.now(timezone.utc)
            await conn.execute(update(operators).where(operators.c.id == operator_id).values(**values))
            changed = sorted(k for k in values if k not in {"updated_at", "token_version", "password_hash",
                                                            "failed_attempts", "locked_until"})
            await audit.record(conn, actor=actor["username"], actor_role=actor["role"], action="operator.update",
                               target=row["username"],
                               detail={"changed": changed + (["password"] if "password_hash" in values else []),
                                       "role": values.get("role"), "active": values.get("active"),
                                       "sessions_revoked": revoke})
            return public(dict(row) | values)

    async def change_own_password(self, actor: dict[str, Any], current: str, new: str) -> None:
        if not await verify_password(current, actor["password_hash"]):
            raise BadRequestError("Current password is incorrect")
        validate_password_policy(new)
        async with self.engine.begin() as conn:
            await conn.execute(update(operators).where(operators.c.id == actor["id"]).values(
                password_hash=await hash_password(new), token_version=actor["token_version"] + 1,
                updated_at=datetime.now(timezone.utc)))
            await audit.record(conn, actor=actor["username"], actor_role=actor["role"], action="operator.password")

    async def logout(self, actor: dict[str, Any]) -> None:
        """Signs the operator out everywhere by bumping the token version."""
        async with self.engine.begin() as conn:
            await conn.execute(update(operators).where(operators.c.id == actor["id"]).values(
                token_version=operators.c.token_version + 1))
            await audit.record(conn, actor=actor["username"], actor_role=actor["role"], action="auth.logout")

    async def bootstrap(self, username: str | None, password: str | None) -> bool:
        if not username or not password or await self.count() > 0:
            return False
        await self.create(None, username=username, display_name="myEye administrator", email=None,
                          role=Role.ADMIN, password=password)
        return True
