"""Rebuild the M2 export artifacts for manuals from their existing local Qdrant points.

Manuals indexed before the M2 export format have no `chunks.json` or
`vectors.npz`. The embeddings are still in the local Qdrant store, and point ids
are deterministic (`uuid5(NAMESPACE_URL, f"{manual_id}:chunk:{i}")`), so both
files can be reconstructed without re-embedding.
"""

from __future__ import annotations

import io
import json
import sys
import uuid

import numpy as np

from backend import retrieval, storage
from backend.schemas import ChunkPayload


def rebuild(manual_id: str) -> int:
    from qdrant_client.models import FieldCondition, Filter, MatchValue

    client = retrieval._client()
    collection = retrieval.get_settings().qdrant_collection
    points, _ = client.scroll(
        collection_name=collection,
        scroll_filter=Filter(
            must=[FieldCondition(key="manual_id", match=MatchValue(value=manual_id))]
        ),
        limit=100_000,
        with_payload=True,
        with_vectors=True,
    )
    by_id = {str(p.id): p for p in points}

    ids = [str(uuid.uuid5(uuid.NAMESPACE_URL, f"{manual_id}:chunk:{i}")) for i in range(len(points))]
    missing = [i for i, pid in enumerate(ids) if pid not in by_id]
    if missing:
        raise RuntimeError(
            f"{manual_id}: {len(missing)} chunk ids absent from local store "
            f"(first {missing[:5]}); this manual needs a real re-index"
        )

    ordered = [by_id[pid] for pid in ids]
    chunks = [
        ChunkPayload(
            text=p.payload["text"],
            vehicle_id=p.payload["vehicle_id"],
            manual_id=manual_id,
            page_number=p.payload["page_number"],
            section_name=p.payload.get("section_name"),
            is_table=p.payload.get("is_table", False),
        )
        for p in ordered
    ]
    vectors = np.asarray([p.vector for p in ordered], dtype="float32")

    payload = json.dumps([c.model_dump(mode="json") for c in chunks], indent=2)
    storage.write_manual_text(manual_id, "chunks.json", payload)
    buf = io.BytesIO()
    np.savez(buf, vectors=vectors)
    storage.write_manual_bytes(manual_id, "vectors.npz", buf.getvalue())
    storage.update_manual(manual_id, chunk_count=len(chunks))
    return len(chunks)


if __name__ == "__main__":
    for mid in sys.argv[1:]:
        print("rebuilt", mid, rebuild(mid), flush=True)
