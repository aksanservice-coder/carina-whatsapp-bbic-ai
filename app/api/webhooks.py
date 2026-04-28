import logging
from datetime import datetime

from fastapi import APIRouter, Depends, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import IncomingMessage
from app.db.session import get_db
from app.schemas.whatsapp import WebhookResponse, WhatsAppWebhookPayload
from app.services.case_routing_service import CaseRoutingService
from app.workers.pipeline import PipelineRunner

router = APIRouter(prefix="/webhooks", tags=["webhooks"])
logger = logging.getLogger(__name__)


def normalize_number(value: str) -> str:
    return value.replace(" ", "").replace("-", "")


@router.post("/whatsapp", response_model=WebhookResponse, status_code=status.HTTP_202_ACCEPTED)
def whatsapp_webhook(payload: WhatsAppWebhookPayload, db: Session = Depends(get_db)) -> WebhookResponse:
    existing = db.scalar(
        select(IncomingMessage).where(IncomingMessage.whatsapp_message_id == payload.whatsapp_message_id)
    )
    if existing:
        return WebhookResponse(message_id=existing.whatsapp_message_id, status=existing.status)

    normalized = normalize_number(payload.from_number)
    routing = CaseRoutingService()
    case_id, phone_number_id = routing.resolve_case_id(db, normalized)
    message_status = "routed" if case_id else "needs_mapping"

    message = IncomingMessage(
        whatsapp_message_id=payload.whatsapp_message_id,
        phone_number_id=phone_number_id,
        case_id=case_id,
        from_number=normalized,
        received_at=payload.timestamp if isinstance(payload.timestamp, datetime) else datetime.utcnow(),
        media_id=payload.media.id,
        media_mime_type=payload.media.mime_type,
        media_duration_sec=payload.media.duration_sec,
        status=message_status,
    )
    db.add(message)
    db.commit()
    db.refresh(message)

    logger.info({"event": "incoming_message_saved", "message_id": message.whatsapp_message_id, "status": message.status})

    response_status = message.status
    if message.status == "routed":
        runner = PipelineRunner()
        runner.run(db, message)
        db.commit()

    return WebhookResponse(message_id=message.whatsapp_message_id, status=response_status)
