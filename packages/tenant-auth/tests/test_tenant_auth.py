import uuid

import fakeredis.aioredis
import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient

from common_errors import UnauthorizedError, register_exception_handlers
from tenant_auth import TenantAuth, TokenService, require_permission
from tenant_auth.testing import TEST_JWT_SECRET, make_auth_headers


def test_token_validation():
    tokens = TokenService(TEST_JWT_SECRET)
    with pytest.raises(ValueError):
        TokenService("short")
    with pytest.raises(UnauthorizedError):
        tokens.decode("garbage")
    other = TokenService("x" * 40)
    tok = other.issue_access_token(user_id=uuid.uuid4(), tenant_id=uuid.uuid4(), role_id=None, role=None,
                                   email=None, permissions=[], perm_v=1)
    with pytest.raises(UnauthorizedError):
        tokens.decode(tok)  # wrong signature


async def test_guard_end_to_end():
    redis = fakeredis.aioredis.FakeRedis()
    tokens = TokenService(TEST_JWT_SECRET)
    app = FastAPI()
    register_exception_handlers(app)
    app.state.tenant_auth = TenantAuth(tokens, redis)

    @app.get("/vms", dependencies=[Depends(require_permission("vm", "read"))])
    async def vms():
        return {"ok": True}

    tid = uuid.uuid4()
    good = await make_auth_headers(tokens, redis, tenant_id=tid, permissions=["vm:read"])
    nope = await make_auth_headers(tokens, redis, tenant_id=tid, permissions=["hardware:read"])
    c = TestClient(app)
    assert c.get("/vms", headers=good).status_code == 200
    assert c.get("/vms", headers=nope).status_code == 403
    assert c.get("/vms", headers={**good, "X-Tenant-ID": str(uuid.uuid4())}).json()["error_code"] == "TENANT_MISMATCH"
    assert c.get("/vms", headers={**good, "X-Tenant-ID": "not-a-uuid"}).status_code == 403
    assert c.get("/vms").status_code == 401
    await redis.incr(next(iter([k async for k in redis.scan_iter("tenant:*:perm_v")])))
    # perm_v bumped for one of the two users -> at least one is now revoked
    codes = {c.get("/vms", headers=good).status_code, c.get("/vms", headers=nope).status_code}
    assert 401 in codes
    with pytest.raises(ValueError):
        require_permission("vm", "fly")


def test_tenant_admin_permission_is_reserved():
    from tenant_auth import full_access_matrix, read_only_matrix, validate_matrix

    assert "tenant" not in full_access_matrix()
    assert "tenant" not in read_only_matrix()
    with pytest.raises(ValueError):
        validate_matrix({"tenant": ["admin"]})
    with pytest.raises(ValueError):
        validate_matrix({"tenant": ["*"]})


async def test_tenant_slug_header_and_admin_guard():
    from tenant_auth import require_tenant_admin

    redis = fakeredis.aioredis.FakeRedis()
    tokens = TokenService(TEST_JWT_SECRET)
    app = FastAPI()
    register_exception_handlers(app)
    app.state.tenant_auth = TenantAuth(tokens, redis)

    @app.get("/admin", dependencies=[Depends(require_tenant_admin())])
    async def admin():
        return {"ok": True}

    tid = uuid.uuid4()
    admin_h = await make_auth_headers(tokens, redis, tenant_id=tid, tenant_slug="acme-corp")
    user_h = await make_auth_headers(tokens, redis, tenant_id=tid, tenant_slug="acme-corp", tenant_admin=False)
    c = TestClient(app)
    assert c.get("/admin", headers=admin_h).status_code == 200
    assert c.get("/admin", headers={**admin_h, "X-Tenant-ID": "ACME-corp"}).status_code == 200
    assert c.get("/admin", headers={**admin_h, "X-Tenant-ID": "other"}).status_code == 403
    assert c.get("/admin", headers=user_h).status_code == 403
    ctx = tokens.decode(admin_h["Authorization"].split()[1])
    assert ctx.is_tenant_admin and ctx.tenant_slug == "acme-corp" and ctx.tenant_role == "tenant_admin"


def test_effective_permissions_per_tenant_role():
    from tenant_auth import AuthContext, contributor_matrix, effective_permissions, flatten, read_only_matrix

    admin = effective_permissions("tenant_admin", [])
    assert "tenant:admin" in admin and "vault:audit" in admin and "users:write" in admin

    contributor = set(effective_permissions("contributor", []))
    assert {"vm:write", "hardware:delete", "vault:write", "vault:reveal", "vault:delete", "tasks:write"} <= contributor
    assert not contributor & {"users:read", "users:write", "roles:write", "settings:write", "vault:audit",
                              "procurement:approve", "tenant:admin"}
    assert "tenant" not in contributor_matrix()
    # A role can explicitly authorise more, but never the reserved tenant:admin.
    extra = set(effective_permissions("contributor", ["users:read", "tenant:admin"]))
    assert "users:read" in extra and "tenant:admin" not in extra

    reader = set(effective_permissions("tenant_user", flatten(read_only_matrix())))
    assert "vault:read" in reader and not {p for p in reader if p.endswith((":write", ":delete"))}
    # Tenant Users never hold Vault write/reveal, even when a custom role grants them.
    granted = set(effective_permissions("tenant_user", ["vm:write", "vault:write", "vault:reveal", "vault:read"]))
    assert granted == {"vm:write", "vault:read"}
    # Unknown tenant roles get the least privilege.
    assert set(effective_permissions("superuser", ["vault:reveal"])) == set()

    ctx = AuthContext(user_id=uuid.uuid4(), tenant_id=uuid.uuid4(), role_id=None, role=None, email=None,
                      tenant_role="contributor")
    assert ctx.is_contributor and ctx.effective_tenant_role == "contributor"
    assert AuthContext(user_id=uuid.uuid4(), tenant_id=uuid.uuid4(), role_id=None, role=None, email=None,
                       tenant_role="contributor", permissions=frozenset({"tenant:admin"})).effective_tenant_role \
        == "tenant_admin"
    assert AuthContext(user_id=uuid.uuid4(), tenant_id=uuid.uuid4(), role_id=None, role=None,
                       email=None).effective_tenant_role == "tenant_user"
