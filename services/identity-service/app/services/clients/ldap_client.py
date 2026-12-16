"""MS Active Directory / OpenLDAP simple-bind authenticator.

Connection parameters come from tenant settings (category ``auth_ad`` or ``auth_ldap``):

* ``server_uri``        e.g. ``ldaps://dc01.corp.example:636``
* ``bind_dn_template``  e.g. ``uid={username},ou=people,dc=example,dc=com`` or ``{username}@corp.example``
* ``username_source``   ``local_part`` (default) or ``email``
* ``connect_timeout``   seconds (default 5)

Injection defence (TC-SEC-04): usernames are RDN-escaped for DN templates and restricted to a
safe character set for UPN templates; empty passwords are rejected before any bind.
"""

from __future__ import annotations

import asyncio
import logging
import re
import uuid

from dynamic_config import DynamicConfigManager
from ldap3 import Connection, Server
from ldap3.core.exceptions import LDAPException
from ldap3.utils.dn import escape_rdn

from app.services.clients.settings_reader import PROVIDER_CATEGORY

logger = logging.getLogger(__name__)
_UPN_SAFE = re.compile(r"^[A-Za-z0-9._+\-@]{1,256}$")


def build_bind_dn(template: str, email: str, username_source: str = "local_part") -> str | None:
    username = email if username_source == "email" else email.split("@", 1)[0]
    if "=" in template:  # DN template -> escape special characters
        return template.format(username=escape_rdn(username))
    if not _UPN_SAFE.match(username):
        return None
    return template.format(username=username)


class LdapDirectoryAuthenticator:
    def __init__(self, config: DynamicConfigManager):
        self.config = config

    async def authenticate(self, tenant_id: uuid.UUID, provider: str, email: str, password: str) -> bool:
        if not password:
            return False
        values = await self.config.require_category(
            tenant_id, PROVIDER_CATEGORY[provider], ["server_uri", "bind_dn_template"]
        )
        bind_dn = build_bind_dn(values["bind_dn_template"], email, values.get("username_source", "local_part"))
        if bind_dn is None:
            return False
        timeout = int(values.get("connect_timeout", "5"))
        return await asyncio.to_thread(self._bind, values["server_uri"], bind_dn, password, timeout)

    @staticmethod
    def _bind(server_uri: str, bind_dn: str, password: str, timeout: int) -> bool:
        try:
            server = Server(server_uri, connect_timeout=timeout)
            conn = Connection(server, user=bind_dn, password=password, receive_timeout=timeout)
            ok = conn.bind()
            conn.unbind()
            return bool(ok)
        except LDAPException:
            logger.warning("ldap_bind_failed", extra={"server": server_uri})
            return False
