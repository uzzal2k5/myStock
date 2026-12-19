"""API contract compliance: every non-public route is RBAC-guarded; paths match the ICD."""

from fastapi.routing import APIRoute

from app.routes.vault_routes import PUBLIC_PATHS, router

EXPECTED = {
    ("GET", "/api/v1/vault/credentials"), ("POST", "/api/v1/vault/credentials"),
    ("POST", "/api/v1/vault/credentials/{vault_id}/reveal"),
    ("PATCH", "/api/v1/vault/credentials/{vault_id}"), ("DELETE", "/api/v1/vault/credentials/{vault_id}"),
    ("GET", "/api/v1/vault/audit-logs"),
    ("POST", "/api/v1/vault/credentials/{vault_id}/shares"),
    ("DELETE", "/api/v1/vault/credentials/{vault_id}/shares/{user_id}"),
    ("GET", "/api/v1/vault/share-recipients"),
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
