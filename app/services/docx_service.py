from __future__ import annotations

from datetime import datetime
from pathlib import Path
import re

from docx import Document as WordDocument

from app.core.config import settings


class DocxService:
    def __init__(self, output_dir: str | None = None) -> None:
        self.output_dir = Path(output_dir or settings.document_output_dir)
        self.output_dir.mkdir(parents=True, exist_ok=True)

    def _mask_phone(self, phone_number: str) -> str:
        digits = "".join(ch for ch in phone_number if ch.isdigit())
        if len(digits) < 4:
            return "***"
        return f"***{digits[-4:]}"

    def _safe_message_id_short(self, message_id: str, length: int = 8) -> str:
        cleaned = re.sub(r"[^A-Za-z0-9]", "", message_id or "")
        if not cleaned:
            cleaned = "msg"
        return cleaned[:length].lower()

    def _safe_label(self, label: str) -> str:
        base = re.sub(r"\s+", "_", label.strip())
        base = re.sub(r"[^A-Za-z0-9_-]", "", base)
        base = re.sub(r"_+", "_", base)
        return base or "unknown_label"

    def _safe_filename(self, case_id: int | None, timestamp: datetime, message_id: str) -> str:
        case_part = str(case_id) if case_id is not None else "unknown"
        ts = timestamp.strftime("%Y%m%d_%H%M")
        msg_short = self._safe_message_id_short(message_id)
        return f"case_{case_part}_{ts}_{msg_short}.docx"

    def create_document(
        self,
        *,
        message_id: str,
        from_number: str,
        timestamp: datetime,
        case_id: int | None,
        case_code: str | None,
        case_folder_path: str | None,
        phone_label: str | None,
        raw_text: str,
        clean_text: str,
        bbic_summary: str,
    ) -> dict:
        ts = timestamp.strftime("%Y%m%d_%H%M")
        msg_short = self._safe_message_id_short(message_id)
        if phone_label:
            file_name = f"{self._safe_label(phone_label)}_{ts}_{msg_short}.docx"
        else:
            file_name = self._safe_filename(case_id, timestamp, message_id)

        case_folder = None
        if case_folder_path:
            case_folder = self._safe_label(case_folder_path.replace("\\", "_").replace("/", "_"))

        output_path = (self.output_dir / case_folder / file_name) if case_folder else (self.output_dir / file_name)
        output_path.parent.mkdir(parents=True, exist_ok=True)

        doc = WordDocument()
        doc.add_heading("Ljudanteckning - AI-genererat utkast", level=1)
        doc.add_paragraph("AI-genererat utkast - maste granskas manuellt")

        doc.add_heading("Metadata", level=2)
        doc.add_paragraph(f"Datum/tid: {timestamp.isoformat()}")
        doc.add_paragraph(f"WhatsApp message id: {message_id}")
        doc.add_paragraph(f"Telefonnummer (maskerat): {self._mask_phone(from_number)}")
        doc.add_paragraph(f"Case id: {case_id if case_id is not None else 'okant'}")
        doc.add_paragraph(f"Case code: {case_code if case_code else 'saknas'}")
        doc.add_paragraph(f"Kontaktlabel: {phone_label if phone_label else 'saknas'}")

        doc.add_heading("Ra transkribering", level=2)
        doc.add_paragraph(raw_text or "Ingen text tillganglig.")

        doc.add_heading("Rensad transkribering", level=2)
        doc.add_paragraph(clean_text or "Ingen text tillganglig.")

        doc.add_heading("BBIC-sammanfattning", level=2)
        doc.add_paragraph(bbic_summary or "Ingen sammanfattning tillganglig.")

        doc.add_heading("Manuell granskning", level=2)
        doc.add_paragraph("Granskad av:")
        doc.add_paragraph("Datum:")
        doc.add_paragraph("Kommentar:")

        doc.save(str(output_path))

        return {
            "file_name": file_name,
            "local_docx_path": str(output_path),
            "disclaimer": "AI-genererat utkast - maste granskas manuellt",
        }
