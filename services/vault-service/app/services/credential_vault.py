"""Credential vault use cases: store, list (masked), reveal/copy (audited), rotate, share, delete, audit.

Every rule about who may see or touch a credential lives in ``app.models.access_policy`` and is
applied here, on the server: the web UI only mirrors it. Unauthorized attempts are written to the
audit log (never with a secret value) and answered with 404 when the person may not even know the
credential exists, or 403 when they can see it but not do what they asked.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from typing import Any, Callable

from common_errors import AppError, BadRequestError, NotFoundError, PermissionDeniedError

from app.models import access_policy as policy
from app.models.access_policy import Viewer
from app.models.audit_action import AuditAction, CredentialType
from app.models.credential import AuditEvent, Credential, CredentialShare
from app.services.envelope_encryption import EnvelopeCipher
from app.services.ports import CounterStore, PeopleDirectory, Person, RateLimiter, VaultEventPublisher
from app.services.repositories.interfaces import VaultUnitOfWork

MAX_SHARES_PER_REQUEST = 50
NOT_FOUND = "Credential not found"


class TooManyRevealsError(AppError):
    status_code = 429
    error_code = "RATE_LIMITED"


@dataclass(frozen=True)
class RequestMeta:
    actor_user_id: uuid.UUID
    ip_address: str | None
    user_agent: str | None
    actor_email: str | None = None


@dataclass(frozen=True)
class RevealResult:
    vault_id: uuid.UUID
    username: str | None
    password: str
    audit_event_id: uuid.UUID
    clipboard_ttl_seconds: int


@dataclass
class CredentialView:
    """A credential as one viewer may see it (the API masks fields from this)."""

    credential: Credential
    viewer: Viewer
    shared_with_viewer: bool = False
    shares: list[CredentialShare] = field(default_factory=list)

    @property
    def is_owner(self) -> bool:
        return policy.owns(self.viewer, self.credential)

    @property
    def manages(self) -> bool:
        """Owners and Tenant Administrators see who a credential is shared with."""
        return self.viewer.sees_secrets and (self.viewer.is_admin or self.is_owner)

    @property
    def can_reveal(self) -> bool:
        return policy.can_reveal(self.viewer, self.credential, self.shared_with_viewer)

    @property
    def can_edit(self) -> bool:
        return policy.can_edit(self.viewer, self.credential)

    @property
    def can_delete(self) -> bool:
        return policy.can_delete(self.viewer, self.credential)

    @property
    def can_share(self) -> bool:
        return policy.can_share(self.viewer, self.credential)


class CredentialVault:
    def __init__(self, uow_factory: Callable[[uuid.UUID], VaultUnitOfWork], cipher: EnvelopeCipher,
                 counters: CounterStore, publisher: VaultEventPublisher, limiter: RateLimiter,
                 reveal_limit_per_minute: int = 10, clipboard_ttl_seconds: int = 30,
                 people: PeopleDirectory | None = None):
        self.uow_factory = uow_factory
        self.cipher = cipher
        self.counters = counters
        self.publisher = publisher
        self.limiter = limiter
        self.reveal_limit = reveal_limit_per_minute
        self.clipboard_ttl = clipboard_ttl_seconds
        self.people = people

    # ---- audit helpers ------------------------------------------------------------------------
    @staticmethod
    def _audit(tenant_id: uuid.UUID, vault_id: uuid.UUID | None, action: AuditAction, meta: RequestMeta,
               reason: str | None = None, subject: uuid.UUID | None = None, title: str | None = None) -> AuditEvent:
        return AuditEvent(tenant_id=tenant_id, vault_id=vault_id, action=action.value,
                          actor_user_id=meta.actor_user_id, actor_email=meta.actor_email, ip_address=meta.ip_address,
                          user_agent=(meta.user_agent or "")[:512] or None, reason=reason, subject_user_id=subject,
                          credential_title=title[:255] if title else None)

    async def record_denied(self, tenant_id: uuid.UUID, vault_id: uuid.UUID | None, meta: RequestMeta,
                            what: str, title: str | None = None) -> None:
        """Log an unauthorized attempt in its own transaction, so it survives the refused request."""
        async with self.uow_factory(tenant_id) as uow:
            await uow.audit.append(self._audit(tenant_id, vault_id, AuditAction.DENIED, meta, what[:1000],
                                               title=title))

    async def _deny(self, tenant_id: uuid.UUID, vault_id: uuid.UUID | None, meta: RequestMeta, what: str,
                    *, hide: bool, title: str | None = None) -> None:
        await self.record_denied(tenant_id, vault_id, meta, what, title)
        if hide:
            raise NotFoundError(NOT_FOUND)
        raise PermissionDeniedError(f"Access denied: {what}")

    # ---- reads --------------------------------------------------------------------------------
    @staticmethod
    def _views(viewer: Viewer, creds: list[Credential], shares: list[CredentialShare]) -> list[CredentialView]:
        by_vault: dict[uuid.UUID, list[CredentialShare]] = {}
        for s in shares:
            by_vault.setdefault(s.vault_id, []).append(s)
        views = []
        for cred in creds:
            mine = by_vault.get(cred.vault_id, [])
            view = CredentialView(cred, viewer, any(s.user_id == viewer.user_id for s in mine))
            if view.manages:
                view.shares = mine
            views.append(view)
        return views

    async def list(self, tenant_id: uuid.UUID, viewer: Viewer, offset: int, limit: int,
                   filters: dict[str, Any]) -> tuple[list[CredentialView], int]:
        async with self.uow_factory(tenant_id) as uow:
            creds, total = await uow.credentials.list(
                offset, limit, {k: v for k, v in filters.items() if v is not None},
                visible_to=None if viewer.is_admin else viewer.user_id, search_usernames=viewer.sees_secrets)
            shares = await uow.shares.for_credentials([c.vault_id for c in creds])
        return self._views(viewer, creds, shares), total

    async def _load(self, uow: VaultUnitOfWork, viewer: Viewer, vault_id: uuid.UUID,
                    for_update: bool = False) -> CredentialView | None:
        cred = await uow.credentials.get(vault_id, for_update=for_update)
        if cred is None:
            return None
        shares = await uow.shares.for_credentials([vault_id])
        return self._views(viewer, [cred], shares)[0]

    @staticmethod
    def _visible(view: CredentialView | None) -> bool:
        return view is not None and policy.can_view(view.viewer, view.credential, view.shared_with_viewer)

    async def get(self, tenant_id: uuid.UUID, viewer: Viewer, vault_id: uuid.UUID, meta: RequestMeta) -> CredentialView:
        async with self.uow_factory(tenant_id) as uow:
            view = await self._load(uow, viewer, vault_id)
        if view is None:
            raise NotFoundError(NOT_FOUND)
        if not self._visible(view):
            await self._deny(tenant_id, vault_id, meta, "view: private credential of another user", hide=True,
                             title=view.credential.title)
        return view

    # ---- people -------------------------------------------------------------------------------
    def _directory(self) -> PeopleDirectory:
        if self.people is None:  # pragma: no cover - misconfiguration
            raise RuntimeError("People directory is not configured")
        return self.people

    async def recipients(self, tenant_id: uuid.UUID, viewer: Viewer, q: str | None, meta: RequestMeta) -> list[Person]:
        if not policy.can_add(viewer):
            await self._deny(tenant_id, None, meta, "list share recipients: Tenant Users cannot share credentials",
                             hide=False)
        return [p for p in await self._directory().list_people(tenant_id, q) if p.user_id != viewer.user_id]

    async def _resolve(self, tenant_id: uuid.UUID, viewer: Viewer, user_ids: list[uuid.UUID]) -> list[Person]:
        unique = list(dict.fromkeys(user_ids))
        if len(unique) > MAX_SHARES_PER_REQUEST:
            raise BadRequestError(f"Share with at most {MAX_SHARES_PER_REQUEST} people at a time")
        people = []
        for uid in unique:
            if uid == viewer.user_id:
                raise BadRequestError("You cannot share a credential with yourself")
            person = await self._directory().get_person(tenant_id, uid)
            if person is None:
                raise BadRequestError(f"User {uid} is not an active member of this tenant")
            people.append(person)
        return people

    # ---- writes -------------------------------------------------------------------------------
    async def store(self, tenant_id: uuid.UUID, viewer: Viewer, data: dict[str, Any], share_with: list[uuid.UUID],
                    meta: RequestMeta) -> CredentialView:
        if not policy.can_add(viewer):
            await self._deny(tenant_id, None, meta, "add credential: Tenant Users cannot add credentials", hide=False)
        kind = data.get("credential_type") or CredentialType.PRIVATE.value
        data["credential_type"] = kind
        if share_with and kind != CredentialType.PRIVATE.value:
            raise BadRequestError("Global credentials are visible to the whole tenant; share Private credentials only")
        recipients = await self._resolve(tenant_id, viewer, share_with) if share_with else []
        password = data.pop("password")
        sealed = await self.cipher.seal(password)
        cred = Credential(tenant_id=tenant_id, encrypted_password=sealed.ciphertext,
                          encrypted_data_key=sealed.wrapped_data_key, encryption_key_id=sealed.key_id,
                          created_by=meta.actor_user_id, **data)
        shares: list[CredentialShare] = []
        async with self.uow_factory(tenant_id) as uow:
            await uow.credentials.add(cred)
            await uow.audit.append(self._audit(tenant_id, cred.vault_id, AuditAction.CREATE, meta,
                                               f"type: {kind}", title=cred.title))
            for person in recipients:
                share = CredentialShare(tenant_id, cred.vault_id, person.user_id, viewer.user_id, person.name[:255])
                await uow.shares.add(share)
                shares.append(share)
                await uow.audit.append(self._audit(tenant_id, cred.vault_id, AuditAction.SHARE, meta,
                                                   f"shared with {person.name}", person.user_id, cred.title))
        await self.counters.adjust(tenant_id, +1)
        return CredentialView(cred, viewer, False, shares)

    async def reveal(self, tenant_id: uuid.UUID, viewer: Viewer, vault_id: uuid.UUID, reason: str, purpose: str,
                     meta: RequestMeta) -> RevealResult:
        if not reason or len(reason.strip()) < 5:
            raise BadRequestError("A justification reason (min 5 characters) is required")
        action = AuditAction.COPY if purpose == "copy" else AuditAction.REVEAL
        allowed = await self.limiter.hit(f"tenant:{tenant_id}:vault:reveal:{meta.actor_user_id}",
                                         self.reveal_limit, 60)
        if not allowed:
            raise TooManyRevealsError("Reveal rate limit exceeded; try again in a minute")
        refusal: tuple[str, bool, str] | None = None
        async with self.uow_factory(tenant_id) as uow:
            view = await self._load(uow, viewer, vault_id)
            if view is None:
                raise NotFoundError(NOT_FOUND)
            if not self._visible(view):
                refusal = (f"{action.value}: private credential of another user", True, view.credential.title)
            elif not view.can_reveal:
                refusal = (f"{action.value}: your role cannot reveal or copy credentials", False, view.credential.title)
            else:
                event = self._audit(tenant_id, vault_id, action, meta, reason.strip(), title=view.credential.title)
                # The audit row is written in the same transaction as the read: no audit, no secret.
                await uow.audit.append(event)
                cred = view.credential
                plaintext = await self.cipher.open(cred.encrypted_password, cred.encrypted_data_key,
                                                   cred.encryption_key_id)
        if refusal is not None:
            await self._deny(tenant_id, vault_id, meta, refusal[0], hide=refusal[1], title=refusal[2])
        await self.publisher.credential_revealed(tenant_id, vault_id, meta.actor_user_id, event.audit_event_id)
        return RevealResult(vault_id, cred.username, plaintext, event.audit_event_id, self.clipboard_ttl)

    async def _managed(self, uow: VaultUnitOfWork, viewer: Viewer, vault_id: uuid.UUID,
                       check: Callable[[CredentialView], bool],
                       what: str) -> tuple[CredentialView | None, tuple[str, bool, str] | None]:
        """Load a credential for a change; returns (view, refusal) without raising inside the transaction."""
        view = await self._load(uow, viewer, vault_id, for_update=True)
        if view is None:
            raise NotFoundError(NOT_FOUND)
        title = view.credential.title
        if not self._visible(view):
            return None, (f"{what}: private credential of another user", True, title)
        if not check(view):
            return None, (f"{what}: only the owner or a Tenant Administrator can do this", False, title)
        return view, None

    async def update(self, tenant_id: uuid.UUID, viewer: Viewer, vault_id: uuid.UUID, changes: dict[str, Any],
                     meta: RequestMeta) -> CredentialView:
        async with self.uow_factory(tenant_id) as uow:
            view, refusal = await self._managed(uow, viewer, vault_id, lambda v: v.can_edit, "edit credential")
            if view is not None:
                cred = view.credential
                action = AuditAction.UPDATE
                if "password" in changes:
                    password = changes.pop("password")
                    if not password:
                        raise BadRequestError("password cannot be empty")
                    sealed = await self.cipher.seal(password)
                    cred.rotate(sealed.ciphertext, sealed.wrapped_data_key, sealed.key_id)
                    action = AuditAction.ROTATE
                note = None
                if changes.get("credential_type") and changes["credential_type"] != cred.credential_type:
                    note = f"type: {cred.credential_type} -> {changes['credential_type']}"
                for key, value in changes.items():
                    if key == "credential_type" and value is None:
                        continue
                    setattr(cred, key, value)
                await uow.credentials.update(cred)
                await uow.audit.append(self._audit(tenant_id, vault_id, action, meta, note, title=cred.title))
                if cred.credential_type == CredentialType.GLOBAL.value and view.shares:
                    # Global credentials are visible to everyone: per-person shares no longer apply.
                    for uid in await uow.shares.remove_all(vault_id):
                        await uow.audit.append(self._audit(tenant_id, vault_id, AuditAction.UNSHARE, meta,
                                                           "credential made global", uid, cred.title))
                    view.shares = []
        if refusal is not None:
            await self._deny(tenant_id, vault_id, meta, refusal[0], hide=refusal[1], title=refusal[2])
        return view

    async def delete(self, tenant_id: uuid.UUID, viewer: Viewer, vault_id: uuid.UUID, meta: RequestMeta) -> None:
        async with self.uow_factory(tenant_id) as uow:
            view, refusal = await self._managed(uow, viewer, vault_id, lambda v: v.can_delete, "delete credential")
            if view is not None:
                await uow.credentials.delete(vault_id)
                await uow.audit.append(self._audit(tenant_id, vault_id, AuditAction.DELETE, meta,
                                                   title=view.credential.title))
        if refusal is not None:
            await self._deny(tenant_id, vault_id, meta, refusal[0], hide=refusal[1], title=refusal[2])
        await self.counters.adjust(tenant_id, -1)

    async def share(self, tenant_id: uuid.UUID, viewer: Viewer, vault_id: uuid.UUID, user_ids: list[uuid.UUID],
                    meta: RequestMeta) -> CredentialView:
        if not user_ids:
            raise BadRequestError("Choose at least one person to share with")
        async with self.uow_factory(tenant_id) as uow:
            view, refusal = await self._managed(uow, viewer, vault_id, lambda v: v.can_edit, "share credential")
        if refusal is not None:
            await self._deny(tenant_id, vault_id, meta, refusal[0], hide=refusal[1], title=refusal[2])
        if view.credential.credential_type != CredentialType.PRIVATE.value:
            raise BadRequestError("Global credentials are visible to the whole tenant; share Private credentials only")
        recipients = await self._resolve(tenant_id, viewer, user_ids)
        async with self.uow_factory(tenant_id) as uow:
            for person in recipients:
                share = CredentialShare(tenant_id, vault_id, person.user_id, viewer.user_id, person.name[:255])
                if await uow.shares.add(share):
                    await uow.audit.append(self._audit(tenant_id, vault_id, AuditAction.SHARE, meta,
                                                       f"shared with {person.name}", person.user_id,
                                                       view.credential.title))
            view = await self._load(uow, viewer, vault_id)
        return view

    async def unshare(self, tenant_id: uuid.UUID, viewer: Viewer, vault_id: uuid.UUID, user_id: uuid.UUID,
                      meta: RequestMeta) -> CredentialView:
        async with self.uow_factory(tenant_id) as uow:
            view, refusal = await self._managed(uow, viewer, vault_id, lambda v: v.can_edit, "revoke sharing")
            if view is not None:
                label = next((s.user_label for s in view.shares if s.user_id == user_id), None)
                if not await uow.shares.remove(vault_id, user_id):
                    raise NotFoundError("This credential is not shared with that user")
                await uow.audit.append(self._audit(tenant_id, vault_id, AuditAction.UNSHARE, meta,
                                                   f"stopped sharing with {label or user_id}", user_id,
                                                   view.credential.title))
                view = await self._load(uow, viewer, vault_id)
        if refusal is not None:
            await self._deny(tenant_id, vault_id, meta, refusal[0], hide=refusal[1], title=refusal[2])
        return view

    async def audit_logs(self, tenant_id: uuid.UUID, offset: int, limit: int,
                         filters: dict[str, Any]) -> tuple[list[AuditEvent], int]:
        async with self.uow_factory(tenant_id) as uow:
            return await uow.audit.list(offset, limit, {k: v for k, v in filters.items() if v is not None})
