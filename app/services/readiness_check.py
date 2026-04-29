from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from subprocess import CompletedProcess
from typing import Callable, Sequence
import subprocess

from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import text

from app.core.config import settings
from app.db.session import SessionLocal


DEFAULT_PROJECT_ROOT = Path(__file__).resolve().parents[2]

SENSITIVE_AUDIO_EXTENSIONS = {".wav", ".mp3", ".m4a", ".ogg", ".aac", ".flac"}
MISSING_SENTINEL_VALUES = {"", "replace_me"}


@dataclass(frozen=True)
class ReadinessResult:
    name: str
    level: str  # PASS | WARN | FAIL
    message: str


CommandRunner = Callable[..., CompletedProcess]


def run_readiness_check(
    *,
    settings_obj=settings,
    session_factory=SessionLocal,
    project_root: Path | None = None,
    command_runner: CommandRunner | None = None,
) -> list[ReadinessResult]:
    root = project_root or DEFAULT_PROJECT_ROOT
    runner = command_runner or subprocess.run
    results: list[ReadinessResult] = []

    results.append(_check_env_file_exists(root, settings_obj))
    results.append(_check_database_reachable(session_factory))
    results.append(_check_alembic_migrations(session_factory, root))
    results.append(_check_document_output_dir(settings_obj, root))
    results.append(_check_ffmpeg(root, runner))
    results.append(_feature_flags_status(settings_obj))
    results.extend(_check_enabled_integrations(settings_obj))
    results.append(_check_git_sensitive_tracking(root, runner))
    return results


def has_failures(results: Sequence[ReadinessResult]) -> bool:
    return any(row.level == "FAIL" for row in results)


def _check_env_file_exists(project_root: Path, settings_obj=settings) -> ReadinessResult:
    if not settings_obj.readiness_require_env_file:
        return ReadinessResult(
            "env_file",
            "PASS",
            "READINESS_REQUIRE_ENV_FILE=false, hoppar krav pa fysisk .env.",
        )

    env_path = project_root / ".env"
    if env_path.exists() and env_path.is_file():
        return ReadinessResult("env_file", "PASS", f".env hittad: {env_path}")
    return ReadinessResult("env_file", "FAIL", f".env saknas i projektroten: {env_path}")


def _check_database_reachable(session_factory) -> ReadinessResult:
    try:
        with session_factory() as db:
            db.execute(text("SELECT 1"))
        return ReadinessResult("database", "PASS", "Databas anslutning OK.")
    except Exception as exc:
        return ReadinessResult(
            "database",
            "FAIL",
            f"Databas kunde inte nas ({exc.__class__.__name__}).",
        )


def _check_alembic_migrations(session_factory, project_root: Path) -> ReadinessResult:
    script_location = project_root / "alembic"
    if not script_location.exists():
        return ReadinessResult("migrations", "FAIL", f"Alembic-mapp saknas: {script_location}")

    try:
        script = ScriptDirectory(str(script_location))
        expected_heads = tuple(script.get_heads())
        with session_factory() as db:
            context = MigrationContext.configure(db.connection())
            current_heads = tuple(context.get_current_heads())
    except Exception as exc:
        return ReadinessResult(
            "migrations",
            "FAIL",
            f"Kunde inte verifiera migrationer ({exc.__class__.__name__}).",
        )

    if not expected_heads:
        return ReadinessResult("migrations", "FAIL", "Inga Alembic-heads hittades i kodbasen.")

    if set(current_heads) == set(expected_heads):
        return ReadinessResult(
            "migrations",
            "PASS",
            f"Migrations OK (current={','.join(current_heads)}).",
        )

    expected = ",".join(expected_heads)
    current = ",".join(current_heads) if current_heads else "none"
    return ReadinessResult(
        "migrations",
        "FAIL",
        f"Migration mismatch (current={current}, expected={expected}).",
    )


def _check_document_output_dir(settings_obj, project_root: Path) -> ReadinessResult:
    configured = settings_obj.document_output_dir
    path = Path(configured)
    if not path.is_absolute():
        path = project_root / path

    try:
        path.mkdir(parents=True, exist_ok=True)
        return ReadinessResult("document_output_dir", "PASS", f"Dokumentmapp OK: {path}")
    except Exception as exc:
        return ReadinessResult(
            "document_output_dir",
            "FAIL",
            f"Kunde inte skapa dokumentmapp ({exc.__class__.__name__}).",
        )


def _check_ffmpeg(project_root: Path, command_runner: CommandRunner) -> ReadinessResult:
    try:
        process = command_runner(
            ["ffmpeg", "-version"],
            cwd=str(project_root),
            capture_output=True,
            text=True,
            check=False,
        )
    except FileNotFoundError:
        return ReadinessResult("ffmpeg", "WARN", "ffmpeg saknas i PATH.")
    except Exception as exc:
        return ReadinessResult("ffmpeg", "WARN", f"ffmpeg-kontroll misslyckades ({exc.__class__.__name__}).")

    if process.returncode == 0:
        return ReadinessResult("ffmpeg", "PASS", "ffmpeg tillganglig i PATH.")
    return ReadinessResult("ffmpeg", "WARN", f"ffmpeg returnerade kod {process.returncode}.")


def _feature_flags_status(settings_obj) -> ReadinessResult:
    message = (
        "WHATSAPP_ENABLED="
        f"{_bool_text(settings_obj.whatsapp_enabled)}, "
        "AZURE_OPENAI_ENABLED="
        f"{_bool_text(settings_obj.azure_openai_enabled)}, "
        "GRAPH_ENABLED="
        f"{_bool_text(settings_obj.graph_enabled)}"
    )
    return ReadinessResult("feature_flags", "PASS", message)


def _check_enabled_integrations(settings_obj) -> list[ReadinessResult]:
    return [
        _check_whatsapp_settings(settings_obj),
        _check_azure_settings(settings_obj),
        _check_graph_settings(settings_obj),
    ]


def _check_whatsapp_settings(settings_obj) -> ReadinessResult:
    if not settings_obj.whatsapp_enabled:
        return ReadinessResult("whatsapp", "PASS", "WhatsApp disabled (mock-lage).")

    missing = _find_missing_fields(
        [
            ("WHATSAPP_VERIFY_TOKEN", settings_obj.whatsapp_verify_token),
            ("WHATSAPP_APP_SECRET", settings_obj.whatsapp_app_secret),
            ("WHATSAPP_ACCESS_TOKEN", settings_obj.whatsapp_access_token),
            ("WHATSAPP_PHONE_NUMBER_ID", settings_obj.whatsapp_phone_number_id),
            ("WHATSAPP_MEDIA_ENCRYPTION_KEY", settings_obj.whatsapp_media_encryption_key),
        ]
    )
    if missing:
        return ReadinessResult(
            "whatsapp",
            "FAIL",
            f"WhatsApp enabled men saknar env: {', '.join(missing)}",
        )
    return ReadinessResult("whatsapp", "PASS", "WhatsApp enabled och obligatoriska env finns.")


def _check_azure_settings(settings_obj) -> ReadinessResult:
    if not settings_obj.azure_openai_enabled:
        return ReadinessResult("azure_openai", "PASS", "Azure OpenAI disabled (mock-lage).")

    missing = _find_missing_fields(
        [
            ("AZURE_OPENAI_ENDPOINT", settings_obj.azure_openai_endpoint),
            ("AZURE_OPENAI_API_KEY", settings_obj.azure_openai_api_key),
            ("AZURE_OPENAI_DEPLOYMENT", settings_obj.azure_openai_deployment),
            ("AZURE_OPENAI_API_VERSION", settings_obj.azure_openai_api_version),
        ]
    )
    if missing:
        return ReadinessResult(
            "azure_openai",
            "FAIL",
            f"Azure OpenAI enabled men saknar env: {', '.join(missing)}",
        )
    return ReadinessResult("azure_openai", "PASS", "Azure OpenAI enabled och obligatoriska env finns.")


def _check_graph_settings(settings_obj) -> ReadinessResult:
    if not settings_obj.graph_enabled:
        return ReadinessResult("graph", "PASS", "Graph disabled (mock-lage).")

    if (settings_obj.graph_auth_mode or "").strip().lower() != "certificate":
        return ReadinessResult("graph", "FAIL", "GRAPH_AUTH_MODE maste vara 'certificate'.")

    required_fields = [
        ("GRAPH_TENANT_ID", settings_obj.graph_tenant_id),
        ("GRAPH_CLIENT_ID", settings_obj.graph_client_id),
        ("GRAPH_CERT_PATH", settings_obj.graph_cert_path),
        ("GRAPH_CERT_THUMBPRINT", settings_obj.graph_cert_thumbprint),
        ("GRAPH_DRIVE_ID", settings_obj.graph_drive_id),
    ]
    site_id_missing = _is_missing_value(settings_obj.graph_site_id)
    if site_id_missing:
        required_fields.extend(
            [
                ("GRAPH_SITE_HOSTNAME", settings_obj.graph_site_hostname),
                ("GRAPH_SITE_PATH", settings_obj.graph_site_path),
            ]
        )

    missing = _find_missing_fields(required_fields)
    if missing:
        return ReadinessResult("graph", "FAIL", f"Graph enabled men saknar env: {', '.join(missing)}")
    return ReadinessResult("graph", "PASS", "Graph enabled och obligatoriska env finns.")


def _check_git_sensitive_tracking(project_root: Path, command_runner: CommandRunner) -> ReadinessResult:
    try:
        probe = command_runner(
            ["git", "rev-parse", "--is-inside-work-tree"],
            cwd=str(project_root),
            capture_output=True,
            text=True,
            check=False,
        )
    except FileNotFoundError:
        return ReadinessResult("git_tracking", "WARN", "Git hittades inte i PATH.")
    except Exception as exc:
        return ReadinessResult("git_tracking", "WARN", f"Git-kontroll misslyckades ({exc.__class__.__name__}).")

    if probe.returncode != 0 or probe.stdout.strip().lower() != "true":
        return ReadinessResult("git_tracking", "WARN", "Ingen git-worktree upptackt i projektroten.")

    listed = command_runner(
        ["git", "ls-files"],
        cwd=str(project_root),
        capture_output=True,
        text=True,
        check=False,
    )
    if listed.returncode != 0:
        return ReadinessResult("git_tracking", "WARN", "Kunde inte lasa tracked filer via git ls-files.")

    tracked_paths = [line.strip() for line in listed.stdout.splitlines() if line.strip()]
    sensitive = [path for path in tracked_paths if _is_sensitive_tracked_path(path)]
    if sensitive:
        return ReadinessResult(
            "git_tracking",
            "FAIL",
            "Kansliga filer ar tracked: " + ", ".join(sorted(sensitive)),
        )

    return ReadinessResult("git_tracking", "PASS", "Ingen kanslig fil ar tracked i git.")


def _find_missing_fields(pairs: Sequence[tuple[str, object]]) -> list[str]:
    return [env_name for env_name, value in pairs if _is_missing_value(value)]


def _is_missing_value(value: object) -> bool:
    if value is None:
        return True
    if isinstance(value, str):
        return value.strip().lower() in MISSING_SENTINEL_VALUES
    return False


def _is_sensitive_tracked_path(path: str) -> bool:
    normalized = path.replace("\\", "/").strip().lower()
    if normalized == ".env":
        return True
    if normalized.startswith("generated_documents/"):
        return True
    if normalized.endswith(".db"):
        return True
    if normalized.startswith("audio/") or normalized.startswith("uploads/"):
        return True

    path_obj = Path(normalized)
    if path_obj.suffix in SENSITIVE_AUDIO_EXTENSIONS:
        return True

    return "/audio/" in normalized or "/uploads/" in normalized


def _bool_text(value: bool) -> str:
    return "true" if value else "false"
