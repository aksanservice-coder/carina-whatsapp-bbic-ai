from __future__ import annotations

from math import exp
from pathlib import Path
import logging
from threading import Lock

from app.core.config import settings

logger = logging.getLogger(__name__)

_MODEL_LOCK = Lock()
_CACHED_MODEL = None
_CACHED_MODEL_KEY: tuple[str, str, str, str | None] | None = None


class TranscriptionService:
    def __init__(self) -> None:
        self.mock_enabled = settings.transcription_mock_enabled

    def _get_model(self):
        global _CACHED_MODEL, _CACHED_MODEL_KEY

        model_key = (
            settings.whisper_model_size,
            settings.whisper_compute_type,
            settings.whisper_device,
            settings.whisper_model_cache_dir,
        )
        if _CACHED_MODEL is not None and _CACHED_MODEL_KEY == model_key:
            return _CACHED_MODEL

        with _MODEL_LOCK:
            if _CACHED_MODEL is not None and _CACHED_MODEL_KEY == model_key:
                return _CACHED_MODEL

            try:
                from faster_whisper import WhisperModel
            except ImportError as exc:
                raise RuntimeError("faster-whisper is not installed in the active environment.") from exc

            _CACHED_MODEL = WhisperModel(
                model_size_or_path=settings.whisper_model_size,
                device=settings.whisper_device,
                compute_type=settings.whisper_compute_type,
                download_root=settings.whisper_model_cache_dir or None,
            )
            _CACHED_MODEL_KEY = model_key
            logger.info(
                {
                    "event": "whisper_model_loaded",
                    "model_size": settings.whisper_model_size,
                    "compute_type": settings.whisper_compute_type,
                    "device": settings.whisper_device,
                }
            )
            return _CACHED_MODEL

    def transcribe(self, local_audio_path: str) -> dict:
        if self.mock_enabled:
            return {
                "model_name": f"faster-whisper-{settings.whisper_model_size}-mock",
                "language": (settings.whisper_language or "sv").lower(),
                "raw_text": "Mockad rå transkribering.",
                "confidence_avg": "0.90",
            }

        audio_path = Path(local_audio_path)
        if not audio_path.exists():
            raise FileNotFoundError(f"Audio file was not found: {audio_path}")

        model = self._get_model()
        forced_language = (settings.whisper_language or "sv").lower()

        segments, info = model.transcribe(
            str(audio_path),
            language=forced_language,
            vad_filter=True,
            beam_size=1,
        )

        segment_list = list(segments)
        raw_text = " ".join(segment.text.strip() for segment in segment_list if segment.text).strip()

        confidences: list[float] = []
        for segment in segment_list:
            avg_logprob = getattr(segment, "avg_logprob", None)
            if avg_logprob is not None:
                confidences.append(max(0.0, min(1.0, exp(float(avg_logprob)))))

        confidence_avg: str | None = None
        if confidences:
            confidence_avg = f"{sum(confidences) / len(confidences):.2f}"

        logger.info(
            {
                "event": "transcription_completed",
                "model_size": settings.whisper_model_size,
                "language": forced_language,
                "segment_count": len(segment_list),
                "duration_seconds": getattr(info, "duration", None),
            }
        )

        return {
            "model_name": f"faster-whisper-{settings.whisper_model_size}",
            "language": forced_language,
            "raw_text": raw_text,
            "confidence_avg": confidence_avg,
        }
