import io
import json
import logging

import pytest

from app.core.config import settings
from app.core.logging import JsonFormatter, PIIRedactionFilter
from app.services.bbic_summary_service import BBICSummaryError, BBICSummaryService
from app.services.text_cleanup_service import TextCleanupService


def test_clean_text_preserves_core_content():
    service = TextCleanupService()
    raw_text = "  Barnet   sov daligt i natt. \n\n Feber 39.5 grader i gar kvall.  "
    clean_text = service.clean(raw_text)

    assert "Barnet sov daligt i natt." in clean_text
    assert "Feber 39.5 grader i gar kvall." in clean_text
    assert "39.5" in clean_text
    assert "Barnet" in clean_text


def test_bbic_summary_contains_all_headings():
    clean_text = "Barnet var ledsen efter skolan. Feber sedan igar. Kontakt med mamma fungerade bra."
    service = BBICSummaryService()
    result = service.summarize(clean_text)
    summary_text = result["summary_text"]

    assert result["prompt_version"] == "bbic_v1"
    assert "AI-genererat utkast - maste granskas manuellt." in summary_text
    for heading in service.SECTION_ORDER:
        assert f"{heading}:" in summary_text


def test_bbic_prompt_template_contains_strict_rules():
    service = BBICSummaryService()
    prompt = service.build_prompt_template()

    assert "ENDAST JSON-objekt" in prompt
    assert "Du far ENDAST anvanda information fran clean_text." in prompt
    assert "Du far INTE hitta pa fakta" in prompt
    for heading in service.SECTION_ORDER:
        assert f'"{heading}"' in prompt


def test_bbic_summary_handles_empty_text_safely():
    service = BBICSummaryService()
    result = service.summarize("")
    summary_text = result["summary_text"]

    assert "Oklart / behover kontrolleras:" in summary_text
    assert "Ingen transkriberad text tillganglig." in summary_text
    assert "far inte anvandas som beslut" in summary_text


def test_bbic_azure_path_requires_all_sections(monkeypatch):
    monkeypatch.setattr(settings, "azure_openai_enabled", True)
    monkeypatch.setattr(settings, "azure_openai_endpoint", "https://example.openai.azure.com")
    monkeypatch.setattr(settings, "azure_openai_api_key", "test-key")
    monkeypatch.setattr(settings, "azure_openai_deployment", "gpt-test")
    monkeypatch.setattr(settings, "azure_openai_api_version", "2024-10-21")

    service = BBICSummaryService()
    incomplete_payload = {"choices": [{"message": {"content": json.dumps({"Halsa": ["feber"]})}}]}
    monkeypatch.setattr(service, "_post_with_retry", lambda *_args, **_kwargs: incomplete_payload)

    with pytest.raises(BBICSummaryError) as exc:
        service.summarize("Barnet hade feber.")
    assert exc.value.error_code == "AZURE_OUTPUT_SCHEMA_INVALID"


def test_bbic_azure_path_blocks_decision_language(monkeypatch):
    monkeypatch.setattr(settings, "azure_openai_enabled", True)
    monkeypatch.setattr(settings, "azure_openai_endpoint", "https://example.openai.azure.com")
    monkeypatch.setattr(settings, "azure_openai_api_key", "test-key")
    monkeypatch.setattr(settings, "azure_openai_deployment", "gpt-test")
    monkeypatch.setattr(settings, "azure_openai_api_version", "2024-10-21")

    service = BBICSummaryService()
    payload = {
        heading: ["Uppgift saknas i underlaget."]
        for heading in service.SECTION_ORDER
    }
    payload["Behov av uppfoljning"] = ["Vi beslutar att omplacera barnet."]
    mocked_response = {"choices": [{"message": {"content": json.dumps(payload)}}]}
    monkeypatch.setattr(service, "_post_with_retry", lambda *_args, **_kwargs: mocked_response)

    with pytest.raises(BBICSummaryError) as exc:
        service.summarize("Kort text.")
    assert exc.value.error_code == "AZURE_OUTPUT_POLICY_VIOLATION"


def test_bbic_azure_success_returns_all_sections(monkeypatch):
    monkeypatch.setattr(settings, "azure_openai_enabled", True)
    monkeypatch.setattr(settings, "azure_openai_endpoint", "https://example.openai.azure.com")
    monkeypatch.setattr(settings, "azure_openai_api_key", "test-key")
    monkeypatch.setattr(settings, "azure_openai_deployment", "gpt-test")
    monkeypatch.setattr(settings, "azure_openai_api_version", "2024-10-21")

    service = BBICSummaryService()
    payload = {heading: ["Uppgift saknas i underlaget."] for heading in service.SECTION_ORDER}
    payload["Barnets situation / aktuell information"] = ["Barnet var trott efter skolan."]
    mocked_response = {"usage": {"prompt_tokens": 10, "completion_tokens": 20}, "choices": [{"message": {"content": json.dumps(payload)}}]}
    monkeypatch.setattr(service, "_post_with_retry", lambda *_args, **_kwargs: mocked_response)

    result = service.summarize("Barnet var trott efter skolan.")
    assert result["model_name"] == "gpt-test"
    for heading in service.SECTION_ORDER:
        assert f"{heading}:" in result["summary_text"]


def test_sensitive_text_is_not_logged():
    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    handler.addFilter(PIIRedactionFilter())
    handler.setFormatter(JsonFormatter())

    logger = logging.getLogger("test.pii")
    logger.handlers = [handler]
    logger.setLevel(logging.INFO)
    logger.propagate = False

    logger.info(
        {
            "event": "test_logging",
            "raw_text": "Anna Karlsson 850101-1234 +46701234567",
            "clean_text": "Personen mar daligt",
            "summary_text": "Behov av uppfoljning",
        }
    )

    payload = json.loads(stream.getvalue())
    message = payload["message"]

    assert "Anna" not in message
    assert "850101-1234" not in message
    assert "+46701234567" not in message
    assert "[REDACTED]" in message
