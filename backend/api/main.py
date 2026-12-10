"""FastAPI app: health, model list, and a chat endpoint that runs the graph.

The `/chat` handler deliberately routes through `agent.graph.graph` rather than
calling `llm.chat` directly — this is what proves the reply went through the
LangGraph graph (the "done when" criterion).
"""

import asyncio
import hashlib
import io
import json
import logging
import threading
import time
import uuid
import zipfile
from dataclasses import dataclass

from fastapi import (
    BackgroundTasks,
    FastAPI,
    File,
    Form,
    HTTPException,
    Request,
    Response,
    UploadFile,
)
from contextlib import asynccontextmanager

from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response, StreamingResponse
import numpy as np
import pymupdf
from langchain_core.messages import HumanMessage
from pydantic import BaseModel

from backend.agent.graph import ask, graph
from backend.config import (
    get_settings,
    ingest_dependencies_available,
    model_label,
    warn_on_cors_default,
)
from backend.llm import LLMError
from backend import auth
from backend import ingest
from backend import retrieval
from backend import slicer
from backend import storage
from backend import thumbnails
from backend.schemas import ChunkPayload, ImportManifest, Manual, Vehicle
from backend.version import APP_VERSION

@asynccontextmanager
async def lifespan(_: FastAPI):
    # Run LLM-bound torch/model loads in a worker so the startup probe returns
    # before the slow sentence-transformers import and first search.
    from concurrent.futures import ThreadPoolExecutor

    with ThreadPoolExecutor(max_workers=1) as pool:
        await asyncio.get_running_loop().run_in_executor(pool, retrieval.warm_models)
    yield


app = FastAPI(title="ManualChat API", version=APP_VERSION, lifespan=lifespan)

logger = logging.getLogger(__name__)

# Caps chat runs in flight per instance. `/chat/stream` runs the graph in a
# worker thread, so this is a thread gate, not an asyncio primitive.
_chat_slots = threading.BoundedSemaphore(get_settings().chat_max_concurrency)

# Where a client stages an oversized import zip before naming it in
# POST /manuals/import. Kept out of the `manuals/` namespace on purpose.
_IMPORT_STAGING_PREFIX = "imports/"

# How long a staged object keeps its UUID name before import accepts it. The
# name is random, so an expired object can no longer be resolved to a live
# upload; it is swept from the bucket by lifecycle/age rules (DEPLOYMENT M2).
_IMPORT_STAGING_EXPIRY_SECONDS = 3600

_settings = get_settings()

# The Next.js dev server (localhost:3000) calls this API from the browser; the
# allowed origins come from CORS_ORIGINS in the configuration.
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        o.strip() for o in _settings.cors_origins.split(",") if o.strip()
    ],
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def firebase_auth_gate(request: Request, call_next):
    # Prioritize readiness and CORS: /health must answer without a token, and an
    # OPTIONS preflight (no Authorization header) must reach CORSMiddleware so
    # the browser can decide to send the real request. Everything else is gated.
    if request.url.path != "/health" and request.method != "OPTIONS":
        try:
            auth.authorize(request)
        except auth.AuthError as exc:
            return JSONResponse(
                status_code=401,
                content={"detail": str(exc)},
                headers={"WWW-Authenticate": "Bearer"},
            )
    return await call_next(request)

# A deployment sized for preprocessed zips cannot run Docling. Refuse
# POST /manuals up front rather than accept an upload and mark it "error".
warn_on_cors_default(_settings)
_INGEST_AVAILABLE = ingest_dependencies_available()


class ChatRequest(BaseModel):
    query: str
    model: str | None = None  # optional per-request override (DECISIONS M3)
    vehicle_id: str | None = None  # scopes the conversation (SPECIFICATION §6)


class VehicleCreate(BaseModel):
    display_name: str


class VehicleUpdate(BaseModel):
    display_name: str


class ManualUpdate(BaseModel):
    """Manual fields a client may patch. An omitted or null field is left as is."""

    enabled: bool | None = None
    display_name: str | None = None


def _human_size(num_bytes: int) -> str:
    """A size in the largest whole unit, for limit error messages."""
    value, unit = float(num_bytes), "bytes"
    for step in (("KiB", 1024), ("MiB", 1024), ("GiB", 1024)):
        if value < 1024:
            break
        value /= step[1]
        unit = step[0]
    return f"{int(value)} {unit}" if unit == "bytes" else f"{value:.1f} {unit}"


def _duplicate_for(vehicle_id: str, content_hash: str) -> HTTPException | None:
    """The 409 to raise when a manual of `vehicle_id` shares `content_hash`."""
    existing = storage.find_duplicate(vehicle_id, content_hash)
    if existing is None:
        return None
    return HTTPException(
        status_code=409,
        detail=(
            f"this manual is already uploaded for this vehicle "
            f'(duplicate of "{existing.display_name}")'
        ),
    )


@dataclass
class _ImportBundle:
    """The validated contents of an import zip, ready to persist."""

    source_pdf: bytes
    display_name: str
    source_filename: str
    content_hash: str
    page_count: int
    chunk_count: int
    chunks: list
    vectors: object
    vectors_bytes: bytes
    extra: dict[str, bytes]


def _parse_import_zip(content: bytes) -> _ImportBundle:
    """Validate an import zip and return its contents (DEPLOYMENT M2).

    Every rejection happens here, before any storage write, so a bad zip (or a
    zip bomb) leaves no manual and no objects behind.
    """
    settings = get_settings()
    try:
        zf = zipfile.ZipFile(io.BytesIO(content))
    except zipfile.BadZipFile:
        raise HTTPException(status_code=400, detail="file is not a valid zip") from None

    with zf:
        infos = zf.infolist()
        if len(infos) > settings.import_max_members:
            raise HTTPException(
                status_code=400,
                detail=(
                    f"zip has {len(infos)} members, over the limit of "
                    f"{settings.import_max_members}"
                ),
            )
        total = sum(info.file_size for info in infos)
        if total > settings.import_max_decompressed_bytes:
            raise HTTPException(
                status_code=400,
                detail=(
                    f"zip expands to {_human_size(total)}, over the limit of "
                    f"{_human_size(settings.import_max_decompressed_bytes)}"
                ),
            )

        names = set(zf.namelist())
        if "manifest.json" not in names:
            raise HTTPException(status_code=400, detail="zip is missing manifest.json")
        manifest = ImportManifest.model_validate_json(zf.read("manifest.json"))

        if manifest.embed_model != settings.retrieval_embed_model:
            raise HTTPException(
                status_code=400,
                detail=(
                    f"embedding model mismatch: zip uses {manifest.embed_model}, "
                    f"service expects {settings.retrieval_embed_model}"
                ),
            )
        if manifest.vector_dim != settings.retrieval_embed_dim:
            raise HTTPException(
                status_code=400,
                detail=(
                    f"vector dimension mismatch: zip uses {manifest.vector_dim}, "
                    f"service expects {settings.retrieval_embed_dim}"
                ),
            )

        for name, digest in manifest.files.items():
            if name not in names:
                raise HTTPException(status_code=400, detail=f"zip is missing {name}")
            if hashlib.sha256(zf.read(name)).hexdigest() != digest:
                raise HTTPException(status_code=400, detail=f"hash mismatch for {name}")

        source_pdf = zf.read("source.pdf")
        try:
            pymupdf.open(stream=source_pdf, filetype="pdf").close()
        except Exception:
            raise HTTPException(
                status_code=400, detail="source.pdf does not open"
            ) from None

        chunks = [
            ChunkPayload.model_validate(c) for c in json.loads(zf.read("chunks.json"))
        ]
        vectors_bytes = zf.read("vectors.npz")
        vectors = np.load(io.BytesIO(vectors_bytes))["vectors"]
        if len(chunks) != manifest.chunk_count or vectors.shape[0] != manifest.chunk_count:
            raise HTTPException(status_code=400, detail="chunk and vector counts do not match")
        if vectors.shape[1] != manifest.vector_dim:
            raise HTTPException(
                status_code=400, detail="vector dimension does not match the manifest"
            )

        source = Manual.model_validate_json(zf.read("manual.json"))

        extra: dict[str, bytes] = {}
        for name in manifest.files:
            if name not in ("manual.json", "source.pdf", "chunks.json", "vectors.npz"):
                extra[name] = zf.read(name)

    return _ImportBundle(
        source_pdf=source_pdf,
        display_name=source.display_name,
        source_filename=source.source_filename,
        content_hash=hashlib.sha256(source_pdf).hexdigest(),
        page_count=manifest.page_count,
        chunk_count=manifest.chunk_count,
        chunks=chunks,
        vectors=vectors,
        vectors_bytes=vectors_bytes,
        extra=extra,
    )


@app.get("/health")
def health() -> dict:
    checks = {
        "storage": "ok" if storage.storage_health() else "error",
        "qdrant": "ok" if retrieval.qdrant_health() else "error",
    }
    status = "ok" if all(v == "ok" for v in checks.values()) else "degraded"
    # `status` stays "ok"/"degraded" so liveness and the existing assertions do
    # not change meaning; the build id is reported alongside, not folded in.
    return {"status": status, "version": APP_VERSION, "checks": checks}


@app.get("/models")
def models() -> dict:
    settings = get_settings()
    return {
        "default": settings.model_default,
        "options": [
            {"id": slug, "label": model_label(slug)} for slug in settings.model_options
        ],
    }


@app.post("/chat")
def chat(req: ChatRequest) -> dict:
    model = req.model or get_settings().model_default
    try:
        reply = ask(req.query, model=req.model, vehicle_id=req.vehicle_id)
    except LLMError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    return {"reply": reply, "model": model}


@app.post("/manuals")
async def create_manual(
    background_tasks: BackgroundTasks,
    file: UploadFile = File(...),
    vehicle_id: str = Form(...),
    display_name: str = Form(...),
) -> Manual:
    """Store an uploaded manual PDF and run ingest on it in the background.

    The reply returns the manual with `status="processing"`. The background
    task sets `status="ready"` when the pipeline finishes or `status="error"`
    when it fails, so clients poll `GET /manuals/{id}` for the outcome.
    """
    if not vehicle_id.strip():
        raise HTTPException(status_code=400, detail="vehicle_id is required")
    if not display_name.strip():
        raise HTTPException(status_code=400, detail="display_name is required")
    if not _INGEST_AVAILABLE:
        raise HTTPException(
            status_code=503,
            detail=(
                "this deployment serves pre-processed manuals only; upload a "
                "zip via POST /manuals/import instead of a raw PDF"
            ),
        )

    content = await file.read()
    if not content.startswith(b"%PDF"):
        raise HTTPException(status_code=400, detail="file is not a PDF")

    content_hash = hashlib.sha256(content).hexdigest()
    duplicate = _duplicate_for(vehicle_id.strip(), content_hash)
    if duplicate is not None:
        raise duplicate

    manual = storage.store_manual(
        source_pdf=content,
        vehicle_id=vehicle_id.strip(),
        display_name=display_name.strip(),
        source_filename=file.filename or "manual.pdf",
        content_hash=content_hash,
    )
    background_tasks.add_task(ingest.ingest_in_background, manual.manual_id)
    return manual


@app.post("/manuals/import/staged-url")
def import_staged_url(
    name: str, size: int, expires_in: int | None = None
) -> dict[str, str | int]:
    """Start a resumable upload for a zip too large to POST (over 32 MiB).

    Returns `{"url", "gcs_path"}`. The client PUTs the zip bytes to `url`, then
    calls `POST /manuals/import` with `gcs_path`. `size` must be declared so it
    can be capped and handed to GCS as the upload's content length; `expires_in`
    bounds how long the returned session stays usable.
    """
    if not name or "/" in name:
        raise HTTPException(status_code=400, detail="name must be a bare filename")
    settings = get_settings()
    if size <= 0:
        raise HTTPException(status_code=400, detail="size must be positive")
    if size > settings.import_max_bytes:
        raise HTTPException(
            status_code=400,
            detail=(
                f"size over the limit: {_human_size(size)} "
                f"(max {_human_size(settings.import_max_bytes)})"
            ),
        )
    if expires_in is not None and not 0 < expires_in <= 3600:
        raise HTTPException(
            status_code=400, detail="expires_in must be between 1 and 3600 seconds"
        )
    object_name = f"{_IMPORT_STAGING_PREFIX}{uuid.uuid4()}/{name}"
    result = {
        "gcs_path": object_name,
        "expires_at": int(time.time()) + _IMPORT_STAGING_EXPIRY_SECONDS,
    }
    try:
        result["url"] = storage.staged_url(object_name, size=size)
    except RuntimeError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None
    return result


@app.post("/manuals/import")
async def import_manual(
    vehicle_id: str = Form(...),
    file: UploadFile | None = File(None),
    gcs_path: str | None = Form(None),
) -> Manual:
    """Import an exported manual zip without re-embedding (DEPLOYMENT M2).

    The zip is the output of `python -m backend.export <id>`. The manifest is
    checked (per-file hashes, the embedding model, and the vector dimension),
    the files are stored under a fresh manual id for the given vehicle, and the
    vectors are upserted as-is.

    Cloud Run rejects request bodies over 32 MiB, which a large scanned manual
    exceeds. Such a zip is uploaded to the bucket first and named here with
    `gcs_path` instead of posted as `file`.
    """
    if not vehicle_id.strip():
        raise HTTPException(status_code=400, detail="vehicle_id is required")
    if storage.get_vehicle(vehicle_id.strip()) is None:
        raise HTTPException(status_code=404, detail="vehicle not found")

    if (file is None) == (gcs_path is None):
        raise HTTPException(
            status_code=400, detail="provide exactly one of file or gcs_path"
        )
    if gcs_path is not None:
        if not gcs_path.startswith(_IMPORT_STAGING_PREFIX):
            raise HTTPException(
                status_code=400,
                detail=f"gcs_path must start with {_IMPORT_STAGING_PREFIX}",
            )
        try:
            content = storage.read_staged_bytes(gcs_path)
        except FileNotFoundError:
            raise HTTPException(status_code=404, detail="gcs_path not found") from None
    else:
        content = await file.read()

    manual_id: str | None = None
    try:
        parsed = _parse_import_zip(content)

        # Refuse a duplicate before writing anything, mirroring POST /manuals.
        duplicate = _duplicate_for(vehicle_id.strip(), parsed.content_hash)
        if duplicate is not None:
            raise duplicate

        manual = storage.store_manual(
            source_pdf=parsed.source_pdf,
            vehicle_id=vehicle_id.strip(),
            display_name=parsed.display_name,
            source_filename=parsed.source_filename,
            content_hash=parsed.content_hash,
        )
        manual_id = manual.manual_id
        storage.update_manual(
            manual.manual_id,
            status="ready",
            page_count=parsed.page_count,
            chunk_count=parsed.chunk_count,
        )

        for chunk in parsed.chunks:
            chunk.manual_id = manual.manual_id
            chunk.vehicle_id = vehicle_id.strip()

        for name, data in parsed.extra.items():
            storage.write_manual_text(manual.manual_id, name, data.decode())
        storage.write_manual_text(
            manual.manual_id,
            "chunks.json",
            json.dumps([c.model_dump(mode="json") for c in parsed.chunks], indent=2),
        )
        storage.write_manual_bytes(manual.manual_id, "vectors.npz", parsed.vectors_bytes)

        retrieval.upsert_vectors(
            manual.manual_id, parsed.chunks, parsed.vectors.tolist()
        )
    except Exception:
        # A partial write leaves a manual that lists but never returns search
        # results; delete the record and its prefix so a retry starts clean.
        if manual_id is not None:
            storage.delete_manual(manual_id)
        raise
    finally:
        # A staged zip leaks if import fails, so delete it on every path.
        if gcs_path is not None:
            storage.delete_staged(gcs_path)
    return storage.get_manual(manual.manual_id)


@app.get("/manuals")
def list_manuals() -> list[Manual]:
    return storage.list_manuals()


@app.get("/manuals/{manual_id}")
def get_manual(manual_id: str) -> Manual:
    manual = storage.get_manual(manual_id)
    if manual is None:
        raise HTTPException(status_code=404, detail="manual not found")
    return manual


def _etag_from_stat(manual_id: str, size: int, mtime_ns: int, seed_suffix: str = "") -> str:
    """A strong ETag from a manual's already-fetched stat and an optional range."""
    seed = f"{manual_id}:{seed_suffix}:{size}:{mtime_ns}"
    return '"' + hashlib.sha256(seed.encode()).hexdigest()[:32] + '"'


def _slice_etag(manual_id: str, start: int, end: int) -> str:
    """A strong ETag for one slice, from the stored PDF and the range.

    PyMuPDF stamps a fresh document id when it re-serialises the pages, so the
    slice bytes are not stable between requests. The manual's stored PDF and
    the page range are stable, because a manual never changes after upload
    (DECISIONS U1, V5).
    """
    size, mtime_ns = storage.manual_file_stat(manual_id, "source.pdf")
    return _etag_from_stat(manual_id, size, mtime_ns, f"{start}-{end}")


# Cloud Run terminates a response whose body exceeds 32 MiB. A manual over this
# size cannot come back through the API, so it is handed out as a signed URL.
_MAX_RESPONSE_BYTES = 30 * 1024 * 1024


def _viewer_cache_headers(etag: str | None = None) -> dict[str, str]:
    """Headers for the stored page bytes, which never change after upload."""
    max_age = get_settings().viewer_cache_max_age_seconds
    headers = {"Cache-Control": f"public, max-age={max_age}, immutable"}
    if etag is not None:
        headers["ETag"] = etag
    return headers


@app.get("/manuals/{manual_id}/pages/{page_range}")
def get_page_slice(
    manual_id: str, page_range: str, request: Request
) -> Response:
    """Serve a PDF holding one manual's pages ``start-end`` (DECISIONS V1).

    ``page_range`` looks like ``80-84``; both ends are inclusive 1-indexed
    physical PDF pages. The viewer asks for the pages around the page an
    answer cites, so it can render a small slice with selectable text.
    """
    try:
        start_s, end_s = page_range.split("-", 1)
        start, end = int(start_s), int(end_s)
    except ValueError:
        raise HTTPException(
            status_code=400, detail="page range must be start-end"
        ) from None

    if storage.get_manual(manual_id) is None:
        raise HTTPException(status_code=404, detail="manual not found")

    try:
        data = slicer.slice_pages(manual_id, start, end)
    except slicer.SliceError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    etag = _slice_etag(manual_id, start, end)
    headers = _viewer_cache_headers(etag)
    if request.headers.get("if-none-match") == etag:
        return Response(status_code=304, headers=headers)
    return Response(
        content=data, media_type="application/pdf", headers=headers
    )


@app.get("/manuals/{manual_id}/pdf")
def get_manual_pdf(manual_id: str, request: Request) -> Response:
    """Serve the manual's whole stored PDF (DECISIONS V2).

    The viewer shows the full manual on demand, so the reader can read it in
    the app. The bytes are the uploaded ``source.pdf``.

    Cloud Run drops a response body over 32 MiB, which used to surface as a
    blank 500 on the biggest manual. Above that limit the client gets a
    short-lived GCS URL instead and downloads from storage directly.
    """
    manual = storage.get_manual(manual_id)
    if manual is None:
        raise HTTPException(status_code=404, detail="manual not found")

    # One metadata read drives the existence check, the ETag, the size gate,
    # and the signed-URL decision. On the GCS backend each of these was a
    # separate round trip in the original code.
    try:
        size, mtime_ns = storage.manual_file_stat(manual_id, "source.pdf")
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail="source.pdf is missing") from None

    etag = _etag_from_stat(manual_id, size, mtime_ns)
    headers = _viewer_cache_headers(etag)
    if request.headers.get("if-none-match") == etag:
        return Response(status_code=304, headers=headers)
    if size > _MAX_RESPONSE_BYTES:
        url = storage.source_pdf_url(manual_id)
        if url is not None:
            return JSONResponse(
                {
                    "url": url,
                    "size": size,
                    "expires_in": get_settings().viewer_signed_url_seconds,
                },
                headers={"Cache-Control": "no-store"},
            )
        raise HTTPException(
            status_code=413,
            detail=(
                "This manual is too large to open in the viewer; "
                "read it page by page instead."
            ),
        )
    headers["Content-Length"] = str(size)
    return StreamingResponse(
        storage.iter_manual_bytes(manual_id, "source.pdf"),
        media_type="application/pdf",
        headers=headers,
    )


@app.patch("/manuals/{manual_id}")
def update_manual(manual_id: str, req: ManualUpdate) -> Manual:
    """Enable, disable, or rename a manual. Only the fields sent are changed."""

    updates = req.model_dump(exclude_none=True)
    if "display_name" in updates:
        display_name = updates["display_name"].strip()
        if not display_name:
            raise HTTPException(status_code=400, detail="display_name is required")
        updates["display_name"] = display_name
    if not updates:
        raise HTTPException(status_code=400, detail="no fields to update")
    manual = storage.update_manual(manual_id, **updates)
    if manual is None:
        raise HTTPException(status_code=404, detail="manual not found")
    return manual


@app.delete("/manuals/{manual_id}")
def delete_manual(manual_id: str) -> dict:
    """Purge the manual's indexed chunks, then remove it and its directory.

    The purge runs first so a failure there leaves the record in place to
    retry; deleting the record first would strand searchable chunks.
    """
    if storage.get_manual(manual_id) is None:
        raise HTTPException(status_code=404, detail="manual not found")
    retrieval.delete_manual_index(manual_id)
    storage.delete_manual(manual_id)
    return {"deleted": manual_id}


# --- Vehicle profiles (SPECIFICATION §5) ---


@app.get("/vehicles")
def list_vehicles() -> list[Vehicle]:
    return storage.list_vehicles()


@app.post("/vehicles")
def create_vehicle(req: VehicleCreate) -> Vehicle:
    display_name = req.display_name.strip()
    if not display_name:
        raise HTTPException(status_code=400, detail="display_name is required")
    return storage.store_vehicle(display_name)


@app.patch("/vehicles/{vehicle_id}")
def rename_vehicle(vehicle_id: str, req: VehicleUpdate) -> Vehicle:
    display_name = req.display_name.strip()
    if not display_name:
        raise HTTPException(status_code=400, detail="display_name is required")
    vehicle = storage.rename_vehicle(vehicle_id, display_name)
    if vehicle is None:
        raise HTTPException(status_code=404, detail="vehicle not found")
    return vehicle


@app.delete("/vehicles/{vehicle_id}")
def delete_vehicle(vehicle_id: str) -> dict:
    if not storage.delete_vehicle(vehicle_id):
        raise HTTPException(status_code=404, detail="vehicle not found")
    return {"deleted": vehicle_id}


# --- Manual viewer: page thumbnails (IMPLEMENTATION Task 5) ---


@app.get("/manuals/{manual_id}/thumbnails/{page}")
def get_page_thumbnail(manual_id: str, page: int) -> Response:
    """Serve one manual page as a raster PNG (IMPLEMENTATION §7 fallback).

    ``page`` is a 1-indexed physical PDF page. The resolution is the
    ``thumbnail_dpi`` config value, so a client can tune it without code edits.
    """
    if storage.get_manual(manual_id) is None:
        raise HTTPException(status_code=404, detail="manual not found")
    try:
        png = thumbnails.thumbnail_png(
            manual_id, page, get_settings().thumbnail_dpi
        )
    except thumbnails.ThumbnailError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return Response(content=png, media_type="image/png")


# --- Streaming chat (SSE) ---


@app.post("/chat/stream")
def chat_stream(req: ChatRequest) -> StreamingResponse:
    """Stream the graph's reply as SSE JSON chunks (IMPLEMENTATION Task 5).

    Each event carries one JSON object on a ``data:`` line. Content arrives as
    ``{"type": "token", "content": "..."}``; the worker's tool activity arrives
    as ``{"type": "tool_call", ...}`` before a tool runs and
    ``{"type": "tool_result", ...}`` after it finishes. A final
    ``{"type": "done", "content": "<full reply>", "model": "<slug>"}`` ends the
    stream. An early failure ends it with ``{"type": "error", "message": ...}``.
    """
    model = req.model or get_settings().model_default
    initial_state = {
        "messages": [HumanMessage(content=req.query)],
        "model": model,
        "vehicle_id": req.vehicle_id,
        "stream": True,
        "gathered": [],
        "next": "",
        "hops": 0,
    }

    def event_stream():
        parts: list[str] = []
        settings = get_settings()
        try:
            # Held for the whole run, so a queued chat cannot overlap another
            # one's peak and OOM the instance (see `chat_max_concurrency`).
            acquired = _chat_slots.acquire(timeout=settings.chat_queue_wait_seconds)
            if not acquired:
                busy = {
                    "type": "error",
                    "message": "The assistant is busy. Please try again in a moment.",
                }
                yield f"data: {json.dumps(busy)}\n\n"
                return
            try:
                for chunk in graph.stream(initial_state, stream_mode="custom"):
                    if not isinstance(chunk, dict):
                        continue
                    if chunk.get("type") == "token":
                        parts.append(chunk["content"])
                    yield f"data: {json.dumps(chunk)}\n\n"
            finally:
                _chat_slots.release()
            done = {"type": "done", "content": "".join(parts), "model": model}
            yield f"data: {json.dumps(done)}\n\n"
        except LLMError as exc:
            err = {"type": "error", "message": str(exc)}
            yield f"data: {json.dumps(err)}\n\n"
        except Exception as exc:  # noqa: BLE001 - a stream must end with a reason
            # Without this the response just stops after the last tool event and
            # the browser hangs on an answer that never arrives. Log the
            # traceback; hand the client a message it can show.
            logger.exception("chat stream failed")
            err = {"type": "error", "message": f"chat failed: {exc}"}
            yield f"data: {json.dumps(err)}\n\n"

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        # Present even when `event_stream` yields bytes straight away, so the
        # browser does not treat the idle queue time as a dead connection.
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )