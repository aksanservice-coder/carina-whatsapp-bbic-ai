from __future__ import annotations

from pathlib import Path
from time import sleep
from typing import Any
from urllib.parse import quote
import logging

import httpx

from app.core.config import settings

logger = logging.getLogger(__name__)


GRAPH_BASE_URL = "https://graph.microsoft.com/v1.0"
GRAPH_SCOPE = ["https://graph.microsoft.com/.default"]
GRAPH_UPLOAD_CHUNK_GRANULARITY = 320 * 1024


class GraphStorageError(RuntimeError):
    def __init__(self, error_code: str, message: str, *, retryable: bool = False) -> None:
        super().__init__(message)
        self.error_code = error_code
        self.retryable = retryable


class GraphStorageService:
    def __init__(self) -> None:
        self.enabled = settings.graph_enabled
        self.auth_mode = settings.graph_auth_mode.lower()
        self.timeout_sec = max(1, settings.graph_timeout_sec)
        self.retry_max = max(0, settings.graph_retry_max)
        self.simple_upload_limit_bytes = max(1, settings.graph_upload_simple_max_mb) * 1024 * 1024
        self.chunk_size_bytes = self._normalize_chunk_size_mb(settings.graph_upload_session_chunk_mb)

        self._token_cache: str | None = None
        self._site_id_cache: str | None = None

    def _normalize_chunk_size_mb(self, chunk_size_mb: int) -> int:
        chunk_bytes = max(1, chunk_size_mb) * 1024 * 1024
        chunk_bytes -= chunk_bytes % GRAPH_UPLOAD_CHUNK_GRANULARITY
        if chunk_bytes <= 0:
            return GRAPH_UPLOAD_CHUNK_GRANULARITY
        return chunk_bytes

    def _get_access_token(self) -> str:
        if self._token_cache:
            return self._token_cache

        if self.auth_mode != "certificate":
            raise GraphStorageError("GRAPH_AUTH_MODE_UNSUPPORTED", f"Unsupported auth mode: {self.auth_mode}")

        cert_path = settings.graph_cert_path
        if not cert_path or cert_path == "replace_me":
            raise GraphStorageError("GRAPH_CERT_PATH_MISSING", "GRAPH_CERT_PATH is missing.")
        thumbprint = settings.graph_cert_thumbprint
        if not thumbprint or thumbprint == "replace_me":
            raise GraphStorageError("GRAPH_CERT_THUMBPRINT_MISSING", "GRAPH_CERT_THUMBPRINT is missing.")
        client_id = settings.graph_client_id
        tenant_id = settings.graph_tenant_id
        if not client_id or client_id == "replace_me":
            raise GraphStorageError("GRAPH_CLIENT_ID_MISSING", "GRAPH_CLIENT_ID is missing.")
        if not tenant_id or tenant_id == "replace_me":
            raise GraphStorageError("GRAPH_TENANT_ID_MISSING", "GRAPH_TENANT_ID is missing.")

        try:
            import msal
        except ImportError as exc:
            raise GraphStorageError("GRAPH_MSAL_NOT_INSTALLED", "msal is not installed in this environment.") from exc

        cert_file = Path(cert_path)
        if not cert_file.exists():
            raise GraphStorageError("GRAPH_CERT_PATH_INVALID", "GRAPH_CERT_PATH does not exist.")

        client_credential: dict[str, str]
        suffix = cert_file.suffix.lower()
        if suffix in {".pfx", ".p12"}:
            client_credential = {
                "private_key_pfx_path": str(cert_file),
                "passphrase": settings.graph_cert_password or "",
            }
        else:
            private_key = cert_file.read_text(encoding="utf-8")
            client_credential = {"thumbprint": thumbprint, "private_key": private_key}
            if settings.graph_cert_password and settings.graph_cert_password != "replace_me":
                client_credential["passphrase"] = settings.graph_cert_password

        app = msal.ConfidentialClientApplication(
            client_id=client_id,
            authority=f"https://login.microsoftonline.com/{tenant_id}",
            client_credential=client_credential,
        )
        result = app.acquire_token_for_client(scopes=GRAPH_SCOPE)
        token = result.get("access_token")
        if not token:
            error = result.get("error", "GRAPH_TOKEN_ERROR")
            desc = result.get("error_description", "Failed to acquire Graph token.")
            raise GraphStorageError(error, desc, retryable=False)

        self._token_cache = token
        return token

    def _headers(self) -> dict[str, str]:
        token = self._get_access_token()
        return {"Authorization": f"Bearer {token}"}

    def _request_with_retry(
        self,
        client: httpx.Client,
        method: str,
        url: str,
        *,
        headers: dict[str, str] | None = None,
        retry_allowed: bool = True,
        **kwargs: Any,
    ) -> httpx.Response:
        attempts = self.retry_max + 1
        last_response: httpx.Response | None = None
        for attempt in range(1, attempts + 1):
            response = client.request(method, url, headers=headers, **kwargs)
            last_response = response
            should_retry = retry_allowed and response.status_code in {429, 500, 502, 503, 504}
            if not should_retry or attempt == attempts:
                return response

            retry_after = response.headers.get("Retry-After")
            delay_seconds = float(retry_after) if retry_after and retry_after.isdigit() else min(5.0, 0.5 * (2 ** (attempt - 1)))
            sleep(delay_seconds)
        return last_response if last_response is not None else client.request(method, url, headers=headers, **kwargs)

    def _parse_graph_error(self, response: httpx.Response, fallback_code: str) -> tuple[str, str]:
        error_code = fallback_code
        message = f"Graph call failed with status {response.status_code}"
        try:
            body = response.json()
            err = body.get("error", {})
            if isinstance(err, dict):
                error_code = str(err.get("code") or error_code)
                message = str(err.get("message") or message)
        except Exception:
            pass
        return error_code, message

    def _normalize_relative_folder(self, folder_path: str | None) -> str:
        if folder_path is None or not folder_path.strip():
            raise GraphStorageError("GRAPH_FOLDER_PATH_MISSING", "Missing case folder path for Graph upload.")

        raw = folder_path.strip().replace("\\", "/")
        if raw.startswith("/"):
            raise GraphStorageError("GRAPH_FOLDER_PATH_INVALID", "Absolute folder paths are not allowed.")

        parts = raw.split("/")
        if any(part.strip() == "" for part in parts):
            raise GraphStorageError("GRAPH_FOLDER_PATH_INVALID", "Folder path contains empty segments.")

        normalized_parts: list[str] = []
        for part in parts:
            segment = part.strip()
            if segment in {".", ".."}:
                raise GraphStorageError("GRAPH_FOLDER_PATH_INVALID", "Folder path traversal is not allowed.")
            if ":" in segment:
                raise GraphStorageError("GRAPH_FOLDER_PATH_INVALID", "Folder path contains invalid characters.")
            normalized_parts.append(segment)
        return "/".join(normalized_parts)

    def _normalize_filename(self, file_name: str) -> str:
        base_name = Path(file_name).name.strip()
        if not base_name or base_name in {".", ".."}:
            raise GraphStorageError("GRAPH_FILE_NAME_INVALID", "Invalid document file name.")
        if "/" in base_name or "\\" in base_name:
            raise GraphStorageError("GRAPH_FILE_NAME_INVALID", "Invalid document file name.")
        return base_name

    def _compose_parent_path(self, case_folder_path: str) -> str:
        root = settings.graph_root_folder.strip() if settings.graph_root_folder else ""
        if root:
            root = self._normalize_relative_folder(root)
            return f"{root}/{case_folder_path}"
        return case_folder_path

    def _resolve_site_id(self, client: httpx.Client, headers: dict[str, str]) -> str:
        if self._site_id_cache:
            return self._site_id_cache

        configured_site_id = settings.graph_site_id
        if configured_site_id and configured_site_id != "replace_me":
            self._site_id_cache = configured_site_id
            return configured_site_id

        hostname = settings.graph_site_hostname.strip()
        site_path = settings.graph_site_path.strip()
        if not hostname or hostname == "replace_me":
            raise GraphStorageError("GRAPH_SITE_HOSTNAME_MISSING", "GRAPH_SITE_HOSTNAME is missing.")
        if not site_path or site_path == "replace_me":
            raise GraphStorageError("GRAPH_SITE_PATH_MISSING", "GRAPH_SITE_PATH is missing.")

        normalized_site_path = site_path if site_path.startswith("/") else f"/{site_path}"
        encoded_path = quote(normalized_site_path, safe="/")
        url = f"{GRAPH_BASE_URL}/sites/{hostname}:{encoded_path}"
        response = self._request_with_retry(client, "GET", url, headers=headers)
        if response.status_code >= 400:
            code, message = self._parse_graph_error(response, "GRAPH_SITE_LOOKUP_FAILED")
            raise GraphStorageError(code, message, retryable=response.status_code >= 500)

        payload = response.json()
        site_id = payload.get("id")
        if not site_id:
            raise GraphStorageError("GRAPH_SITE_LOOKUP_FAILED", "Graph response did not include site id.")
        self._site_id_cache = site_id
        return site_id

    def _validate_drive_access(self, client: httpx.Client, headers: dict[str, str], site_id: str) -> None:
        drive_id = settings.graph_drive_id
        if not drive_id or drive_id == "replace_me":
            raise GraphStorageError("GRAPH_DRIVE_ID_MISSING", "GRAPH_DRIVE_ID is missing.")
        url = f"{GRAPH_BASE_URL}/sites/{site_id}/drives/{drive_id}"
        response = self._request_with_retry(client, "GET", url, headers=headers)
        if response.status_code >= 400:
            code, message = self._parse_graph_error(response, "GRAPH_DRIVE_ACCESS_FAILED")
            raise GraphStorageError(code, message, retryable=response.status_code >= 500)

    def _get_item_by_path(
        self, client: httpx.Client, headers: dict[str, str], drive_id: str, relative_path: str
    ) -> dict[str, Any] | None:
        encoded_path = quote(relative_path, safe="/")
        url = f"{GRAPH_BASE_URL}/drives/{drive_id}/root:/{encoded_path}"
        response = self._request_with_retry(client, "GET", url, headers=headers)
        if response.status_code == 404:
            return None
        if response.status_code >= 400:
            code, message = self._parse_graph_error(response, "GRAPH_FOLDER_LOOKUP_FAILED")
            raise GraphStorageError(code, message, retryable=response.status_code >= 500)
        return response.json()

    def _ensure_folder_tree(self, client: httpx.Client, headers: dict[str, str], drive_id: str, relative_path: str) -> None:
        current_parts: list[str] = []
        for segment in relative_path.split("/"):
            current_parts.append(segment)
            current_path = "/".join(current_parts)
            existing = self._get_item_by_path(client, headers, drive_id, current_path)
            if existing is not None:
                continue

            parent_id = "root"
            if len(current_parts) > 1:
                parent_path = "/".join(current_parts[:-1])
                parent_item = self._get_item_by_path(client, headers, drive_id, parent_path)
                if not parent_item or "id" not in parent_item:
                    raise GraphStorageError("GRAPH_FOLDER_PARENT_MISSING", "Could not resolve parent folder in Graph.")
                parent_id = str(parent_item["id"])

            url = f"{GRAPH_BASE_URL}/drives/{drive_id}/items/{parent_id}/children"
            payload = {
                "name": segment,
                "folder": {},
                "@microsoft.graph.conflictBehavior": "fail",
            }
            response = self._request_with_retry(client, "POST", url, headers=headers, json=payload)
            if response.status_code in {200, 201, 409}:
                continue
            code, message = self._parse_graph_error(response, "GRAPH_FOLDER_CREATE_FAILED")
            raise GraphStorageError(code, message, retryable=response.status_code >= 500)

    def _simple_upload(
        self,
        client: httpx.Client,
        headers: dict[str, str],
        *,
        drive_id: str,
        parent_path: str,
        file_name: str,
        local_docx_path: Path,
    ) -> dict[str, str]:
        full_path = f"{parent_path}/{file_name}"
        encoded_path = quote(full_path, safe="/")
        url = f"{GRAPH_BASE_URL}/drives/{drive_id}/root:/{encoded_path}:/content?@microsoft.graph.conflictBehavior=rename"
        with local_docx_path.open("rb") as content_stream:
            response = self._request_with_retry(client, "PUT", url, headers=headers, content=content_stream.read())
        if response.status_code not in {200, 201}:
            code, message = self._parse_graph_error(response, "GRAPH_SIMPLE_UPLOAD_FAILED")
            raise GraphStorageError(code, message, retryable=response.status_code >= 500)
        payload = response.json()
        graph_item_id = payload.get("id")
        graph_web_url = payload.get("webUrl")
        if not graph_item_id or not graph_web_url:
            raise GraphStorageError("GRAPH_SIMPLE_UPLOAD_INVALID_RESPONSE", "Graph upload response was incomplete.")
        return {"graph_item_id": str(graph_item_id), "graph_web_url": str(graph_web_url)}

    def _upload_session(
        self,
        client: httpx.Client,
        headers: dict[str, str],
        *,
        drive_id: str,
        parent_path: str,
        file_name: str,
        local_docx_path: Path,
    ) -> dict[str, str]:
        full_path = f"{parent_path}/{file_name}"
        encoded_path = quote(full_path, safe="/")
        create_url = f"{GRAPH_BASE_URL}/drives/{drive_id}/root:/{encoded_path}:/createUploadSession"
        payload = {"item": {"@microsoft.graph.conflictBehavior": "rename", "name": file_name}}
        session_response = self._request_with_retry(client, "POST", create_url, headers=headers, json=payload)
        if session_response.status_code >= 400:
            code, message = self._parse_graph_error(session_response, "GRAPH_UPLOAD_SESSION_CREATE_FAILED")
            raise GraphStorageError(code, message, retryable=session_response.status_code >= 500)

        upload_url = session_response.json().get("uploadUrl")
        if not upload_url:
            raise GraphStorageError("GRAPH_UPLOAD_SESSION_CREATE_FAILED", "Graph did not return uploadUrl.")

        file_size = local_docx_path.stat().st_size
        final_payload: dict[str, Any] | None = None
        with local_docx_path.open("rb") as file_stream:
            start = 0
            while start < file_size:
                chunk = file_stream.read(self.chunk_size_bytes)
                if not chunk:
                    break
                end = start + len(chunk) - 1
                chunk_headers = {
                    "Content-Length": str(len(chunk)),
                    "Content-Range": f"bytes {start}-{end}/{file_size}",
                }
                put_response = self._request_with_retry(
                    client,
                    "PUT",
                    upload_url,
                    headers=chunk_headers,
                    content=chunk,
                    retry_allowed=False,
                )
                if put_response.status_code in {200, 201}:
                    final_payload = put_response.json()
                elif put_response.status_code == 202:
                    pass
                else:
                    code, message = self._parse_graph_error(put_response, "GRAPH_UPLOAD_SESSION_PUT_FAILED")
                    raise GraphStorageError(code, message, retryable=put_response.status_code >= 500)
                start = end + 1

        if not final_payload:
            raise GraphStorageError("GRAPH_UPLOAD_SESSION_INCOMPLETE", "Graph upload session did not return final item.")
        graph_item_id = final_payload.get("id")
        graph_web_url = final_payload.get("webUrl")
        if not graph_item_id or not graph_web_url:
            raise GraphStorageError("GRAPH_UPLOAD_SESSION_INVALID_RESPONSE", "Upload session final response is incomplete.")
        return {"graph_item_id": str(graph_item_id), "graph_web_url": str(graph_web_url)}

    def upload_document(
        self, local_docx_path: str, case_folder_path: str | None = None, file_name: str | None = None
    ) -> dict[str, str]:
        local_path = Path(local_docx_path)
        if not local_path.exists():
            raise GraphStorageError("GRAPH_LOCAL_FILE_MISSING", "Local DOCX file was not found.")
        effective_file_name = self._normalize_filename(file_name or local_path.name)

        if not self.enabled:
            return {
                "graph_item_id": "stub-item-id",
                "graph_web_url": "https://example.sharepoint.com/stub-item",
            }

        normalized_case_folder = self._normalize_relative_folder(case_folder_path)
        parent_path = self._compose_parent_path(normalized_case_folder)

        headers = self._headers()
        drive_id = settings.graph_drive_id

        with httpx.Client(timeout=self.timeout_sec) as client:
            site_id = self._resolve_site_id(client, headers)
            self._validate_drive_access(client, headers, site_id)
            self._ensure_folder_tree(client, headers, drive_id, parent_path)

            logger.info({"event": "graph_upload_started"})

            file_size = local_path.stat().st_size
            if file_size <= self.simple_upload_limit_bytes:
                result = self._simple_upload(
                    client,
                    headers,
                    drive_id=drive_id,
                    parent_path=parent_path,
                    file_name=effective_file_name,
                    local_docx_path=local_path,
                )
            else:
                result = self._upload_session(
                    client,
                    headers,
                    drive_id=drive_id,
                    parent_path=parent_path,
                    file_name=effective_file_name,
                    local_docx_path=local_path,
                )

            logger.info(
                {
                    "event": "graph_upload_completed",
                    "graph_item_id": result["graph_item_id"],
                }
            )
            return result
