from datetime import datetime
import io
from contextlib import redirect_stdout
from pathlib import Path
import uuid

from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

import app.cli as cli
from app.core.config import settings
from app.db.base import Base
from app.db.models import Case, CasePhoneLink, Document, IncomingMessage, JobRun, PhoneNumber


def _setup_test_db(monkeypatch):
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    TestingSessionLocal = sessionmaker(bind=engine, autocommit=False, autoflush=False, class_=Session)
    Base.metadata.create_all(bind=engine)
    monkeypatch.setattr(cli, "SessionLocal", TestingSessionLocal)
    return TestingSessionLocal


def _test_output_dir(monkeypatch) -> Path:
    output_dir = Path(".test_output_docs") / uuid.uuid4().hex
    output_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(settings, "document_output_dir", str(output_dir))
    return output_dir


def test_create_case(monkeypatch):
    TestingSessionLocal = _setup_test_db(monkeypatch)
    code = cli.main(["create-case", "--case-code", "CASE001", "--display-name", "Familjehem A", "--folder-path", "Familjehem_A"])
    assert code == 0

    with TestingSessionLocal() as db:
        row = db.scalar(select(Case).where(Case.case_code == "CASE001"))
        assert row is not None
        assert row.display_name == "Familjehem A"
        assert row.sharepoint_folder_path == "Familjehem_A"


def test_add_two_phones_to_same_case_with_labels(monkeypatch):
    TestingSessionLocal = _setup_test_db(monkeypatch)
    cli.main(["create-case", "--case-code", "ANDERSSON", "--display-name", "Familjen Andersson", "--folder-path", "Familjen_Andersson"])

    code1 = cli.main(["add-phone", "--case-code", "ANDERSSON", "--phone", "0701234567", "--label", "Anna Andersson"])
    code2 = cli.main(["add-phone", "--case-code", "ANDERSSON", "--phone", "0731234567", "--label", "Johan Andersson"])
    assert code1 == 0
    assert code2 == 0

    with TestingSessionLocal() as db:
        case = db.scalar(select(Case).where(Case.case_code == "ANDERSSON"))
        assert case is not None
        links = db.scalars(select(CasePhoneLink).where(CasePhoneLink.case_id == case.id)).all()
        assert len(links) == 2
        phones = db.scalars(select(PhoneNumber).order_by(PhoneNumber.e164_number.asc())).all()
        assert [p.e164_number for p in phones] == ["+46701234567", "+46731234567"]
        assert {p.label for p in phones} == {"Anna Andersson", "Johan Andersson"}


def test_unknown_number_is_needs_mapping(monkeypatch):
    TestingSessionLocal = _setup_test_db(monkeypatch)
    with TestingSessionLocal() as db:
        msg = IncomingMessage(
            whatsapp_message_id="wamid-unknown-cli",
            from_number="+46799999999",
            received_at=datetime.utcnow(),
            media_id="media-x",
            media_mime_type="audio/ogg",
            media_duration_sec=10,
            status="needs_mapping",
            created_at=datetime.utcnow(),
            updated_at=datetime.utcnow(),
        )
        db.add(msg)
        db.commit()

    buffer = io.StringIO()
    with redirect_stdout(buffer):
        code = cli.main(["list-unmapped"])
    assert code == 0
    output = buffer.getvalue()
    assert "needs_mapping" in output
    assert "9999" in output
    assert "+46799999999" not in output


def test_map_message_maps_and_runs_pipeline(monkeypatch):
    TestingSessionLocal = _setup_test_db(monkeypatch)
    cli.main(["create-case", "--case-code", "ANDERSSON", "--display-name", "Familjen Andersson", "--folder-path", "Familjen_Andersson"])
    cli.main(["add-phone", "--case-code", "ANDERSSON", "--phone", "0701234567", "--label", "Anna Andersson"])

    with TestingSessionLocal() as db:
        msg = IncomingMessage(
            whatsapp_message_id="wamid-map-me",
            from_number="+46701234567",
            received_at=datetime.utcnow(),
            media_id="media-y",
            media_mime_type="audio/ogg",
            media_duration_sec=12,
            status="needs_mapping",
            created_at=datetime.utcnow(),
            updated_at=datetime.utcnow(),
        )
        db.add(msg)
        db.commit()
        message_id = msg.id

    code = cli.main(["map-message", "--message-id", str(message_id), "--case-code", "ANDERSSON"])
    assert code == 0

    with TestingSessionLocal() as db:
        updated = db.get(IncomingMessage, message_id)
        assert updated is not None
        assert updated.case_id is not None
        assert updated.phone_number_id is not None
        assert updated.status == "completed"


def test_add_phone_does_not_auto_move_between_active_cases(monkeypatch):
    TestingSessionLocal = _setup_test_db(monkeypatch)
    cli.main(["create-case", "--case-code", "CASE_A", "--display-name", "Familj A", "--folder-path", "Familj_A"])
    cli.main(["create-case", "--case-code", "CASE_B", "--display-name", "Familj B", "--folder-path", "Familj_B"])
    cli.main(["add-phone", "--case-code", "CASE_A", "--phone", "0701234567", "--label", "Anna Andersson"])

    buffer = io.StringIO()
    with redirect_stdout(buffer):
        code = cli.main(["add-phone", "--case-code", "CASE_B", "--phone", "0701234567", "--label", "Anna Andersson"])
    assert code == 1
    assert "Ingen flytt gjordes" in buffer.getvalue()

    with TestingSessionLocal() as db:
        phones = db.scalars(select(PhoneNumber).where(PhoneNumber.e164_number == "+46701234567")).all()
        assert len(phones) == 1
        case_a = db.scalar(select(Case).where(Case.case_code == "CASE_A"))
        case_b = db.scalar(select(Case).where(Case.case_code == "CASE_B"))
        links_a = db.scalars(select(CasePhoneLink).where(CasePhoneLink.case_id == case_a.id)).all()
        links_b = db.scalars(select(CasePhoneLink).where(CasePhoneLink.case_id == case_b.id)).all()
        assert len(links_a) == 1
        assert len(links_b) == 0


def test_add_phone_can_move_with_explicit_confirm_reassign(monkeypatch):
    TestingSessionLocal = _setup_test_db(monkeypatch)
    cli.main(["create-case", "--case-code", "CASE_A", "--display-name", "Familj A", "--folder-path", "Familj_A"])
    cli.main(["create-case", "--case-code", "CASE_B", "--display-name", "Familj B", "--folder-path", "Familj_B"])
    cli.main(["add-phone", "--case-code", "CASE_A", "--phone", "0701234567", "--label", "Anna Andersson"])

    code = cli.main(
        [
            "add-phone",
            "--case-code",
            "CASE_B",
            "--phone",
            "0701234567",
            "--label",
            "Anna Andersson",
            "--confirm-reassign",
        ]
    )
    assert code == 0

    with TestingSessionLocal() as db:
        phones = db.scalars(select(PhoneNumber).where(PhoneNumber.e164_number == "+46701234567")).all()
        assert len(phones) == 1
        case_a = db.scalar(select(Case).where(Case.case_code == "CASE_A"))
        case_b = db.scalar(select(Case).where(Case.case_code == "CASE_B"))
        links_a = db.scalars(select(CasePhoneLink).where(CasePhoneLink.case_id == case_a.id)).all()
        links_b = db.scalars(select(CasePhoneLink).where(CasePhoneLink.case_id == case_b.id)).all()
        assert len(links_a) == 0
        assert len(links_b) == 1


def test_demo_run_creates_case_phone_and_docx(monkeypatch):
    TestingSessionLocal = _setup_test_db(monkeypatch)
    output_dir = _test_output_dir(monkeypatch)

    buffer = io.StringIO()
    with redirect_stdout(buffer):
        code = cli.main(
            [
                "demo-run",
                "--case-code",
                "ANDERSSON",
                "--display-name",
                "Familjen Andersson",
                "--folder-path",
                "Familjen_Andersson",
                "--phone",
                "0701234567",
                "--label",
                "Anna Andersson",
            ]
        )
    assert code == 0
    out = buffer.getvalue()
    assert "Demo klar. DOCX sparad:" in out

    with TestingSessionLocal() as db:
        case = db.scalar(select(Case).where(Case.case_code == "ANDERSSON"))
        assert case is not None
        phone = db.scalar(select(PhoneNumber).where(PhoneNumber.e164_number == "+46701234567"))
        assert phone is not None
        assert phone.label == "Anna Andersson"
        message = db.scalar(select(IncomingMessage).order_by(IncomingMessage.id.desc()))
        assert message is not None
        assert message.status == "completed"

    docx_files = list(output_dir.rglob("*.docx"))
    assert len(docx_files) == 1
    doc_name = docx_files[0].name
    assert "Anna_Andersson" in doc_name
    assert "701234567" not in doc_name
    assert "+46701234567" not in doc_name
    assert "Familjen_Andersson" in str(docx_files[0].parent)


def test_demo_run_blocks_if_phone_in_other_active_case(monkeypatch):
    TestingSessionLocal = _setup_test_db(monkeypatch)
    _test_output_dir(monkeypatch)

    cli.main(["create-case", "--case-code", "CASE_A", "--display-name", "Familj A", "--folder-path", "Familj_A"])
    cli.main(["add-phone", "--case-code", "CASE_A", "--phone", "0701234567", "--label", "Anna Andersson"])

    buffer = io.StringIO()
    with redirect_stdout(buffer):
        code = cli.main(
            [
                "demo-run",
                "--case-code",
                "CASE_B",
                "--display-name",
                "Familj B",
                "--folder-path",
                "Familj_B",
                "--phone",
                "0701234567",
                "--label",
                "Anna Andersson",
            ]
        )
    assert code == 1
    assert "Ingen flytt gjordes" in buffer.getvalue()

    with TestingSessionLocal() as db:
        case_b = db.scalar(select(Case).where(Case.case_code == "CASE_B"))
        assert case_b is not None
        links_b = db.scalars(select(CasePhoneLink).where(CasePhoneLink.case_id == case_b.id)).all()
        assert len(links_b) == 0


def test_list_messages_shows_masked_fields(monkeypatch):
    _setup_test_db(monkeypatch)
    _test_output_dir(monkeypatch)
    cli.main(
        [
            "demo-run",
            "--case-code",
            "ANDERSSON",
            "--display-name",
            "Familjen Andersson",
            "--folder-path",
            "Familjen_Andersson",
            "--phone",
            "0701234567",
            "--label",
            "Anna Andersson",
        ]
    )

    buffer = io.StringIO()
    with redirect_stdout(buffer):
        code = cli.main(["list-messages"])
    assert code == 0
    out = buffer.getvalue()
    assert "case_code=ANDERSSON" in out
    assert "label=Anna Andersson" in out
    assert "status=completed" in out
    assert "+46701234567" not in out
    assert "***4567" in out


def test_show_message_displays_status_without_raw_text(monkeypatch):
    TestingSessionLocal = _setup_test_db(monkeypatch)
    _test_output_dir(monkeypatch)
    cli.main(
        [
            "demo-run",
            "--case-code",
            "ANDERSSON",
            "--display-name",
            "Familjen Andersson",
            "--folder-path",
            "Familjen_Andersson",
            "--phone",
            "0701234567",
            "--label",
            "Anna Andersson",
        ]
    )
    with TestingSessionLocal() as db:
        message = db.scalar(select(IncomingMessage).order_by(IncomingMessage.id.desc()))
        assert message is not None
        message_id = message.id

    buffer = io.StringIO()
    with redirect_stdout(buffer):
        code = cli.main(["show-message", "--message-id", str(message_id)])
    assert code == 0
    out = buffer.getvalue()
    assert f"id={message_id}" in out
    assert "document_path=" in out
    assert "jobs:" in out
    assert "Mockad rå transkribering." not in out
    assert "raw_text" not in out


def test_list_documents_and_latest_document(monkeypatch):
    _setup_test_db(monkeypatch)
    output_dir = _test_output_dir(monkeypatch)
    cli.main(
        [
            "demo-run",
            "--case-code",
            "ANDERSSON",
            "--display-name",
            "Familjen Andersson",
            "--folder-path",
            "Familjen_Andersson",
            "--phone",
            "0701234567",
            "--label",
            "Anna Andersson",
        ]
    )

    list_buffer = io.StringIO()
    with redirect_stdout(list_buffer):
        code = cli.main(["list-documents"])
    assert code == 0
    list_out = list_buffer.getvalue()
    assert "case_code=ANDERSSON" in list_out
    assert "label=Anna Andersson" in list_out
    assert str(output_dir) in list_out

    latest_buffer = io.StringIO()
    with redirect_stdout(latest_buffer):
        code = cli.main(["latest-document"])
    assert code == 0
    latest_out = latest_buffer.getvalue().strip()
    assert latest_out.endswith(".docx")
    assert "Anna_Andersson" in latest_out
    assert "+46701234567" not in latest_out


def test_list_failed_jobs_only_failed(monkeypatch):
    TestingSessionLocal = _setup_test_db(monkeypatch)
    with TestingSessionLocal() as db:
        msg = IncomingMessage(
            whatsapp_message_id="wamid-failed",
            from_number="+46799999999",
            received_at=datetime.utcnow(),
            media_id="media-failed",
            media_mime_type="audio/ogg",
            media_duration_sec=9,
            status="failed",
            created_at=datetime.utcnow(),
            updated_at=datetime.utcnow(),
        )
        db.add(msg)
        db.flush()
        db.add(
            JobRun(
                incoming_message_id=msg.id,
                step="transcribe",
                status="failed",
                error_code="TRANSCRIBE_ERR",
                error_message_redacted="redacted error",
                created_at=datetime.utcnow(),
                updated_at=datetime.utcnow(),
            )
        )
        db.add(
            JobRun(
                incoming_message_id=msg.id,
                step="clean",
                status="completed",
                error_code=None,
                error_message_redacted=None,
                created_at=datetime.utcnow(),
                updated_at=datetime.utcnow(),
            )
        )
        db.commit()

    buffer = io.StringIO()
    with redirect_stdout(buffer):
        code = cli.main(["list-failed-jobs"])
    assert code == 0
    out = buffer.getvalue()
    assert "status=failed" in out
    assert "TRANSCRIBE_ERR" in out
    assert "step=clean" not in out
