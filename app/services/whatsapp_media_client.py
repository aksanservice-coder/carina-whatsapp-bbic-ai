from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path
from time import sleep
from uuid import uuid4
import base64
import hashlib
import logging
import os

import httpx
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from app.core.config import settings

logger = logging.getLogger(__name__)


class WhatsAppMediaError(RuntimeError):
    def __init__(self, error_code: str, message: str, *, retryable: bool = False) -> None:
        super().__init__(message)
        self.error_code = error_code
        self.retryable = retryable


class WhatsAppMediaClient:
    def __init__(self) -> None:
        self.enabled = settings.whatsapp_enabled
        self.timeout_sec = max(1, settings.whatsapp_timeout_sec)
        self.retry_max = max(0, settings.whatsapp_retry_max)
        self.graph_api_version = settings.whatsapp_graph_api_version.strip() or "v23.0"

    def download_media(self, media_id: str) -> dict:
        if not self.enabled:
            return {
                "media_id": media_id,
                "local_encrypted_path": f"/tmp/{media_id}.enc",
                "sha256": "stub_sha256",
                "size_bytes": 1024,
                "retention_delete_at": None,
            }

        metadata = self.get_media_metadata(media_id)
        media_url = metadata.get("url")
        if not media_url:
            raise WhatsAppMediaError("WHATSAPP_MEDIA_URL_MISSING", "Media URL missing in metadata response.")

        media_bytes = self.download_media_bytes(media_url)
        sha_hex = hashlib.sha256(media_bytes).hexdigest()
        mime_type = str(metadata.get("mime_type") or "audio/ogg")
        encrypted_path = self.store_encrypted_audio(media_bytes, mime_type)
        work_path = self._store_work_audio(media_bytes, mime_type)
        retention_delete_at = datetime.utcnow() + timedelta(hours=max(1, settings.whatsapp_media_retention_hours))

        logger.info(
            {
                "event": "whatsapp_media_stored",
                "media_id": media_id,
                "size_bytes": len(media_bytes),
            }
        )

        return {
            "media_id": media_id,
            "local_encrypted_path": encrypted_path,
            "local_work_path": work_path,
            "sha256": sha_hex,
            "size_bytes": len(media_bytes),
            "retention_delete_at": retention_delete_at,
        }

    def get_media_metadata(self, media_id: str) -> dict:
        self._validate_live_config()
        url = f"https://graph.facebook.com/{self.graph_api_version}/{media_id}"
        headers = self._auth_headers()

        response = self._request_with_retry("GET", url, headers=headers)
        if response.status_code >= 400:
            raise self._error_from_response(response, "WHATSAPP_MEDIA_METADATA_FAILED")

        payload = response.json()
        if not isinstance(payload, dict):
            raise WhatsAppMediaError("WHATSAPP_MEDIA_METADATA_INVALID", "Invalid media metadata response.")
        return payload

    def download_media_bytes(self, media_url: str) -> bytes:
        headers = self._auth_headers()
        response = self._request_with_retry("GET", media_url, headers=headers)
        if response.status_code >= 400:
            raise self._error_from_response(response, "WHATSAPP_MEDIA_DOWNLOAD_FAILED")
        return response.content

    def store_encrypted_audio(self, media_bytes: bytes, mime_type: str) -> str:
        key = self._decode_encryption_key()
        aesgcm = AESGCM(key)
        nonce = os.urandom(12)
        ciphertext = aesgcm.encrypt(nonce, media_bytes, None)

        output_dir = Path(settings.whatsapp_media_dir)
        output_dir.mkdir(parents=True, exist_ok=True)
        file_name = f"{uuid4().hex}.{self._safe_extension_for_mime(mime_type)}.enc"
        file_path = output_dir / file_name
        file_path.write_bytes(nonce + ciphertext)
        self._restrict_permissions(file_path)
        return str(file_path)

    def _decode_encryption_key(self) -> bytes:
        raw = settings.whatsapp_media_encryption_key
        if not raw or raw == "replace_me":
            raise WhatsAppMediaError(
                "WHATSAPP_MEDIA_KEY_MISSING",
                "WHATSAPP_MEDIA_ENCRYPTION_KEY is missing.",
            )
        try:
            key = base64.b64decode(raw)
        except Exception as exc:  # pragma: no cover - defensive
            raise WhatsAppMediaError("WHATSAPP_MEDIA_KEY_INVALID", "Encryption key is not valid base64.") from exc
        if len(key) != 32:
            raise WhatsAppMediaError("WHATSAPP_MEDIA_KEY_INVALID", "Encryption key must decode to exactly 32 bytes.")
        return key

    def _safe_extension_for_mime(self, mime_type: str) -> str:
        lowered = (mime_type or "").lower()
        if "ogg" in lowered:
            return "ogg"
        if "mpeg" in lowered or "mp3" in lowered:
            return "mp3"
        if "wav" in lowered:
            return "wav"
        if "m4a" in lowered or "mp4" in lowered:
            return "m4a"
        return "audio"

    def _store_work_audio(self, media_bytes: bytes, mime_type: str) -> str:
        output_dir = Path(settings.whatsapp_media_dir) / "work"
        output_dir.mkdir(parents=True, exist_ok=True)
        extension = self._safe_extension_for_mime(mime_type)
        path = output_dir / f"{uuid4().hex}.{extension}"
        path.write_bytes(media_bytes)
        self._restrict_permissions(path)
        return str(path)

    def _restrict_permissions(self, file_path: Path) -> None:
        try:
            os.chmod(file_path, 0o600)
        except Exception:
            # Best effort on platforms where chmod semantics differ.
            pass

    def _validate_live_config(self) -> None:
        pairs = [
            ("WHATSAPP_ACCESS_TOKEN", settings.whatsapp_access_token),
            ("WHATSAPP_PHONE_NUMBER_ID", settings.whatsapp_phone_number_id),
            ("WHATSAPP_APP_SECRET", settings.whatsapp_app_secret),
        ]
        for key, value in pairs:
            if not value or value == "replace_me":
                raise WhatsAppMediaError("WHATSAPP_CONFIG_INVALID", f"{key} is missing.")

    def _auth_headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {settings.whatsapp_access_token}",
            "Accept": "application/json",
        }

    def _request_with_retry(self, method: str, url: str, *, headers: dict[str, str]) -> httpx.Response:
        attempts = self.retry_max + 1
        with httpx.Client(timeout=self.timeout_sec) as client:
            for attempt in range(1, attempts + 1):
                try:
                    response = client.request(method, url, headers=headers)
                except httpx.TimeoutException as exc:
                    if attempt < attempts:
                        sleep(min(2.0 * attempt, 5.0))
                        continue
                    raise WhatsAppMediaError("WHATSAPP_TIMEOUT", "WhatsApp media request timed out.", retryable=True) from exc
                except httpx.HTTPError as exc:
                    if attempt < attempts:
                        sleep(min(2.0 * attempt, 5.0))
                        continue
                    raise WhatsAppMediaError(
                        "WHATSAPP_NETWORK_ERROR",
                        "WhatsApp media network error.",
                        retryable=True,
                    ) from exc

                if response.status_code in {429, 500, 502, 503, 504} and attempt < attempts:
                    retry_after = response.headers.get("Retry-After")
                    delay = float(retry_after) if retry_after and retry_after.isdigit() else min(2.0 * attempt, 5.0)
                    sleep(delay)
                    continue

                return response
        raise WhatsAppMediaError("WHATSAPP_REQUEST_FAILED", "WhatsApp media request failed.")

    def _error_from_response(self, response: httpx.Response, fallback_code: str) -> WhatsAppMediaError:
        error_code = fallback_code
        message = f"WhatsApp media request failed with status {response.status_code}."
        try:
            payload = response.json()
            error_obj = payload.get("error", {}) if isinstance(payload, dict) else {}
            if isinstance(error_obj, dict):
                error_code = str(error_obj.get("code") or error_obj.get("error_subcode") or error_code)
                message = str(error_obj.get("message") or message)
        except Exception:
            pass
        return WhatsAppMediaError(error_code, message, retryable=response.status_code >= 500 or response.status_code == 429)
