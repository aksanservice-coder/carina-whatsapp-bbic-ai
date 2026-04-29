from datetime import datetime
from pathlib import Path
import logging

from sqlalchemy.orm import Session

from app.core.config import settings
from app.db.models import AudioAsset, BBICSummary, Case, Document, IncomingMessage, JobRun, PhoneNumber, Transcription
from app.services.bbic_summary_service import BBICSummaryError, BBICSummaryService
from app.services.docx_service import DocxService
from app.services.graph_storage_service import GraphStorageError, GraphStorageService
from app.services.text_cleanup_service import TextCleanupService
from app.services.transcription_service import TranscriptionService
from app.services.whatsapp_media_client import WhatsAppMediaClient, WhatsAppMediaError

logger = logging.getLogger(__name__)


class PipelineRunner:
    def __init__(self) -> None:
        self.media_client = WhatsAppMediaClient()
        self.transcription_service = TranscriptionService()
        self.cleanup_service = TextCleanupService()
        self.summary_service = BBICSummaryService()
        self.docx_service = DocxService()
        self.graph_service = GraphStorageService()

    def _job(
        self,
        db: Session,
        incoming_message_id: int,
        step: str,
        status: str,
        *,
        error_code: str | None = None,
        error_message_redacted: str | None = None,
    ) -> None:
        db.add(
            JobRun(
                incoming_message_id=incoming_message_id,
                step=step,
                status=status,
                error_code=error_code,
                error_message_redacted=error_message_redacted,
            )
        )
        db.flush()

    def _fail_message(
        self,
        db: Session,
        message: IncomingMessage,
        *,
        step: str,
        error_code: str,
        error_message_redacted: str,
    ) -> None:
        self._job(
            db,
            message.id,
            step,
            "failed",
            error_code=error_code,
            error_message_redacted=error_message_redacted,
        )
        message.status = "failed"
        db.flush()
        logger.error(
            {
                "event": "pipeline_failed",
                "incoming_message_id": message.id,
                "step": step,
                "error_code": error_code,
            }
        )

    def run(self, db: Session, message: IncomingMessage) -> None:
        message.status = "processing"
        db.flush()

        self._job(db, message.id, "download", "started")
        try:
            media = self.media_client.download_media(message.media_id or "unknown")
        except WhatsAppMediaError as exc:
            self._fail_message(
                db,
                message,
                step="download",
                error_code=exc.error_code,
                error_message_redacted=str(exc),
            )
            return
        except Exception:
            self._fail_message(
                db,
                message,
                step="download",
                error_code="WHATSAPP_MEDIA_UNEXPECTED_ERROR",
                error_message_redacted="Unexpected media download error.",
            )
            return
        self._job(db, message.id, "download", "completed")
        work_path = media.get("local_work_path") or media["local_encrypted_path"]
        db.add(
            AudioAsset(
                incoming_message_id=message.id,
                local_encrypted_path=media["local_encrypted_path"],
                sha256=media["sha256"],
                size_bytes=media["size_bytes"],
                retention_delete_at=media.get("retention_delete_at"),
            )
        )

        self._job(db, message.id, "transcribe", "started")
        try:
            transcript = self.transcription_service.transcribe(work_path)
        finally:
            if work_path != media["local_encrypted_path"]:
                try:
                    Path(work_path).unlink(missing_ok=True)
                except Exception:
                    pass
        self._job(db, message.id, "transcribe", "completed")
        trans = Transcription(
            incoming_message_id=message.id,
            model_name=transcript["model_name"],
            language=transcript["language"],
            raw_text=transcript["raw_text"],
            confidence_avg=transcript["confidence_avg"],
            completed_at=datetime.utcnow(),
        )
        db.add(trans)
        db.flush()

        self._job(db, message.id, "clean", "started")
        clean_text = self.cleanup_service.clean(trans.raw_text)
        trans.clean_text = clean_text
        self._job(db, message.id, "clean", "completed")

        self._job(db, message.id, "summarize", "started")
        try:
            summary_result = self.summary_service.summarize(clean_text)
            summary_text = summary_result["summary_text"]
            self._job(db, message.id, "summarize", "completed")
        except BBICSummaryError as exc:
            fallback_summary = self.summary_service.safe_fallback_summary("Automatisk validering misslyckades.")
            db.add(
                BBICSummary(
                    incoming_message_id=message.id,
                    summary_text=fallback_summary,
                    prompt_version=self.summary_service.prompt_version,
                    model_name=settings.azure_openai_deployment if settings.azure_openai_enabled else "bbic_stub_v1",
                    completed_at=datetime.utcnow(),
                )
            )
            self._fail_message(
                db,
                message,
                step="summarize",
                error_code=exc.error_code,
                error_message_redacted=str(exc),
            )
            return
        except Exception:
            fallback_summary = self.summary_service.safe_fallback_summary("Automatisk validering misslyckades.")
            db.add(
                BBICSummary(
                    incoming_message_id=message.id,
                    summary_text=fallback_summary,
                    prompt_version=self.summary_service.prompt_version,
                    model_name=settings.azure_openai_deployment if settings.azure_openai_enabled else "bbic_stub_v1",
                    completed_at=datetime.utcnow(),
                )
            )
            self._fail_message(
                db,
                message,
                step="summarize",
                error_code="SUMMARY_UNEXPECTED_ERROR",
                error_message_redacted="Unexpected summary error.",
            )
            return

        db.add(
            BBICSummary(
                incoming_message_id=message.id,
                summary_text=summary_text,
                prompt_version=summary_result["prompt_version"],
                model_name=summary_result["model_name"],
                completed_at=datetime.utcnow(),
            )
        )

        self._job(db, message.id, "docx", "started")
        case_code = None
        case_folder_path = None
        phone_label = None
        if message.case_id is not None:
            case = db.get(Case, message.case_id)
            if case:
                case_code = case.case_code
                case_folder_path = case.sharepoint_folder_path
        if message.phone_number_id is not None:
            phone = db.get(PhoneNumber, message.phone_number_id)
            phone_label = phone.label if phone else None
        doc = self.docx_service.create_document(
            message_id=message.whatsapp_message_id,
            from_number=message.from_number,
            timestamp=message.received_at,
            case_id=message.case_id,
            case_code=case_code,
            case_folder_path=case_folder_path,
            phone_label=phone_label,
            raw_text=trans.raw_text,
            clean_text=clean_text,
            bbic_summary=summary_text,
        )
        self._job(db, message.id, "docx", "completed")

        document_row = Document(
            incoming_message_id=message.id,
            file_name=doc["file_name"],
            local_docx_path=doc["local_docx_path"],
            graph_item_id=None,
            graph_web_url=None,
            uploaded_at=None,
            created_at=datetime.utcnow(),
        )
        db.add(document_row)
        db.flush()

        self._job(db, message.id, "upload", "started")
        if message.case_id is None:
            self._fail_message(
                db,
                message,
                step="upload",
                error_code="CASE_REQUIRED_FOR_UPLOAD",
                error_message_redacted="Upload requires case mapping before Graph upload.",
            )
            return

        case = db.get(Case, message.case_id)
        if not case or not case.is_active:
            self._fail_message(
                db,
                message,
                step="upload",
                error_code="CASE_INACTIVE_OR_MISSING",
                error_message_redacted="Upload requires an active case.",
            )
            return

        if not case.sharepoint_folder_path or not case.sharepoint_folder_path.strip():
            self._fail_message(
                db,
                message,
                step="upload",
                error_code="CASE_FOLDER_PATH_MISSING",
                error_message_redacted="Upload requires case folder path.",
            )
            return

        try:
            uploaded = self.graph_service.upload_document(
                doc["local_docx_path"],
                case_folder_path=case.sharepoint_folder_path,
                file_name=doc["file_name"],
            )
        except GraphStorageError as exc:
            self._fail_message(
                db,
                message,
                step="upload",
                error_code=exc.error_code,
                error_message_redacted=str(exc),
            )
            return
        except Exception:
            self._fail_message(
                db,
                message,
                step="upload",
                error_code="GRAPH_UPLOAD_UNEXPECTED_ERROR",
                error_message_redacted="Unexpected Graph upload error.",
            )
            return

        document_row.graph_item_id = uploaded["graph_item_id"]
        document_row.graph_web_url = uploaded["graph_web_url"]
        document_row.uploaded_at = datetime.utcnow()
        self._job(db, message.id, "upload", "completed")

        message.status = "completed"
        logger.info({"event": "pipeline_completed", "incoming_message_id": message.id})

    # Backward-compatible alias while this file is still named pipeline stub in MVP docs.
    def run_stub(self, db: Session, message: IncomingMessage) -> None:
        self.run(db, message)
