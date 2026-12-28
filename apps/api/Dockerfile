# Build context is the repo root (see docker-compose.yml) so this image can
# mount packages/intel (football_pipeline, a git submodule) — apps/api alone
# can't see outside itself. Build with:
#   docker build -f apps/api/Dockerfile -t aidirector-api .

# ─── Stage 1: dependency builder ─────────────────────────────────────────────
FROM python:3.12-slim AS builder

# Build the virtualenv at the same absolute path used by the runtime image.
# Console scripts otherwise retain a /build/.venv shebang when copied into /app.
WORKDIR /app

# Install uv
COPY --from=ghcr.io/astral-sh/uv:latest /uv /uvx /usr/local/bin/

# Copy only the dependency manifests first so this layer is cached
# as long as dependencies don't change.
COPY apps/api/pyproject.toml ./
COPY apps/api/src/ ./src/
COPY apps/api/workers/ ./workers/
COPY packages/intel/ ./intel/
# Fail the build loudly if the (private) submodule was not fetched
RUN test -f ./intel/football_pipeline/__init__.py || { \
      echo "ERROR: packages/intel/football_pipeline missing — git submodule not fetched (private OmegaClips). Grant the builder access / init submodules before build." >&2; \
      exit 1; }

# Install into /build/.venv (no-system-python keeps it isolated). The
# "intel" extra pulls in opencv/numpy/pytesseract/anthropic — required at
# import time by apps/api/workers/scene_analysis_worker.py's real
# football_pipeline call path, not just by the optional ASR transcription.
RUN uv sync --extra asr --extra intel --no-dev --no-editable

# ─── Stage 2: runtime ────────────────────────────────────────────────────────
FROM python:3.12-slim AS runtime

WORKDIR /app

# ffmpeg for rendering, fonts-liberation for drawtext title burn-in,
# tesseract-ocr + libgl1/libglib2.0-0 for football_pipeline's scoreboard OCR
# (opencv-python-headless still links against these at import time).
RUN apt-get update && apt-get install -y --no-install-recommends \
    ffmpeg \
    fonts-liberation \
    tesseract-ocr \
    libgl1 \
    libglib2.0-0 \
    && rm -rf /var/lib/apt/lists/*

# Copy the pre-built venv and source from builder
COPY --from=builder /app/.venv /app/.venv
COPY --from=builder /app/src /app/src
COPY --from=builder /app/workers /app/workers
COPY --from=builder /app/intel /app/intel
COPY apps/api/start-worker.sh /app/start-worker.sh
RUN chmod 755 /app/start-worker.sh

# Alembic migrations bundled so the container can run `alembic upgrade head`
COPY apps/api/alembic/ /app/alembic/
COPY apps/api/alembic.ini /app/alembic.ini
RUN printf '%s\n' \
    '#!/bin/sh' \
    'set -e' \
    'if [ "${RUN_MIGRATIONS:-false}" = "true" ]; then' \
    '    echo "docker-entrypoint: running alembic upgrade head..."' \
    '    alembic upgrade head' \
    '    echo "docker-entrypoint: migrations complete."' \
    'fi' \
    'exec "$@"' \
    > /app/docker-entrypoint.sh \
    && chmod +x /app/docker-entrypoint.sh

ENV PATH="/app/.venv/bin:$PATH" \
    # /app/src → the `api` package. /app → the `workers` package (enqueued
    # by string name as "workers.scene_analysis_worker...", see jobs.py).
    # /app/intel → football_pipeline (the OmegaClips submodule).
    PYTHONPATH="/app/src:/app:/app/intel" \
OMEGA_CLIPS_PATH="/app/intel" \
    PYTHONUNBUFFERED=1 \
    # Point drawtext to Liberation Sans (installed above)
    FFMPEG_DRAWTEXT_FONT="/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf"

# Create non-root user for security
RUN groupadd -r aidirector && useradd -r -g aidirector -d /app -s /sbin/nologin aidirector \
    && chown -R aidirector:aidirector /app

EXPOSE 8000

USER aidirector

ENTRYPOINT ["/app/docker-entrypoint.sh"]

# Default: run the FastAPI app. Override CMD for the RQ worker.
# Set RUN_MIGRATIONS=true (only on the api service) to run
# `alembic upgrade head` before startup — see docker-entrypoint.sh.
CMD ["sh", "-c", "uvicorn api.main:app --host 0.0.0.0 --port ${PORT:-8000} --workers 2"]
