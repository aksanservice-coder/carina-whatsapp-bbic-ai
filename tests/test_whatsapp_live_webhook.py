import hashlib
import hmac
import json
from sqlalchemy import func, select

from app.core.config import settings
from app.db.models import IncomingMessage


def _meta_payload(*, wamid: str, from_number: str, phone_number_id: str, message_type: str = "audio") -> dict:
    message_obj: dict = {
        "from": from_number,
        "id": wamid,
        "timestamp": "1714305600",
        "type": message_type,
    }
    if message_type == "audio":
        message_obj["audio"] = {"mime_type": "audio/ogg; codecs=opus", "id": "media-audio-1", "voice": True}
    return {
        "object": "whatsapp_business_account",
        "entry": [
            {
                "id": "waba-1",
                "changes": [
                    {
                        "field": "messages",
                        "value": {
                            "messaging_product": "whatsapp",
                            "metadata": {
                                "display_phone_number": "46701111111",
                                "phone_number_id": phone_number_id,
                            },
                            "messages": [message_obj],
                        },
                    }
                ],
            }
        ],
    }


def _sign(raw_body: bytes, secret: str) -> str:
    digest = hmac.new(secret.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()
    return f"sha256={digest}"


def test_whatsapp_verify_get_success_and_forbidden(client, monkeypatch):
    monkeypatch.setattr(settings, "whatsapp_verify_token", "verify-123")
    ok = client.get(
        "/webhooks/whatsapp",
        params={"hub.mode": "subscribe", "hub.verify_token": "verify-123", "hub.challenge": "999"},
    )
    forbidden = client.get(
        "/webhooks/whatsapp",
        params={"hub.mode": "subscribe", "hub.verify_token": "wrong", "hub.challenge": "999"},
    )
    assert ok.status_code == 200
    assert ok.text == "999"
    assert forbidden.status_code == 403


def test_whatsapp_live_post_requires_valid_signature(client, monkeypatch):
    monkeypatch.setattr(settings, "whatsapp_enabled", True)
    monkeypatch.setattr(settings, "whatsapp_app_secret", "super-secret")
    monkeypatch.setattr(settings, "whatsapp_phone_number_id", "pnid-1")
    monkeypatch.setattr(settings, "whatsapp_access_token", "token")

    payload = _meta_payload(wamid="wamid.sig", from_number="46709999999", phone_number_id="pnid-1")
    raw = json.dumps(payload).encode("utf-8")
    bad = client.post("/webhooks/whatsapp", data=raw, headers={"Content-Type": "application/json"})
    assert bad.status_code == 403

    good = client.post(
        "/webhooks/whatsapp",
        data=raw,
        headers={"Content-Type": "application/json", "X-Hub-Signature-256": _sign(raw, "super-secret")},
    )
    assert good.status_code == 200
    assert good.json()["status"] == "ok"


def test_whatsapp_live_post_audio_saved_needs_mapping_and_dedupe(client, db_session, monkeypatch):
    monkeypatch.setattr(settings, "whatsapp_enabled", True)
    monkeypatch.setattr(settings, "whatsapp_app_secret", "super-secret")
    monkeypatch.setattr(settings, "whatsapp_phone_number_id", "pnid-1")
    monkeypatch.setattr(settings, "whatsapp_access_token", "token")

    payload = _meta_payload(wamid="wamid.audio1", from_number="46701234567", phone_number_id="pnid-1")
    raw = json.dumps(payload).encode("utf-8")
    headers = {"Content-Type": "application/json", "X-Hub-Signature-256": _sign(raw, "super-secret")}

    first = client.post("/webhooks/whatsapp", data=raw, headers=headers)
    second = client.post("/webhooks/whatsapp", data=raw, headers=headers)
    assert first.status_code == 200
    assert second.status_code == 200

    total = db_session.scalar(select(func.count(IncomingMessage.id)))
    assert total == 1
    row = db_session.scalar(select(IncomingMessage).where(IncomingMessage.whatsapp_message_id == "wamid.audio1"))
    assert row is not None
    assert row.status == "needs_mapping"
    assert row.media_id == "media-audio-1"
    assert row.media_mime_type.startswith("audio/ogg")


def test_whatsapp_live_post_ignores_wrong_phone_id_and_non_audio(client, db_session, monkeypatch):
    monkeypatch.setattr(settings, "whatsapp_enabled", True)
    monkeypatch.setattr(settings, "whatsapp_app_secret", "super-secret")
    monkeypatch.setattr(settings, "whatsapp_phone_number_id", "pnid-accepted")
    monkeypatch.setattr(settings, "whatsapp_access_token", "token")

    wrong_phone_payload = _meta_payload(
        wamid="wamid.wrongphone",
        from_number="46701230000",
        phone_number_id="pnid-other",
    )
    non_audio_payload = _meta_payload(
        wamid="wamid.text",
        from_number="46701230001",
        phone_number_id="pnid-accepted",
        message_type="text",
    )

    for payload in (wrong_phone_payload, non_audio_payload):
        raw = json.dumps(payload).encode("utf-8")
        headers = {"Content-Type": "application/json", "X-Hub-Signature-256": _sign(raw, "super-secret")}
        res = client.post("/webhooks/whatsapp", data=raw, headers=headers)
        assert res.status_code == 200

    total = db_session.scalar(select(func.count(IncomingMessage.id)))
    assert total == 0
