# Slim serving image for Cloud Run. Carries only the serving dependencies —
# the `ingest` group (Docling, torchvision) is omitted, so this image cannot
# run ingest. It serves, searches, and imports preprocessed zips (DEPLOYMENT M1).
#
# Multi-stage: Stage 1 uses torch + sentence-transformers to export ONNX models
# and tokenizers. Stage 2 is the serving image with onnxruntime only — no torch,
# no sentence-transformers, no HuggingFace Hub access at run time.

FROM ghcr.io/astral-sh/uv:latest AS uv

# ---- Stage 1: export ONNX models (needs torch) ---------------------------
FROM python:3.11-slim AS export

COPY --from=uv /uv /uvx /bin/

WORKDIR /app
ENV PYTHONPATH=/app \
    UV_PROJECT_ENVIRONMENT=/app/.venv

# Install torch + sentence-transformers just for export.
COPY pyproject.toml uv.lock ./
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev --group ingest

# The export script needs the HF cache; bake the models so it never hits the
# network (same offline pattern as the old Dockerfile).
ENV HF_HOME=/app/hf-cache
RUN /app/.venv/bin/python -c \
    "from sentence_transformers import SentenceTransformer, CrossEncoder; import torch; SentenceTransformer('multi-qa-mpnet-base-dot-v1'); CrossEncoder('cross-encoder/ms-marco-MiniLM-L-6-v2', activation_fn=torch.nn.Sigmoid())"
ENV HF_HUB_OFFLINE=1 \
    TRANSFORMERS_OFFLINE=1

COPY export_onnx_models.py ./
RUN /app/.venv/bin/python export_onnx_models.py

# ---- Stage 2: slim serving image (no torch) -------------------------------
FROM python:3.11-slim

COPY --from=uv /uv /uvx /bin/

WORKDIR /app
ENV PYTHONPATH=/app \
    UV_PROJECT_ENVIRONMENT=/app/.venv

# Serving dependencies only: onnxruntime + tokenizers, no torch.
COPY pyproject.toml uv.lock ./
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev --no-group ingest

# Copy ONNX models and tokenizers from the export stage.
COPY --from=export /app/models ./backend/models

# The package source (the build context is `backend/`).
COPY . ./backend

# Non-root user. Source and models must be world-readable.
RUN useradd --create-home appuser && chmod -R a+rX /app/backend
USER appuser

EXPOSE 8080

CMD exec /app/.venv/bin/uvicorn backend.api.main:app --host 0.0.0.0 --port "${PORT:-8080}"
