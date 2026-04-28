from datetime import datetime
from pathlib import Path
import uuid

from docx import Document as WordDocument

from app.services.docx_service import DocxService


def _output_dir() -> Path:
    path = Path(".test_output_docs") / uuid.uuid4().hex
    path.mkdir(parents=True, exist_ok=True)
    return path


def test_docx_file_is_created():
    service = DocxService(output_dir=str(_output_dir()))
    result = service.create_document(
        message_id="wamid.test-123456",
        from_number="+46701234567",
        timestamp=datetime(2026, 4, 28, 13, 45),
        case_id=7,
        case_code="CASE-7",
        case_folder_path="Familjen_Andersson",
        phone_label="Anna Andersson",
        raw_text="Rå text.",
        clean_text="Rensad text.",
        bbic_summary="BBIC text.",
    )

    path = Path(result["local_docx_path"])
    assert path.exists()
    assert path.suffix == ".docx"


def test_docx_filename_does_not_include_phone_number():
    service = DocxService(output_dir=str(_output_dir()))
    result = service.create_document(
        message_id="wamid.abc-9988",
        from_number="+46701234567",
        timestamp=datetime(2026, 4, 28, 13, 45),
        case_id=12,
        case_code="CASE-12",
        case_folder_path="Familjen Andersson",
        phone_label="Johan Andersson",
        raw_text="Rå text.",
        clean_text="Rensad text.",
        bbic_summary="BBIC text.",
    )

    file_name = result["file_name"]
    assert file_name.startswith("Johan_Andersson_20260428_1345_")
    assert "701234567" not in file_name
    assert "+46701234567" not in file_name
    assert "Familjen_Andersson" in result["local_docx_path"]


def test_docx_contains_required_headings():
    service = DocxService(output_dir=str(_output_dir()))
    result = service.create_document(
        message_id="wamid.heading-001",
        from_number="+46701234567",
        timestamp=datetime(2026, 4, 28, 13, 45),
        case_id=None,
        case_code=None,
        case_folder_path=None,
        phone_label=None,
        raw_text="Rå transkribering innehåll.",
        clean_text="Rensad transkribering innehåll.",
        bbic_summary="BBIC sammanfattning innehåll.",
    )

    doc = WordDocument(result["local_docx_path"])
    text = "\n".join(p.text for p in doc.paragraphs)

    assert "Ljudanteckning - AI-genererat utkast" in text
    assert "AI-genererat utkast - maste granskas manuellt" in text
    assert "Metadata" in text
    assert "Ra transkribering" in text
    assert "Rensad transkribering" in text
    assert "BBIC-sammanfattning" in text
    assert "Manuell granskning" in text
    assert "Granskad av:" in text
    assert "Datum:" in text
    assert "Kommentar:" in text
