"""Sign-in configuration (Tenant Administrator only): one external method per tenant.

* ``status`` shows each method (AD, LDAP, SSO) with its saved values (secrets masked) and
  whether it is enabled.
* ``test`` checks a configuration (the form's values over the saved ones) against the real
  directory or identity provider.
* ``save`` checks required fields and, when the method is being enabled, runs the test first and
  refuses to enable a configuration that fails it. The System gateway then stores it (encrypting
  secrets), disables the other methods and writes the configuration audit log.

Local Tenant Administrators can always sign in with their password, so a broken directory or
identity provider never locks the tenant out.
"""

from __future__ import annotations

import asyncio
import uuid
from dataclasses import dataclass
from typing import Callable, Protocol

from common_errors import BadRequestError

from app.models.audit_entry import Actor, AdminAuditEntry
from app.models.sign_in import METHOD_CATEGORY, METHOD_LABEL, ConnectionTest
from app.services.repositories.interfaces import IdentityUnitOfWork

MASK = "********"
SECRET_KEYS = {"bind_password", "client_secret"}
DIRECTORY_REQUIRED = ("server_uri",)
SSO_REQUIRED = ("provider", "client_id", "client_secret", "authorization_endpoint", "token_endpoint",
                "userinfo_endpoint", "redirect_uri")


class MethodSettings(Protocol):
    async def method_settings(self, tenant_id: uuid.UUID, method: str) -> dict[str, str]: ...


class SettingsWriter(Protocol):
    async def save_signin(self, tenant_id: uuid.UUID, category: str, values: dict[str, str], remove: list[str],
                          actor_id: uuid.UUID, actor_email: str | None) -> None: ...


class DirectoryTester(Protocol):
    def test(self, values: dict[str, str], provider: str, test_email: str | None = None,
             test_password: str | None = None) -> ConnectionTest: ...


class OidcTester(Protocol):
    async def test(self, conf: dict[str, str]) -> ConnectionTest: ...


@dataclass
class MethodStatus:
    method: str
    label: str
    enabled: bool
    configured: bool
    values: dict[str, str]


def required_missing(method: str, values: dict[str, str]) -> list[str]:
    have = {k for k, v in values.items() if v}
    if method == "sso":
        return [k for k in SSO_REQUIRED if k not in have]
    missing = [k for k in DIRECTORY_REQUIRED if k not in have]
    search = ("bind_dn", "bind_password", "user_search_base", "user_search_filter")
    if "bind_dn_template" not in have and not all(k in have for k in search):
        missing.append("a user bind DN template, or a service account with user search base and filter")
    return missing


class SignInConfiguration:
    def __init__(self, uow_factory: Callable[[uuid.UUID], IdentityUnitOfWork], settings: MethodSettings,
                 writer: SettingsWriter, directory: DirectoryTester, oidc: OidcTester):
        self.uow_factory = uow_factory
        self.settings = settings
        self.writer = writer
        self.directory = directory
        self.oidc = oidc

    @staticmethod
    def _method(method: str) -> str:
        if method not in METHOD_CATEGORY:
            raise BadRequestError("Sign-in method must be ad, ldap or sso")
        return method

    async def status(self, tenant_id: uuid.UUID) -> list[MethodStatus]:
        out = []
        for method in METHOD_CATEGORY:
            values = await self.settings.method_settings(tenant_id, method)
            masked = {k: (MASK if k in SECRET_KEYS and v else v) for k, v in values.items()}
            out.append(MethodStatus(method, METHOD_LABEL[method], values.get("enabled", "false").lower() == "true",
                                    not required_missing(method, values), masked))
        return out

    async def _merged(self, tenant_id: uuid.UUID, method: str, values: dict[str, str]) -> dict[str, str]:
        saved = await self.settings.method_settings(tenant_id, method)
        merged = dict(saved)
        for key, value in values.items():
            value = value.strip()
            if key in SECRET_KEYS and value in ("", MASK):
                continue  # keep the saved secret
            merged[key] = value
        return {k: v for k, v in merged.items() if v != ""}

    async def _run_test(self, method: str, conf: dict[str, str], test_email: str | None,
                        test_password: str | None) -> ConnectionTest:
        missing = required_missing(method, conf)
        if missing:
            report = ConnectionTest()
            report.add(False, "Fill in " + ", ".join(missing))
            return report
        if method == "sso":
            return await self.oidc.test(conf)
        return await asyncio.to_thread(self.directory.test, conf, method, test_email, test_password)

    async def _audit(self, tenant_id: uuid.UUID, actor: Actor, action: str, method: str, details: dict) -> None:
        async with self.uow_factory(tenant_id) as uow:
            await uow.audit.append(AdminAuditEntry(
                tenant_id=tenant_id, action=action, target_type="signin", target_id=method,
                actor_id=actor.user_id, actor_email=actor.email, details=details))

    async def test(self, tenant_id: uuid.UUID, method: str, values: dict[str, str], actor: Actor,
                   test_email: str | None = None, test_password: str | None = None) -> ConnectionTest:
        method = self._method(method)
        conf = await self._merged(tenant_id, method, values)
        report = await self._run_test(method, conf, test_email, test_password)
        await self._audit(tenant_id, actor, "signin.tested", method, {
            "result": "passed" if report.ok else "failed", "summary": report.summary,
            "test_user": test_email or None})
        return report

    async def save(self, tenant_id: uuid.UUID, method: str, values: dict[str, str], enabled: bool,
                   actor: Actor) -> ConnectionTest | None:
        method = self._method(method)
        conf = await self._merged(tenant_id, method, values)
        missing = required_missing(method, conf)
        if missing:
            raise BadRequestError("Fill in " + ", ".join(missing) + " before saving")
        report = None
        if enabled:
            report = await self._run_test(method, conf, None, None)
            if not report.ok:
                await self._audit(tenant_id, actor, "signin.enable_blocked", method, {"summary": report.summary})
                raise BadRequestError(f"Not enabled: the connection test failed. {report.summary}")
        to_save = {k: v.strip() for k, v in values.items() if k != "enabled"}
        to_save["enabled"] = "true" if enabled else "false"
        for key in SECRET_KEYS & set(to_save):
            if to_save[key] == MASK:
                to_save[key] = ""  # unchanged secret
        await self.writer.save_signin(tenant_id, METHOD_CATEGORY[method], to_save, [], actor.user_id, actor.email)
        return report
