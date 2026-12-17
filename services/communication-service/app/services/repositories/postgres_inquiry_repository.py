from __future__ import annotations

import dataclasses
import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.db.email_models import VendorInquiryModel as M
from app.models.inquiry import VendorInquiry
from app.services.repositories.interfaces import InquiryRepository

_FIELDS = [f.name for f in dataclasses.fields(VendorInquiry)]


class PostgresInquiryRepository(InquiryRepository):
    def __init__(self, session: AsyncSession, tenant_id: uuid.UUID):
        self.s, self.t = session, tenant_id

    async def add(self, inquiry: VendorInquiry) -> None:
        self.s.add(M(**{f: getattr(inquiry, f) for f in _FIELDS}))
        await self.s.flush()
