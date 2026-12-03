"""Round-trip and rejection tests for export and import (DEPLOYMENT M2)."""

import io
import json
import uuid
import zipfile

import pytest
from fastapi.testclient import TestClient

from backend import export, retrieval, storage
from backend.api.main import app
from backend.config import get_settings

DIM = 768


@pytest.fixture(autouse=True)
def _fresh_settings(tmp_path, monkeypatch):
    get_settings.cache_clear()
    monkeypatch.setenv("MANUALS_DIR", str(tmp_path / "manuals"))
    monkeypatch.setenv("VEHICLES_DIR", str(tmp_path / "vehicles"))
    monkeypatch.setenv("QDRANT_PATH", ":memory:")
    monkeypatch.setenv("QDRANT_URL", "")
    monkeypatch.setenv("QDRANT_COLLECTION", f"test_import_{uuid.uuid4().hex}")
    monkeypatch.setenv("RETRIEVAL_EMBED_DIM", str(DIM))
    get_settings.cache_clear()


def _fake_embed(texts):
    return [[float(i + 1)] * DIM for i in range(len(texts))]


def _fake_rerank(query, candidates, top_n):
    return candidates[:top_n]


def _pdf_bytes():
    import pymupdf

    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((72, 72), "The oil drain bolt torque is 30 Nm.", fontsize=11)
    data = doc.tobytes(garbage=0)
    doc.close()
    return data


def _indexed_manual_id():
    vehicle = storage.store_vehicle("Demo vehicle")
    manual = storage.store_manual(
        source_pdf=_pdf_bytes(),
        vehicle_id=vehicle.vehicle_id,
        display_name="Demo manual",
        source_filename="demo.pdf",
    )
    manual_dir = storage.manual_dir(manual.manual_id)
    page_dir = manual_dir / "page_text"
    page_dir.mkdir(parents=True, exist_ok=True)
    (page_dir / "page_0001.txt").write_text("The oil drain bolt torque is 30 Nm.")
    (manual_dir / "tables.json").write_text("[]")
    storage.update_manual(manual.manual_id, page_count=1)
    retrieval.index_manual(manual.manual_id, embed=_fake_embed)
    return manual.manual_id


def _export_zip(tmp_path, manual_id):
    out = tmp_path / "manual.zip"
    export.export_manual(manual_id, out)
    return out.read_bytes()


def _post_import(client, vehicle_id, zip_bytes):
    return client.post(
        "/manuals/import",
        data={"vehicle_id": vehicle_id},
        files={"file": ("manual.zip", zip_bytes, "application/zip")},
    )


def _rewrite_manifest(zip_bytes, **changes):
    buf = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(zip_bytes)) as src, zipfile.ZipFile(buf, "w") as dst:
        for item in src.infolist():
            data = src.read(item.filename)
            if item.filename == "manifest.json":
                manifest = json.loads(data)
                manifest.update(changes)
                data = json.dumps(manifest).encode()
            dst.writestr(item, data)
    return buf.getvalue()


def test_round_trip_imports_and_serves(tmp_path):
    client = TestClient(app)
    zip_bytes = _export_zip(tmp_path, _indexed_manual_id())

    target = storage.store_vehicle("Serving vehicle")
    resp = _post_import(client, target.vehicle_id, zip_bytes)
    assert resp.status_code == 200, resp.text
    imported = resp.json()
    assert imported["status"] == "ready"
    assert imported["page_count"] == 1
    assert imported["chunk_count"] == 1

    stored = storage.get_manual(imported["manual_id"])
    assert stored.vehicle_id == target.vehicle_id
    assert storage.read_manual_text(imported["manual_id"], "page_text/page_0001.txt") == (
        "The oil drain bolt torque is 30 Nm."
    )

    chunks = retrieval.search(
        "oil drain bolt",
        target.vehicle_id,
        top_n=5,
        embed=_fake_embed,
        rerank=_fake_rerank,
    )
    assert len(chunks) == 1
    assert chunks[0].vehicle_id == target.vehicle_id
    assert chunks[0].manual_id == imported["manual_id"]


def test_import_unknown_vehicle_returns_404():
    client = TestClient(app)
    resp = _post_import(client, "no-such-vehicle", b"x")
    assert resp.status_code == 404


def test_import_rejects_a_non_zip():
    client = TestClient(app)
    vehicle = storage.store_vehicle("V")
    assert _post_import(client, vehicle.vehicle_id, b"not a zip").status_code == 400


def test_import_rejects_wrong_embed_model(tmp_path):
    client = TestClient(app)
    vehicle = storage.store_vehicle("V")
    zip_bytes = _export_zip(tmp_path, _indexed_manual_id())
    resp = _post_import(client, vehicle.vehicle_id, _rewrite_manifest(zip_bytes, embed_model="other/model"))
    assert resp.status_code == 400


def test_import_rejects_wrong_vector_dim(tmp_path):
    client = TestClient(app)
    vehicle = storage.store_vehicle("V")
    zip_bytes = _export_zip(tmp_path, _indexed_manual_id())
    resp = _post_import(client, vehicle.vehicle_id, _rewrite_manifest(zip_bytes, vector_dim=123))
    assert resp.status_code == 400


def test_import_rejects_hash_mismatch(tmp_path):
    client = TestClient(app)
    vehicle = storage.store_vehicle("V")
    zip_bytes = _export_zip(tmp_path, _indexed_manual_id())

    buf = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(zip_bytes)) as src, zipfile.ZipFile(buf, "w") as dst:
        for item in src.infolist():
            data = src.read(item.filename)
            if item.filename == "tables.json":
                data = b"[{}]"
            dst.writestr(item, data)
    assert _post_import(client, vehicle.vehicle_id, buf.getvalue()).status_code == 400


def test_staged_import_reads_zip_from_bucket(tmp_path, monkeypatch):
    """A zip over the Cloud Run request limit is staged in the bucket first."""
    client = TestClient(app)
    zip_bytes = _export_zip(tmp_path, _indexed_manual_id())
    staged: dict[str, bytes] = {}
    deleted: list[str] = []

    monkeypatch.setattr(
        storage, "staged_url", lambda name, size=None: f"https://upload/{name}"
    )
    monkeypatch.setattr(storage, "read_staged_bytes", lambda name: staged[name])
    monkeypatch.setattr(storage, "delete_staged", deleted.append)

    upload = client.post(
        "/manuals/import/staged-url",
        params={"name": "manual.zip", "size": len(zip_bytes)},
    )
    assert upload.status_code == 200, upload.text
    gcs_path = upload.json()["gcs_path"]
    assert gcs_path.startswith("imports/")
    assert upload.json()["url"].startswith("https://upload/")

    staged[gcs_path] = zip_bytes
    vehicle = storage.store_vehicle("V")
    resp = client.post(
        "/manuals/import",
        data={"vehicle_id": vehicle.vehicle_id, "gcs_path": gcs_path},
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["chunk_count"] == 1
    assert deleted == [gcs_path]


def test_import_requires_exactly_one_source(tmp_path):
    client = TestClient(app)
    vehicle = storage.store_vehicle("V")

    neither = client.post("/manuals/import", data={"vehicle_id": vehicle.vehicle_id})
    assert neither.status_code == 400

    both = client.post(
        "/manuals/import",
        data={"vehicle_id": vehicle.vehicle_id, "gcs_path": "imports/x/y.zip"},
        files={"file": ("manual.zip", b"x", "application/zip")},
    )
    assert both.status_code == 400


def test_import_rejects_staged_path_outside_staging_prefix():
    client = TestClient(app)
    vehicle = storage.store_vehicle("V")
    resp = client.post(
        "/manuals/import",
        data={"vehicle_id": vehicle.vehicle_id, "gcs_path": "manuals/x/source.pdf"},
    )
    assert resp.status_code == 400


def test_staged_url_rejected_without_gcs_backend():
    client = TestClient(app)
    resp = client.post(
        "/manuals/import/staged-url",
        params={"name": "manual.zip", "size": 10},
    )
    assert resp.status_code == 400


def test_staged_url_is_refused_over_the_size_limit():
    client = TestClient(app)
    limit = get_settings().import_max_bytes
    resp = client.post(
        "/manuals/import/staged-url",
        params={"name": "manual.zip", "size": limit + 1},
    )
    assert resp.status_code == 400
    assert "size over the limit" in resp.json()["detail"]


def test_import_failure_after_store_leaves_no_manual(tmp_path, monkeypatch):
    """A failure past the first write must not leave an orphan manual."""
    client = TestClient(app, raise_server_exceptions=False)
    source_id = _indexed_manual_id()
    zip_bytes = _export_zip(tmp_path, source_id)
    target = storage.store_vehicle("V")

    created: list[str] = []
    real_store = storage.store_manual

    def store_then_remember(*args, **kwargs):
        manual = real_store(*args, **kwargs)
        created.append(manual.manual_id)
        return manual

    def boom(*args, **kwargs):
        raise RuntimeError("vector upsert failed")

    monkeypatch.setattr(storage, "store_manual", store_then_remember)
    monkeypatch.setattr(retrieval, "upsert_vectors", boom)

    resp = _post_import(client, target.vehicle_id, zip_bytes)
    assert resp.status_code == 500

    assert len(created) == 1
    manual_id = created[0]
    assert storage.get_manual(manual_id) is None
    assert not storage.manual_dir(manual_id).exists()
    # Only the source manual survives; the failed import is fully rolled back.
    assert [m.manual_id for m in storage.list_manuals()] == [source_id]


def test_failed_staged_import_deletes_the_staged_object(tmp_path, monkeypatch):
    client = TestClient(app, raise_server_exceptions=False)
    zip_bytes = _export_zip(tmp_path, _indexed_manual_id())
    staged: dict[str, bytes] = {}
    deleted: list[str] = []

    monkeypatch.setattr(
        storage, "staged_url", lambda name, size=None: f"https://upload/{name}"
    )
    monkeypatch.setattr(storage, "read_staged_bytes", lambda name: staged[name])
    monkeypatch.setattr(storage, "delete_staged", deleted.append)

    def boom(*args, **kwargs):
        raise RuntimeError("boom")

    monkeypatch.setattr(retrieval, "upsert_vectors", boom)

    upload = client.post(
        "/manuals/import/staged-url",
        params={"name": "manual.zip", "size": len(zip_bytes)},
    )
    gcs_path = upload.json()["gcs_path"]
    staged[gcs_path] = zip_bytes

    vehicle = storage.store_vehicle("V")
    resp = client.post(
        "/manuals/import",
        data={"vehicle_id": vehicle.vehicle_id, "gcs_path": gcs_path},
    )
    assert resp.status_code == 500
    assert deleted == [gcs_path]


def test_duplicate_zip_import_returns_409(tmp_path):
    client = TestClient(app)
    zip_bytes = _export_zip(tmp_path, _indexed_manual_id())
    target = storage.store_vehicle("V")

    first = _post_import(client, target.vehicle_id, zip_bytes)
    assert first.status_code == 200, first.text

    second = _post_import(client, target.vehicle_id, zip_bytes)
    assert second.status_code == 409
    assert "already uploaded" in second.json()["detail"]


def test_import_rejects_zip_over_member_limit(tmp_path, monkeypatch):
    client = TestClient(app)
    monkeypatch.setenv("IMPORT_MAX_MEMBERS", "3")
    get_settings.cache_clear()
    try:
        zip_bytes = _export_zip(tmp_path, _indexed_manual_id())
        target = storage.store_vehicle("V")
        resp = _post_import(client, target.vehicle_id, zip_bytes)
        assert resp.status_code == 400
        assert "members, over the limit" in resp.json()["detail"]
    finally:
        get_settings.cache_clear()
