"""PipaOps Contact page: store each inquiry, then mail it to PipaOps' inquiry mailbox when one is configured.

The inquiry is always kept (tenant-scoped, RLS) so nothing is lost when SMTP is down or not set up. Mail goes
through the tenant's organisation SMTP as system mail, with Reply-To set to the person who asked, and the
outcome is recorded on the inquiry (received / emailed / email_failed).
"""

from __future__ import annotations

import uuid
from typing import Callable

from common_errors import AppError
from redis.asyncio import Redis

from app.models.email_enums import EmailCategory, EmailStatus
from app.models.inquiry import InquiryStatus, VendorInquiry
from app.services.mailbox import Mailbox
from app.services.repositories.interfaces import CommunicationUnitOfWork


class TooManyInquiriesError(AppError):
    status_code = 429
    error_code = "RATE_LIMITED"


class InquiryDesk:
    def __init__(self, uow_factory: Callable[[uuid.UUID], CommunicationUnitOfWork], mailbox: Mailbox, redis: Redis,
                 *, inquiry_email: str | None, hourly_limit: int):
        self.uow_factory = uow_factory
        self.mailbox = mailbox
        self.redis = redis
        self.inquiry_email = inquiry_email
        self.hourly_limit = hourly_limit

    async def _check_rate(self, tenant_id: uuid.UUID, user_id: uuid.UUID | None) -> None:
        key = f"comms:inquiry-rate:{tenant_id}:{user_id}"
        count = await self.redis.incr(key)
        if count == 1:
            await self.redis.expire(key, 3600)
        if count > self.hourly_limit:
            raise TooManyInquiriesError("You have sent several inquiries in the last hour. Please try again later.")

    @staticmethod
    def _body(inquiry: VendorInquiry) -> str:
        lines = [
            "New inquiry from the myStock Contact page",
            "",
            f"Name:          {inquiry.full_name}",
            f"Organisation:  {inquiry.organization}",
            f"Email:         {inquiry.email}",
            f"Mobile:        {inquiry.mobile or '-'}",
            f"Service:       {inquiry.service_label}",
            f"Subject:       {inquiry.subject}",
            f"Tenant ID:     {inquiry.tenant_id}",
            f"Inquiry ID:    {inquiry.inquiry_id}",
            "",
            inquiry.message,
        ]
        return "\n".join(lines)

    async def submit(self, inquiry: VendorInquiry) -> VendorInquiry:
        await self._check_rate(inquiry.tenant_id, inquiry.user_id)
        if self.inquiry_email:
            try:
                record = await self.mailbox.send(
                    inquiry.tenant_id, to=[self.inquiry_email], cc=[],
                    subject=f"[myStock inquiry] {inquiry.service_label}: {inquiry.subject}",
                    body_text=self._body(inquiry), category=EmailCategory.VENDOR_INQUIRY.value,
                    raise_on_failure=False, reply_to=inquiry.email, actor=inquiry.user_id)
                if record.status == EmailStatus.SENT.value:
                    inquiry.status = InquiryStatus.EMAILED.value
                else:
                    inquiry.status, inquiry.email_error = InquiryStatus.EMAIL_FAILED.value, record.error
            except AppError as exc:  # e.g. the organisation has no SMTP server configured yet
                inquiry.status, inquiry.email_error = InquiryStatus.EMAIL_FAILED.value, exc.detail[:2000]
        async with self.uow_factory(inquiry.tenant_id) as uow:
            await uow.inquiries.add(inquiry)
        return inquiry
