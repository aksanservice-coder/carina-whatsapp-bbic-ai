from datetime import datetime

from pydantic import BaseModel


class MediaPayload(BaseModel):
    id: str
    mime_type: str
    duration_sec: int | None = None


class WhatsAppWebhookPayload(BaseModel):
    whatsapp_message_id: str
    from_number: str
    timestamp: datetime
    media: MediaPayload


class WebhookResponse(BaseModel):
    message_id: str
    status: str
