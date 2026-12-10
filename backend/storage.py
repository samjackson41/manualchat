"""Manual and vehicle storage over a local disk or a GCS bucket (DEPLOYMENT M1).

Implements DECISIONS U1: each manual is uploaded once and its processed result
stays under ``manuals/{manual_id}/`` so it is never re-derived. A
``StorageBackend`` maps object keys (``manuals/{id}/source.pdf``) to local files
or GCS blobs, so the serving image can read and write the same layout without
local disk.

Ingest and indexing are local-only by design (DEPLOYMENT M1): they need a real
file path for Docling and PyMuPDF. ``manual_dir`` returns that path and raises
on the ``gcs`` backend, which never runs ingest.
"""

import hashlib
import json
import logging
import os
import shutil
import uuid
from pathlib import Path
from typing import Iterator, Protocol

from pydantic import ValidationError

from backend.config import get_settings
from backend.schemas import Manual, Vehicle

logger = logging.getLogger(__name__)


class StorageBackend(Protocol):
    """Byte and text access to one storage backend, keyed by object keys."""

    def read_bytes(self, key: str) -> bytes: ...
    def write_bytes(self, key: str, data: bytes) -> None: ...
    def read_text(self, key: str) -> str: ...
    def write_text(self, key: str, text: str) -> None: ...
    def exists(self, key: str) -> bool: ...
    def delete(self, key: str) -> None: ...
    def delete_prefix(self, prefix: str) -> None: ...
    def stat(self, key: str) -> tuple[int, int]: ...
    def list_keys(self, prefix: str) -> list[str]: ...


def _manual_key(manual_id: str, name: str) -> str:
    return f"manuals/{manual_id}/{name}"


def _vehicle_key(vehicle_id: str) -> str:
    return f"vehicles/{vehicle_id}/vehicle.json"


def manuals_root() -> Path:
    """Absolute path to the manuals directory (DECISIONS U1 / `manuals_dir`)."""
    configured = Path(get_settings().manuals_dir)
    if configured.is_absolute():
        return configured
    return Path(__file__).resolve().parent.parent / configured


def vehicles_root() -> Path:
    """Absolute path to the vehicles directory (`vehicles_dir`)."""
    configured = Path(get_settings().vehicles_dir)
    if configured.is_absolute():
        return configured
    return Path(__file__).resolve().parent.parent / configured


class LocalStorage:
    """Local disk backend: ``manuals/…`` and ``vehicles/…`` keys map to files."""

    def __init__(self, manuals: Path, vehicles: Path):
        self._manuals = manuals
        self._vehicles = vehicles

    def _path(self, key: str) -> Path:
        if key.startswith("manuals/"):
            return self._manuals / key[len("manuals/"):]
        if key.startswith("vehicles/"):
            return self._vehicles / key[len("vehicles/"):]
        raise ValueError(f"unknown key prefix: {key}")

    def _atomic_write(self, path: Path, data: bytes) -> None:
        # Ingest rewrites records while a reader polls them; the tmp+replace
        # keeps a reader from ever catching a half-written file.
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.name + ".tmp")
        tmp.write_bytes(data)
        os.replace(tmp, path)

    def read_bytes(self, key: str) -> bytes:
        return self._path(key).read_bytes()

    def write_bytes(self, key: str, data: bytes) -> None:
        self._atomic_write(self._path(key), data)

    def read_text(self, key: str) -> str:
        return self._path(key).read_text()

    def write_text(self, key: str, text: str) -> None:
        self._atomic_write(self._path(key), text.encode())

    def exists(self, key: str) -> bool:
        return self._path(key).is_file()

    def delete(self, key: str) -> None:
        self._path(key).unlink(missing_ok=True)

    def delete_prefix(self, prefix: str) -> None:
        root, rel = self._split_prefix(prefix)
        base = root / rel
        if base.is_dir():
            shutil.rmtree(base)

    def stat(self, key: str) -> tuple[int, int]:
        st = self._path(key).stat()
        return (st.st_size, st.st_mtime_ns)

    def list_keys(self, prefix: str) -> list[str]:
        root, rel = self._split_prefix(prefix)
        base = root / rel
        if not base.is_dir():
            return []
        namespace = "manuals" if root == self._manuals else "vehicles"
        return [
            f"{namespace}/" + str(p.relative_to(root))
            for p in base.rglob("*")
            if p.is_file()
        ]

    def _split_prefix(self, prefix: str) -> tuple[Path, str]:
        for namespace, root in (("manuals", self._manuals), ("vehicles", self._vehicles)):
            if prefix.startswith(namespace):
                return root, prefix[len(namespace):].lstrip("/")
        raise ValueError(f"unknown key prefix: {prefix}")


class GCSStorage:
    """Google Cloud Storage backend: object keys map to blob names."""

    def __init__(self, bucket_name: str, client):
        self._bucket = client.bucket(bucket_name)

    def read_bytes(self, key: str) -> bytes:
        # A download of a missing object already answers NotFound, the same
        # round trip an exists() check would spend first.
        from google.api_core.exceptions import NotFound

        blob = self._bucket.blob(key)
        try:
            return blob.download_as_bytes()
        except NotFound:
            raise FileNotFoundError(key) from None

    def write_bytes(self, key: str, data: bytes) -> None:
        self._bucket.blob(key).upload_from_string(data)

    def read_text(self, key: str) -> str:
        return self.read_bytes(key).decode()

    def write_text(self, key: str, text: str) -> None:
        self.write_bytes(key, text.encode())

    def exists(self, key: str) -> bool:
        return self._bucket.blob(key).exists()

    def delete(self, key: str) -> None:
        self._bucket.blob(key).delete()

    def delete_prefix(self, prefix: str) -> None:
        blobs = list(self._bucket.list_blobs(prefix=prefix))
        if blobs:
            self._bucket.delete_blobs(blobs)

    def stat(self, key: str) -> tuple[int, int]:
        blob = self._bucket.get_blob(key)
        if blob is None:
            raise FileNotFoundError(key)
        return (blob.size or 0, int(blob.updated.timestamp() * 1e9))

    def list_keys(self, prefix: str) -> list[str]:
        return [blob.name for blob in self._bucket.list_blobs(prefix=prefix)]


_gcs_client = None


def _gcs():
    global _gcs_client
    if _gcs_client is None:
        from google.cloud import storage as gcs

        _gcs_client = gcs.Client()
    return _gcs_client


def _backend() -> StorageBackend:
    settings = get_settings()
    if settings.storage_backend == "gcs":
        if not settings.gcs_bucket:
            raise RuntimeError("GCS_BUCKET must be set when STORAGE_BACKEND=gcs")
        return GCSStorage(settings.gcs_bucket, _gcs())
    return LocalStorage(manuals_root(), vehicles_root())


def storage_health() -> bool:
    """True when the configured storage backend is reachable."""
    settings = get_settings()
    if settings.storage_backend == "gcs":
        try:
            return _gcs().bucket(settings.gcs_bucket).exists()
        except Exception:
            return False
    return True


# --- Staged zip uploads (large imports bypass Cloud Run's 32 MiB limit) ----


def staged_url(object_name: str, size: int | None = None) -> str:
    """A resumable-upload session URL for a zip the client will then import.

    Only the GCS backend supports this; a local deployment has no size limit.
    ``size`` is the declared upper bound on the upload, enforced by GCS itself
    (DEPLOYMENT M2: an unsigned write URL must carry a cap).
    """
    settings = get_settings()
    if settings.storage_backend != "gcs":
        raise RuntimeError("staged uploads need STORAGE_BACKEND=gcs")
    blob = _gcs().bucket(settings.gcs_bucket).blob(object_name)
    return blob.create_resumable_upload_session(size=size)


def read_staged_bytes(object_name: str) -> bytes:
    return _gcs().bucket(get_settings().gcs_bucket).blob(object_name).download_as_bytes()


def source_pdf_url(manual_id: str) -> str | None:
    """A short-lived direct-GCS URL for a manual's `source.pdf`, or None."""
    return signed_read_url(_manual_key(manual_id, "source.pdf"))


def signed_read_url(object_name: str) -> str | None:
    """Sign through IAM so Cloud Run needs no service-account private key."""
    settings = get_settings()
    if settings.storage_backend != "gcs" or not settings.gcs_bucket:
        return None
    try:
        from google.auth import default
        from google.auth.compute_engine import _metadata as metadata
        from google.auth.transport.requests import Request

        client = _gcs()
        request = Request()
        # Use the metadata server for the attached identity. The storage
        # client's internal credentials are not a stable public interface.
        credentials, _ = default(
            scopes=["https://www.googleapis.com/auth/cloud-platform"],
            request=request,
        )
        credentials.refresh(request)
        # google-auth's metadata credentials use the placeholder "default" even
        # when Cloud Run has a custom identity. IAM needs the actual email.
        email = metadata.get(request, "instance/service-accounts/default/email")
        return client.bucket(settings.gcs_bucket).blob(object_name).generate_signed_url(
            version="v4",
            expiration=settings.viewer_signed_url_seconds,
            method="GET",
            service_account_email=email,
            access_token=credentials.token,
        )
    except Exception as exc:  # The API turns an unavailable signer into a readable 413.
        logger.warning("Could not sign manual download URL: %s", exc)
        return None


def delete_staged(object_name: str) -> None:
    _gcs().bucket(get_settings().gcs_bucket).blob(object_name).delete()


# --- Byte-level manual accessors (the serving read/write surface) ----------


def read_manual_bytes(manual_id: str, name: str) -> bytes:
    return _backend().read_bytes(_manual_key(manual_id, name))


def write_manual_bytes(manual_id: str, name: str, data: bytes) -> None:
    _backend().write_bytes(_manual_key(manual_id, name), data)


def read_manual_text(manual_id: str, name: str) -> str:
    return _backend().read_text(_manual_key(manual_id, name))


def write_manual_text(manual_id: str, name: str, text: str) -> None:
    _backend().write_text(_manual_key(manual_id, name), text)


def manual_file_exists(manual_id: str, name: str) -> bool:
    return _backend().exists(_manual_key(manual_id, name))


def manual_file_stat(manual_id: str, name: str) -> tuple[int, int]:
    return _backend().stat(_manual_key(manual_id, name))


def iter_manual_bytes(
    manual_id: str, name: str, chunk_size: int = 4 * 1024 * 1024
) -> Iterator[bytes]:
    """Yield a stored manual file in chunks so a large PDF never sits whole in memory.

    A 63 MiB ``source.pdf`` read with ``read_bytes`` lands on the heap beside the
    warm models and can exhaust a small instance. These readers pull one chunk
    at a time instead; the GCS reader range-fetches with its own retrying client.
    """
    settings = get_settings()
    if settings.storage_backend == "gcs":
        if not settings.gcs_bucket:
            raise RuntimeError("GCS_BUCKET must be set when STORAGE_BACKEND=gcs")
        yield from _gcs_stream_chunks(
            settings.gcs_bucket, _manual_key(manual_id, name), chunk_size
        )
    else:
        path = manuals_root() / manual_id / name
        with path.open("rb") as fh:
            while True:
                chunk = fh.read(chunk_size)
                if not chunk:
                    break
                yield chunk


def _gcs_stream_chunks(bucket: str, key: str, chunk_size: int) -> Iterator[bytes]:
    from google.api_core.exceptions import NotFound

    blob = _gcs().bucket(bucket).blob(key)
    # `exists()` leaves `blob.size` as None, which would make the range loop
    # below yield nothing while the response still promised a Content-Length.
    try:
        blob.reload()
    except NotFound:
        raise FileNotFoundError(key) from None
    total = blob.size or 0
    offset = 0
    while offset < total:
        end = min(offset + chunk_size, total) - 1
        yield blob.download_as_bytes(start=offset, end=end)
        offset = end + 1


def page_text_name(page_number: int) -> str:
    return f"page_text/page_{page_number:04d}.txt"


# --- Manual records ---------------------------------------------------------


def store_manual(
    source_pdf: bytes,
    vehicle_id: str,
    display_name: str,
    source_filename: str,
    content_hash: str | None = None,
) -> Manual:
    """Write an uploaded manual and return its record."""
    manual_id = str(uuid.uuid4())
    write_manual_bytes(manual_id, "source.pdf", source_pdf)

    manual = Manual(
        manual_id=manual_id,
        vehicle_id=vehicle_id,
        display_name=display_name,
        source_filename=source_filename,
        content_hash=content_hash,
        status="processing",
        source_bytes=len(source_pdf),
    )
    _write_manual(manual)
    return manual


def manual_dir(manual_id: str) -> Path:
    """Local-only path to one manual's directory (ingest and indexing)."""
    if get_settings().storage_backend == "gcs":
        raise RuntimeError("manual_dir is local-only; the gcs backend has no paths")
    return manuals_root() / manual_id


def _write_manual(manual: Manual) -> None:
    write_manual_text(
        manual.manual_id, "manual.json", json.dumps(manual.model_dump(mode="json"), indent=2)
    )


def content_hash_of(manual: Manual) -> str | None:
    """Return a manual's content hash, computing it from `source.pdf` if absent."""
    if manual.content_hash:
        return manual.content_hash
    if not manual_file_exists(manual.manual_id, "source.pdf"):
        return None
    digest = hashlib.sha256(read_manual_bytes(manual.manual_id, "source.pdf")).hexdigest()
    update_manual(manual.manual_id, content_hash=digest)
    return digest


def find_duplicate(vehicle_id: str, content_hash: str) -> Manual | None:
    """Return the manual of `vehicle_id` whose bytes hash to `content_hash`."""
    for manual in list_manuals():
        if manual.vehicle_id != vehicle_id:
            continue
        if content_hash_of(manual) == content_hash:
            return manual
    return None


def update_manual(manual_id: str, **updates) -> Manual | None:
    """Patch a manual's record fields and persist it, or return None when unknown."""
    manual = get_manual(manual_id)
    if manual is None:
        return None
    updated = manual.model_copy(update=updates)
    _write_manual(updated)
    return updated


def list_manuals() -> list[Manual]:
    """Return every stored manual, newest first.

    Reads the ``manual.json`` keys directly instead of walking every object
    under ``manuals/``, which is mostly page text. ``get_manual`` then costs
    one fetch per manual rather than a second listing first.
    """
    backend = _backend()
    records: list[Manual] = []
    for key in backend.list_keys("manuals/"):
        if not key.endswith("/manual.json"):
            continue
        try:
            record = Manual.model_validate_json(backend.read_text(key))
        except (ValidationError, json.JSONDecodeError, FileNotFoundError):
            continue
        records.append(record)
    records.sort(key=lambda m: m.created_at, reverse=True)
    return records


def get_manual(manual_id: str) -> Manual | None:
    """Return one manual by id, or None when unknown."""
    try:
        return Manual.model_validate_json(read_manual_text(manual_id, "manual.json"))
    except (ValidationError, json.JSONDecodeError, FileNotFoundError):
        return None


def delete_manual(manual_id: str) -> bool:
    """Remove a manual and its files, or return False when unknown.

    This is permanent. Indexed chunks are purged by the API layer before this
    runs (retrieval imports storage, so storage cannot import retrieval).
    """
    if get_manual(manual_id) is None:
        return False
    _backend().delete_prefix(f"manuals/{manual_id}/")
    return True


# --- Vehicle profiles (SPECIFICATION §5) ------------------------------------


def _write_vehicle(vehicle: Vehicle) -> None:
    _backend().write_text(
        _vehicle_key(vehicle.vehicle_id),
        json.dumps(vehicle.model_dump(mode="json"), indent=2),
    )


def store_vehicle(display_name: str) -> Vehicle:
    """Create a new vehicle profile and return its record."""
    vehicle_id = str(uuid.uuid4())
    vehicle = Vehicle(vehicle_id=vehicle_id, display_name=display_name)
    _write_vehicle(vehicle)
    return vehicle


def list_vehicles() -> list[Vehicle]:
    """Return every vehicle profile, newest first."""
    records: list[Vehicle] = []
    for key in _backend().list_keys("vehicles/"):
        if not key.endswith("/vehicle.json"):
            continue
        vehicle = get_vehicle(key.split("/")[1])
        if vehicle is not None:
            records.append(vehicle)
    records.sort(key=lambda v: v.created_at, reverse=True)
    return records


def get_vehicle(vehicle_id: str) -> Vehicle | None:
    """Return one vehicle by id, or None when unknown."""
    key = _vehicle_key(vehicle_id)
    if not _backend().exists(key):
        return None
    try:
        return Vehicle.model_validate_json(_backend().read_text(key))
    except (ValidationError, json.JSONDecodeError):
        return None


def rename_vehicle(vehicle_id: str, display_name: str) -> Vehicle | None:
    """Change a vehicle's display name, or return None when unknown."""
    vehicle = get_vehicle(vehicle_id)
    if vehicle is None:
        return None
    updated = vehicle.model_copy(update={"display_name": display_name})
    _write_vehicle(updated)
    return updated


def delete_vehicle(vehicle_id: str) -> bool:
    """Remove a vehicle and its files, or return False when unknown."""
    if get_vehicle(vehicle_id) is None:
        return False
    _backend().delete_prefix(f"vehicles/{vehicle_id}/")
    return True
