"""The app version, as shipped inside the backend image.

The root `VERSION` file is the repo-wide source of truth and is what the deploy
workflow tags releases from; this literal is the copy that survives into the
container, because only `backend/` is copied into the image. `scripts/version.py`
updates both, and `tests/test_version.py` fails if they drift apart.
"""

APP_VERSION = "0.2.0"
