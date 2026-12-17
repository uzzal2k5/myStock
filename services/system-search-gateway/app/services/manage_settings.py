"""Dynamic runtime settings (FR-ADM-02): upsert with encryption + immediate Redis cache bust.

Access rules (checked here, on top of the route's ``settings:*`` permission):

* AD, LDAP, SSO, global SMTP and IMAP (``ADMIN_CATEGORIES``) are read and changed by Tenant
  Administrators only.
* ``user_smtp.<user_id>`` belongs to that user and is changed only through the "my SMTP" calls,
  and only while the tenant allows personal SMTP (``smtp.allow_user_override = true``).
* Every change writes a ``config_audit_log`` row in the same transaction. Secret values never
  reach the audit log.
"""

from __future__ import annotations

import uuid
from typing import Any, Callable, Protocol

from common_errors import BadRequestError, NotFoundError, PermissionDeniedError
from dynamic_config import SettingsCipher, user_smtp_category

from app.models.config_audit import Actor, ConfigAuditEntry
from app.models.setting_rules import (
    MASK,
    NAME_RE,
    USER_SMTP_KEYS,
    SettingRuleViolation,
    is_admin_category,
    is_secret_key,
    is_user_category,
    schema_field,
    validate_setting,
)
from app.models.tenant_setting import TenantSetting
from app.services.repositories.interfaces import SystemUnitOfWork

SECRET_CHANGED = "(secret changed)"
ADMIN_ONLY = "Only a Tenant Administrator can view or change {category} settings"


class CacheInvalidator(Protocol):
    async def invalidate(self, tenant_id: uuid.UUID, category: str) -> None: ...


class SettingsEvents(Protocol):
    async def settings_changed(self, tenant_id: uuid.UUID, category: str, key: str) -> None: ...


class SettingsAdministration:
    def __init__(self, uow_factory: Callable[[uuid.UUID], SystemUnitOfWork], cipher: SettingsCipher,
                 cache: CacheInvalidator, events: SettingsEvents):
        self.uow_factory = uow_factory
        self.cipher = cipher
        self.cache = cache
        self.events = events

    # ---- guards ----------------------------------------------------------------------------
    @staticmethod
    def _guard(category: str, actor: Actor) -> None:
        if is_user_category(category):
            raise PermissionDeniedError("Personal SMTP settings are changed from My SMTP settings only")
        if is_admin_category(category) and not actor.is_tenant_admin:
            raise PermissionDeniedError(ADMIN_ONLY.format(category=category))

    @staticmethod
    def visible_to(actor: Actor, category: str) -> bool:
        if is_user_category(category):
            return False  # personal overrides are never listed, not even to admins
        return actor.is_tenant_admin or not is_admin_category(category)

    def _validate(self, category: str, key: str, value: str, is_secret: bool) -> None:
        try:
            validate_setting(category, key, value, is_secret)
        except SettingRuleViolation as exc:
            raise BadRequestError(str(exc)) from exc

    @staticmethod
    def _change(old: TenantSetting | None, new_value: str | None, secret: bool) -> dict[str, Any]:
        if secret or (old is not None and old.is_secret):
            return {"from": MASK if old else None, "to": SECRET_CHANGED if new_value is not None else None}
        return {"from": old.config_value if old else None, "to": new_value}

    async def _bust(self, tenant_id: uuid.UUID, category: str, keys: list[str]) -> None:
        await self.cache.invalidate(tenant_id, category)
        for key in keys:
            await self.events.settings_changed(tenant_id, category, key)

    # ---- tenant settings -------------------------------------------------------------------
    async def list(self, tenant_id: uuid.UUID, category: str | None, actor: Actor) -> list[TenantSetting]:
        if category:
            self._guard(category, actor)
        async with self.uow_factory(tenant_id) as uow:
            items = await uow.settings.list(category)
        return [s for s in items if self.visible_to(actor, s.category)]

    async def upsert(self, tenant_id: uuid.UUID, category: str, key: str, value: str, is_secret: bool,
                     actor: Actor) -> TenantSetting:
        self._guard(category, actor)
        if self._schema_ok(category, key) and is_secret_key(category, key):
            is_secret = True  # schema secrets are always encrypted, whatever the client sent
        self._validate(category, key, value, is_secret)
        stored = self.cipher.encrypt(value) if is_secret else value
        async with self.uow_factory(tenant_id) as uow:
            old = await uow.settings.get(category, key)
            setting = await uow.settings.upsert(TenantSetting(
                tenant_id=tenant_id, category=category, config_key=key, config_value=stored,
                is_secret=is_secret, updated_by=actor.user_id))
            await uow.audit.append(ConfigAuditEntry(
                tenant_id=tenant_id, action="settings.updated", category=category,
                changes={key: self._change(old, value, is_secret)}, actor_id=actor.user_id,
                actor_email=actor.email))
        await self._bust(tenant_id, category, [key])
        return setting

    @staticmethod
    def _schema_ok(category: str, key: str) -> bool:
        try:
            is_secret_key(category, key)
            return True
        except SettingRuleViolation:
            return False  # validate_setting reports the problem

    async def update_category(self, tenant_id: uuid.UUID, category: str, values: dict[str, str],
                              remove: list[str], actor: Actor) -> list[TenantSetting]:
        """Save a whole settings form at once (one transaction, one audit entry).

        A secret field sent as an empty string keeps its stored value, so forms never need to
        show or resend secrets. Keys in ``remove`` are deleted.
        """
        self._guard(category, actor)
        return await self._save_category(tenant_id, category, values, remove, actor, "settings.updated")

    async def _save_category(self, tenant_id: uuid.UUID, category: str, values: dict[str, str],
                             remove: list[str], actor: Actor, action: str) -> list[TenantSetting]:
        if not values and not remove:
            raise BadRequestError("Nothing to save")
        if set(values) & set(remove):
            raise BadRequestError("A key cannot be both set and removed")
        prepared: list[tuple[str, str, bool]] = []
        for key, raw in values.items():
            value = raw.strip()
            secret = is_secret_key(category, key) if self._schema_ok(category, key) else False
            if secret and value == "":
                continue  # keep the stored secret
            if value == "":
                remove = [*remove, key]
                continue
            self._validate(category, key, value, secret)
            prepared.append((key, value, secret))
        for key in remove:
            self._validate_name(category, key)

        changes: dict[str, Any] = {}
        async with self.uow_factory(tenant_id) as uow:
            for key, value, secret in prepared:
                old = await uow.settings.get(category, key)
                if old is not None and not secret and not old.is_secret and old.config_value == value:
                    continue
                stored = self.cipher.encrypt(value) if secret else value
                await uow.settings.upsert(TenantSetting(
                    tenant_id=tenant_id, category=category, config_key=key, config_value=stored,
                    is_secret=secret, updated_by=actor.user_id))
                changes[key] = self._change(old, value, secret)
            for key in remove:
                old = await uow.settings.get(category, key)
                if old is not None and await uow.settings.delete(category, key):
                    changes[key] = self._change(old, None, old.is_secret)
            if changes:
                await uow.audit.append(ConfigAuditEntry(
                    tenant_id=tenant_id, action=action, category=category, changes=changes,
                    actor_id=actor.user_id, actor_email=actor.email))
            items = await uow.settings.list(category)
        if changes:
            await self._bust(tenant_id, category, list(changes))
        return items

    @staticmethod
    def _validate_name(category: str, key: str) -> None:
        try:
            if not NAME_RE.match(key):
                raise SettingRuleViolation("config_key must match [a-z0-9_.-] (max 100)")
            schema_field(category, key)
        except SettingRuleViolation as exc:
            raise BadRequestError(str(exc)) from exc

    async def delete(self, tenant_id: uuid.UUID, category: str, key: str, actor: Actor) -> None:
        self._guard(category, actor)
        async with self.uow_factory(tenant_id) as uow:
            old = await uow.settings.get(category, key)
            if old is None or not await uow.settings.delete(category, key):
                raise NotFoundError("Setting not found")
            await uow.audit.append(ConfigAuditEntry(
                tenant_id=tenant_id, action="settings.deleted", category=category,
                changes={key: self._change(old, None, old.is_secret)}, actor_id=actor.user_id,
                actor_email=actor.email))
        await self._bust(tenant_id, category, [key])

    async def audit_log(self, tenant_id: uuid.UUID, offset: int, limit: int, category: str | None,
                        actor: Actor) -> tuple[list[ConfigAuditEntry], int]:
        if not actor.is_tenant_admin:
            raise PermissionDeniedError("Only a Tenant Administrator can view the configuration audit log")
        async with self.uow_factory(tenant_id) as uow:
            return await uow.audit.list(offset, limit, {"category": category})

    # ---- personal SMTP override -------------------------------------------------------------
    async def user_smtp_allowed(self, tenant_id: uuid.UUID) -> bool:
        async with self.uow_factory(tenant_id) as uow:
            flag = await uow.settings.get("smtp", "allow_user_override")
        return bool(flag) and flag.config_value.lower() == "true"

    async def my_smtp(self, tenant_id: uuid.UUID, actor: Actor) -> tuple[bool, list[TenantSetting]]:
        allowed = await self.user_smtp_allowed(tenant_id)
        async with self.uow_factory(tenant_id) as uow:
            items = await uow.settings.list(user_smtp_category(actor.user_id))
        return allowed, items

    async def save_my_smtp(self, tenant_id: uuid.UUID, values: dict[str, str], actor: Actor) -> list[TenantSetting]:
        if not await self.user_smtp_allowed(tenant_id):
            raise PermissionDeniedError("Your Tenant Administrator has not enabled personal SMTP settings")
        unknown = set(values) - set(USER_SMTP_KEYS)
        if unknown:
            raise BadRequestError("Unknown SMTP settings: " + ", ".join(sorted(unknown)))
        category = user_smtp_category(actor.user_id)
        async with self.uow_factory(tenant_id) as uow:
            existing = {s.config_key for s in await uow.settings.list(category)}
        missing = [k for k in ("host", "from_address") if not values.get(k, "").strip() and k not in existing]
        if missing:
            raise BadRequestError("Personal SMTP needs " + " and ".join(missing))
        return await self._save_category(tenant_id, category, values, [], actor, "user_smtp.updated")

    async def delete_my_smtp(self, tenant_id: uuid.UUID, actor: Actor) -> None:
        category = user_smtp_category(actor.user_id)
        async with self.uow_factory(tenant_id) as uow:
            items = await uow.settings.list(category)
            for s in items:
                await uow.settings.delete(category, s.config_key)
            if items:
                await uow.audit.append(ConfigAuditEntry(
                    tenant_id=tenant_id, action="user_smtp.deleted", category=category,
                    changes={s.config_key: self._change(s, None, s.is_secret) for s in items},
                    actor_id=actor.user_id, actor_email=actor.email))
        if items:
            await self._bust(tenant_id, category, [s.config_key for s in items])

    # ---- internal API -----------------------------------------------------------------------
    async def raw_category(self, tenant_id: uuid.UUID, category: str) -> dict[str, dict]:
        """Internal API payload: secrets remain ciphertext (decrypted only by the consumer)."""
        async with self.uow_factory(tenant_id) as uow:
            items = await uow.settings.list(category)
        return {s.config_key: {"value": s.config_value, "is_secret": s.is_secret} for s in items}
