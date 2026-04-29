from __future__ import annotations

from datetime import UTC, datetime
import hashlib
import hmac
import json
import logging
from typing import Any

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, Response, status
from fastapi.responses import JSONResponse, PlainTextResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.db.models import IncomingMessage
from app.db.session import SessionLocal, get_db
from app.schemas.whatsapp import WebhookResponse, WhatsAppWebhookPayload
from app.services.case_routing_service import CaseRoutingService
from app.workers.pipeline import PipelineRunner

router = APIRouter(prefix="/webhooks", tags=["webhooks"])
logger = logging.getLogger(__name__)


def normalize_number(value: str) -> str:
    return value.replace(" ", "").replace("-", "")


def _verify_meta_signature(raw_body: bytes, signature_header: str | None) -> bool:
    if not signature_header:
        return False
    if not signature_header.startswith("sha256="):
        return False
    expected = hmac.new(
        settings.whatsapp_app_secret.encode("utf-8"),
        raw_body,
        hashlib.sha256,
    ).hexdigest()
    provided = signature_header.split("=", 1)[1]
    return hmac.compare_digest(expected, provided)


def _parse_timestamp(value: str | int | None) -> datetime:
    if value is None:
        return datetime.now(UTC)
    try:
        ts = int(str(value))
        return datetime.fromtimestamp(ts, tz=UTC).replace(tzinfo=None)
    except Exception:
        return datetime.now(UTC).replace(tzinfo=None)


def _extract_meta_audio_messages(payload: dict[str, Any]) -> list[dict[str, Any]]:
    results: list[dict[str, Any]] = []
    if payload.get("object") != "whatsapp_business_account":
        return results
    entries = payload.get("entry")
    if not isinstance(entries, list):
        return results

    for entry in entries:
        if not isinstance(entry, dict):
            continue
        changes = entry.get("changes")
        if not isinstance(changes, list):
            continue
        for change in changes:
            if not isinstance(change, dict) or change.get("field") != "messages":
                continue
            value = change.get("value")
            if not isinstance(value, dict):
                continue
            metadata = value.get("metadata", {})
            if not isinstance(metadata, dict):
                continue
            incoming_phone_id = str(metadata.get("phone_number_id") or "")
            if incoming_phone_id != settings.whatsapp_phone_number_id:
                continue
            messages = value.get("messages")
            if not isinstance(messages, list):
                continue

            for msg in messages:
                if not isinstance(msg, dict):
                    continue
                if msg.get("type") != "audio":
                    continue
                audio = msg.get("audio")
                if not isinstance(audio, dict):
                    continue
                media_id = audio.get("id")
                if not media_id:
                    continue
                results.append(
                    {
                        "whatsapp_message_id": str(msg.get("id") or ""),
                        "from_number": normalize_number(str(msg.get("from") or "")),
                        "timestamp": _parse_timestamp(msg.get("timestamp")),
                        "media_id": str(media_id),
                        "mime_type": str(audio.get("mime_type") or "audio/ogg"),
                    }
                )
    return [item for item in results if item["whatsapp_message_id"] and item["from_number"]]


def _persist_message(
    db: Session,
    *,
    whatsapp_message_id: str,
    from_number: str,
    timestamp: datetime,
    media_id: str,
    mime_type: str,
) -> IncomingMessage:
    existing = db.scalar(select(IncomingMessage).where(IncomingMessage.whatsapp_message_id == whatsapp_message_id))
    if existing:
        return existing

    routing = CaseRoutingService()
    case_id, phone_number_id = routing.resolve_case_id(db, from_number)
    message_status = "routed" if case_id else "needs_mapping"

    message = IncomingMessage(
        whatsapp_message_id=whatsapp_message_id,
        phone_number_id=phone_number_id,
        case_id=case_id,
        from_number=from_number,
        received_at=timestamp,
        media_id=media_id,
        media_mime_type=mime_type,
        media_duration_sec=None,
        status=message_status,
    )
    db.add(message)
    db.flush()
    return message


def _run_pipeline_for_message(message_id: int) -> None:
    with SessionLocal() as db:
        message = db.get(IncomingMessage, message_id)
        if not message:
            return
        try:
            runner = PipelineRunner()
            runner.run(db, message)
            db.commit()
        except Exception:
            db.rollback()
            logger.error({"event": "pipeline_background_failed", "incoming_message_id": message_id})


@router.get("/whatsapp")
def whatsapp_webhook_verify(request: Request) -> Response:
    mode = request.query_params.get("hub.mode")
    verify_token = request.query_params.get("hub.verify_token")
    challenge = request.query_params.get("hub.challenge")
    if mode == "subscribe" and verify_token == settings.whatsapp_verify_token and challenge:
        return PlainTextResponse(content=challenge, status_code=status.HTTP_200_OK)
    return PlainTextResponse(content="forbidden", status_code=status.HTTP_403_FORBIDDEN)


@router.post("/whatsapp")
async def whatsapp_webhook(
    request: Request,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
) -> Response:
    raw_body = await request.body()

    if not settings.whatsapp_enabled:
        try:
            payload = WhatsAppWebhookPayload.model_validate_json(raw_body.decode("utf-8"))
        except Exception as exc:
            raise HTTPException(status_code=422, detail="Invalid mock payload format.") from exc

        message = _persist_message(
            db,
            whatsapp_message_id=payload.whatsapp_message_id,
            from_number=normalize_number(payload.from_number),
            timestamp=payload.timestamp if isinstance(payload.timestamp, datetime) else datetime.utcnow(),
            media_id=payload.media.id,
            mime_type=payload.media.mime_type,
        )
        db.commit()
        db.refresh(message)
        response_status = message.status

        if message.status == "routed":
            runner = PipelineRunner()
            runner.run(db, message)
            db.commit()

        return JSONResponse(
            status_code=status.HTTP_202_ACCEPTED,
            content=WebhookResponse(message_id=message.whatsapp_message_id, status=response_status).model_dump(),
        )

    if not settings.whatsapp_app_secret or settings.whatsapp_app_secret == "replace_me":
        raise HTTPException(status_code=503, detail="WhatsApp configuration is incomplete.")
    if not settings.whatsapp_phone_number_id or settings.whatsapp_phone_number_id == "replace_me":
        raise HTTPException(status_code=503, detail="WhatsApp configuration is incomplete.")

    signature = request.headers.get("X-Hub-Signature-256")
    if not _verify_meta_signature(raw_body, signature):
        raise HTTPException(status_code=403, detail="Invalid webhook signature.")

    try:
        payload = json.loads(raw_body.decode("utf-8"))
    except Exception as exc:
        raise HTTPException(status_code=400, detail="Invalid JSON payload.") from exc

    events = _extract_meta_audio_messages(payload)
    routed_message_ids: list[int] = []
    for event in events:
        message = _persist_message(
            db,
            whatsapp_message_id=event["whatsapp_message_id"],
            from_number=event["from_number"],
            timestamp=event["timestamp"],
            media_id=event["media_id"],
            mime_type=event["mime_type"],
        )
        if message.status == "routed":
            routed_message_ids.append(message.id)

    db.commit()

    for message_id in routed_message_ids:
        background_tasks.add_task(_run_pipeline_for_message, message_id)

    logger.info(
        {
            "event": "whatsapp_webhook_accepted",
            "audio_event_count": len(events),
            "routed_count": len(routed_message_ids),
        }
    )
    return JSONResponse(status_code=status.HTTP_200_OK, content={"status": "ok"})
