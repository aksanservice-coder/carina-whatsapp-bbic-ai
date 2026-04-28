class WhatsAppMediaClient:
    def download_media(self, media_id: str) -> dict:
        return {
            "media_id": media_id,
            "local_encrypted_path": f"/tmp/{media_id}.enc",
            "sha256": "stub_sha256",
            "size_bytes": 1024,
        }
