"""Sign-in / sign-out for myEye operators."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Response

from app.core.dependencies import SESSION_COOKIE, Container, container, current_operator
from app.models.rbac import permissions_for
from app.schemas.requests import LoginRequest, PasswordChange

router = APIRouter(prefix="/api/v1/myeye/auth", tags=["auth"])


def _me(op: dict[str, Any]) -> dict[str, Any]:
    return {"id": op["id"], "username": op["username"], "display_name": op["display_name"], "role": op["role"],
            "permissions": sorted(p.value for p in permissions_for(op["role"]))}


@router.post("/login")
async def login(body: LoginRequest, response: Response, c: Container = Depends(container)) -> dict[str, Any]:
    op = await c.operators.authenticate(body.username, body.password)
    token, expires = c.tokens.issue(op["id"], op["username"], op["token_version"])
    response.set_cookie(SESSION_COOKIE, token, httponly=True, secure=c.settings.cookie_secure, samesite="strict",
                        max_age=c.settings.session_minutes * 60, path="/")
    return {"access_token": token, "token_type": "bearer", "expires_at": expires, "operator": _me(op)}


@router.post("/logout")
async def logout(response: Response, op: dict[str, Any] = Depends(current_operator),
                 c: Container = Depends(container)) -> dict[str, str]:
    await c.operators.logout(op)
    response.delete_cookie(SESSION_COOKIE, path="/")
    return {"status": "signed_out"}


@router.get("/me")
async def me(op: dict[str, Any] = Depends(current_operator)) -> dict[str, Any]:
    return _me(op)


@router.post("/password")
async def change_password(body: PasswordChange, response: Response, op: dict[str, Any] = Depends(current_operator),
                          c: Container = Depends(container)) -> dict[str, str]:
    await c.operators.change_own_password(op, body.current_password, body.new_password)
    response.delete_cookie(SESSION_COOKIE, path="/")
    return {"status": "password_changed"}
