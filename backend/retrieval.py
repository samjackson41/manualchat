"""Chunking, embedding, reranking, and Qdrant search/index (IMPLEMENTATION Task 3).

Turns a manual's ingest output into the chunks the RAG tools search over. The
ingest stage already wrote two things under ``manuals/{manual_id}/``: per-page
text (``page_text/page_NNNN.txt``) and the extracted tables (``tables.json``).
This module reads them, chunks them, embeds the chunks, and upserts them into a
local Qdrant collection.

Chunking follows the ratified values (DECISIONS D9-D11, D13):

  - D9  prose splits on section headings, and each table stays one chunk
  - D10 prose chunks target ``ingest_chunk_tokens`` tokens (512)
  - D11 adjacent chunks overlap by ``ingest_chunk_overlap_tokens`` tokens (64)
  - D13 token counting uses the ``ingest_tokenizer`` encoding (cl100k_base)

Storage follows D9-R9: an embedded local Qdrant (a directory on disk, no
server, no network, no credentials) with the ``qdrant_collection`` collection.
Heavy imports (tiktoken, onnxruntime, tokenizers, qdrant-client) are deferred to
the functions that need them, so importing this module is free.  Run it with
``python -m backend.retrieval <manual_id>`` to index, or add a query argument to
search.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import uuid
from functools import lru_cache
from pathlib import Path

import numpy as np

from backend import storage
from backend.config import get_settings
from backend.schemas import ChunkPayload, IngestTable


# --- Token counting (DECISIONS D13) ---------------------------------------


@lru_cache(maxsize=None)
def _encoding(name: str):
    import tiktoken

    return tiktoken.get_encoding(name)


def _tokenizer():
    return _encoding(get_settings().ingest_tokenizer)


def count_tokens(text: str) -> int:
    """Token count under the configured chunking encoding."""
    return len(_tokenizer().encode(text))


# --- Section headings (DECISIONS D9) --------------------------------------


def is_heading(line: str) -> bool:
    """True when a line reads as a section heading, not prose.

    A heading is short, has no sentence ending, is numbered or mostly
    uppercase, and — when a single all-caps word — is long enough that inline
    attention labels (DANGER, WARNING, NOTE, CAUTION) do not split prose.
    """
    stripped = line.strip()
    if not stripped or len(stripped) > 80:
        return False
    if stripped[-1] in ".!?,;:":
        return False
    if not any(c.isalpha() for c in stripped):
        return False  # figure labels like "1" or "2"
    if stripped[0].isdigit() and stripped[1:2] in (" ", "."):
        return True  # numbered heading, e.g. "3. OIL"
    letters = [c for c in stripped if c.isalpha()]
    if sum(c.isupper() for c in letters) / len(letters) < 0.66:
        return False
    return " " in stripped or len(stripped) >= 8


def _prose_runs(page_number: int, text: str) -> list[tuple[str | None, str]]:
    """Split one page's text into (heading, body) runs at heading lines.

    A heading stays attached to the body it introduces, so windowing never
    splits a section title away from its content (D9).
    """
    if not get_settings().ingest_chunk_structure_aware:
        return [(None, text.strip())] if text.strip() else []

    runs: list[tuple[str | None, str]] = []
    heading: str | None = None
    body: list[str] = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        if is_heading(line):
            if heading is not None or body:
                runs.append((heading, "\n".join(body).strip()))
            heading = line
            body = []
        else:
            body.append(line)
    if heading is not None or body:
        runs.append((heading, "\n".join(body).strip()))
    return runs


def _window_text(text: str, max_tokens: int, overlap_tokens: int) -> list[str]:
    """Split one run of text into token-bounded windows with overlap."""
    if overlap_tokens >= max_tokens:
        raise ValueError("overlap must be smaller than the chunk size")
    tokens = _tokenizer().encode(text)
    if len(tokens) <= max_tokens:
        return [text] if text else []

    pieces: list[str] = []
    step = max_tokens - overlap_tokens
    start = 0
    total = len(tokens)
    while start < total:
        pieces.append(_tokenizer().decode(tokens[start : start + max_tokens]))
        if start + max_tokens >= total:
            break
        start += step
    return pieces


def _prose_chunks(
    text: str,
    page_number: int,
    section_name: str | None,
    vehicle_id: str,
    manual_id: str,
) -> list[ChunkPayload]:
    settings = get_settings()
    pieces = _window_text(
        text, settings.ingest_chunk_tokens, settings.ingest_chunk_overlap_tokens
    )
    return [
        ChunkPayload(
            text=piece,
            vehicle_id=vehicle_id,
            manual_id=manual_id,
            page_number=page_number,
            section_name=section_name,
        )
        for piece in pieces
    ]


def build_chunks(
    pages: dict[int, str],
    tables: list[IngestTable],
    vehicle_id: str,
    manual_id: str,
) -> list[ChunkPayload]:
    """Chunk pages and tables into the payloads that get embedded and stored.

    ``pages`` maps a 1-indexed physical page number to its normalized text;
    ``tables`` holds the extracted tables. Each chunk carries ``vehicle_id``,
    ``manual_id``, and ``page_number`` so retrieval can filter and cite.
    """
    chunks: list[ChunkPayload] = []
    for page_number in sorted(pages):
        for heading, body in _prose_runs(page_number, pages[page_number]):
            text = "\n".join(part for part in (heading, body) if part)
            chunks.extend(
                _prose_chunks(text, page_number, heading, vehicle_id, manual_id)
            )
    for table in tables:
        markdown = table.markdown.strip()
        if not markdown:
            continue
        # D9: a table stays one whole chunk, even when it exceeds the prose budget.
        chunks.append(
            ChunkPayload(
                text=markdown,
                vehicle_id=vehicle_id,
                manual_id=manual_id,
                page_number=table.page_number,
                section_name=table.caption,
                is_table=True,
            )
        )
    return chunks


# --- ONNX Runtime inference (DECISIONS R6-R8) ------------------------------


def _models_dir() -> Path:
    """Absolute path to the ONNX models directory, relative to this package."""
    configured = Path(get_settings().retrieval_models_dir)
    if configured.is_absolute():
        return configured
    return Path(__file__).resolve().parent / configured


def _read_cpu_max() -> str:
    """Raw contents of the cgroup v2 CPU quota file, or ``""`` when absent."""
    try:
        return Path("/sys/fs/cgroup/cpu.max").read_text()
    except OSError:
        return ""


def _cpu_quota_threads() -> int:
    """Inference thread count from the cgroup CPU quota, clamped to [1, 4].

    cgroup v2 exposes ``/sys/fs/cgroup/cpu.max`` as ``"<quota> <period>"`` (or
    ``"max <period>"`` for unlimited); the value is ``ceil(quota / period)``
    cores. When that file is absent (cgroup v1 or a bare host), fall back to the
    number of CPUs this process is pinned to via ``sched_getaffinity``.
    """
    raw = _read_cpu_max().split()
    if len(raw) == 2 and raw[0] != "max":
        try:
            quota = max(1, -(-int(raw[0]) // int(raw[1])))
        except ValueError:
            quota = 1
    else:
        quota = len(os.sched_getaffinity(0))
    return min(max(quota, 1), 4)


def _ort_session_options():
    """SessionOptions with thread counts pinned to the container CPU quota."""
    import onnxruntime

    opts = onnxruntime.SessionOptions()
    quota = _cpu_quota_threads()
    opts.intra_op_num_threads = quota
    opts.inter_op_num_threads = 1
    return opts


@lru_cache(maxsize=None)
def _hf_tokenizer(name: str):
    """Load a HuggingFace ``tokenizer.json`` from the models directory."""
    from tokenizers import Tokenizer

    return Tokenizer.from_file(str(_models_dir() / f"{name}_tokenizer.json"))


@lru_cache(maxsize=None)
def _ort_session(model_name: str):
    """Load an ONNX model, pinning threads to the container CPU quota."""
    import onnxruntime

    return onnxruntime.InferenceSession(
        str(_models_dir() / f"{model_name}.onnx"),
        _ort_session_options(),
        providers=["CPUExecutionProvider"],
    )


def _tokenize_batch(tokenizer, texts: list[str]) -> tuple:
    """Encode a batch of single texts, returning (input_ids, attention_mask)."""
    all_ids = [tokenizer.encode(t).ids for t in texts]
    max_len = max((len(ids) for ids in all_ids), default=1)
    input_ids = np.zeros((len(texts), max_len), dtype=np.int64)
    attention_mask = np.zeros((len(texts), max_len), dtype=np.int64)
    for i, ids in enumerate(all_ids):
        input_ids[i, : len(ids)] = ids
        attention_mask[i, : len(ids)] = 1
    return input_ids, attention_mask


def _tokenize_pairs(tokenizer, pairs: list[tuple[str, str]]) -> tuple:
    """Encode (query, chunk) pairs for the cross-encoder."""
    all_ids = [tokenizer.encode(q, d).ids for q, d in pairs]
    max_len = max((len(ids) for ids in all_ids), default=1)
    input_ids = np.zeros((len(pairs), max_len), dtype=np.int64)
    attention_mask = np.zeros((len(pairs), max_len), dtype=np.int64)
    for i, ids in enumerate(all_ids):
        input_ids[i, : len(ids)] = ids
        attention_mask[i, : len(ids)] = 1
    return input_ids, attention_mask


def embed_texts(texts: list[str]) -> list[list[float]]:
    """Embed texts with the bi-encoder ONNX model, L2-normalized (R6)."""
    session = _ort_session("bi_encoder")
    tok = _hf_tokenizer("bi_encoder")
    input_ids, attention_mask = _tokenize_batch(tok, texts)
    hidden = session.run(None, {"input_ids": input_ids, "attention_mask": attention_mask})[0]
    emb = hidden[:, 0, :]  # CLS pooling
    emb = emb / np.linalg.norm(emb, axis=1, keepdims=True)
    return emb.astype(np.float32).tolist()


def rerank_chunks(
    query: str, chunks: list[ChunkPayload], top_n: int
) -> list[ChunkPayload]:
    """Second pass with the cross-encoder ONNX model (R7), keeping top-n."""
    if not chunks:
        return []
    session = _ort_session("cross_encoder")
    tok = _hf_tokenizer("cross_encoder")
    pairs = [(query, c.text) for c in chunks]
    input_ids, attention_mask = _tokenize_pairs(tok, pairs)
    logits = session.run(None, {"input_ids": input_ids, "attention_mask": attention_mask})[0]
    scores = 1.0 / (1.0 + np.exp(-logits))  # sigmoid
    ranked = sorted(
        (
            c.model_copy(update={"score": float(score)})
            for c, score in zip(chunks, scores.flatten())
        ),
        key=lambda c: c.score,
        reverse=True,
    )
    return ranked[:top_n]


def warm_models() -> None:
    """Load both ONNX sessions before the first search (Task 3).

    The serving image carries the ONNX files (Dockerfile); this lifts them into
    memory early so a cold start does not add the load to the first query's
    latency.
    """
    _ort_session("bi_encoder")
    _ort_session("cross_encoder")
    _hf_tokenizer("bi_encoder")
    _hf_tokenizer("cross_encoder")


# --- Qdrant (DECISIONS R3-R4) --------------------------------------------


def _qdrant_dir() -> Path:
    """Absolute path to the local Qdrant store, repo-root-relative like manuals."""
    configured = Path(get_settings().qdrant_path)
    if configured.is_absolute():
        return configured
    return Path(__file__).resolve().parent.parent / configured


@lru_cache(maxsize=None)
def _client_for(location: tuple[str, str, bool, str]):
    url, api_key, is_memory, path = location
    from qdrant_client import QdrantClient

    if url:
        return QdrantClient(url=url, api_key=api_key or None)
    if is_memory:
        return QdrantClient(":memory:")
    return QdrantClient(path=path)


def _client():
    settings = get_settings()
    return _client_for(
        (
            settings.qdrant_url,
            settings.qdrant_api_key,
            settings.qdrant_path == ":memory:",
            str(_qdrant_dir()),
        )
    )


def qdrant_health() -> bool:
    """True when the configured Qdrant is reachable (local mode is always)."""
    if not get_settings().qdrant_url:
        return True
    try:
        _client().get_collections()
        return True
    except Exception:
        return False


def _payload(chunk: ChunkPayload) -> dict:
    return {
        "text": chunk.text,
        "vehicle_id": chunk.vehicle_id,
        "manual_id": chunk.manual_id,
        "page_number": chunk.page_number,
        "section_name": chunk.section_name,
        "is_table": chunk.is_table,
    }


def _ensure_collection(client, dim: int) -> None:
    from qdrant_client.models import Distance, PayloadSchemaType, VectorParams

    collection = get_settings().qdrant_collection
    if not client.collection_exists(collection):
        client.create_collection(
            collection_name=collection,
            vectors_config=VectorParams(size=dim, distance=Distance.COSINE),
        )
    # Qdrant Cloud refuses filters on unindexed keys (self-hosted does not), and
    # every query filters by vehicle_id and manual_id. Creating an existing index
    # is a no-op, so this also repairs collections made before the indexes existed.
    for field in ("vehicle_id", "manual_id"):
        client.create_payload_index(
            collection_name=collection,
            field_name=field,
            field_schema=PayloadSchemaType.KEYWORD,
        )


def _delete_manual_points(client, manual_id: str) -> None:
    """Drop this manual's existing points so a re-index never duplicates them."""
    from qdrant_client.models import Filter, FieldCondition, FilterSelector, MatchValue

    client.delete(
        collection_name=get_settings().qdrant_collection,
        points_selector=FilterSelector(
            filter=Filter(
                must=[FieldCondition(key="manual_id", match=MatchValue(value=manual_id))]
            )
        ),
    )


def delete_manual_index(manual_id: str) -> None:
    """Purge every indexed chunk of a manual (used when the manual is deleted).

    A missing store or collection means nothing was ever indexed, so this is
    a no-op rather than an error (and never creates a store just to delete
    from it).
    """
    settings = get_settings()
    if not settings.qdrant_url and not _qdrant_dir().is_dir():
        return
    client = _client()
    if not client.collection_exists(settings.qdrant_collection):
        return
    _delete_manual_points(client, manual_id)


def index_manual(manual_id: str, *, embed=None, on_progress=None) -> int:
    """Chunk one ingested manual, embed the chunks, and upsert them into Qdrant.

    Returns the number of chunks stored and records it on the manual. ``embed``
    is injectable so tests never download a model (DECISIONS T1). ``on_progress``
    receives ``(completed, total)`` chunk counts as the batches embed, which is
    how the upload dialog follows a large manual (DECISIONS U3).
    """
    manual = storage.get_manual(manual_id)
    if manual is None:
        raise LookupError(f"manual not found: {manual_id}")

    chunks = build_chunks(
        _read_pages(manual_id), _read_tables(manual_id), manual.vehicle_id, manual_id
    )
    if not chunks:
        storage.update_manual(manual_id, chunk_count=0)
        return 0

    embed_fn = embed or embed_texts
    vectors: list[list[float]] = []
    batch = get_settings().retrieval_embed_batch_size
    for start in range(0, len(chunks), batch):
        texts = [c.text for c in chunks[start : start + batch]]
        vectors.extend(embed_fn(texts))
        if on_progress is not None:
            on_progress(min(start + batch, len(chunks)), len(chunks))
    upsert_vectors(manual_id, chunks, vectors)
    _persist_chunks_and_vectors(manual_id, chunks, vectors)
    storage.update_manual(manual_id, chunk_count=len(chunks))
    return len(chunks)


def _persist_chunks_and_vectors(
    manual_id: str, chunks: list[ChunkPayload], vectors: list[list[float]]
) -> None:
    """Write the ordered chunks and their vectors for the export zip (DEPLOYMENT M2)."""
    import io

    import numpy as np

    storage.write_manual_text(
        manual_id,
        "chunks.json",
        json.dumps([c.model_dump(mode="json") for c in chunks], indent=2),
    )
    buf = io.BytesIO()
    np.savez(buf, vectors=np.asarray(vectors, dtype="float32"))
    storage.write_manual_bytes(manual_id, "vectors.npz", buf.getvalue())


def upsert_vectors(
    manual_id: str, chunks: list[ChunkPayload], vectors: list[list[float]]
) -> int:
    """Store precomputed vectors without re-embedding (DEPLOYMENT M2).

    ``index_manual`` calls this with freshly embedded vectors; the import path
    calls it with the vectors it read from the zip. The point ids derive from
    the manual id, so re-upserting replaces the same manual's points.
    """
    from qdrant_client.models import PointStruct

    client = _client()
    _ensure_collection(client, len(vectors[0]))
    _delete_manual_points(client, manual_id)

    points = [
        PointStruct(
            id=str(uuid.uuid5(uuid.NAMESPACE_URL, f"{manual_id}:chunk:{i}")),
            vector=[float(x) for x in vec],
            payload=_payload(chunk),
        )
        for i, (chunk, vec) in enumerate(zip(chunks, vectors))
    ]
    client.upsert(
        collection_name=get_settings().qdrant_collection, points=points, wait=True
    )
    return len(chunks)


def search(
    query: str,
    vehicle_id: str,
    manual_id: str | None = None,
    top_n: int | None = None,
    *,
    embed=None,
    rerank=None,
) -> list[ChunkPayload]:
    """Two-stage retrieval: bi-encoder first pass, cross-encoder rerank (R6-R9).

    Chunks from disabled manuals (DECISIONS M1) never come back, even when
    ``manual_id`` names one directly.
    """
    from qdrant_client.models import FieldCondition, Filter, MatchAny, MatchValue

    settings = get_settings()
    embed_fn = embed or embed_texts
    rerank_fn = rerank or rerank_chunks

    must = [FieldCondition(key="vehicle_id", match=MatchValue(value=vehicle_id))]
    if manual_id:
        must.append(FieldCondition(key="manual_id", match=MatchValue(value=manual_id)))

    disabled = [
        m.manual_id
        for m in storage.list_manuals()
        if m.vehicle_id == vehicle_id and not m.enabled
    ]
    must_not = (
        [FieldCondition(key="manual_id", match=MatchAny(any=disabled))]
        if disabled
        else []
    )

    vector = [float(x) for x in embed_fn([query])[0]]
    hits = _client().query_points(
        collection_name=settings.qdrant_collection,
        query=vector,
        query_filter=Filter(must=must, must_not=must_not),
        limit=settings.retrieval_candidate_k,
        with_payload=True,
    ).points

    candidates = [
        ChunkPayload(
            text=hit.payload.get("text", ""),
            vehicle_id=hit.payload.get("vehicle_id", vehicle_id),
            manual_id=hit.payload.get("manual_id", ""),
            page_number=hit.payload.get("page_number", 0),
            section_name=hit.payload.get("section_name"),
            is_table=bool(hit.payload.get("is_table", False)),
            score=float(hit.score),
        )
        for hit in hits
    ]
    return rerank_fn(query, candidates, top_n or settings.retrieval_top_n)


# --- Ingest-output readers ------------------------------------------------


def _read_pages(manual_id: str) -> dict[int, str]:
    page_dir = storage.manual_dir(manual_id) / "page_text"
    pages: dict[int, str] = {}
    if not page_dir.is_dir():
        return pages
    for path in sorted(page_dir.glob("page_*.txt")):
        try:
            page_number = int(path.stem.split("_", 1)[1])
        except (IndexError, ValueError):
            continue
        pages[page_number] = path.read_text()
    return pages


def _read_tables(manual_id: str) -> list[IngestTable]:
    tables_path = storage.manual_dir(manual_id) / "tables.json"
    if not tables_path.is_file():
        return []
    return [IngestTable.model_validate(t) for t in json.loads(tables_path.read_text())]


def _main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(
        prog="backend.retrieval",
        description="Chunk and index one ingested manual, or search it.",
    )
    parser.add_argument("manual_id", help="the stored manual's UUID directory name")
    parser.add_argument(
        "query", nargs="?", default=None, help="search the manual instead of indexing"
    )
    args = parser.parse_args(argv)

    manual = storage.get_manual(args.manual_id)
    if manual is None:
        print(f"manual not found: {args.manual_id}", file=sys.stderr)
        return 1

    if args.query is None:
        count = index_manual(args.manual_id)
        print(f"Indexed {count} chunks for manual {args.manual_id}")
        return 0

    for chunk in search(args.query, manual.vehicle_id, args.manual_id):
        print(f"{chunk.score:.3f}  [p{chunk.page_number}]  {chunk.text[:80].strip()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(_main(sys.argv[1:]))