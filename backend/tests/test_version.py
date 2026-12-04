"""The version appears in several files; they must agree.

`VERSION` is the source of truth. The other copies exist because each build
context needs its own: the image copies only `backend/`, the bundler reads
`package.json`. A silent drift would ship a build whose version field lies, so
this compares the real files.
"""

import json
import re
from pathlib import Path

from fastapi.testclient import TestClient

from backend.api.main import app
from backend.version import APP_VERSION

# tests/ -> backend/ -> repo root (pytest runs with cwd=backend in CI).
ROOT = Path(__file__).resolve().parents[2]
PATTERN = re.compile(r"^\d+\.\d+\.\d+$")


def _root_version() -> str:
    return (ROOT / "VERSION").read_text().strip()


def test_version_is_semver() -> None:
    assert PATTERN.match(_root_version()), _root_version()


def test_backend_module_matches() -> None:
    assert APP_VERSION == _root_version()


def test_pyproject_matches() -> None:
    text = (ROOT / "backend" / "pyproject.toml").read_text()
    found = re.search(r'(?m)^version = "([^"]*)"', text)
    assert found, "no [project] version in pyproject.toml"
    assert found.group(1) == _root_version()


def test_package_json_matches() -> None:
    data = json.loads((ROOT / "frontend" / "package.json").read_text())
    assert data["version"] == _root_version()


def test_health_reports_version() -> None:
    body = TestClient(app).get("/health").json()
    # The gate and its smoke test key on `status`; version is additive.
    assert body["version"] == APP_VERSION
