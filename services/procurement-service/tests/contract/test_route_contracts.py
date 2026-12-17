"""API contract compliance: every non-public route is RBAC-guarded; the PR/PO endpoints exist."""

from fastapi.routing import APIRoute

from app.routes.procurement_routes import PUBLIC_PATHS, router

P = "/api/v1/procurement"
EXPECTED = {
    ("GET", f"{P}/requisitions"), ("POST", f"{P}/requisitions"),
    ("GET", f"{P}/requisitions/{{pr_id}}"), ("PATCH", f"{P}/requisitions/{{pr_id}}"),
    ("POST", f"{P}/requisitions/{{pr_id}}/status"),
    ("POST", f"{P}/requisitions/{{pr_id}}/purchase-order"), ("PATCH", f"{P}/requisitions/{{pr_id}}/purchase-order"),
    ("POST", f"{P}/requisitions/{{pr_id}}/purchase-order/status"),
    ("POST", f"{P}/requisitions/{{pr_id}}/items"), ("PATCH", f"{P}/requisitions/{{pr_id}}/items/{{item_id}}"),
    ("GET", f"{P}/requisitions/{{pr_id}}/audit"), ("GET", f"{P}/reports/{{kind}}"),
    ("POST", f"{P}/requisitions/{{pr_id}}/upload-quote"), ("POST", f"{P}/requisitions/{{pr_id}}/convert-assets"),
}


def _routes():
    return [r for r in router.routes if isinstance(r, APIRoute)]


def test_icd_endpoints_exist():
    present = {(m, r.path) for r in _routes() for m in r.methods}
    assert EXPECTED <= present


def test_no_standalone_purchase_order_route():
    """A PO is only ever reached through its PR."""
    for route in _routes():
        if "purchase-order" in route.path:
            assert route.path.startswith(f"{P}/requisitions/{{pr_id}}/")


def test_every_protected_route_declares_require_permission():
    for route in _routes():
        if route.path in PUBLIC_PATHS:
            continue
        rbac = [getattr(d.dependency, "__rbac__", None) for d in route.dependencies]
        assert any(rbac), f"{route.methods} {route.path} lacks require_permission"
