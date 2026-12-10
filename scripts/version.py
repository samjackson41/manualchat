#!/usr/bin/env python3
"""Read or bump the app version, keeping the copies in sync.

`VERSION` at the repo root is the source of truth. This script also writes the
version into `backend/pyproject.toml` and `frontend/package.json`, so a bump
never leaves three files disagreeing. Deployment tags (vX.Y.Z) are cut from the
same value by the deploy workflow.

    python3 scripts/version.py              # print the current version
    python3 scripts/version.py bump patch   # 0.1.0 -> 0.1.1
    python3 scripts/version.py bump minor   # 0.1.1 -> 0.2.0
    python3 scripts/version.py bump major   # 0.2.0 -> 1.0.0
"""

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
VERSION_FILE = ROOT / "VERSION"
PYPROJECT = ROOT / "backend" / "pyproject.toml"
BACKEND_VERSION = ROOT / "backend" / "version.py"
PACKAGE_JSON = ROOT / "frontend" / "package.json"
PACKAGE_LOCK = ROOT / "frontend" / "package-lock.json"
UV_LOCK = ROOT / "backend" / "uv.lock"

PATTERN = re.compile(r"^(\d+)\.(\d+)\.(\d+)$")


def read() -> str:
    version = VERSION_FILE.read_text().strip()
    if not PATTERN.match(version):
        raise SystemExit(f"VERSION is not MAJOR.MINOR.PATCH: {version!r}")
    return version


def bump(version: str, part: str) -> str:
    major, minor, patch = (int(n) for n in PATTERN.match(version).groups())
    if part == "major":
        major, minor, patch = major + 1, 0, 0
    elif part == "minor":
        minor, patch = minor + 1, 0
    elif part == "patch":
        patch += 1
    else:
        raise SystemExit(f"unknown part {part!r}; use major, minor, or patch")
    return f"{major}.{minor}.{patch}"


def write(version: str) -> None:
    VERSION_FILE.write_text(version + "\n")
    # Only the first match is rewritten: it is the [project] table version.
    text = PYPROJECT.read_text()
    PYPROJECT.write_text(
        re.sub(r'(?m)^version = "[^"]*"', f'version = "{version}"', text, count=1)
    )
    text = BACKEND_VERSION.read_text()
    BACKEND_VERSION.write_text(
        re.sub(r'(?m)^APP_VERSION = "[^"]*"', f'APP_VERSION = "{version}"', text, count=1)
    )
    text = PACKAGE_JSON.read_text()
    PACKAGE_JSON.write_text(
        re.sub(
            r'(?m)^(\s*)"version": "[^"]*"',
            rf'\1"version": "{version}"',
            text,
            count=1,
        )
    )
    # The lockfile records the package's own version twice: at the root and in
    # the "" entry of `packages`. Both are rewritten, or `npm ci` would see a
    # lock that disagrees with package.json.
    text = PACKAGE_LOCK.read_text()
    PACKAGE_LOCK.write_text(
        re.sub(
            r'(?m)^(\s*)"version": "[^"]*"',
            rf'\1"version": "{version}"',
            text,
            count=2,
        )
    )
    # uv records this project's version in its lock as well.
    text = UV_LOCK.read_text()
    UV_LOCK.write_text(
        re.sub(
            r'(?ms)(name = "manualchat-backend"\n)version = "[^"]*"',
            rf'\1version = "{version}"',
            text,
            count=1,
        )
    )


def main(argv: list[str]) -> int:
    if len(argv) == 1:
        print(read())
        return 0
    if len(argv) == 3 and argv[1] == "bump":
        version = bump(read(), argv[2])
        write(version)
        print(version)
        return 0
    print(__doc__.strip(), file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
