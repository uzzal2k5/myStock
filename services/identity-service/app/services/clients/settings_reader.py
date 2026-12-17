"""Reads identity-related tenant settings through DynamicConfigManager (no hardcoded hosts)."""

from __future__ import annotations

import uuid

from dynamic_config import DynamicConfigManager

PROVIDER_CATEGORY = {"ad": "auth_ad", "ldap": "auth_ldap", "sso": "auth_sso"}


class IdentitySettingsReader:
    def __init__(self, config: DynamicConfigManager):
        self.config = config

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
