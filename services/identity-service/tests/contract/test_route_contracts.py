"""API contract compliance: every non-public route is RBAC-guarded; paths match the ICD."""

from fastapi.routing import APIRoute

from src.api.rest.routes.identity_routes import PUBLIC_PATHS, internal_router, router

EXPECTED = {
    ("POST", "/api/v1/identity/tenants"),
    ("POST", "/api/v1/identity/auth/login"),
    ("GET", "/api/v1/identity/auth/sso/{provider}/authorize"),
    ("POST", "/api/v1/identity/auth/sso/{provider}/callback"),
    ("POST", "/api/v1/identity/auth/refresh"),
    ("GET", "/api/v1/identity/users"),
    ("POST", "/api/v1/identity/users"),
    ("PATCH", "/api/v1/identity/users/{user_id}"),
    ("GET", "/api/v1/identity/roles"),
    ("POST", "/api/v1/identity/roles"),
}


def _routes():
    return [r for r in router.routes if isinstance(r, APIRoute)]


def test_icd_endpoints_exist():
    present = {(m, r.path) for r in _routes() for m in r.methods}
    assert EXPECTED <= present


def test_every_protected_route_declares_require_permission():
    for route in _routes():
        if route.path in PUBLIC_PATHS:
            continue
        rbac = [getattr(d.dependency, "__rbac__", None) for d in route.dependencies]
        assert any(rbac), f"{route.methods} {route.path} lacks require_permission"


def test_internal_routes_require_service_token():
    names = {d.dependency.__name__ for d in internal_router.dependencies}
    assert "require_internal_service" in names
