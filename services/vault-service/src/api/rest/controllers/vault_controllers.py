from __future__ import annotations

import math
import uuid
from datetime import datetime

from fastapi import Depends, Query, Response
from tenant_auth import AuthContext, get_auth_context
from tenant_db import PageParams

from ....application.use_cases.credential_vault import CredentialVault, RequestMeta
from ....domain.value_objects.audit_action import AuditAction, LinkedAssetType
from ..dtos.vault_dtos import (
    AuditEventResponse,
    AuditPage,
    CredentialCreate,
    CredentialPage,
    CredentialResponse,
    CredentialUpdate,
    RevealRequest,
    RevealResponse,
)
from ..middlewares.dependencies import request_meta, vault_uc


def _pages(total: int, limit: int) -> int:
    return math.ceil(total / limit) if total else 0


def _dump(body, partial: bool) -> dict:
    data = body.model_dump(exclude_unset=partial)
    if data.get("linked_asset_type") is not None:
        data["linked_asset_type"] = data["linked_asset_type"].value
    return data


async def list_credentials(q: str | None = Query(None, max_length=100),
                           linked_asset_type: LinkedAssetType | None = None,
                           linked_asset_id: uuid.UUID | None = None, p: PageParams = Depends(),
                           ctx: AuthContext = Depends(get_auth_context),
                           uc: CredentialVault = Depends(vault_uc)) -> CredentialPage:
    items, total = await uc.list(ctx.tenant_id, p.offset, p.limit, {
        "q": q, "linked_asset_type": linked_asset_type.value if linked_asset_type else None,
        "linked_asset_id": linked_asset_id})
    return CredentialPage(items=[CredentialResponse.model_validate(i) for i in items], total=total,
                          page=p.page, limit=p.limit, pages=_pages(total, p.limit))


async def create_credential(body: CredentialCreate, ctx: AuthContext = Depends(get_auth_context),
                            meta: RequestMeta = Depends(request_meta),
                            uc: CredentialVault = Depends(vault_uc)) -> CredentialResponse:
    return CredentialResponse.model_validate(await uc.store(ctx.tenant_id, _dump(body, False), meta))


async def get_credential(vault_id: uuid.UUID, ctx: AuthContext = Depends(get_auth_context),
                         uc: CredentialVault = Depends(vault_uc)) -> CredentialResponse:
    return CredentialResponse.model_validate(await uc.get(ctx.tenant_id, vault_id))


async def reveal_credential(vault_id: uuid.UUID, body: RevealRequest, ctx: AuthContext = Depends(get_auth_context),
                            meta: RequestMeta = Depends(request_meta),
                            uc: CredentialVault = Depends(vault_uc)) -> Response:
    r = await uc.reveal(ctx.tenant_id, vault_id, body.reason, meta)
    payload = RevealResponse(**r.__dict__).model_dump_json()
    # Never cache plaintext secrets in browsers or proxies.
    return Response(payload, media_type="application/json",
                    headers={"Cache-Control": "no-store", "Pragma": "no-cache"})


async def update_credential(vault_id: uuid.UUID, body: CredentialUpdate, ctx: AuthContext = Depends(get_auth_context),
                            meta: RequestMeta = Depends(request_meta),
                            uc: CredentialVault = Depends(vault_uc)) -> CredentialResponse:
    return CredentialResponse.model_validate(await uc.update(ctx.tenant_id, vault_id, _dump(body, True), meta))


async def delete_credential(vault_id: uuid.UUID, ctx: AuthContext = Depends(get_auth_context),
                            meta: RequestMeta = Depends(request_meta),
                            uc: CredentialVault = Depends(vault_uc)) -> Response:
    await uc.delete(ctx.tenant_id, vault_id, meta)
    return Response(status_code=204)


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
