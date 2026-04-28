import json
import logging
import re
from typing import Any


RE_PHONE = re.compile(r"(\+?\d[\d\-\s]{6,}\d)")
RE_PNR = re.compile(r"\b(\d{6,8}[-+]?\d{4})\b")
RE_FREE_TEXT_KEYS = {"raw_text", "clean_text", "summary_text", "transcript", "text", "name", "full_name"}


def _redact_value(value: Any, key: str | None = None) -> Any:
    if isinstance(value, dict):
        return {k: _redact_value(v, k) for k, v in value.items()}
    if isinstance(value, list):
        return [_redact_value(v, key) for v in value]
    if isinstance(value, str):
        if key in RE_FREE_TEXT_KEYS:
            return "[REDACTED]"
        redacted = RE_PHONE.sub("[REDACTED_PHONE]", value)
        redacted = RE_PNR.sub("[REDACTED_PNR]", redacted)
        return redacted
    return value


class PIIRedactionFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        record.msg = _redact_value(record.msg)
        if record.args:
            if isinstance(record.args, dict):
                record.args = _redact_value(record.args)
            elif isinstance(record.args, tuple):
                record.args = tuple(_redact_value(a) for a in record.args)
            else:
                record.args = _redact_value(record.args)
        return True


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload = {
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        return json.dumps(payload, ensure_ascii=True)


def setup_logging(level: str = "INFO") -> None:
    handler = logging.StreamHandler()
    handler.addFilter(PIIRedactionFilter())
    handler.setFormatter(JsonFormatter())

    root = logging.getLogger()
    root.handlers = [handler]
    root.setLevel(level.upper())
