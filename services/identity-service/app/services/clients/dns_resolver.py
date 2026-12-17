"""DNS TXT lookups for tenant domain verification (dnspython's async resolver, system nameservers)."""

from __future__ import annotations

import logging

import dns.asyncresolver
import dns.exception
import dns.resolver

logger = logging.getLogger(__name__)


class DnsTxtResolver:
    def __init__(self, timeout_seconds: float = 5.0):
        self.timeout = timeout_seconds

    async def txt_records(self, name: str) -> list[str]:
        try:
            answer = await dns.asyncresolver.resolve(name, "TXT", lifetime=self.timeout)
        except (dns.resolver.NXDOMAIN, dns.resolver.NoAnswer, dns.resolver.NoNameservers):
            return []
        except dns.exception.DNSException:
            logger.warning("domain_txt_lookup_failed", extra={"name": name})
            return []
        return [b"".join(r.strings).decode("utf-8", "replace") for r in answer]
