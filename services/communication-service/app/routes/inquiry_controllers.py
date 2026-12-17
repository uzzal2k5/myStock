"""PipaOps Contact page inquiries: any signed-in user may send one for their own tenant."""

from __future__ import annotations

from fastapi import Depends
from tenant_auth import AuthContext, get_auth_context

from app.core.dependencies import inquiry_desk
from app.models.inquiry import InquiryStatus, VendorInquiry
from app.schemas.email_dtos import InquiryRequest, InquiryResponse
from app.services.vendor_inquiries import InquiryDesk


async def submit_inquiry(body: InquiryRequest, ctx: AuthContext = Depends(get_auth_context),
                         desk: InquiryDesk = Depends(inquiry_desk)) -> InquiryResponse:
    inquiry = await desk.submit(VendorInquiry(
        tenant_id=ctx.tenant_id, user_id=ctx.user_id, full_name=body.full_name, organization=body.organization,
        email=str(body.email), mobile=body.mobile, service=body.service.value, subject=body.subject,
        message=body.message))
    return InquiryResponse(inquiry_id=inquiry.inquiry_id, status=inquiry.status,
                           emailed=inquiry.status == InquiryStatus.EMAILED.value, created_at=inquiry.created_at)
