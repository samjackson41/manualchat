"""Tests for the whole-manual PDF endpoint (DECISIONS V2).

The endpoint streams the stored `source.pdf` back, so the viewer can show the
full manual. These build a real PDF with PyMuPDF, as the slicer tests do.
"""

import pymupdf
import pytest
from fastapi.testclient import TestClient

from backend import storage
from backend.api.main import app
from backend.config import get_settings


@pytest.fixture(autouse=True)
def _fresh_settings(tmp_path, monkeypatch):
    get_settings.cache_clear()
    monkeypatch.setenv("MANUALS_DIR", str(tmp_path / "manuals"))
    yield
    get_settings.cache_clear()


def _pdf_bytes(pages: list[str]) -> bytes:
    doc = pymupdf.open()
    for text in pages:
        page = doc.new_page()
        if text:
            page.insert_text((72, 72), text, fontsize=11)
    data = doc.tobytes(garbage=0)
    doc.close()
    return data


def _store_manual(pages: list[str]) -> str:
    return storage.store_manual(
        source_pdf=_pdf_bytes(pages),
        vehicle_id="demo_vehicle",
        display_name="Demo manual",
        source_filename="demo.pdf",
    ).manual_id


def _pdf_pages(data: bytes) -> list[str]:
    doc = pymupdf.open(stream=data, filetype="pdf")
    try:
        return [page.get_text().strip() for page in doc]
    finally:
        doc.close()


def test_whole_pdf_returns_every_page():
    manual_id = _store_manual(["one", "two", "three"])
    client = TestClient(app)

    resp = client.get(f"/manuals/{manual_id}/pdf")
    assert resp.status_code == 200
    assert resp.headers["content-type"] == "application/pdf"
    assert _pdf_pages(resp.content) == ["one", "two", "three"]


def test_whole_pdf_unknown_manual_returns_404():
    client = TestClient(app)
    resp = client.get("/manuals/does-not-exist/pdf")
    assert resp.status_code == 404


def test_whole_pdf_is_cacheable():
    manual_id = _store_manual(["one", "two"])
    client = TestClient(app)

    resp = client.get(f"/manuals/{manual_id}/pdf")
    assert resp.status_code == 200
    assert "immutable" in resp.headers["cache-control"]
    assert resp.headers["etag"]


def test_pdf_route_reads_pdf_metadata_once(monkeypatch):
    """The route stats `source.pdf` once, not once per check.

    The existence test, the ETag, and the size gate all need the same stat.
    On the GCS backend each was a separate metadata round trip; a fresh request
    must not pay for all three.
    """
    manual_id = _store_manual(["one", "two"])
    calls: list[str] = []
    real = storage.manual_file_stat

    def counting(manual_id_: str, name: str):
        calls.append(name)
        return real(manual_id_, name)

    monkeypatch.setattr(storage, "manual_file_stat", counting)
    resp = TestClient(app).get(f"/manuals/{manual_id}/pdf")

    assert resp.status_code == 200
    assert calls.count("source.pdf") == 1


def test_whole_pdf_streams_with_content_length():
    """The route streams the stored bytes and declares their size up front."""
    pages = [f"page {i}" for i in range(40)]
    manual_id = _store_manual(pages)
    expected = storage.read_manual_bytes(manual_id, "source.pdf")
    client = TestClient(app)

    resp = client.get(f"/manuals/{manual_id}/pdf")
    assert resp.status_code == 200
    assert resp.headers["content-length"] == str(len(expected))
    assert resp.content == expected


def test_iter_manual_bytes_yields_in_chunks():
    """The reader pages the file through a small buffer instead of one blob."""
    manual_id = _store_manual(["a" * 4000])
    source = storage.read_manual_bytes(manual_id, "source.pdf")

    chunks = list(storage.iter_manual_bytes(manual_id, "source.pdf", chunk_size=64))
    assert len(chunks) > 1
    assert b"".join(chunks) == source


class _FakeBlob:
    """A GCS blob whose metadata only appears after `reload()`, like the real one."""

    def __init__(self, data: bytes):
        self._data = data
        self.size = None

    def reload(self) -> None:
        self.size = len(self._data)

    def download_as_bytes(self, start: int, end: int) -> bytes:
        return self._data[start : end + 1]


def test_gcs_stream_reloads_size_before_ranging(monkeypatch):
    """`exists()` leaves size None, so the reader must reload or it streams nothing."""
    data = b"%PDF-1.4 " + b"x" * 9000
    blob = _FakeBlob(data)
    bucket = type("B", (), {"blob": lambda self, key: blob})()
    client = type("C", (), {"bucket": lambda self, name: bucket})()

    monkeypatch.setattr(storage, "_gcs_client", client)
    chunks = list(storage._gcs_stream_chunks("bucket", "key", chunk_size=1024))

    assert b"".join(chunks) == data
    assert len(chunks) > 1


def _shrink_cap(monkeypatch, cap: int) -> None:
    from backend.api import main

    monkeypatch.setattr(main, "_MAX_RESPONSE_BYTES", cap)


def test_large_manual_hands_back_a_signed_url(monkeypatch):
    """Past Cloud Run's body cap the API answers with a direct-GCS URL, not a 500."""
    manual_id = _store_manual(["one", "two"])
    monkeypatch.setattr(storage, "source_pdf_url", lambda *a, **k: "https://gcs.test/x?sig=1")
    _shrink_cap(monkeypatch, 10)

    resp = TestClient(app).get(f"/manuals/{manual_id}/pdf")

    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("application/json")
    body = resp.json()
    assert body["url"] == "https://gcs.test/x?sig=1"
    assert body["size"] > 10


def test_large_manual_without_signing_is_a_clear_413(monkeypatch):
    """With no signing key the client gets a readable error, not a blank 500."""
    manual_id = _store_manual(["one", "two"])
    monkeypatch.setattr(storage, "source_pdf_url", lambda *a, **k: None)
    _shrink_cap(monkeypatch, 10)

    resp = TestClient(app).get(f"/manuals/{manual_id}/pdf")

    assert resp.status_code == 413
    assert "page by page" in resp.json()["detail"]


def test_source_bytes_is_recorded_on_upload():
    data = _pdf_bytes(["one", "two"])
    manual = storage.store_manual(
        source_pdf=data,
        vehicle_id="demo_vehicle",
        display_name="Demo manual",
        source_filename="demo.pdf",
    )
    assert manual.source_bytes == len(data)


def test_signed_url_uses_iam_with_compute_credentials(monkeypatch):
    """Cloud Run signs through IAM rather than a nonexistent private key."""
    from google.auth import compute_engine
    from google.auth.compute_engine import _metadata as metadata
    monkeypatch.setenv("STORAGE_BACKEND", "gcs")
    monkeypatch.setenv("GCS_BUCKET", "manuals-test")
    monkeypatch.setenv("VIEWER_SIGNED_URL_SECONDS", "600")
    get_settings.cache_clear()
    credentials = compute_engine.Credentials()
    monkeypatch.setattr(
        "google.auth.default",
        lambda **kwargs: (credentials, "test-project"),
    )
    monkeypatch.setattr(
        metadata,
        "get",
        lambda request, path: "runtime@test.iam.gserviceaccount.com",
    )
    monkeypatch.setattr(
        credentials,
        "refresh",
        lambda request: setattr(credentials, "token", "test-access-token"),
    )
    blob = type(
        "Blob",
        (),
        {
            "generate_signed_url": lambda self, **kwargs: kwargs,
        },
    )()
    bucket = type("Bucket", (), {"blob": lambda self, name: blob})()
    client = type(
        "Client",
        (),
        {
            "_credentials": credentials,
            "bucket": lambda self, name: bucket,
        },
    )()
    monkeypatch.setattr(storage, "_gcs_client", client)

    url = storage.signed_read_url("manuals/test/source.pdf")

    assert url["service_account_email"] == "runtime@test.iam.gserviceaccount.com"
    assert url["access_token"] == "test-access-token"
    assert url["expiration"] == 600
