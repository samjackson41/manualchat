# Slim serving image for Cloud Run. Carries only the serving dependencies —
# the `ingest` group (Docling, torchvision) is omitted, so this image cannot
# run ingest. It serves, searches, and imports preprocessed zips (DEPLOYMENT M1).

FROM ghcr.io/astral-sh/uv:latest AS uv

FROM python:3.11-slim

# uv binaries from the official image.
COPY --from=uv /uv /uvx /bin/

WORKDIR /app

# `backend` is the Python package, copied to /app/backend below; its parent is
# on PYTHONPATH so `import backend` resolves.
ENV PYTHONPATH=/app \
    UV_PROJECT_ENVIRONMENT=/app/.venv

# Serving dependencies only: no dev group, no ingest group.
COPY pyproject.toml uv.lock ./
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev --no-group ingest

# Bake the retrieval models into the image so a cold start never downloads them
# from the Hugging Face Hub (unauthenticated + rate-limited) before the first
# query. The two names below must match the RETRIEVAL_EMBED_MODEL and
# RETRIEVAL_RERANK_MODEL defaults in backend/config.py; runtime is then offline
# so a mismatch fails fast instead of silently hitting the network again.
ENV HF_HOME=/app/hf-cache
RUN /app/.venv/bin/python -c \
    "from sentence_transformers import SentenceTransformer, CrossEncoder; import torch; SentenceTransformer('multi-qa-mpnet-base-dot-v1'); CrossEncoder('cross-encoder/ms-marco-MiniLM-L-6-v2', activation_fn=torch.nn.Sigmoid())"
ENV HF_HUB_OFFLINE=1 \
    TRANSFORMERS_OFFLINE=1

# Keep the resident set near the 1 GiB instance limit. glibc sizes one malloc
# arena per thread by default, and torch spawns a thread per visible CPU; on a
# small instance those arenas alone cost ~100 MiB that the app never uses.
# Pinning the thread counts makes the peak predictable under Cloud Run's
# memory accounting, which counts a little higher than `docker stats`.
ENV MALLOC_ARENA_MAX=2 \
    OMP_NUM_THREADS=1 \
    OPENBLAS_NUM_THREADS=1 \
    MKL_NUM_THREADS=1

# The package source (the build context is `backend/`).
COPY . ./backend

# The service is stateless — it reads and writes GCS and Qdrant Cloud, never
# local disk — so it runs as a non-root user. Source must be world-readable
# because a checked-out file can be mode 600 (e.g. a newly `git add`ed file),
# which would make `import backend...` fail for the non-root user.
RUN useradd --create-home appuser && chmod -R a+rX /app/hf-cache /app/backend
USER appuser

EXPOSE 8080

CMD exec /app/.venv/bin/uvicorn backend.api.main:app --host 0.0.0.0 --port "${PORT:-8080}"
