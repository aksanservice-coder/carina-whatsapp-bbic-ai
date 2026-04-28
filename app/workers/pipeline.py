from datetime import datetime
import logging

from sqlalchemy.orm import Session

from app.db.models import AudioAsset, BBICSummary, Case, Document, IncomingMessage, JobRun, PhoneNumber, Transcription
from app.services.bbic_summary_service import BBICSummaryService
from app.services.docx_service import DocxService
from app.services.graph_storage_service import GraphStorageService
from app.services.text_cleanup_service import TextCleanupService
from app.services.transcription_service import TranscriptionService
from app.services.whatsapp_media_client import WhatsAppMediaClient

logger = logging.getLogger(__name__)


class PipelineRunner:
    def __init__(self) -> None:
        self.media_client = WhatsAppMediaClient()
        self.transcription_service = TranscriptionService()
        self.cleanup_service = TextCleanupService()
        self.summary_service = BBICSummaryService()
        self.docx_service = DocxService()
        self.graph_service = GraphStorageService()

    def _job(self, db: Session, incoming_message_id: int, step: str, status: str) -> None:
        db.add(JobRun(incoming_message_id=incoming_message_id, step=step, status=status))
        db.flush()

    def run(self, db: Session, message: IncomingMessage) -> None:
        message.status = "processing"
        db.flush()

        self._job(db, message.id, "download", "started")
        media = self.media_client.download_media(message.media_id or "unknown")
        self._job(db, message.id, "download", "completed")
        db.add(
            AudioAsset(
                incoming_message_id=message.id,
                local_encrypted_path=media["local_encrypted_path"],
                sha256=media["sha256"],
                size_bytes=media["size_bytes"],
                retention_delete_at=None,
            )
        )

        self._job(db, message.id, "transcribe", "started")
        transcript = self.transcription_service.transcribe(media["local_encrypted_path"])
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
        summary_result = self.summary_service.summarize(clean_text)
        summary_text = summary_result["summary_text"]
        self._job(db, message.id, "summarize", "completed")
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

        self._job(db, message.id, "upload", "started")
        uploaded = self.graph_service.upload_document(doc["local_docx_path"])
        self._job(db, message.id, "upload", "completed")

        db.add(
            Document(
                incoming_message_id=message.id,
                file_name=doc["file_name"],
                local_docx_path=doc["local_docx_path"],
                graph_item_id=uploaded["graph_item_id"],
                graph_web_url=uploaded["graph_web_url"],
                uploaded_at=datetime.utcnow(),
            )
        )
        message.status = "completed"
        logger.info({"event": "pipeline_completed", "incoming_message_id": message.id})

    # Backward-compatible alias while this file is still named pipeline stub in MVP docs.
    def run_stub(self, db: Session, message: IncomingMessage) -> None:
        self.run(db, message)
