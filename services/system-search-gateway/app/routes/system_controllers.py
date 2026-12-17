from __future__ import annotations

import math

from fastapi import Depends, Path, Query, Response
from tenant_auth import AuthContext, get_auth_context, internal_tenant_id
from tenant_db import PageParams

from app.models.config_audit import Actor
from app.services.global_search import GlobalSearch
from app.services.manage_settings import SettingsAdministration
from app.models.tenant_setting import TenantSetting
from app.models.setting_rules import ADMIN_CATEGORIES, KNOWN_CATEGORIES
from app.schemas.system_dtos import (
    CategoryUpdate,
    InternalSigninSave,
    ConfigAuditEntryResponse,
    ConfigAuditPage,
    MySmtpResponse,
    MySmtpUpdate,
    InternalSettings,
    SearchResponse,
    SearchResult,
    SettingResponse,
    SettingsList,
    SettingUpsert,
)
from app.core.dependencies import global_search, settings_admin

NAME = r"^[a-z0-9][a-z0-9_.\-]{0,99}$"


def _out(s: TenantSetting, invalidated: bool = False) -> SettingResponse:
    return SettingResponse(setting_id=s.setting_id, tenant_id=s.tenant_id, category=s.category,
                           config_key=s.config_key, config_value=s.display_value, is_secret=s.is_secret,
                           updated_at=s.updated_at, cache_invalidated=invalidated)


def _actor(ctx: AuthContext) -> Actor:
    return Actor(user_id=ctx.user_id, email=ctx.email, is_tenant_admin=ctx.is_tenant_admin)


def _list(items: list[TenantSetting], ctx: AuthContext) -> SettingsList:
    known = {k: v for k, v in KNOWN_CATEGORIES.items() if ctx.is_tenant_admin or k not in ADMIN_CATEGORIES}
    return SettingsList(items=[_out(s) for s in items], total=len(items), known_categories=known,
                        admin_categories=sorted(ADMIN_CATEGORIES))


async def list_settings(category: str | None = Query(None, pattern=NAME), ctx: AuthContext = Depends(get_auth_context),
                        uc: SettingsAdministration = Depends(settings_admin)) -> SettingsList:
    return _list(await uc.list(ctx.tenant_id, category, _actor(ctx)), ctx)


async def update_category(body: CategoryUpdate, category: str = Path(pattern=NAME),
                          ctx: AuthContext = Depends(get_auth_context),
                          uc: SettingsAdministration = Depends(settings_admin)) -> SettingsList:
    items = await uc.update_category(ctx.tenant_id, category, body.values, body.remove, _actor(ctx))
    return _list(items, ctx)


async def upsert_setting(body: SettingUpsert, category: str = Path(pattern=NAME), key: str = Path(pattern=NAME),
                         ctx: AuthContext = Depends(get_auth_context),
                         uc: SettingsAdministration = Depends(settings_admin)) -> SettingResponse:
    setting = await uc.upsert(ctx.tenant_id, category, key, body.config_value, body.is_secret, _actor(ctx))
    return _out(setting, invalidated=True)


async def delete_setting(category: str = Path(pattern=NAME), key: str = Path(pattern=NAME),
                         ctx: AuthContext = Depends(get_auth_context),
                         uc: SettingsAdministration = Depends(settings_admin)) -> Response:
    await uc.delete(ctx.tenant_id, category, key, _actor(ctx))
    return Response(status_code=204)


async def config_audit(category: str | None = Query(None, pattern=NAME), page: PageParams = Depends(),
                       ctx: AuthContext = Depends(get_auth_context),
                       uc: SettingsAdministration = Depends(settings_admin)) -> ConfigAuditPage:
    items, total = await uc.audit_log(ctx.tenant_id, page.offset, page.limit, category, _actor(ctx))
    return ConfigAuditPage(
        items=[ConfigAuditEntryResponse(audit_id=e.audit_id, action=e.action, category=e.category,
                                        changes=e.changes, actor_id=e.actor_id, actor_email=e.actor_email,
                                        created_at=e.created_at) for e in items],
        total=total, page=page.page, limit=page.limit, pages=math.ceil(total / page.limit) if total else 0)


async def _my_smtp(uc: SettingsAdministration, ctx: AuthContext) -> MySmtpResponse:
    allowed, items = await uc.my_smtp(ctx.tenant_id, _actor(ctx))
    return MySmtpResponse(allowed=allowed, configured=bool(items),
                          values={s.config_key: s.display_value for s in items})


async def get_my_smtp(ctx: AuthContext = Depends(get_auth_context),
                      uc: SettingsAdministration = Depends(settings_admin)) -> MySmtpResponse:
    return await _my_smtp(uc, ctx)


async def put_my_smtp(body: MySmtpUpdate, ctx: AuthContext = Depends(get_auth_context),
                      uc: SettingsAdministration = Depends(settings_admin)) -> MySmtpResponse:
    await uc.save_my_smtp(ctx.tenant_id, body.model_dump(exclude_none=True), _actor(ctx))
    return await _my_smtp(uc, ctx)


async def delete_my_smtp(ctx: AuthContext = Depends(get_auth_context),
                         uc: SettingsAdministration = Depends(settings_admin)) -> Response:
    await uc.delete_my_smtp(ctx.tenant_id, _actor(ctx))
    return Response(status_code=204)


async def search(q: str = Query(..., min_length=1, max_length=200), modules: list[str] | None = Query(None),
                 limit: int = Query(20, ge=1, le=100), ctx: AuthContext = Depends(get_auth_context),
                 uc: GlobalSearch = Depends(global_search)) -> SearchResponse:
    hits, total, took = await uc.execute(ctx.tenant_id, q, modules, limit)
    return SearchResponse(query=q, took_ms=took, total_hits=total,
                          results=[SearchResult(module=h.module, record_id=h.record_id, title=h.title,
                                                highlight=h.highlight) for h in hits])


async def internal_settings(category: str = Path(pattern=NAME), tenant_id=Depends(internal_tenant_id),
                            uc: SettingsAdministration = Depends(settings_admin)) -> InternalSettings:
    return InternalSettings(settings=await uc.raw_category(tenant_id, category))


async def internal_save_signin(body: InternalSigninSave, category: str = Path(pattern=NAME),
                               tenant_id=Depends(internal_tenant_id),
                               uc: SettingsAdministration = Depends(settings_admin)) -> InternalSettings:
    actor = Actor(user_id=body.actor_id, email=body.actor_email, is_tenant_admin=True)
    await uc.save_signin_method(tenant_id, category, body.values, body.remove, actor)
    return InternalSettings(settings=await uc.raw_category(tenant_id, category))
