from datetime import datetime
from pathlib import Path
import uuid

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.config import settings
from app.db.base import Base
from app.db.models import BBICSummary, Case, CasePhoneLink, Document, IncomingMessage, JobRun, PhoneNumber
from app.services.bbic_summary_service import BBICSummaryError
from app.services.graph_storage_service import GraphStorageError, GraphStorageService
from app.workers.pipeline import PipelineRunner


def _setup_db() -> sessionmaker:
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    SessionLocal = sessionmaker(bind=engine, autocommit=False, autoflush=False, class_=Session)
    Base.metadata.create_all(bind=engine)
    return SessionLocal


def _temp_doc_file() -> Path:
    root = Path(".test_output_docs") / uuid.uuid4().hex
    root.mkdir(parents=True, exist_ok=True)
    path = root / "demo.docx"
    path.write_bytes(b"docx-bytes")
    return path


def test_graph_storage_mock_mode_returns_stub(monkeypatch):
    monkeypatch.setattr(settings, "graph_enabled", False)
    doc_path = _temp_doc_file()
    service = GraphStorageService()

    result = service.upload_document(str(doc_path), case_folder_path=None, file_name="demo.docx")
    assert result["graph_item_id"] == "stub-item-id"
    assert result["graph_web_url"].startswith("https://")


def test_graph_storage_rejects_invalid_folder_path_in_real_mode(monkeypatch):
    monkeypatch.setattr(settings, "graph_enabled", True)
    doc_path = _temp_doc_file()
    service = GraphStorageService()

    with pytest.raises(GraphStorageError) as exc:
        service.upload_document(str(doc_path), case_folder_path="../forbidden", file_name="demo.docx")
    assert exc.value.error_code == "GRAPH_FOLDER_PATH_INVALID"


def test_graph_storage_selects_upload_session_for_large_files(monkeypatch):
    monkeypatch.setattr(settings, "graph_enabled", True)
    monkeypatch.setattr(settings, "graph_drive_id", "drive-123")
    doc_path = _temp_doc_file()
    service = GraphStorageService()
    service.simple_upload_limit_bytes = 1

    calls: dict[str, int] = {"simple": 0, "session": 0}

    monkeypatch.setattr(service, "_headers", lambda: {"Authorization": "Bearer stub"})
    monkeypatch.setattr(service, "_resolve_site_id", lambda *_args, **_kwargs: "site-123")
    monkeypatch.setattr(service, "_validate_drive_access", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(service, "_ensure_folder_tree", lambda *_args, **_kwargs: None)

    def _simple(*_args, **_kwargs):
        calls["simple"] += 1
        return {"graph_item_id": "simple", "graph_web_url": "https://simple"}

    def _session(*_args, **_kwargs):
        calls["session"] += 1
        return {"graph_item_id": "session", "graph_web_url": "https://session"}

    monkeypatch.setattr(service, "_simple_upload", _simple)
    monkeypatch.setattr(service, "_upload_session", _session)

    result = service.upload_document(str(doc_path), case_folder_path="Familjen_Andersson", file_name="demo.docx")
    assert result["graph_item_id"] == "session"
    assert calls["simple"] == 0
    assert calls["session"] == 1


def test_pipeline_upload_fails_fast_when_case_folder_missing(monkeypatch):
    SessionLocal = _setup_db()
    output_dir = Path(".test_output_docs") / uuid.uuid4().hex
    output_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(settings, "document_output_dir", str(output_dir))
    monkeypatch.setattr(settings, "graph_enabled", False)
    monkeypatch.setattr(settings, "transcription_mock_enabled", True)

    with SessionLocal() as db:
        case = Case(case_code="CASE_NO_FOLDER", display_name="Case Missing Folder", sharepoint_folder_path=None, is_active=True)
        phone = PhoneNumber(e164_number="+46700000001", label="Label One")
        db.add_all([case, phone])
        db.flush()
        db.add(CasePhoneLink(case_id=case.id, phone_number_id=phone.id, is_primary=True))

        message = IncomingMessage(
            whatsapp_message_id="wamid-no-folder",
            phone_number_id=phone.id,
            case_id=case.id,
            from_number=phone.e164_number,
            received_at=datetime.utcnow(),
            media_id="media-no-folder",
            media_mime_type="audio/ogg",
            media_duration_sec=10,
            status="routed",
            created_at=datetime.utcnow(),
            updated_at=datetime.utcnow(),
        )
        db.add(message)
        db.commit()
        db.refresh(message)

        runner = PipelineRunner()
        runner.run(db, message)
        db.commit()
        db.refresh(message)

        assert message.status == "failed"
        upload_failed = db.scalar(
            select(JobRun).where(JobRun.incoming_message_id == message.id, JobRun.step == "upload", JobRun.status == "failed")
        )
        assert upload_failed is not None
        assert upload_failed.error_code == "CASE_FOLDER_PATH_MISSING"

        document_row = db.scalar(select(Document).where(Document.incoming_message_id == message.id))
        assert document_row is not None
        assert document_row.graph_item_id is None
        assert document_row.graph_web_url is None


def test_pipeline_persists_graph_references_on_success(monkeypatch):
    SessionLocal = _setup_db()
    output_dir = Path(".test_output_docs") / uuid.uuid4().hex
    output_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(settings, "document_output_dir", str(output_dir))
    monkeypatch.setattr(settings, "graph_enabled", False)
    monkeypatch.setattr(settings, "transcription_mock_enabled", True)

    with SessionLocal() as db:
        case = Case(case_code="CASE_OK", display_name="Case OK", sharepoint_folder_path="Familjen_OK", is_active=True)
        phone = PhoneNumber(e164_number="+46700000002", label="Label Two")
        db.add_all([case, phone])
        db.flush()
        db.add(CasePhoneLink(case_id=case.id, phone_number_id=phone.id, is_primary=True))

        message = IncomingMessage(
            whatsapp_message_id="wamid-ok-folder",
            phone_number_id=phone.id,
            case_id=case.id,
            from_number=phone.e164_number,
            received_at=datetime.utcnow(),
            media_id="media-ok-folder",
            media_mime_type="audio/ogg",
            media_duration_sec=10,
            status="routed",
            created_at=datetime.utcnow(),
            updated_at=datetime.utcnow(),
        )
        db.add(message)
        db.commit()
        db.refresh(message)

        runner = PipelineRunner()
        runner.run(db, message)
        db.commit()
        db.refresh(message)

        assert message.status == "completed"
        document_row = db.scalar(select(Document).where(Document.incoming_message_id == message.id))
        assert document_row is not None
        assert document_row.graph_item_id == "stub-item-id"
        assert document_row.graph_web_url == "https://example.sharepoint.com/stub-item"


def test_pipeline_summary_failure_creates_fallback_and_fails(monkeypatch):
    SessionLocal = _setup_db()
    output_dir = Path(".test_output_docs") / uuid.uuid4().hex
    output_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(settings, "document_output_dir", str(output_dir))
    monkeypatch.setattr(settings, "graph_enabled", False)
    monkeypatch.setattr(settings, "transcription_mock_enabled", True)

    with SessionLocal() as db:
        case = Case(case_code="CASE_SUM_FAIL", display_name="Case Summary Fail", sharepoint_folder_path="Familj_Fail", is_active=True)
        phone = PhoneNumber(e164_number="+46700000003", label="Label Three")
        db.add_all([case, phone])
        db.flush()
        db.add(CasePhoneLink(case_id=case.id, phone_number_id=phone.id, is_primary=True))

        message = IncomingMessage(
            whatsapp_message_id="wamid-sum-fail",
            phone_number_id=phone.id,
            case_id=case.id,
            from_number=phone.e164_number,
            received_at=datetime.utcnow(),
            media_id="media-sum-fail",
            media_mime_type="audio/ogg",
            media_duration_sec=10,
            status="routed",
            created_at=datetime.utcnow(),
            updated_at=datetime.utcnow(),
        )
        db.add(message)
        db.commit()
        db.refresh(message)

        runner = PipelineRunner()

        def _fail_summary(_clean_text: str):
            raise BBICSummaryError("AZURE_OUTPUT_SCHEMA_INVALID", "Missing sections")

        monkeypatch.setattr(runner.summary_service, "summarize", _fail_summary)
        runner.run(db, message)
        db.commit()
        db.refresh(message)

        assert message.status == "failed"
        summary_failed = db.scalar(
            select(JobRun).where(
                JobRun.incoming_message_id == message.id,
                JobRun.step == "summarize",
                JobRun.status == "failed",
            )
        )
        assert summary_failed is not None
        assert summary_failed.error_code == "AZURE_OUTPUT_SCHEMA_INVALID"

        summary_row = db.scalar(select(BBICSummary).where(BBICSummary.incoming_message_id == message.id))
        assert summary_row is not None
        assert "AI-sammanfattning kunde inte valideras automatiskt." in summary_row.summary_text
