"""Storage read-path tests: one round trip per record, not two.

On GCS every ``exists()`` is a separate network call, so an ``exists()`` check
before a read doubles the cost of loading a manual. These tests count backend
calls to keep that pattern out (see ``GCSStorage.read_bytes``).
"""

import uuid

import pytest

from backend import storage
from backend.config import get_settings


class _CountingBackend:
    """Delegates to the real local backend and records the calls it receives."""

    def __init__(self, inner):
        self._inner = inner
        self.calls: list[str] = []

    def __getattr__(self, name):
        attr = getattr(self._inner, name)

        def record(*args, **kwargs):
            self.calls.append(name)
            return attr(*args, **kwargs)

        return record

    def count(self, name: str) -> int:
        return self.calls.count(name)


@pytest.fixture(autouse=True)
def _fresh_settings(tmp_path, monkeypatch):
    get_settings.cache_clear()
    monkeypatch.setenv("MANUALS_DIR", str(tmp_path / "manuals"))
    monkeypatch.setenv("VEHICLES_DIR", str(tmp_path / "vehicles"))
    monkeypatch.setenv("STORAGE_BACKEND", "local")
    yield
    get_settings.cache_clear()


@pytest.fixture
def backend(monkeypatch):
    counting = _CountingBackend(storage._backend())
    monkeypatch.setattr(storage, "_backend", lambda: counting)
    return counting


def _store(vehicle_id: str) -> str:
    manual = storage.store_manual(
        source_pdf=b"%PDF-1.4 fake",
        vehicle_id=vehicle_id,
        display_name="m",
        source_filename="m.pdf",
    )
    return manual.manual_id


def test_get_manual_reads_once_without_an_exists_check(backend):
    manual_id = _store("v1")
    backend.calls.clear()

    assert storage.get_manual(manual_id) is not None

    assert backend.count("exists") == 0
    assert backend.count("read_text") == 1


def test_get_manual_unknown_returns_none_from_the_read(backend):
    backend.calls.clear()

    assert storage.get_manual("missing") is None

    assert backend.count("exists") == 0
    assert backend.count("read_text") == 1


def test_list_manuals_reads_only_the_record_not_page_text(backend):
    _store("v1")
    _store("v2")
    storage.write_manual_text(_store("v3"), "page_text/page_0001.txt", "text")
    backend.calls.clear()

    manuals = storage.list_manuals()

    assert len(manuals) == 3
    assert backend.count("read_text") == 3