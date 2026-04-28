import io
import json
import logging

from app.core.logging import JsonFormatter, PIIRedactionFilter
from app.services.bbic_summary_service import BBICSummaryService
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


def test_bbic_summary_handles_empty_text_safely():
    service = BBICSummaryService()
    result = service.summarize("")
    summary_text = result["summary_text"]

    assert "Oklart / behover kontrolleras:" in summary_text
    assert "Ingen transkriberad text tillganglig." in summary_text
    assert "far inte anvandas som beslut" in summary_text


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
