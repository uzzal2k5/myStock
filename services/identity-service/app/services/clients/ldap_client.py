"""Microsoft Active Directory / LDAP sign-in, group lookup and connection test.

Connection parameters come from tenant settings (category ``auth_ad`` or ``auth_ldap``):

* ``enabled``           must be ``true`` (only one sign-in method is active per tenant)
* ``server_uri``        e.g. ``ldaps://dc01.corp.example:636``
* ``username_source``   ``local_part`` (default) or ``email``
* ``connect_timeout``   seconds (default 5)

and one of two ways to find the user's DN:

* direct bind: ``bind_dn_template`` e.g. ``uid={username},ou=people,dc=example,dc=com`` or
  ``{username}@corp.example``;
* search then bind: ``bind_dn`` + ``bind_password`` (secret, a read-only service account),
  ``user_search_base`` and ``user_search_filter`` e.g. ``(sAMAccountName={username})``.

Group-based access (search-then-bind only): the user's groups come from ``memberOf`` and, when
``group_search_base`` is set, from groups whose ``member``/``uniqueMember`` is the user (for AD
including nested groups). Only the group common names (CN) are compared.

Injection defence (TC-SEC-04): usernames are RDN-escaped for DN templates, filter-escaped for
searches and restricted to a safe character set for UPN templates; empty passwords never bind.
"""

from __future__ import annotations

import asyncio
import logging
import re
import uuid
from typing import Any

from dynamic_config import DynamicConfigManager
from ldap3 import BASE, Connection, Server
from ldap3.core.exceptions import LDAPException
from ldap3.utils.conv import escape_filter_chars
from ldap3.utils.dn import escape_rdn, parse_dn

from app.models.sign_in import ConnectionTest, DirectoryIdentity
from app.services.clients.settings_reader import PROVIDER_CATEGORY

logger = logging.getLogger(__name__)
_UPN_SAFE = re.compile(r"^[A-Za-z0-9._+\-@]{1,256}$")
AD_IN_CHAIN = "1.2.840.113556.1.4.1941"  # LDAP_MATCHING_RULE_IN_CHAIN: nested AD groups


def _username(email: str, username_source: str) -> str:
    return email if username_source == "email" else email.split("@", 1)[0]


def build_bind_dn(template: str, email: str, username_source: str = "local_part") -> str | None:
    username = _username(email, username_source)
    if "=" in template:  # DN template -> escape special characters
        return template.format(username=escape_rdn(username))
    if not _UPN_SAFE.match(username):
        return None
    return template.format(username=username)


def build_search_filter(template: str, email: str, username_source: str = "local_part") -> str:
    return template.format(username=escape_filter_chars(_username(email, username_source)))


def group_cn(dn: str) -> str | None:
    """CN=IT-Portal-Users,OU=Groups,DC=acme,DC=local -> it-portal-users"""
    try:
        attr, value, _ = parse_dn(dn)[0]
    except (LDAPException, IndexError, ValueError):
        return None
    return value.strip().lower() if attr.lower() == "cn" else None


def domain_root(dn: str) -> str:
    """OU=Staff,DC=acme,DC=local -> DC=acme,DC=local (where groups usually live)."""
    try:
        parts = [f"{a}={v}" for a, v, _ in parse_dn(dn) if a.lower() == "dc"]
    except LDAPException:
        return dn
    return ",".join(parts) or dn


class LdapDirectoryAuthenticator:
    def __init__(self, config: DynamicConfigManager):
        self.config = config

    # Overridden in tests: everything that touches the network goes through these two.
    @staticmethod
    def _server(uri: str, timeout: int) -> Any:
        return Server(uri, connect_timeout=timeout)

    @staticmethod
    def _connection(server: Any, user: str | None, password: str | None, timeout: int) -> Any:
        return Connection(server, user=user, password=password, receive_timeout=timeout)

    async def authenticate(self, tenant_id: uuid.UUID, provider: str, email: str,
                           password: str) -> DirectoryIdentity | None:
        if not password:
            return None
        values = await self.config.get_category(tenant_id, PROVIDER_CATEGORY[provider])
        if values.get("enabled", "false").lower() != "true" or not values.get("server_uri"):
            return None
        return await asyncio.to_thread(self.verify, values, provider, email, password)

    # ---- synchronous core (worker thread) -------------------------------------------------
    def verify(self, values: dict[str, str], provider: str, email: str, password: str) -> DirectoryIdentity | None:
        if not password:
            return None
        source = values.get("username_source", "local_part")
        timeout = int(values.get("connect_timeout") or "5")
        try:
            server = self._server(values["server_uri"], timeout)
            if self._search_mode(values):
                return self._search_and_bind(server, values, provider, email, password, timeout, source)
            if not values.get("bind_dn_template"):
                return None
            bind_dn = build_bind_dn(values["bind_dn_template"], email, source)
            if bind_dn is None:
                return None
            conn = self._connection(server, bind_dn, password, timeout)
            ok = conn.bind()
            conn.unbind()
            return DirectoryIdentity(bind_dn) if ok else None
        except LDAPException:
            logger.warning("ldap_bind_failed", extra={"server": values.get("server_uri")})
            return None

    @staticmethod
    def _search_mode(values: dict[str, str]) -> bool:
        return bool(values.get("bind_dn") and values.get("user_search_base") and values.get("user_search_filter"))

    def _service(self, server: Any, values: dict[str, str], timeout: int) -> Any | None:
        svc = self._connection(server, values["bind_dn"], values.get("bind_password", ""), timeout)
        return svc if svc.bind() else None

    def _search_and_bind(self, server: Any, values: dict[str, str], provider: str, email: str, password: str,
                         timeout: int, source: str) -> DirectoryIdentity | None:
        svc = self._service(server, values, timeout)
        if svc is None:
            logger.warning("ldap_service_bind_failed", extra={"server": values["server_uri"]})
            return None
        try:
            search = build_search_filter(values["user_search_filter"], email, source)
            svc.search(values["user_search_base"], search, attributes=["memberOf"], size_limit=2)
            entries = list(svc.entries)
            if len(entries) != 1:
                return None
            user_dn = entries[0].entry_dn
            user = self._connection(server, user_dn, password, timeout)
            if not user.bind():
                return None
            user.unbind()
            return DirectoryIdentity(user_dn, self._groups(svc, values, provider, entries[0]))
        finally:
            svc.unbind()

    @staticmethod
    def _attr_values(entry: Any, name: str) -> list[str]:
        attrs = getattr(entry, "entry_attributes_as_dict", None) or {}
        lowered = {k.lower(): v for k, v in attrs.items()}
        return [str(v) for v in lowered.get(name.lower(), [])]

    def _groups(self, svc: Any, values: dict[str, str], provider: str, entry: Any) -> frozenset[str]:
        names = {group_cn(dn) for dn in self._attr_values(entry, "memberOf")}
        base = values.get("group_search_base")
        if base:
            dn = escape_filter_chars(entry.entry_dn)
            if provider == "ad":
                flt = f"(member:{AD_IN_CHAIN}:={dn})"
            else:
                flt = f"(|(member={dn})(uniqueMember={dn}))"
            svc.search(base, flt, attributes=["cn"], size_limit=500)
            names |= {group_cn(g.entry_dn) for g in svc.entries}
        return frozenset(n for n in names if n)

    # ---- connection test -----------------------------------------------------------------
    def test(self, values: dict[str, str], provider: str, test_email: str | None = None,
             test_password: str | None = None) -> ConnectionTest:
        report = ConnectionTest()
        uri = values.get("server_uri") or ""
        timeout = int(values.get("connect_timeout") or "5")
        if not uri:
            report.add(False, "Server URI is missing")
            return report
        try:
            server = self._server(uri, timeout)
            probe = self._connection(server, None, None, timeout)
            probe.open()
            report.add(True, f"Reached {uri}")
            probe.unbind()
        except LDAPException as exc:
            report.add(False, f"Could not reach {uri}: {exc.__class__.__name__}")
            return report

        if self._search_mode(values):
            try:
                svc = self._service(server, values, timeout)
            except LDAPException as exc:
                svc = None
                logger.warning("ldap_test_service_bind", extra={"error": exc.__class__.__name__})
            if not report.add(svc is not None, "Service account signed in" if svc else
                              "Service account was rejected: check the service account DN and password"):
                return report
            try:
                svc.search(values["user_search_base"], "(objectClass=*)", search_scope=BASE, attributes=[])
                report.add(bool(svc.entries), "User search base found" if svc.entries
                           else f"User search base {values['user_search_base']} was not found")
                for key, label in (("allowed_group_cn", "Allowed group"), ("admin_group_cn", "Administrator group"),
                                   ("contributor_group_cn", "Contributor group")):
                    if values.get(key):
                        base = values.get("group_search_base") or domain_root(values["user_search_base"])
                        svc.search(base, f"(cn={escape_filter_chars(values[key])})", attributes=[], size_limit=1)
                        found = bool(svc.entries)
                        report.add(found, f"{label} '{values[key]}' found" if found
                                   else f"{label} '{values[key]}' was not found under {base}")
            except LDAPException as exc:
                report.add(False, f"Directory search failed: {exc.__class__.__name__}")
            finally:
                svc.unbind()
        elif not test_email:
            report.add(True, "Direct bind: add a test user to check the bind DN template")

        if test_email and test_password:
            ident = self.verify({**values, "enabled": "true"}, provider, test_email, test_password)
            if report.add(ident is not None, f"Test user signed in as {ident.dn}" if ident
                          else f"Test user {test_email} could not sign in"):
                groups = ", ".join(sorted(ident.groups)) or "none found"
                report.add(True, f"Test user's groups: {groups}")
        return report
