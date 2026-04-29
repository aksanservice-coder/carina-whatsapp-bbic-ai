#!/usr/bin/env sh
set -eu

echo "Starting Carina AI container..."

RUN_READINESS_CHECK_ON_STARTUP="${RUN_READINESS_CHECK_ON_STARTUP:-true}"
READINESS_STRICT="${READINESS_STRICT:-false}"
RUN_ALEMBIC_ON_STARTUP="${RUN_ALEMBIC_ON_STARTUP:-true}"
UVICORN_HOST="${UVICORN_HOST:-0.0.0.0}"
UVICORN_PORT="${UVICORN_PORT:-8000}"
UVICORN_WORKERS="${UVICORN_WORKERS:-1}"

if [ "${RUN_READINESS_CHECK_ON_STARTUP}" = "true" ]; then
  echo "Running readiness-check..."
  if ! python -m app.cli readiness-check; then
    if [ "${READINESS_STRICT}" = "true" ]; then
      echo "Readiness-check failed in strict mode. Exiting."
      exit 1
    fi
    echo "Readiness-check reported FAIL. Continuing because READINESS_STRICT=false."
  fi
fi

if [ "${RUN_ALEMBIC_ON_STARTUP}" = "true" ]; then
  echo "Applying alembic migrations..."
  alembic upgrade head
fi

echo "Starting uvicorn on ${UVICORN_HOST}:${UVICORN_PORT} with workers=${UVICORN_WORKERS}"
exec uvicorn app.main:app \
  --host "${UVICORN_HOST}" \
  --port "${UVICORN_PORT}" \
  --workers "${UVICORN_WORKERS}" \
  --proxy-headers \
  --forwarded-allow-ips "*"
