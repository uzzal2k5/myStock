from __future__ import annotations

from fastapi import Depends, Path, Query, Response
from tenant_auth import AuthContext, get_auth_context, internal_tenant_id

from ....application.use_cases.global_search import GlobalSearch
from ....application.use_cases.manage_settings import SettingsAdministration
from ....domain.entities.tenant_setting import TenantSetting
from ....domain.value_objects.setting_rules import KNOWN_CATEGORIES
from ..dtos.system_dtos import (
    InternalSettings,
    SearchResponse,
    SearchResult,
    SettingResponse,
    SettingsList,
    SettingUpsert,
)
from ..middlewares.dependencies import global_search, settings_admin

NAME = r"^[a-z0-9][a-z0-9_.\-]{0,99}$"


def _out(s: TenantSetting, invalidated: bool = False) -> SettingResponse:
    return SettingResponse(setting_id=s.setting_id, tenant_id=s.tenant_id, category=s.category,
                           config_key=s.config_key, config_value=s.display_value, is_secret=s.is_secret,
                           updated_at=s.updated_at, cache_invalidated=invalidated)


async def list_settings(category: str | None = Query(None, pattern=NAME), ctx: AuthContext = Depends(get_auth_context),
                        uc: SettingsAdministration = Depends(settings_admin)) -> SettingsList:
    items = await uc.list(ctx.tenant_id, category)
    return SettingsList(items=[_out(s) for s in items], total=len(items), known_categories=KNOWN_CATEGORIES)


async def upsert_setting(body: SettingUpsert, category: str = Path(pattern=NAME), key: str = Path(pattern=NAME),
                         ctx: AuthContext = Depends(get_auth_context),
                         uc: SettingsAdministration = Depends(settings_admin)) -> SettingResponse:
    setting = await uc.upsert(ctx.tenant_id, category, key, body.config_value, body.is_secret, ctx.user_id)
    return _out(setting, invalidated=True)


async def delete_setting(category: str = Path(pattern=NAME), key: str = Path(pattern=NAME),
                         ctx: AuthContext = Depends(get_auth_context),
                         uc: SettingsAdministration = Depends(settings_admin)) -> Response:
    await uc.delete(ctx.tenant_id, category, key)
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
