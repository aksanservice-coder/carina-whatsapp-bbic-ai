from __future__ import annotations

from time import perf_counter, sleep
from typing import Any
import json
import logging
import re

import httpx

from app.core.config import settings

logger = logging.getLogger(__name__)


class BBICSummaryError(RuntimeError):
    def __init__(self, error_code: str, message: str, *, retryable: bool = False) -> None:
        super().__init__(message)
        self.error_code = error_code
        self.retryable = retryable


class BBICSummaryService:
    SECTION_ORDER = [
        "Barnets situation / aktuell information",
        "Halsa",
        "Skola/forskola",
        "Kanslor och beteende",
        "Familj och relationer",
        "Risker eller oro",
        "Styrkor och skyddsfaktorer",
        "Behov av uppfoljning",
        "Oklart / behover kontrolleras",
    ]

    SECTION_KEYWORDS = {
        "Halsa": ["halsa", "feber", "sjuk", "medicin", "vard", "lakare", "sovn", "aptit"],
        "Skola/forskola": ["skola", "forskola", "larare", "lektion", "narvaro", "franvaro", "hemlaxa"],
        "Kanslor och beteende": ["arg", "ledsen", "orolig", "glad", "utbrott", "beteende", "konflikt"],
        "Familj och relationer": ["mamma", "pappa", "syskon", "familj", "kontakt", "relation"],
        "Risker eller oro": ["risk", "oro", "farlig", "vald", "hot", "skada", "missbruk"],
        "Styrkor och skyddsfaktorer": ["styrka", "fungerar", "trygg", "stabil", "positiv", "skydd"],
        "Behov av uppfoljning": ["uppfoljning", "behover", "fortsatt", "planera", "aterkoppling"],
    }

    DECISION_PATTERNS = [
        re.compile(r"\bbeslut[a-z]*\b", re.IGNORECASE),
        re.compile(r"\brekommender[a-z]*\b", re.IGNORECASE),
        re.compile(r"\bvi\s+beslutar\b", re.IGNORECASE),
        re.compile(r"\bbor\s+goras\b", re.IGNORECASE),
        re.compile(r"\bska\s+beslutas\b", re.IGNORECASE),
    ]

    JSON_FENCE_RE = re.compile(r"^```(?:json)?\s*|\s*```$", re.IGNORECASE)

    def __init__(self) -> None:
        self.enabled = settings.azure_openai_enabled
        self.prompt_version = settings.bbic_prompt_version
        self.model_name = "bbic_stub_v1"
        self.timeout_sec = max(1, settings.azure_openai_timeout_sec)
        self.retry_max = max(0, settings.azure_openai_retry_max)

    def build_prompt_template(self) -> str:
        heading_lines = "\n".join(f'- "{heading}"' for heading in self.SECTION_ORDER)
        return (
            "Du ar ett stod i social dokumentation. Returnera ENDAST JSON-objekt.\n"
            "Du far ENDAST anvanda information fran clean_text.\n"
            "Du far INTE hitta pa fakta, fatta beslut eller skriva rekommendationer.\n"
            "Om underlag saknas i en rubrik, skriv exakt: 'Uppgift saknas i underlaget.'.\n"
            "JSON ska innehalla exakt dessa rubriker som nycklar:\n"
            f"{heading_lines}\n"
            "Varje nyckel ska vara en lista med 1 eller fler korta punkter (strangar)."
        )

    def summarize(self, clean_text: str) -> dict:
        normalized = (clean_text or "").strip()
        if not normalized:
            return {
                "summary_text": self._safe_fallback_summary("Ingen transkriberad text tillganglig."),
                "prompt_version": self.prompt_version,
                "model_name": "bbic_empty_input",
                "prompt_template": self.build_prompt_template(),
            }

        if not self.enabled:
            sections = self._summarize_with_stub(normalized)
            return {
                "summary_text": self._render_summary(sections),
                "prompt_version": self.prompt_version,
                "model_name": self.model_name,
                "prompt_template": self.build_prompt_template(),
            }

        payload = self._summarize_with_azure(normalized)
        sections = self._validate_and_normalize_sections(payload)
        summary_text = self._render_summary(sections)
        return {
            "summary_text": summary_text,
            "prompt_version": self.prompt_version,
            "model_name": settings.azure_openai_deployment,
            "prompt_template": self.build_prompt_template(),
        }

    def safe_fallback_summary(self, reason: str) -> str:
        return self._safe_fallback_summary(reason)

    def _summarize_with_stub(self, clean_text: str) -> dict[str, list[str]]:
        sections = {heading: [] for heading in self.SECTION_ORDER}
        sentences = self._split_sentences(clean_text)
        for sentence in sentences:
            assigned = False
            lowered = sentence.lower()
            for heading, keywords in self.SECTION_KEYWORDS.items():
                if any(keyword in lowered for keyword in keywords):
                    sections[heading].append(sentence)
                    assigned = True
                    break
            if not assigned:
                sections["Barnets situation / aktuell information"].append(sentence)
        return sections

    def _split_sentences(self, text: str) -> list[str]:
        parts = re.split(r"(?<=[.!?])\s+", text)
        return [part.strip() for part in parts if part and part.strip()]

    def _validate_config(self) -> None:
        required_pairs = [
            ("AZURE_OPENAI_ENDPOINT", settings.azure_openai_endpoint),
            ("AZURE_OPENAI_API_KEY", settings.azure_openai_api_key),
            ("AZURE_OPENAI_DEPLOYMENT", settings.azure_openai_deployment),
            ("AZURE_OPENAI_API_VERSION", settings.azure_openai_api_version),
        ]
        for key, value in required_pairs:
            if not value or value == "replace_me":
                raise BBICSummaryError("AZURE_CONFIG_INVALID", f"{key} is missing.")

    def _chat_completions_url(self) -> str:
        endpoint = settings.azure_openai_endpoint.rstrip("/")
        deployment = settings.azure_openai_deployment
        api_version = settings.azure_openai_api_version
        return f"{endpoint}/openai/deployments/{deployment}/chat/completions?api-version={api_version}"

    def _summarize_with_azure(self, clean_text: str) -> dict[str, Any]:
        self._validate_config()
        url = self._chat_completions_url()
        messages = [
            {"role": "system", "content": self.build_prompt_template()},
            {"role": "user", "content": f"clean_text:\n{clean_text}"},
        ]
        body: dict[str, Any] = {
            "messages": messages,
            "temperature": settings.azure_openai_temperature,
            "max_tokens": settings.azure_openai_max_tokens,
            "response_format": {"type": "json_object"},
        }
        if settings.azure_openai_seed is not None:
            body["seed"] = settings.azure_openai_seed

        start = perf_counter()
        response_data = self._post_with_retry(url, body)
        elapsed_ms = int((perf_counter() - start) * 1000)

        usage = response_data.get("usage", {})
        logger.info(
            {
                "event": "azure_summary_completed",
                "prompt_version": self.prompt_version,
                "deployment": settings.azure_openai_deployment,
                "latency_ms": elapsed_ms,
                "prompt_tokens": usage.get("prompt_tokens"),
                "completion_tokens": usage.get("completion_tokens"),
            }
        )

        choices = response_data.get("choices")
        if not isinstance(choices, list) or not choices:
            raise BBICSummaryError("AZURE_OUTPUT_INVALID", "Azure response did not include choices.")
        message = choices[0].get("message", {})
        content = message.get("content")
        if not isinstance(content, str) or not content.strip():
            raise BBICSummaryError("AZURE_OUTPUT_INVALID", "Azure response content was empty.")
        return self._extract_json_content(content)

    def _post_with_retry(self, url: str, body: dict[str, Any]) -> dict[str, Any]:
        headers = {
            "api-key": settings.azure_openai_api_key,
            "Content-Type": "application/json",
        }
        attempts = self.retry_max + 1
        with httpx.Client(timeout=self.timeout_sec) as client:
            for attempt in range(1, attempts + 1):
                try:
                    response = client.post(url, headers=headers, json=body)
                except httpx.TimeoutException as exc:
                    if attempt < attempts:
                        sleep(min(2.0 * attempt, 5.0))
                        continue
                    raise BBICSummaryError("AZURE_TIMEOUT", "Azure request timed out.", retryable=True) from exc
                except httpx.HTTPError as exc:
                    if attempt < attempts:
                        sleep(min(2.0 * attempt, 5.0))
                        continue
                    raise BBICSummaryError("AZURE_NETWORK_ERROR", "Azure network error.", retryable=True) from exc

                if response.status_code == 429:
                    if attempt < attempts:
                        retry_after = response.headers.get("Retry-After")
                        delay = float(retry_after) if retry_after and retry_after.isdigit() else min(2.0 * attempt, 5.0)
                        sleep(delay)
                        continue
                    raise BBICSummaryError("AZURE_RATE_LIMIT", "Azure rate limit reached.", retryable=True)

                if response.status_code >= 500:
                    if attempt < attempts:
                        sleep(min(2.0 * attempt, 5.0))
                        continue
                    raise BBICSummaryError(
                        "AZURE_SERVER_ERROR",
                        f"Azure server error status {response.status_code}.",
                        retryable=True,
                    )

                if response.status_code >= 400:
                    raise BBICSummaryError(
                        "AZURE_API_ERROR",
                        f"Azure API error status {response.status_code}.",
                        retryable=False,
                    )

                try:
                    return response.json()
                except ValueError as exc:
                    raise BBICSummaryError("AZURE_OUTPUT_INVALID", "Azure response was not valid JSON.") from exc

        raise BBICSummaryError("AZURE_API_ERROR", "Azure request failed.")

    def _extract_json_content(self, content: str) -> dict[str, Any]:
        stripped = content.strip()
        stripped = self.JSON_FENCE_RE.sub("", stripped).strip()
        try:
            parsed = json.loads(stripped)
        except json.JSONDecodeError as exc:
            raise BBICSummaryError("AZURE_OUTPUT_INVALID", "Azure content was not valid JSON object.") from exc
        if not isinstance(parsed, dict):
            raise BBICSummaryError("AZURE_OUTPUT_INVALID", "Azure content must be a JSON object.")
        return parsed

    def _validate_and_normalize_sections(self, payload: dict[str, Any]) -> dict[str, list[str]]:
        normalized: dict[str, list[str]] = {}
        for heading in self.SECTION_ORDER:
            if heading not in payload:
                raise BBICSummaryError("AZURE_OUTPUT_SCHEMA_INVALID", f"Missing section: {heading}")
            value = payload[heading]
            items: list[str] = []
            if isinstance(value, str):
                if value.strip():
                    items = [value.strip()]
            elif isinstance(value, list):
                for entry in value:
                    if isinstance(entry, str) and entry.strip():
                        items.append(entry.strip())
            else:
                raise BBICSummaryError("AZURE_OUTPUT_SCHEMA_INVALID", f"Invalid section type: {heading}")

            if not items:
                items = ["Uppgift saknas i underlaget."]
            self._validate_no_decision_language(items, heading)
            normalized[heading] = items
        return normalized

    def _validate_no_decision_language(self, items: list[str], heading: str) -> None:
        for item in items:
            for pattern in self.DECISION_PATTERNS:
                if pattern.search(item):
                    raise BBICSummaryError(
                        "AZURE_OUTPUT_POLICY_VIOLATION",
                        f"Output contains decision/recommendation language in section: {heading}",
                    )

    def _safe_fallback_summary(self, reason: str) -> str:
        sections = {heading: [] for heading in self.SECTION_ORDER}
        sections["Oklart / behover kontrolleras"] = [
            "AI-sammanfattning kunde inte valideras automatiskt.",
            reason,
            "Uppgift saknas i underlaget.",
        ]
        return self._render_summary(sections)

    def _render_summary(self, sections: dict[str, list[str]]) -> str:
        lines = [
            "AI-genererat utkast - maste granskas manuellt.",
            "Detta ar en strukturerad sammanstallning och far inte anvandas som beslut.",
            "",
        ]
        for heading in self.SECTION_ORDER:
            lines.append(f"{heading}:")
            values = sections.get(heading) or []
            if values:
                for value in values:
                    lines.append(f"- {value}")
            else:
                lines.append("- Uppgift saknas i underlaget.")
            lines.append("")
        return "\n".join(lines).strip()
