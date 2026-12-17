"""Outbound ports used by identity use cases."""

from __future__ import annotations

import uuid
from typing import Protocol


from app.models.sign_in import DirectoryIdentity


class DirectoryAuthenticator(Protocol):
    async def authenticate(self, tenant_id: uuid.UUID, provider: str, email: str,
                           password: str) -> DirectoryIdentity | None: ...


class DirectorySettingsReader(Protocol):

    async def method_settings(self, tenant_id: uuid.UUID, method: str) -> dict[str, str]: ...

    async def active_method(self, tenant_id: uuid.UUID) -> str | None: ...


class OidcClient(Protocol):
    async def authorization_url(self, tenant_id: uuid.UUID, provider: str, state: str, code_challenge: str) -> str: ...

    async def fetch_user_email(self, tenant_id: uuid.UUID, provider: str, code: str, code_verifier: str) -> str: ...


class IdentityEventPublisher(Protocol):
    async def tenant_onboarded(self, tenant_id: uuid.UUID, admin_user_id: uuid.UUID) -> None: ...

    async def user_access_changed(self, tenant_id: uuid.UUID, user_id: uuid.UUID) -> None: ...


class DomainTxtResolver(Protocol):
    async def txt_records(self, name: str) -> list[str]:
        """TXT strings published at `name`; empty when there are none or the lookup fails."""
        ...
