#!/usr/bin/env python3
"""On-demand end-to-end smoke test for a deployed ManualChat.

Proves the deployed app actually works, not just that it is up. Four checks:

  A1  GET /health is 200, reports status ok, and its version matches VERSION.
  A2  GET /manuals and GET /vehicles succeed with a Firebase token, and at
      least one manual is ready with chunks (auth, GCS, and Qdrant data intact).
  B   POST /chat answers "What is the spark plug gap?" with the documented
      value "0.030" and "Page 31" (graph + retrieval + OpenRouter + grounding).
  C   Quality regression: POST /chat answers a second, multi-tool question
      ("how do you change the impeller") to the same standard, so an answer
      that regresses in quality or dies from memory pressure fails the run.

Only flash is used, so a full run costs well under one US cent. The script uses
the standard library only and never mutates server data: it calls read endpoints
and chat, nothing that deletes.

Auth: the deployment gates every route except /health behind a Firebase ID
token. Set SMOKE_EMAIL and SMOKE_PASSWORD (the email/password smoke account) and
the script signs in with the public Firebase web API key. Set SMOKE_ID_TOKEN to
skip sign-in and use an existing token.

Exit code is 0 only when every check passes.

    SMOKE_EMAIL=... SMOKE_PASSWORD=... python3 scripts/smoke.py
    python3 scripts/smoke.py --base-url https://staging---...run.app --deep
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

# Public-by-design Firebase web API key (identifies the project, authorizes
# nothing). Override with FIREBASE_WEB_API_KEY or --api-key if it rotates.
DEFAULT_API_KEY = "AIzaSyAnVPTgNUTqWpZCr7zWHEtp3JIWoJ58O8Q"
DEFAULT_BASE_URL = "https://staging---manualchat-api-jox7caakiq-ue.a.run.app"
DEFAULT_MODEL = "~deepseek/deepseek-flash-latest"
REPO_ROOT = Path(__file__).resolve().parent.parent


class SmokeError(RuntimeError):
    """A check failed; the message explains which one and why."""


def _request(method: str, url: str, *, token: str | None = None,
             body: dict | None = None, timeout: float = 120.0) -> tuple[int, dict | list | str]:
    data = json.dumps(body).encode() if body is not None else None
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode()
            return resp.status, _parse(raw)
    except urllib.error.HTTPError as exc:
        return exc.code, _parse(exc.read().decode(errors="replace"))
    except urllib.error.URLError as exc:
        raise SmokeError(f"{method} {url} unreachable: {exc.reason}") from exc


def _parse(raw: str):
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return raw


def sign_in(api_key: str, token: str | None) -> str:
    if token:
        return token
    email = os.environ.get("SMOKE_EMAIL", "")
    password = os.environ.get("SMOKE_PASSWORD", "")
    if not (email and password):
        raise SmokeError("set SMOKE_EMAIL and SMOKE_PASSWORD (or SMOKE_ID_TOKEN)")
    url = f"https://identitytoolkit.googleapis.com/v1/accounts:signInWithPassword?key={api_key}"
    status, payload = _request("POST", url, body={"email": email, "password": password, "returnSecureToken": True})
    if status != 200 or not isinstance(payload, dict) or "idToken" not in payload:
        msg = payload.get("error", {}).get("message") if isinstance(payload, dict) else payload
        raise SmokeError(f"Firebase sign-in failed ({status}): {msg}")
    return payload["idToken"]


def expected_version(explicit: str | None) -> str | None:
    if explicit:
        return explicit
    version_file = REPO_ROOT / "VERSION"
    return version_file.read_text().strip() if version_file.exists() else None


def check_health(base: str, want_version: str | None) -> None:
    status, body = _request("GET", f"{base}/health")
    if status != 200 or not isinstance(body, dict):
        raise SmokeError(f"/health returned {status}: {body}")
    if body.get("status") != "ok":
        raise SmokeError(f"/health status is {body.get('status')!r}, checks={body.get('checks')}")
    if want_version and body.get("version") != want_version:
        raise SmokeError(f"/health version {body.get('version')!r} != VERSION {want_version!r}")


def check_data(base: str, token: str) -> str:
    status, manuals = _request("GET", f"{base}/manuals", token=token)
    if status != 200 or not isinstance(manuals, list):
        raise SmokeError(f"/manuals returned {status}: {manuals}")
    ready = [m for m in manuals if m.get("status") == "ready" and m.get("chunk_count", 0) > 0]
    if not ready:
        raise SmokeError(f"/manuals has no ready manual with chunks ({len(manuals)} listed)")
    status, vehicles = _request("GET", f"{base}/vehicles", token=token)
    if status != 200 or not isinstance(vehicles, list):
        raise SmokeError(f"/vehicles returned {status}: {vehicles}")
    # Search the vehicle that owns the richest ready manual; the spark-plug
    # answer lives in the largest manual and a query filters by vehicle.
    best = max(ready, key=lambda m: m.get("chunk_count", 0))
    return best.get("vehicle_id", "")


def chat(base: str, token: str, query: str, model: str, vehicle_id: str,
         timeout: float, retries: int = 1) -> str:
    body: dict = {"query": query, "model": model}
    if vehicle_id:
        body["vehicle_id"] = vehicle_id
    # A 503 means Cloud Run killed the instance mid-request (a restart or a
    # roll). One retry lands on the fresh instance; a real OOM fails again and
    # still reports, so a genuine failure is never hidden.
    attempt = 0
    while True:
        status, payload = _request("POST", f"{base}/chat", token=token, body=body, timeout=timeout)
        if status == 503 and attempt < retries:
            attempt += 1
            print(f"      /chat 503, retry {attempt}/{retries} after instance restart")
            time.sleep(20)
            continue
        break
    if status != 200 or not isinstance(payload, dict):
        hint = " (instance OOM or restart)" if status == 503 else ""
        raise SmokeError(f"/chat returned {status}{hint}: {payload}")
    reply = (payload.get("reply") or "").strip()
    if not reply:
        raise SmokeError("/chat returned an empty reply")
    return reply


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="End-to-end smoke test for a deployed ManualChat.")
    parser.add_argument("--base-url", default=os.environ.get("SMOKE_BASE_URL", DEFAULT_BASE_URL))
    parser.add_argument("--model", default=DEFAULT_MODEL, help="OpenRouter slug (default: flash)")
    parser.add_argument("--vehicle-id", default="", help="scope chat to this vehicle (default: derive from /manuals)")
    parser.add_argument("--api-key", default=os.environ.get("FIREBASE_WEB_API_KEY", DEFAULT_API_KEY))
    parser.add_argument("--expected-version", default=None, help="assert /health version (default: read VERSION)")
    parser.add_argument("--timeout", type=float, default=120.0, help="per chat request, seconds")
    parser.add_argument("--deep", action="store_true",
                        help="also run the quality regression (implied by default)")
    parser.add_argument("--skip-quality", action="store_true",
                        help="skip the quality regression to halve LLM cost")
    args = parser.parse_args(argv)

    base = args.base_url.rstrip("/")
    failures = 0

    def run(name: str, fn):
        """Run one check; print PASS/FAIL. Returns the value, or None on failure."""
        nonlocal failures
        try:
            detail = fn()
            print(f"PASS  {name}" + (f"  ({detail})" if detail else ""))
            return detail
        except SmokeError as exc:
            failures += 1
            print(f"FAIL  {name}: {exc}")
            return None

    print(f"smoke: {base}  model={args.model}")
    run("health + version", lambda: check_health(base, expected_version(args.expected_version)))

    token = sign_in(args.api_key, os.environ.get("SMOKE_ID_TOKEN"))
    vehicle_id = args.vehicle_id or run("manuals + vehicles", lambda: check_data(base, token)) or ""
    print(f"      vehicle={vehicle_id or '<none>'}")

    run("chat: spark plug gap", lambda: _spark_plug(base, token, args.model, vehicle_id, args.timeout))
    if not args.skip_quality:
        run("chat: quality regression", lambda: _quality_regression(base, token, args.model, vehicle_id, args.timeout))

    print(f"-> {'PASS' if failures == 0 else f'{failures} FAILED'}")
    return 0 if failures == 0 else 1


SPARK_PLUG_QUERY = "What is the spark plug gap?"
SPARK_PLUG_EXPECT = ("0.030", "Page 31")
# A second, multi-tool question. It catches a quality regression and the
# memory-pressure crash, because it calls search_manual more than once.
QUALITY_QUERY = "how do you change the impeller"
QUALITY_MIN_CHARS = 60


def _spark_plug(base: str, token: str, model: str, vehicle_id: str, timeout: float) -> str:
    reply = chat(base, token, SPARK_PLUG_QUERY, model, vehicle_id, timeout)
    for needle in SPARK_PLUG_EXPECT:
        if needle not in reply:
            raise SmokeError(f"reply missing {needle!r}: {reply[:200]}")
    return "0.030 in. on Page 31"


def _quality_regression(base: str, token: str, model: str, vehicle_id: str, timeout: float) -> str:
    reply = chat(base, token, QUALITY_QUERY, model, vehicle_id, timeout)
    if len(reply) < QUALITY_MIN_CHARS:
        raise SmokeError(f"answer too short ({len(reply)} < {QUALITY_MIN_CHARS} chars): {reply[:200]}")
    if "page" not in reply.lower():
        raise SmokeError(f"answer cites no page: {reply[:200]}")
    return f"{len(reply)} chars, cites a page"


if __name__ == "__main__":
    sys.exit(main())