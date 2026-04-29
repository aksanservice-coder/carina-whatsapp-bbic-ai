import httpx
import pytest

from app.core.config import settings
from app.services import bbic_summary_service as bbic_mod
from app.services.bbic_summary_service import BBICSummaryError, BBICSummaryService


class _FakeResponse:
    def __init__(self, status_code: int, payload: dict | None = None, headers: dict | None = None) -> None:
        self.status_code = status_code
        self._payload = payload or {}
        self.headers = headers or {}

    def json(self):
        return self._payload


class _FakeClient:
    def __init__(self, script):
        self._script = script

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False

    def post(self, *_args, **_kwargs):
        action = self._script.pop(0)
        if isinstance(action, Exception):
            raise action
        return action


def _build_service_for_retry(monkeypatch):
    monkeypatch.setattr(settings, "azure_openai_enabled", True)
    monkeypatch.setattr(settings, "azure_openai_endpoint", "https://example.openai.azure.com")
    monkeypatch.setattr(settings, "azure_openai_api_key", "test-key")
    monkeypatch.setattr(settings, "azure_openai_deployment", "gpt-test")
    monkeypatch.setattr(settings, "azure_openai_api_version", "2024-10-21")
    monkeypatch.setattr(settings, "azure_openai_retry_max", 2)
    monkeypatch.setattr(settings, "azure_openai_timeout_sec", 30)
    return BBICSummaryService()


def test_post_with_retry_handles_timeout_then_success(monkeypatch):
    service = _build_service_for_retry(monkeypatch)
    monkeypatch.setattr(bbic_mod, "sleep", lambda _seconds: None)
    script = [
        httpx.TimeoutException("timeout"),
        _FakeResponse(200, {"choices": [{"message": {"content": "{}"}}]}),
    ]
    monkeypatch.setattr(bbic_mod.httpx, "Client", lambda timeout: _FakeClient(script))

    result = service._post_with_retry("https://example", {"messages": []})
    assert "choices" in result


def test_post_with_retry_handles_429_then_success(monkeypatch):
    service = _build_service_for_retry(monkeypatch)
    monkeypatch.setattr(bbic_mod, "sleep", lambda _seconds: None)
    script = [
        _FakeResponse(429, {"error": {"code": "rate_limit"}}, headers={"Retry-After": "0"}),
        _FakeResponse(200, {"choices": [{"message": {"content": "{}"}}]}),
    ]
    monkeypatch.setattr(bbic_mod.httpx, "Client", lambda timeout: _FakeClient(script))

    result = service._post_with_retry("https://example", {"messages": []})
    assert "choices" in result


def test_post_with_retry_raises_on_api_error(monkeypatch):
    service = _build_service_for_retry(monkeypatch)
    monkeypatch.setattr(bbic_mod, "sleep", lambda _seconds: None)
    script = [_FakeResponse(400, {"error": {"code": "bad_request"}})]
    monkeypatch.setattr(bbic_mod.httpx, "Client", lambda timeout: _FakeClient(script))

    with pytest.raises(BBICSummaryError) as exc:
        service._post_with_retry("https://example", {"messages": []})
    assert exc.value.error_code == "AZURE_API_ERROR"
