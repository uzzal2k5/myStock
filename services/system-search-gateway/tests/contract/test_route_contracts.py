"""API contract compliance: every non-public route is RBAC-guarded; paths match the ICD."""

from fastapi.routing import APIRoute

from src.api.rest.routes.system_routes import PUBLIC_PATHS, internal_router, router

EXPECTED = {
    ("GET", "/api/v1/system/settings"),
    ("PUT", "/api/v1/system/settings/{category}/{key}"),
    ("GET", "/api/v1/system/search"),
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
