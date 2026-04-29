from pathlib import Path
import base64
import os
import uuid

import pytest
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from app.core.config import settings
from app.services.whatsapp_media_client import WhatsAppMediaClient, WhatsAppMediaError


class _FakeResponse:
    def __init__(self, status_code: int, payload: dict | None = None, content: bytes | None = None, headers: dict | None = None):
        self.status_code = status_code
        self._payload = payload or {}
        self.content = content or b""
        self.headers = headers or {}

    def json(self):
        return self._payload


def _temp_media_dir(monkeypatch) -> Path:
    root = Path(".tmp") / f"wa_media_{uuid.uuid4().hex}"
    root.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(settings, "whatsapp_media_dir", str(root))
    return root


def test_whatsapp_media_client_mock_mode_returns_stub(monkeypatch):
    monkeypatch.setattr(settings, "whatsapp_enabled", False)
    client = WhatsAppMediaClient()
    result = client.download_media("media-stub-1")
    assert result["media_id"] == "media-stub-1"
    assert result["sha256"] == "stub_sha256"


def test_whatsapp_media_client_rejects_invalid_key(monkeypatch):
    monkeypatch.setattr(settings, "whatsapp_enabled", True)
    monkeypatch.setattr(settings, "whatsapp_access_token", "token")
    monkeypatch.setattr(settings, "whatsapp_phone_number_id", "pnid")
    monkeypatch.setattr(settings, "whatsapp_app_secret", "app-secret")
    monkeypatch.setattr(settings, "whatsapp_media_encryption_key", base64.b64encode(b"short").decode("utf-8"))

    client = WhatsAppMediaClient()
    with pytest.raises(WhatsAppMediaError) as exc:
        client.store_encrypted_audio(b"abc", "audio/ogg")
    assert exc.value.error_code == "WHATSAPP_MEDIA_KEY_INVALID"


def test_whatsapp_media_client_download_and_encrypt(monkeypatch):
    media_dir = _temp_media_dir(monkeypatch)
    key = os.urandom(32)
    monkeypatch.setattr(settings, "whatsapp_enabled", True)
    monkeypatch.setattr(settings, "whatsapp_access_token", "token")
    monkeypatch.setattr(settings, "whatsapp_phone_number_id", "pnid")
    monkeypatch.setattr(settings, "whatsapp_app_secret", "app-secret")
    monkeypatch.setattr(settings, "whatsapp_media_encryption_key", base64.b64encode(key).decode("utf-8"))
    monkeypatch.setattr(settings, "whatsapp_graph_api_version", "v23.0")

    client = WhatsAppMediaClient()
    plain_audio = b"OggS\x00\x01\x02demo-audio"
    responses = [
        _FakeResponse(200, payload={"url": "https://example.invalid/download", "mime_type": "audio/ogg"}),
        _FakeResponse(200, content=plain_audio),
    ]
    monkeypatch.setattr(client, "_request_with_retry", lambda *_args, **_kwargs: responses.pop(0))

    result = client.download_media("media-live-1")
    encrypted_path = Path(result["local_encrypted_path"])
    work_path = Path(result["local_work_path"])
    assert encrypted_path.exists()
    assert work_path.exists()
    assert result["size_bytes"] == len(plain_audio)
    assert result["sha256"]

    blob = encrypted_path.read_bytes()
    nonce, ciphertext = blob[:12], blob[12:]
    decrypted = AESGCM(key).decrypt(nonce, ciphertext, None)
    assert decrypted == plain_audio
    assert work_path.read_bytes() == plain_audio
    assert str(encrypted_path).startswith(str(media_dir))
