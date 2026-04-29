FROM python:3.11-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends \
    ffmpeg \
    && rm -rf /var/lib/apt/lists/*

COPY pyproject.toml README.md ./
COPY alembic.ini ./
COPY alembic ./alembic
COPY app ./app

RUN python -m pip install --upgrade pip && \
    python -m pip install .

RUN addgroup --system app && adduser --system --ingroup app app && \
    mkdir -p /app/database /app/generated_documents /app/encrypted_audio /app/models && \
    chown -R app:app /app

ENV DATABASE_URL=sqlite:////app/database/carina.db \
    DOCUMENT_OUTPUT_DIR=/app/generated_documents \
    WHATSAPP_MEDIA_DIR=/app/encrypted_audio \
    WHISPER_MODEL_CACHE_DIR=/app/models \
    APP_HOST=0.0.0.0 \
    APP_PORT=8000 \
    UVICORN_HOST=0.0.0.0 \
    UVICORN_PORT=8000 \
    UVICORN_WORKERS=1 \
    TRANSCRIPTION_MOCK_ENABLED=true \
    WHATSAPP_ENABLED=false \
    AZURE_OPENAI_ENABLED=false \
    GRAPH_ENABLED=false

USER app

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=4)" || exit 1

CMD ["sh", "-c", "uvicorn app.main:app --host ${APP_HOST:-0.0.0.0} --port ${APP_PORT:-8000} --workers ${UVICORN_WORKERS:-1} --proxy-headers --forwarded-allow-ips '*'"]
