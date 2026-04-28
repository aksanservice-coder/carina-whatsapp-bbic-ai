from datetime import datetime

from sqlalchemy import func, select

from app.db.models import IncomingMessage


def _payload(message_id: str, from_number: str) -> dict:
    return {
        "whatsapp_message_id": message_id,
        "from_number": from_number,
        "timestamp": datetime.utcnow().isoformat(),
        "media": {"id": "media-1", "mime_type": "audio/ogg", "duration_sec": 12},
    }


def test_webhook_creates_message_needs_mapping(client, db_session):
    res = client.post("/webhooks/whatsapp", json=_payload("wamid-1", "+46700000001"))
    assert res.status_code == 202
    assert res.json()["status"] == "needs_mapping"

    total = db_session.scalar(select(func.count(IncomingMessage.id)))
    assert total == 1


def test_webhook_deduplicates_by_whatsapp_message_id(client, db_session):
    first = client.post("/webhooks/whatsapp", json=_payload("wamid-dup", "+46700000002"))
    second = client.post("/webhooks/whatsapp", json=_payload("wamid-dup", "+46700000002"))
    assert first.status_code == 202
    assert second.status_code == 202

    total = db_session.scalar(select(func.count(IncomingMessage.id)))
    assert total == 1
