#!/usr/bin/env python3
"""On-demand end-to-end smoke test for a deployed ManualChat.

Proves the deployed app actually works, not just that it is up. Five checks:

  A1  GET /health is 200, reports status ok, and its version matches VERSION.
  A2  GET /manuals and GET /vehicles succeed with a Firebase token, and at
      least one manual is ready with chunks (auth, GCS, and Qdrant data intact).
  A3  GET /manuals/{id}/pdf answers the way the viewer needs: a small manual
      streams PDF bytes, and one past Cloud Run's 32 MiB body cap returns a
      JSON signed URL (the large-PDF path). Free; no LLM.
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
import re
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
    status, _, raw = _request_raw(method, url, token=token, body=body, timeout=timeout)
    return status, _parse(raw)


def _request_raw(method: str, url: str, *, token: str | None = None,
                 body: dict | None = None, timeout: float = 120.0
                 ) -> tuple[int, dict[str, str], bytes]:
    """Like ``_request`` but returns ``(status, headers, body)`` untouched.

    The viewer check needs the response Content-Type and a byte count, which a
    parsed body would hide.
    """
    data = json.dumps(body).encode() if body is not None else None
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, dict(resp.headers), resp.read()
    except urllib.error.HTTPError as exc:
        return exc.code, dict(exc.headers), exc.read()
    except urllib.error.URLError as exc:
        raise SmokeError(f"{method} {url} unreachable: {exc.reason}") from exc


def _parse(raw: str | bytes):
    try:
        return json.loads(raw)
    except (json.JSONDecodeError, UnicodeDecodeError):
        return raw.decode(errors="replace") if isinstance(raw, bytes) else raw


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


def check_data(base: str, token: str) -> tuple[str, list[dict]]:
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
    return best.get("vehicle_id", ""), ready


# Cloud Run drops a response body over 32 MiB; the API hands one back as a
# signed URL at 30 MiB. A manual over the cap must answer with JSON, and one
# under it must stream the bytes, or the viewer breaks either way.
_MAX_RESPONSE_BYTES = 30 * 1024 * 1024


def check_viewer(base: str, token: str, ready: list[dict]) -> str:
    """Prove the viewer's PDF path: signed URL above the cap, bytes below it."""
    if not any(m.get("source_bytes") for m in ready):
        raise SmokeError(
            "/manuals carries no source_bytes, so the viewer size gate cannot be "
            "checked; the deployment predates the large-PDF change"
        )
    small = [m for m in ready if 0 < m.get("source_bytes", 0) <= _MAX_RESPONSE_BYTES]
    large = [m for m in ready if m.get("source_bytes", 0) > _MAX_RESPONSE_BYTES]
    if not small:
        raise SmokeError("no manual under the 30 MiB cap to test the streamed PDF path")

    manual_id = small[0]["manual_id"]
    status, headers, body = _request_raw("GET", f"{base}/manuals/{manual_id}/pdf", token=token)
    ctype = headers.get("Content-Type") or headers.get("content-type") or ""
    if status != 200 or "application/pdf" not in ctype:
        raise SmokeError(f"/manuals/{manual_id}/pdf returned {status} {ctype!r}: {body[:200]!r}")
    if not body.startswith(b"%PDF"):
        raise SmokeError(f"/manuals/{manual_id}/pdf is not a PDF: {body[:8]!r}")
    if len(body) != small[0].get("source_bytes"):
        raise SmokeError(
            f"/manuals/{manual_id}/pdf is {len(body)} bytes, "
            f"source_bytes says {small[0].get('source_bytes')}"
        )
    streamed = len(body)

    if not large:
        return f"{small[0]['display_name']} streams {streamed} bytes; no manual over the cap here"

    big = large[0]
    status, headers, body = _request_raw("GET", f"{base}/manuals/{big['manual_id']}/pdf", token=token)
    ctype = headers.get("Content-Type") or headers.get("content-type") or ""
    if status != 200 or "application/json" not in ctype:
        raise SmokeError(
            f"large manual /pdf returned {status} {ctype!r}, expected a signed URL: {body[:200]!r}"
        )
    payload = _parse(body)
    if not isinstance(payload, dict) or not payload.get("url"):
        raise SmokeError(f"large manual /pdf JSON has no url: {payload!r}")
    if payload.get("size") != big["source_bytes"]:
        raise SmokeError(f"large manual /pdf size {payload.get('size')} != source_bytes {big['source_bytes']}")
    return (
        f"{small[0]['display_name']} streams {streamed} bytes; "
        f"{big['display_name']} → signed URL ({payload.get('size')} bytes)"
    )


def chat(base: str, token: str, query: str, model: str, vehicle_id: str,
         timeout: float, retries: int = 1) -> str:
    body: dict = {"query": query, "model": model}
    if vehicle_id:
        body["vehicle_id"] = vehicle_id
    # A 503 means Cloud Run killed the instance mid-request (a restart or a
    # roll). One retry lands on a fresh instance, so a transient restart does
    # not fail the run; a real out-of-memory fails again and still reports.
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
            note = f"  ({detail})" if isinstance(detail, str) and detail else ""
            print(f"PASS  {name}{note}")
            return detail
        except SmokeError as exc:
            failures += 1
            print(f"FAIL  {name}: {exc}")
            return None

    print(f"smoke: {base}  model={args.model}")
    run("health + version", lambda: check_health(base, expected_version(args.expected_version)))

    token = sign_in(args.api_key, os.environ.get("SMOKE_ID_TOKEN"))
    data = run("manuals + vehicles", lambda: check_data(base, token))
    if data is None:
        print("-> FAILED (the viewer and chat checks need /manuals)")
        return 1
    vehicle_id = args.vehicle_id or data[0]
    ready = data[1]
    print(f"      vehicle={vehicle_id or '<none>'}  ready manuals={len(ready)}")

    run("viewer: pdf path", lambda: check_viewer(base, token, ready))

    run("chat: spark plug gap", lambda: _spark_plug(base, token, args.model, vehicle_id, args.timeout))
    if not args.skip_quality:
        run("chat: quality regression", lambda: _quality_regression(base, token, args.model, vehicle_id, args.timeout))

    print(f"-> {'PASS' if failures == 0 else f'{failures} FAILED'}")
    return 0 if failures == 0 else 1


SPARK_PLUG_QUERY = "What is the spark plug gap?"
SPARK_PLUG_VALUE = "0.030"
# The service manual repeats the same plug table on pages 31, 49, and 101, and
# the model cites any of them run to run. Grounding means a page from that set,
# not one exact page, or the check fails on a correct answer.
SPARK_PLUG_PAGES = {"31", "49", "101"}
# A second, multi-tool question. It catches a quality regression and the
# memory-pressure crash, because it calls search_manual more than once.
QUALITY_QUERY = "how do you change the impeller"
QUALITY_MIN_CHARS = 60


def _spark_plug(base: str, token: str, model: str, vehicle_id: str, timeout: float) -> str:
    reply = chat(base, token, SPARK_PLUG_QUERY, model, vehicle_id, timeout)
    if SPARK_PLUG_VALUE not in reply:
        raise SmokeError(f"reply missing {SPARK_PLUG_VALUE!r}: {reply[:200]}")
    cited = re.findall(r"page\s+(\d+)", reply, re.IGNORECASE)
    if not SPARK_PLUG_PAGES.intersection(cited):
        raise SmokeError(
            f"reply cites no grounding page {sorted(SPARK_PLUG_PAGES)}: {reply[:200]}"
        )
    return f"{SPARK_PLUG_VALUE} in., cited page {sorted(SPARK_PLUG_PAGES.intersection(cited))[0]}"


def _quality_regression(base: str, token: str, model: str, vehicle_id: str, timeout: float) -> str:
    reply = chat(base, token, QUALITY_QUERY, model, vehicle_id, timeout)
    if len(reply) < QUALITY_MIN_CHARS:
        raise SmokeError(f"answer too short ({len(reply)} < {QUALITY_MIN_CHARS} chars): {reply[:200]}")
    if not re.search(r"page\s+\d+", reply, re.IGNORECASE):
        raise SmokeError(f"answer cites no page: {reply[:200]}")
    return f"{len(reply)} chars, cites a page"


if __name__ == "__main__":
    sys.exit(main())
