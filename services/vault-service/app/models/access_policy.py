"""Who may see, reveal, change and share a credential (pure rules, no I/O).

* Tenant Administrators: everything in their tenant, Private credentials included.
* Contributors: every Global credential, their own Private credentials and Private credentials
  shared with them. They may reveal and copy what they can see, add credentials, and change,
  delete or share only the credentials they own.
* Tenant Users: Global credentials and Private credentials shared with them, with the username and
  password always masked. They can never reveal, copy, add, change, delete or share.

These rules are enforced by the Vault Service API; the web UI only mirrors them.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field

from tenant_auth import CONTRIBUTOR, TENANT_ADMIN, AuthContext, has_permission

from app.models.audit_action import CredentialType
from app.models.credential import Credential


@dataclass(frozen=True)
class Viewer:
    user_id: uuid.UUID
    tenant_role: str  # tenant_admin | contributor | tenant_user
    permissions: frozenset[str] = field(default_factory=frozenset)

    @classmethod
    def from_auth(cls, ctx: AuthContext) -> "Viewer":
        return cls(ctx.user_id, ctx.effective_tenant_role, ctx.permissions)

    @property
    def is_admin(self) -> bool:
        return self.tenant_role == TENANT_ADMIN

    @property
    def sees_secrets(self) -> bool:
        """Only Tenant Administrators and Contributors ever receive usernames and passwords."""
        return self.tenant_role in (TENANT_ADMIN, CONTRIBUTOR)

    def may(self, action: str) -> bool:
        return has_permission(self.permissions, "vault", action)


def owns(viewer: Viewer, cred: Credential) -> bool:
    return cred.created_by == viewer.user_id


def can_view(viewer: Viewer, cred: Credential, shared_with_viewer: bool) -> bool:
    if viewer.is_admin or cred.credential_type == CredentialType.GLOBAL.value:
        return True
    return owns(viewer, cred) or shared_with_viewer


def can_reveal(viewer: Viewer, cred: Credential, shared_with_viewer: bool) -> bool:
    return viewer.sees_secrets and viewer.may("reveal") and can_view(viewer, cred, shared_with_viewer)


def can_add(viewer: Viewer) -> bool:
    return viewer.sees_secrets and viewer.may("write")


def can_edit(viewer: Viewer, cred: Credential) -> bool:
    return viewer.sees_secrets and viewer.may("write") and (viewer.is_admin or owns(viewer, cred))


def can_delete(viewer: Viewer, cred: Credential) -> bool:
    return viewer.sees_secrets and viewer.may("delete") and (viewer.is_admin or owns(viewer, cred))


def can_share(viewer: Viewer, cred: Credential) -> bool:
    """Owners and Tenant Administrators share and revoke; sharing applies to Private credentials."""
    return (viewer.sees_secrets and viewer.may("write") and (viewer.is_admin or owns(viewer, cred))
            and cred.credential_type == CredentialType.PRIVATE.value)
