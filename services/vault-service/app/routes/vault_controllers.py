from __future__ import annotations

import math
import uuid
from datetime import datetime

from fastapi import Depends, Query, Response
from tenant_auth import AuthContext, get_auth_context
from tenant_db import PageParams

from app.core.dependencies import request_meta, vault_uc, viewer
from app.models.access_policy import Viewer
from app.models.audit_action import AuditAction, CredentialType, LinkedAssetType
from app.models.credential import MASK
from app.schemas.vault_dtos import (
    AuditEventResponse,
    AuditPage,
    CredentialAccess,
    CredentialCreate,
    CredentialPage,
    CredentialResponse,
    CredentialUpdate,
    Recipient,
    RevealRequest,
    RevealResponse,
    ShareEntry,
    ShareRequest,
)
from app.services.credential_vault import CredentialVault, CredentialView, RequestMeta


def _pages(total: int, limit: int) -> int:
    return math.ceil(total / limit) if total else 0


def _dump(body, partial: bool) -> dict:
    data = body.model_dump(exclude_unset=partial)
    for key in ("linked_asset_type", "credential_type"):
        if data.get(key) is not None:
            data[key] = data[key].value
    return data


def credential_dto(view: CredentialView) -> CredentialResponse:
    """The only place a credential becomes an API response: masking happens here, server-side."""
    c = view.credential
    masked = not view.viewer.sees_secrets and bool(c.username)
    return CredentialResponse(
        vault_id=c.vault_id, tenant_id=c.tenant_id, title=c.title, target_url=c.target_url,
        username=MASK if masked else c.username, username_masked=masked, password_masked=c.password_masked,
        credential_type=c.credential_type, linked_asset_type=c.linked_asset_type,
        linked_asset_id=c.linked_asset_id, notes=c.notes, encryption_key_id=c.encryption_key_id,
        created_by=c.created_by, is_owner=view.is_owner, shared_with_me=view.shared_with_viewer,
        shared_with=[ShareEntry(user_id=s.user_id, name=s.user_label, shared_by=s.shared_by, shared_at=s.created_at)
                     for s in view.shares],
        access=CredentialAccess(can_reveal=view.can_reveal, can_copy=view.can_reveal, can_edit=view.can_edit,
                                can_delete=view.can_delete, can_share=view.can_share),
        created_at=c.created_at, updated_at=c.updated_at)


async def list_credentials(q: str | None = Query(None, max_length=100),
                           credential_type: CredentialType | None = None,
                           linked_asset_type: LinkedAssetType | None = None,
                           linked_asset_id: uuid.UUID | None = None, p: PageParams = Depends(),
                           ctx: AuthContext = Depends(get_auth_context), who: Viewer = Depends(viewer),
                           uc: CredentialVault = Depends(vault_uc)) -> CredentialPage:
    items, total = await uc.list(ctx.tenant_id, who, p.offset, p.limit, {
        "q": q, "credential_type": credential_type.value if credential_type else None,
        "linked_asset_type": linked_asset_type.value if linked_asset_type else None,
        "linked_asset_id": linked_asset_id})
    return CredentialPage(items=[credential_dto(i) for i in items], total=total,
                          page=p.page, limit=p.limit, pages=_pages(total, p.limit))


async def create_credential(body: CredentialCreate, ctx: AuthContext = Depends(get_auth_context),
                            who: Viewer = Depends(viewer), meta: RequestMeta = Depends(request_meta),
                            uc: CredentialVault = Depends(vault_uc)) -> CredentialResponse:
    data = _dump(body, False)
    share_with = data.pop("share_with", [])
    return credential_dto(await uc.store(ctx.tenant_id, who, data, share_with, meta))


async def get_credential(vault_id: uuid.UUID, ctx: AuthContext = Depends(get_auth_context),
                         who: Viewer = Depends(viewer), meta: RequestMeta = Depends(request_meta),
                         uc: CredentialVault = Depends(vault_uc)) -> CredentialResponse:
    return credential_dto(await uc.get(ctx.tenant_id, who, vault_id, meta))


async def reveal_credential(vault_id: uuid.UUID, body: RevealRequest, ctx: AuthContext = Depends(get_auth_context),
                            who: Viewer = Depends(viewer), meta: RequestMeta = Depends(request_meta),
                            uc: CredentialVault = Depends(vault_uc)) -> Response:
    r = await uc.reveal(ctx.tenant_id, who, vault_id, body.reason, body.purpose, meta)
    payload = RevealResponse(**r.__dict__).model_dump_json()
    # Never cache plaintext secrets in browsers or proxies.
    return Response(payload, media_type="application/json",
                    headers={"Cache-Control": "no-store", "Pragma": "no-cache"})


async def update_credential(vault_id: uuid.UUID, body: CredentialUpdate, ctx: AuthContext = Depends(get_auth_context),
                            who: Viewer = Depends(viewer), meta: RequestMeta = Depends(request_meta),
                            uc: CredentialVault = Depends(vault_uc)) -> CredentialResponse:
    return credential_dto(await uc.update(ctx.tenant_id, who, vault_id, _dump(body, True), meta))


async def delete_credential(vault_id: uuid.UUID, ctx: AuthContext = Depends(get_auth_context),
                            who: Viewer = Depends(viewer), meta: RequestMeta = Depends(request_meta),
                            uc: CredentialVault = Depends(vault_uc)) -> Response:
    await uc.delete(ctx.tenant_id, who, vault_id, meta)
    return Response(status_code=204)


async def share_credential(vault_id: uuid.UUID, body: ShareRequest, ctx: AuthContext = Depends(get_auth_context),
                           who: Viewer = Depends(viewer), meta: RequestMeta = Depends(request_meta),
                           uc: CredentialVault = Depends(vault_uc)) -> CredentialResponse:
    return credential_dto(await uc.share(ctx.tenant_id, who, vault_id, body.user_ids, meta))


async def unshare_credential(vault_id: uuid.UUID, user_id: uuid.UUID, ctx: AuthContext = Depends(get_auth_context),
                             who: Viewer = Depends(viewer), meta: RequestMeta = Depends(request_meta),
                             uc: CredentialVault = Depends(vault_uc)) -> CredentialResponse:
    return credential_dto(await uc.unshare(ctx.tenant_id, who, vault_id, user_id, meta))


async def share_recipients(q: str | None = Query(None, max_length=100), ctx: AuthContext = Depends(get_auth_context),
                           who: Viewer = Depends(viewer), meta: RequestMeta = Depends(request_meta),
                           uc: CredentialVault = Depends(vault_uc)) -> list[Recipient]:
    return [Recipient(user_id=p.user_id, name=p.name, email=p.email)
            for p in await uc.recipients(ctx.tenant_id, who, q, meta)]


async def audit_logs(vault_id: uuid.UUID | None = None, actor_user_id: uuid.UUID | None = None,
                     action: AuditAction | None = None, since: datetime | None = None,
                     until: datetime | None = None, p: PageParams = Depends(),
                     ctx: AuthContext = Depends(get_auth_context),
                     uc: CredentialVault = Depends(vault_uc)) -> AuditPage:
    items, total = await uc.audit_logs(ctx.tenant_id, p.offset, p.limit, {
        "vault_id": vault_id, "actor_user_id": actor_user_id, "action": action.value if action else None,
        "since": since, "until": until})
    return AuditPage(items=[AuditEventResponse.model_validate(i) for i in items], total=total, page=p.page,
                     limit=p.limit, pages=_pages(total, p.limit))
