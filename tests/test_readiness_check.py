from __future__ import annotations

from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from subprocess import CompletedProcess
from uuid import uuid4

from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

import app.cli as cli
import app.services.readiness_check as readiness
from app.core.config import settings
from app.db.base import Base


def _setup_test_db(monkeypatch):
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    testing_session_local = sessionmaker(bind=engine, autocommit=False, autoflush=False, class_=Session)
    Base.metadata.create_all(bind=engine)
    monkeypatch.setattr(cli, "SessionLocal", testing_session_local)
    return testing_session_local


def _completed(stdout: str = "", returncode: int = 0) -> CompletedProcess:
    return CompletedProcess(args=[], returncode=returncode, stdout=stdout, stderr="")


def _run_cli_and_capture(args: list[str]) -> tuple[int, str]:
    buffer = StringIO()
    with redirect_stdout(buffer):
        code = cli.main(args)
    return code, buffer.getvalue()


def _make_local_test_root() -> Path:
    root = Path(".tmp") / f"readiness_{uuid4().hex}"
    root.mkdir(parents=True, exist_ok=True)
    return root


def test_readiness_check_all_green(monkeypatch):
    test_root = _make_local_test_root()
    _setup_test_db(monkeypatch)
    (test_root / ".env").write_text("APP_ENV=dev\n", encoding="utf-8")
    monkeypatch.setattr(readiness, "DEFAULT_PROJECT_ROOT", test_root)
    monkeypatch.setattr(settings, "document_output_dir", "generated_documents")
    monkeypatch.setattr(
        readiness,
        "_check_alembic_migrations",
        lambda *_args, **_kwargs: readiness.ReadinessResult("migrations", "PASS", "Migrations OK."),
    )

    def fake_run(command, **_kwargs):
        if command[:2] == ["ffmpeg", "-version"]:
            return _completed("ffmpeg version 6")
        if command[:3] == ["git", "rev-parse", "--is-inside-work-tree"]:
            return _completed("true\n")
        if command[:2] == ["git", "ls-files"]:
            return _completed("README.md\napp/cli.py\n")
        raise AssertionError(f"Unexpected command: {command}")

    monkeypatch.setattr(readiness.subprocess, "run", fake_run)

    code, output = _run_cli_and_capture(["readiness-check"])
    assert code == 0
    assert "[PASS] env_file" in output
    assert "[PASS] database" in output
    assert "[PASS] document_output_dir" in output
    assert "[PASS] feature_flags" in output
    assert "Summary: PASS=" in output
    assert "FAIL=0" in output


def test_readiness_check_fails_when_env_missing(monkeypatch):
    test_root = _make_local_test_root()
    _setup_test_db(monkeypatch)
    monkeypatch.setattr(readiness, "DEFAULT_PROJECT_ROOT", test_root)
    monkeypatch.setattr(settings, "document_output_dir", "generated_documents")
    monkeypatch.setattr(
        readiness,
        "_check_alembic_migrations",
        lambda *_args, **_kwargs: readiness.ReadinessResult("migrations", "PASS", "Migrations OK."),
    )
    monkeypatch.setattr(readiness.subprocess, "run", lambda *_args, **_kwargs: _completed("true\n"))

    code, output = _run_cli_and_capture(["readiness-check"])
    assert code == 1
    assert "[FAIL] env_file" in output


def test_readiness_check_fails_when_database_unreachable(monkeypatch):
    test_root = _make_local_test_root()
    (test_root / ".env").write_text("APP_ENV=dev\n", encoding="utf-8")
    monkeypatch.setattr(readiness, "DEFAULT_PROJECT_ROOT", test_root)
    monkeypatch.setattr(settings, "document_output_dir", "generated_documents")
    monkeypatch.setattr(
        readiness,
        "_check_alembic_migrations",
        lambda *_args, **_kwargs: readiness.ReadinessResult("migrations", "PASS", "Migrations OK."),
    )
    monkeypatch.setattr(readiness.subprocess, "run", lambda *_args, **_kwargs: _completed("true\n"))

    class _BrokenSession:
        def __enter__(self):
            raise RuntimeError("db down")

        def __exit__(self, exc_type, exc, tb):
            return False

    monkeypatch.setattr(cli, "SessionLocal", lambda: _BrokenSession())

    code, output = _run_cli_and_capture(["readiness-check"])
    assert code == 1
    assert "[FAIL] database" in output


def test_migration_mismatch_is_detected(monkeypatch):
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    testing_session_local = sessionmaker(bind=engine, autocommit=False, autoflush=False, class_=Session)

    result = readiness._check_alembic_migrations(testing_session_local, Path.cwd())
    assert result.level == "FAIL"
    assert "Migration mismatch" in result.message or "Kunde inte verifiera migrationer" in result.message


def test_readiness_check_warns_when_ffmpeg_missing(monkeypatch):
    test_root = _make_local_test_root()
    _setup_test_db(monkeypatch)
    (test_root / ".env").write_text("APP_ENV=dev\n", encoding="utf-8")
    monkeypatch.setattr(readiness, "DEFAULT_PROJECT_ROOT", test_root)
    monkeypatch.setattr(settings, "document_output_dir", "generated_documents")
    monkeypatch.setattr(
        readiness,
        "_check_alembic_migrations",
        lambda *_args, **_kwargs: readiness.ReadinessResult("migrations", "PASS", "Migrations OK."),
    )

    def fake_run(command, **_kwargs):
        if command[:2] == ["ffmpeg", "-version"]:
            raise FileNotFoundError("ffmpeg")
        if command[:3] == ["git", "rev-parse", "--is-inside-work-tree"]:
            return _completed("true\n")
        if command[:2] == ["git", "ls-files"]:
            return _completed("README.md\n")
        raise AssertionError(f"Unexpected command: {command}")

    monkeypatch.setattr(readiness.subprocess, "run", fake_run)

    code, output = _run_cli_and_capture(["readiness-check"])
    assert code == 0
    assert "[WARN] ffmpeg" in output
    assert "FAIL=0" in output


def test_readiness_check_fails_when_enabled_integration_is_missing_env(monkeypatch):
    test_root = _make_local_test_root()
    _setup_test_db(monkeypatch)
    (test_root / ".env").write_text("APP_ENV=dev\n", encoding="utf-8")
    monkeypatch.setattr(readiness, "DEFAULT_PROJECT_ROOT", test_root)
    monkeypatch.setattr(settings, "document_output_dir", "generated_documents")
    monkeypatch.setattr(
        readiness,
        "_check_alembic_migrations",
        lambda *_args, **_kwargs: readiness.ReadinessResult("migrations", "PASS", "Migrations OK."),
    )
    monkeypatch.setattr(readiness.subprocess, "run", lambda *_args, **_kwargs: _completed("true\n"))

    monkeypatch.setattr(settings, "whatsapp_enabled", True)
    monkeypatch.setattr(settings, "whatsapp_verify_token", "replace_me")
    monkeypatch.setattr(settings, "whatsapp_app_secret", "replace_me")
    monkeypatch.setattr(settings, "whatsapp_access_token", "replace_me")
    monkeypatch.setattr(settings, "whatsapp_phone_number_id", "replace_me")
    monkeypatch.setattr(settings, "whatsapp_media_encryption_key", "replace_me")

    code, output = _run_cli_and_capture(["readiness-check"])
    assert code == 1
    assert "[FAIL] whatsapp" in output
    assert "WHATSAPP_VERIFY_TOKEN" in output


def test_readiness_check_fails_when_sensitive_git_file_is_tracked(monkeypatch):
    test_root = _make_local_test_root()
    _setup_test_db(monkeypatch)
    (test_root / ".env").write_text("APP_ENV=dev\n", encoding="utf-8")
    monkeypatch.setattr(readiness, "DEFAULT_PROJECT_ROOT", test_root)
    monkeypatch.setattr(settings, "document_output_dir", "generated_documents")
    monkeypatch.setattr(
        readiness,
        "_check_alembic_migrations",
        lambda *_args, **_kwargs: readiness.ReadinessResult("migrations", "PASS", "Migrations OK."),
    )

    def fake_run(command, **_kwargs):
        if command[:2] == ["ffmpeg", "-version"]:
            return _completed("ffmpeg version 6")
        if command[:3] == ["git", "rev-parse", "--is-inside-work-tree"]:
            return _completed("true\n")
        if command[:2] == ["git", "ls-files"]:
            return _completed(".env\ngenerated_documents/out.docx\n")
        raise AssertionError(f"Unexpected command: {command}")

    monkeypatch.setattr(readiness.subprocess, "run", fake_run)

    code, output = _run_cli_and_capture(["readiness-check"])
    assert code == 1
    assert "[FAIL] git_tracking" in output
    assert ".env" in output


def test_readiness_check_warns_when_git_is_missing(monkeypatch):
    test_root = _make_local_test_root()
    _setup_test_db(monkeypatch)
    (test_root / ".env").write_text("APP_ENV=dev\n", encoding="utf-8")
    monkeypatch.setattr(readiness, "DEFAULT_PROJECT_ROOT", test_root)
    monkeypatch.setattr(settings, "document_output_dir", "generated_documents")
    monkeypatch.setattr(
        readiness,
        "_check_alembic_migrations",
        lambda *_args, **_kwargs: readiness.ReadinessResult("migrations", "PASS", "Migrations OK."),
    )

    def fake_run(command, **_kwargs):
        if command[:2] == ["ffmpeg", "-version"]:
            return _completed("ffmpeg version 6")
        raise FileNotFoundError("git")

    monkeypatch.setattr(readiness.subprocess, "run", fake_run)

    code, output = _run_cli_and_capture(["readiness-check"])
    assert code == 0
    assert "[WARN] git_tracking" in output


def test_readiness_check_can_skip_env_file_requirement(monkeypatch):
    test_root = _make_local_test_root()
    _setup_test_db(monkeypatch)
    monkeypatch.setattr(readiness, "DEFAULT_PROJECT_ROOT", test_root)
    monkeypatch.setattr(settings, "document_output_dir", "generated_documents")
    monkeypatch.setattr(settings, "readiness_require_env_file", False)
    monkeypatch.setattr(
        readiness,
        "_check_alembic_migrations",
        lambda *_args, **_kwargs: readiness.ReadinessResult("migrations", "PASS", "Migrations OK."),
    )

    def fake_run(command, **_kwargs):
        if command[:2] == ["ffmpeg", "-version"]:
            return _completed("ffmpeg version 6")
        if command[:3] == ["git", "rev-parse", "--is-inside-work-tree"]:
            return _completed("true\n")
        if command[:2] == ["git", "ls-files"]:
            return _completed("README.md\n")
        raise AssertionError(f"Unexpected command: {command}")

    monkeypatch.setattr(readiness.subprocess, "run", fake_run)

    code, output = _run_cli_and_capture(["readiness-check"])
    assert code == 0
    assert "[PASS] env_file: READINESS_REQUIRE_ENV_FILE=false" in output
