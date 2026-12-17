"""Settings → Meeting clients: status, connection test and save for Teams, Google Meet, Zoom, Slack
and Calendar. Tenant Administrators only (enforced by the routes and again by SettingsAdministration).

Saving with ``enabled = true`` runs the connection test first and only enables the integration when
it passes, like the sign-in methods. Secrets typed as blank (or the mask) keep the stored value.
Every test, blocked enable and save is written to the configuration audit log.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Callable, Protocol

from common_errors import BadRequestError, NotFoundError
from dynamic_config import SettingsCipher

from app.models.config_audit import Actor, ConfigAuditEntry
from app.models.integration_test import ConnectionTest
from app.models.meeting_integrations import (
    CALENDAR_SOURCES,
    INTEGRATIONS,
    Integration,
    missing_for_enable,
)
from app.models.setting_rules import MASK, SettingRuleViolation, validate_setting
from app.services.manage_settings import SettingsAdministration
from app.services.repositories.interfaces import SystemUnitOfWork

DIRECTORY_METHODS = {"auth_ad": "ad", "auth_ldap": "ldap", "auth_sso": "sso"}


class Connectors(Protocol):
    async def test(self, key: str, conf: dict[str, str], others: dict[str, dict[str, str]]) -> ConnectionTest: ...


@dataclass
class IntegrationStatus:
    key: str
    title: str
    summary: str
    enabled: bool
    configured: bool
    values: dict[str, str]  # secrets masked


class MeetingIntegrations:
    def __init__(self, uow_factory: Callable[[uuid.UUID], SystemUnitOfWork], cipher: SettingsCipher,
                 settings: SettingsAdministration, connectors: Connectors):
        self.uow_factory = uow_factory
        self.cipher = cipher
        self.settings = settings
        self.connectors = connectors

    @staticmethod
    def _integration(key: str) -> Integration:
        if key not in INTEGRATIONS:
            raise NotFoundError("Unknown meeting client integration")
        return INTEGRATIONS[key]

    async def _saved(self, tenant_id: uuid.UUID, integration: Integration) -> dict[str, str]:
        async with self.uow_factory(tenant_id) as uow:
            items = await uow.settings.list(integration.category)
        return {s.config_key: (self.cipher.decrypt(s.config_value) if s.is_secret else s.config_value) for s in items}

    async def directory_method(self, tenant_id: uuid.UUID) -> str | None:
        """The enabled sign-in method (ad, ldap or sso), which provides the identities users are matched by."""
        async with self.uow_factory(tenant_id) as uow:
            for category, method in DIRECTORY_METHODS.items():
                flag = await uow.settings.get(category, "enabled")
                if flag is not None and flag.config_value.lower() == "true":
                    return method
        return None

    async def status(self, tenant_id: uuid.UUID) -> list[IntegrationStatus]:
        out = []
        for integration in INTEGRATIONS.values():
            values = await self._saved(tenant_id, integration)
            masked = {k: (MASK if k in integration.secret_keys and v else v) for k, v in values.items()}
            out.append(IntegrationStatus(
                integration.key, integration.title, integration.summary,
                values.get("enabled", "false").lower() == "true", not missing_for_enable(integration, values), masked))
        return out

    def _merge(self, integration: Integration, saved: dict[str, str], values: dict[str, str]) -> dict[str, str]:
        unknown = set(values) - set(integration.fields)
        if unknown:
            raise BadRequestError(f"Not {integration.title} settings: " + ", ".join(sorted(unknown)))
        merged = dict(saved)
        for key, raw in values.items():
            value = raw.strip()
            if key in integration.secret_keys and value in ("", MASK):
                continue  # keep the stored secret
            merged[key] = value
        merged = {k: v for k, v in merged.items() if v != ""}
        for key, value in merged.items():
            try:
                validate_setting(integration.category, key, value, key in integration.secret_keys)
            except SettingRuleViolation as exc:
                raise BadRequestError(str(exc)) from exc
        return merged

    async def _run(self, tenant_id: uuid.UUID, integration: Integration, conf: dict[str, str]) -> ConnectionTest:
        missing = missing_for_enable(integration, conf)
        if missing:
            report = ConnectionTest()
            report.add(False, "Fill in " + ", ".join(missing))
            return report
        if conf.get("allowed_group_cn") and await self.directory_method(tenant_id) not in ("ad", "ldap"):
            report = ConnectionTest()
            report.add(False, "An allowed AD/LDAP group needs Active Directory or LDAP sign-in to be enabled "
                              "(Settings → Sign-in configuration)")
            return report
        others = {}
        if integration.key == "calendar" and conf.get("provider") in CALENDAR_SOURCES:
            source = CALENDAR_SOURCES[conf["provider"]]
            others[source] = await self._saved(tenant_id, INTEGRATIONS[source])
        return await self.connectors.test(integration.key, conf, others)

    async def _audit(self, tenant_id: uuid.UUID, actor: Actor, action: str, integration: Integration,
                     report: ConnectionTest) -> None:
        async with self.uow_factory(tenant_id) as uow:
            await uow.audit.append(ConfigAuditEntry(
                tenant_id=tenant_id, action=action, category=integration.category,
                changes={"result": "passed" if report.ok else "failed", "summary": report.summary},
                actor_id=actor.user_id, actor_email=actor.email))

    async def test(self, tenant_id: uuid.UUID, key: str, values: dict[str, str], actor: Actor) -> ConnectionTest:
        integration = self._integration(key)
        conf = self._merge(integration, await self._saved(tenant_id, integration), values)
        report = await self._run(tenant_id, integration, conf)
        await self._audit(tenant_id, actor, "integration.tested", integration, report)
        return report

    async def save(self, tenant_id: uuid.UUID, key: str, values: dict[str, str],
                   actor: Actor) -> tuple[IntegrationStatus, ConnectionTest | None]:
        integration = self._integration(key)
        saved = await self._saved(tenant_id, integration)
        conf = self._merge(integration, saved, values)
        report = None
        enabling = conf.get("enabled", "false").lower() == "true"
        if enabling:
            report = await self._run(tenant_id, integration, conf)
            if not report.ok:
                await self._audit(tenant_id, actor, "integration.enable_blocked", integration, report)
                raise BadRequestError(f"{integration.title} was not enabled: {report.summary}")
        # Blank non-secret fields remove the stored value; blank secrets keep it.
        to_save = {k: ("" if k in integration.secret_keys and v.strip() == MASK else v) for k, v in values.items()}
        await self.settings.save_integration(tenant_id, integration.category, to_save, actor)
        status = next(s for s in await self.status(tenant_id) if s.key == key)
        return status, report
