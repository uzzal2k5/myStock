"""Notification bell: every route acts only on the caller's own notifications (ctx.user_id)."""

from __future__ import annotations

import math
import uuid

from common_errors import NotFoundError
from fastapi import Depends, Query
from tenant_auth import AuthContext, get_auth_context
from tenant_db import PageParams

from app.core.dependencies import notification_center
from app.models.notification import Notification
from app.schemas.email_dtos import (
    NotificationChangeResponse,
    NotificationIdsRequest,
    NotificationPage,
    NotificationResponse,
    UnreadCountResponse,
)
from app.services.notification_center import NotificationCenter


def _dto(n: Notification) -> NotificationResponse:
    return NotificationResponse(notification_id=n.notification_id, category=n.category, severity=n.severity,
                                title=n.title, body=n.body, link=n.link, is_read=n.is_read, read_at=n.read_at,
                                created_at=n.created_at)


async def list_notifications(unread_only: bool = Query(False), page: PageParams = Depends(),
                             ctx: AuthContext = Depends(get_auth_context),
                             uc: NotificationCenter = Depends(notification_center)) -> NotificationPage:
    items, total, unread = await uc.list(ctx.tenant_id, ctx.user_id, page.offset, page.limit, unread_only)
    return NotificationPage(items=[_dto(n) for n in items], total=total, unread=unread, page=page.page,
                            limit=page.limit, pages=max(1, math.ceil(total / page.limit)))


async def unread_count(ctx: AuthContext = Depends(get_auth_context),
                       uc: NotificationCenter = Depends(notification_center)) -> UnreadCountResponse:
    return UnreadCountResponse(unread=await uc.unread_count(ctx.tenant_id, ctx.user_id))


async def _changed(uc: NotificationCenter, ctx: AuthContext, changed: int) -> NotificationChangeResponse:
    return NotificationChangeResponse(changed=changed, unread=await uc.unread_count(ctx.tenant_id, ctx.user_id))


async def mark_read(body: NotificationIdsRequest, ctx: AuthContext = Depends(get_auth_context),
                    uc: NotificationCenter = Depends(notification_center)) -> NotificationChangeResponse:
    return await _changed(uc, ctx, await uc.mark(ctx.tenant_id, ctx.user_id, body.ids, True))


async def mark_unread(body: NotificationIdsRequest, ctx: AuthContext = Depends(get_auth_context),
                      uc: NotificationCenter = Depends(notification_center)) -> NotificationChangeResponse:
    return await _changed(uc, ctx, await uc.mark(ctx.tenant_id, ctx.user_id, body.ids, False))


async def dismiss(body: NotificationIdsRequest, ctx: AuthContext = Depends(get_auth_context),
                  uc: NotificationCenter = Depends(notification_center)) -> NotificationChangeResponse:
    return await _changed(uc, ctx, await uc.dismiss(ctx.tenant_id, ctx.user_id, body.ids, body.read_only))


async def dismiss_one(notification_id: uuid.UUID, ctx: AuthContext = Depends(get_auth_context),
                      uc: NotificationCenter = Depends(notification_center)) -> NotificationChangeResponse:
    changed = await uc.dismiss(ctx.tenant_id, ctx.user_id, [notification_id])
    if not changed:
        raise NotFoundError("Notification not found")
    return await _changed(uc, ctx, changed)
