import uuid

import pytest
from tenant_auth import flatten, has_permission

from app.models.tenant import Tenant, slugify
from app.models.user import User
from app.models.password_policy import password_policy_violations
from app.models.permission_matrix import PermissionMatrix
from app.services.clients.ldap_client import build_bind_dn


def test_permission_matrix_validates_and_flattens():
    m = PermissionMatrix.from_mapping({"vm": ["read"], "hardware": ["write", "read"], "vault": []})
    assert m.flatten() == ["hardware:read", "hardware:write", "vm:read"]
    with pytest.raises(ValueError):
        PermissionMatrix.from_mapping({"nuclear": ["launch"]})
    with pytest.raises(ValueError):
        PermissionMatrix.from_mapping({"vm": ["reveal"]})


def test_wildcard_expands_to_module_actions():
    perms = flatten({"vault": ["*"]})
    assert "vault:reveal" in perms and has_permission(perms, "vault", "audit")
    assert not has_permission(perms, "vm", "read")


def test_password_policy():
    assert password_policy_violations("Str0ng!AdminPassword#2026") == []
    assert len(password_policy_violations("short")) >= 3


def test_tenant_id_slug_rules():
    assert Tenant(name="Acme", slug="ACME").slug == "acme"
    for bad in ("-bad-", "has space", "admin", ""):
        with pytest.raises(ValueError):
            Tenant(name="Bad", slug=bad)


def test_slugify_makes_plain_text_tenant_id():
    assert slugify("Acme Corp (EU)") == "acme-corp-eu"
    assert slugify("  Café   Ünïcode ") == "cafe-unicode"
    assert slugify("x" * 80) == "x" * 63


def test_federated_user_cannot_have_password():
    with pytest.raises(ValueError):
        User(tenant_id=uuid.uuid4(), email="a@acme.com", auth_provider="ad", password_hash="x")


@pytest.mark.parametrize("email", ["*)(uid=*))(|(uid=*@acme.com", "admin)(|(objectClass=*@acme.com"])
def test_ldap_dn_escaping_blocks_filter_injection(email):
    dn = build_bind_dn("uid={username},ou=people,dc=acme,dc=com", email)
    local = email.split("@")[0]
    assert local not in dn  # raw payload never reaches the DN unescaped
    assert "\\," in dn or "\\28" in dn or "\\2a" in dn.lower() or "\\" in dn


def test_upn_template_rejects_unsafe_username():
    assert build_bind_dn("{username}@corp.acme.com", "j.doe@acme.com") == "j.doe@corp.acme.com"
    assert build_bind_dn("{username}@corp.acme.com", "bad*)(x@acme.com") is None


def test_contributor_group_makes_contributors():
    from app.models.role import TenantRole
    from app.models.sign_in import GroupPolicy, decide_access

    policy = GroupPolicy.from_settings({"allowed_group_cn": "Portal", "admin_group_cn": "Admins",
                                        "contributor_group_cn": "Editors"})
    assert policy.group_based and policy.contributor_group == "editors"
    assert decide_access(policy, frozenset({"admins", "editors"})).tenant_role is TenantRole.ADMIN
    editor = decide_access(policy, frozenset({"editors"}))
    assert editor.allowed and editor.tenant_role is TenantRole.CONTRIBUTOR and editor.matched == ("editors",)
    member = decide_access(policy, frozenset({"portal"}))
    assert member.tenant_role is TenantRole.USER
    assert not decide_access(policy, frozenset({"other"})).allowed
    assert TenantRole.CONTRIBUTOR.label == "Contributor" and TenantRole.USER.label == "Tenant User"
    assert GroupPolicy.from_settings({"contributor_group_cn": "Editors"}).group_based
