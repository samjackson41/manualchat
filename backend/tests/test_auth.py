"""Tests for the Firebase Auth gate (auth.authorize + the HTTP middleware)."""

import pytest
from fastapi.testclient import TestClient

from backend import auth
from backend.api.main import app
from backend.config import get_settings


@pytest.fixture(autouse=True)
def _fresh_settings(monkeypatch):
    get_settings.cache_clear()
    monkeypatch.setenv("AUTH_ENABLED", "false")
    monkeypatch.delenv("FIREBASE_PROJECT_ID", raising=False)
    # Unset (not empty-string) so the list field falls back to its default;
    # an empty string would be JSON-decoded before the comma-split validator.
    monkeypatch.delenv("AUTH_ALLOWED_EMAILS", raising=False)
    yield
    get_settings.cache_clear()


def _client():
    # A fresh settings snapshot; get_settings is cleared per-test above.
    return TestClient(app)


def test_health_open_without_token_when_enabled(monkeypatch):
    monkeypatch.setenv("AUTH_ENABLED", "true")
    monkeypatch.setenv("FIREBASE_PROJECT_ID", "manualchat-516620")
    monkeypatch.setenv("AUTH_ALLOWED_EMAILS", "owner@example.com")
    resp = _client().get("/health")
    assert resp.status_code == 200


def test_models_401_when_enabled_and_no_token(monkeypatch):
    monkeypatch.setenv("AUTH_ENABLED", "true")
    monkeypatch.setenv("FIREBASE_PROJECT_ID", "manualchat-516620")
    monkeypatch.setenv("AUTH_ALLOWED_EMAILS", "owner@example.com")
    resp = _client().get("/models")
    assert resp.status_code == 401
    assert resp.headers.get("www-authenticate") == "Bearer"


def test_models_open_when_disabled():
    resp = _client().get("/models")
    assert resp.status_code == 200


def test_options_preflight_skips_gate(monkeypatch):
    monkeypatch.setenv("AUTH_ENABLED", "true")
    monkeypatch.setenv("FIREBASE_PROJECT_ID", "manualchat-516620")
    resp = _client().options(
        "/models",
        headers={
            "Origin": "http://localhost:3000",
            "Access-Control-Request-Method": "GET",
        },
    )
    # Starlette's CORS middleware answers the preflight itself; the gate must not 401.
    assert resp.status_code == 200


def test_allowed_email_passes(monkeypatch):
    monkeypatch.setenv("AUTH_ENABLED", "true")
    monkeypatch.setenv("FIREBASE_PROJECT_ID", "manualchat-516620")
    monkeypatch.setenv("AUTH_ALLOWED_EMAILS", "Owner@Example.com")

    calls = {}

    def fake_verify(token, request, audience=None, clock_skew_in_seconds=0):
        calls["audience"] = audience
        return {"aud": "manualchat-516620", "email": "owner@example.com", "sub": "u1"}

    monkeypatch.setattr(auth.id_token, "verify_firebase_token", fake_verify)
    resp = _client().get("/models", headers={"Authorization": "Bearer tok"})
    assert resp.status_code == 200
    assert calls["audience"] == "manualchat-516620"


def test_disallowed_email_401(monkeypatch):
    monkeypatch.setenv("AUTH_ENABLED", "true")
    monkeypatch.setenv("FIREBASE_PROJECT_ID", "manualchat-516620")
    monkeypatch.setenv("AUTH_ALLOWED_EMAILS", "owner@example.com")

    def fake_verify(token, request, audience=None, clock_skew_in_seconds=0):
        # "aud" is checked against firebase_project_id, email against the list.
        return {"aud": "manualchat-516620", "email": "intruder@example.com", "sub": "u2"}

    monkeypatch.setattr(auth.id_token, "verify_firebase_token", fake_verify)
    resp = _client().get("/models", headers={"Authorization": "Bearer tok"})
    assert resp.status_code == 401


def test_invalid_token_401(monkeypatch):
    monkeypatch.setenv("AUTH_ENABLED", "true")
    monkeypatch.setenv("FIREBASE_PROJECT_ID", "manualchat-516620")

    def fake_verify(token, request, audience=None, clock_skew_in_seconds=0):
        raise ValueError("bad signature")

    monkeypatch.setattr(auth.id_token, "verify_firebase_token", fake_verify)
    resp = _client().get("/models", headers={"Authorization": "Bearer tok"})
    assert resp.status_code == 401
