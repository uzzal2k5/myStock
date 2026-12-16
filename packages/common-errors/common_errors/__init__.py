"""Standard error codes, exception classes and FastAPI exception handlers.

Every service returns the same error envelope (API ICD section 1.3):

    {"error_code": "...", "detail": "...", "tenant_id": "...", "timestamp": "..."}
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

logger = logging.getLogger("common_errors")


class ErrorCode:
    BAD_REQUEST = "BAD_REQUEST"
    VALIDATION_ERROR = "VALIDATION_ERROR"
    UNAUTHORIZED = "UNAUTHORIZED"
    TOKEN_REVOKED = "TOKEN_REVOKED"
    PERMISSION_DENIED = "PERMISSION_DENIED"
    TENANT_MISMATCH = "TENANT_MISMATCH"
    NOT_FOUND = "NOT_FOUND"
    CONFLICT = "CONFLICT"
    INVALID_STATE_TRANSITION = "INVALID_STATE_TRANSITION"
    CONFIGURATION_MISSING = "CONFIGURATION_MISSING"
    UPSTREAM_ERROR = "UPSTREAM_ERROR"
    NOT_IMPLEMENTED = "NOT_IMPLEMENTED"
    INTERNAL_ERROR = "INTERNAL_ERROR"


class AppError(Exception):
    """Base class for all expected, client-facing errors."""

    status_code: int = 400
    error_code: str = ErrorCode.BAD_REQUEST

    def __init__(self, detail: str, *, error_code: str | None = None, status_code: int | None = None):
        super().__init__(detail)
        self.detail = detail
        if error_code:
            self.error_code = error_code
        if status_code:
            self.status_code = status_code


class BadRequestError(AppError):
    status_code = 400
    error_code = ErrorCode.BAD_REQUEST


class UnauthorizedError(AppError):
    status_code = 401
    error_code = ErrorCode.UNAUTHORIZED


class TokenRevokedError(UnauthorizedError):
    error_code = ErrorCode.TOKEN_REVOKED


class PermissionDeniedError(AppError):
    status_code = 403
    error_code = ErrorCode.PERMISSION_DENIED


class TenantMismatchError(AppError):
    status_code = 403
    error_code = ErrorCode.TENANT_MISMATCH


class NotFoundError(AppError):
    status_code = 404
    error_code = ErrorCode.NOT_FOUND


class ConflictError(AppError):
    status_code = 409
    error_code = ErrorCode.CONFLICT


class InvalidStateTransitionError(AppError):
    status_code = 409
    error_code = ErrorCode.INVALID_STATE_TRANSITION


class ConfigurationMissingError(AppError):
    status_code = 422
    error_code = ErrorCode.CONFIGURATION_MISSING


class UpstreamServiceError(AppError):
    status_code = 502
    error_code = ErrorCode.UPSTREAM_ERROR


class NotImplementedFeatureError(AppError):
    status_code = 501
    error_code = ErrorCode.NOT_IMPLEMENTED


_STATUS_TO_CODE = {
    400: ErrorCode.BAD_REQUEST,
    401: ErrorCode.UNAUTHORIZED,
    403: ErrorCode.PERMISSION_DENIED,
    404: ErrorCode.NOT_FOUND,
    405: ErrorCode.BAD_REQUEST,
    409: ErrorCode.CONFLICT,
    422: ErrorCode.VALIDATION_ERROR,
}


def error_body(error_code: str, detail: Any, tenant_id: str | None) -> dict[str, Any]:
    return {
        "error_code": error_code,
        "detail": detail,
        "tenant_id": tenant_id,
        "timestamp": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }


def _tenant_of(request: Request) -> str | None:
    ctx = getattr(request.state, "auth", None)
    if ctx is not None and getattr(ctx, "tenant_id", None):
        return str(ctx.tenant_id)
    return request.headers.get("x-tenant-id")


def register_exception_handlers(app: FastAPI) -> None:
    @app.exception_handler(AppError)
    async def _app_error(request: Request, exc: AppError) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content=error_body(exc.error_code, exc.detail, _tenant_of(request)),
        )

    @app.exception_handler(RequestValidationError)
    async def _validation_error(request: Request, exc: RequestValidationError) -> JSONResponse:
        errors = []
        for err in exc.errors():
            err = dict(err)
            err.pop("input", None)  # never echo submitted secrets back
            err.pop("ctx", None)
            errors.append(err)
        return JSONResponse(
            status_code=422,
            content=error_body(ErrorCode.VALIDATION_ERROR, errors, _tenant_of(request)),
        )

    @app.exception_handler(StarletteHTTPException)
    async def _http_error(request: Request, exc: StarletteHTTPException) -> JSONResponse:
        code = _STATUS_TO_CODE.get(exc.status_code, ErrorCode.INTERNAL_ERROR)
        return JSONResponse(
            status_code=exc.status_code,
            content=error_body(code, exc.detail, _tenant_of(request)),
            headers=getattr(exc, "headers", None),
        )

    @app.exception_handler(Exception)
    async def _unhandled(request: Request, exc: Exception) -> JSONResponse:
        logger.exception("unhandled_error", extra={"path": request.url.path})
        return JSONResponse(
            status_code=500,
            content=error_body(ErrorCode.INTERNAL_ERROR, "Internal server error", _tenant_of(request)),
        )


__all__ = [
    "AppError",
    "BadRequestError",
    "ConfigurationMissingError",
    "ConflictError",
    "ErrorCode",
    "InvalidStateTransitionError",
    "NotFoundError",
    "NotImplementedFeatureError",
    "PermissionDeniedError",
    "TenantMismatchError",
    "TokenRevokedError",
    "UnauthorizedError",
    "UpstreamServiceError",
    "error_body",
    "register_exception_handlers",
]
