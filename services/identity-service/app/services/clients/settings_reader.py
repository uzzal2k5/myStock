"""Reads identity-related tenant settings through DynamicConfigManager (no hardcoded hosts)."""

from __future__ import annotations

import uuid

from dynamic_config import DynamicConfigManager

PROVIDER_CATEGORY = {"ad": "auth_ad", "ldap": "auth_ldap", "sso": "auth_sso"}


class IdentitySettingsReader:
    def __init__(self, config: DynamicConfigManager):
        self.config = config

    async def jit_settings(self, tenant_id: uuid.UUID, provider: str) -> tuple[bool, uuid.UUID | None]:
        values = await self.config.get_category(tenant_id, PROVIDER_CATEGORY[provider])
        enabled = values.get("jit_provision", "false").lower() == "true"
        try:
            role_id = uuid.UUID(values["default_role_id"]) if values.get("default_role_id") else None
        except ValueError:
            role_id = None
        return enabled, role_id


    async def method_settings(self, tenant_id: uuid.UUID, method: str) -> dict[str, str]:
        """Decrypted settings of one sign-in method (never returned to a browser unmasked)."""
        return await self.config.get_category(tenant_id, PROVIDER_CATEGORY[method])

    async def active_method(self, tenant_id: uuid.UUID) -> str | None:
        """The enabled external sign-in method ("ad", "ldap" or "sso"), or None for local only."""
        for method, category in PROVIDER_CATEGORY.items():
            values = await self.config.get_category(tenant_id, category)
            if values.get("enabled", "false").lower() == "true":
                return method
        return None
