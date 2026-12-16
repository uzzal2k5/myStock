from __future__ import annotations

from event_bus import EventPublisher, Topics

from ...domain.entities.email import EmailRecord


class EmailIndexPublisher:
    """Publishes stored emails to the search indexer (module ``emails``)."""

    def __init__(self, publisher: EventPublisher):
        self.publisher = publisher

    async def email_stored(self, record: EmailRecord) -> None:
        await self.publisher.publish(Topics.ASSET_CHANGED, str(record.tenant_id), {
            "module": "emails", "record_id": str(record.email_id), "action": "upsert",
            "title": record.subject or "(no subject)",
            "highlight": f"{record.direction} • {record.sender} • {record.sent_received_at:%Y-%m-%d}",
            "text": " ".join([record.subject or "", record.sender, " ".join(record.recipients),
                              (record.body_text or "")[:5000]])})
