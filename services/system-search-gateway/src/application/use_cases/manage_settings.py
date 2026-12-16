"""Dynamic runtime settings (FR-ADM-02): upsert with encryption + immediate Redis cache bust."""

from __future__ import annotations

import uuid
from typing import Callable, Protocol

from common_errors import BadRequestError, NotFoundError
from dynamic_config import SettingsCipher

from ...domain.entities.tenant_setting import TenantSetting
from ...domain.repositories.interfaces import SystemUnitOfWork
from ...domain.value_objects.setting_rules import SettingRuleViolation, validate_setting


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

    async def list(self, tenant_id: uuid.UUID, category: str | None) -> list[TenantSetting]:
        async with self.uow_factory(tenant_id) as uow:
            return await uow.settings.list(category)

    async def upsert(self, tenant_id: uuid.UUID, category: str, key: str, value: str, is_secret: bool,
                     actor: uuid.UUID) -> TenantSetting:
        try:
            validate_setting(category, key, value, is_secret)
        except SettingRuleViolation as exc:
            raise BadRequestError(str(exc)) from exc
        stored = self.cipher.encrypt(value) if is_secret else value
        async with self.uow_factory(tenant_id) as uow:
            setting = await uow.settings.upsert(TenantSetting(
                tenant_id=tenant_id, category=category, config_key=key, config_value=stored,
                is_secret=is_secret, updated_by=actor))
        await self.cache.invalidate(tenant_id, category)
        await self.events.settings_changed(tenant_id, category, key)
        return setting

    async def delete(self, tenant_id: uuid.UUID, category: str, key: str) -> None:
        async with self.uow_factory(tenant_id) as uow:
            if not await uow.settings.delete(category, key):
                raise NotFoundError("Setting not found")
        await self.cache.invalidate(tenant_id, category)
        await self.events.settings_changed(tenant_id, category, key)

    async def raw_category(self, tenant_id: uuid.UUID, category: str) -> dict[str, dict]:
        """Internal API payload: secrets remain ciphertext (decrypted only by the consumer)."""
        async with self.uow_factory(tenant_id) as uow:
            items = await uow.settings.list(category)
        return {s.config_key: {"value": s.config_value, "is_secret": s.is_secret} for s in items}
