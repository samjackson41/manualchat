// Typed calls to the ManualChat backend. Field names stay snake_case to match
// the wire format exactly, so there is no mapping layer to drift.

// A Firebase preview channel (`<project>--staging-<hash>.web.app`) is a
// separate deployment of the backend too: `deploy-staging` creates a revision
// behind the `staging` tag and allows that channel's origin in its CORS list.
// Reusing the production URL here would make every staging API call depend on
// production's CORS config and serve production's revision, which is how
// staging ended up showing no manuals while production was fine.
//
// Cloud Run derives the tagged URL by prefixing the tag to the service
// hostname, so it is computed rather than configured: one build serves both
// channels, and promotion (which clones this channel to `live`) still yields a
// production site that points at production.
export function resolveBackendUrl(
  hostname: string,
  configured: string,
): string {
  const isPreviewChannel = /--staging-/.test(hostname);
  if (!isPreviewChannel) return configured;
  // Only a deployed backend has a tagged sibling. A localhost default is left
  // alone so a staged channel previewed locally still reaches the dev server.
  if (!/^https:\/\/[^/]*\.a\.run\.app/.test(configured)) return configured;
  return configured.replace(/^https:\/\/(?!staging---)/, "https://staging---");
}

// Prerendering has no `window`; the static export is a client app, so the
// browser resolves this once on load.
const BACKEND_URL = resolveBackendUrl(
  typeof window === "undefined" ? "" : window.location.hostname,
  process.env.NEXT_PUBLIC_BACKEND_URL || "http://localhost:8000",
);

// Cloud Run's request-body cap; a larger zip goes through the staged upload.
export const STAGED_UPLOAD_THRESHOLD = 32 * 1024 * 1024;

export type ModelOption = { id: string; label: string };

export type Vehicle = {
  vehicle_id: string;
  user_id: string;
  display_name: string;
  created_at: string;
};

export type Manual = {
  manual_id: string;
  vehicle_id: string;
  display_name: string;
  source_filename: string;
  description?: string | null;
  status: "processing" | "ready" | "error";
  page_count: number;
  chunk_count: number;
  source_bytes: number;
  enabled: boolean;
  progress: IngestProgress;
  created_at: string;
};

export type IngestStage = "probe" | "convert" | "index" | "done";

// The live position of an ingest run (DECISIONS U3). `completed` and `total`
// count pages while `stage` is "convert", and chunks while it is "index".
export type IngestProgress = {
  stage: IngestStage;
  completed: number;
  total: number;
};

// A resumable upload session for a zip too large to POST.
export type StagedUpload = {
  url: string;
  gcs_path: string;
  expires_at: number;
};

// One `data:` event from `POST /chat/stream` (see backend/api/main.py).
export type ChatStreamEvent =
  | { type: "token"; content: string }
  | {
      type: "tool_call";
      tool_call_id: string;
      tool_name: string;
      args_text: string;
    }
  | {
      type: "tool_result";
      tool_call_id: string;
      result: string;
      error: boolean;
    }
  | { type: "done"; content: string; model: string }
  | { type: "error"; message: string };

async function errorDetail(res: Response): Promise<string> {
  const data = await res.json().catch(() => null);
  return typeof data?.detail === "string"
    ? data.detail
    : `Request failed (${res.status})`;
}

// --- Authorization --------------------------------------------------------

// Every API call goes through `authFetch`, the single place where credentials
// are attached. Access is gated by Firebase Auth (DECISIONS R12 alternative):
// the browser holds a Google ID token (set via `setAuthToken` by AuthGate) and
// sends it as a Bearer header. No API key ever appears in the bundle; cookies
// are deliberately unused so the backend CORS reply needs no credentials flag.
let authToken: string | null = null;
let tokenRefresher: (() => Promise<string | null>) | null = null;
let authErrorHandler: ((status: number) => void) | null = null;

export function setAuthToken(token: string | null): void {
  authToken = token;
}

/**
 * Registers a way to mint a fresh ID token on demand.
 *
 * `onIdTokenChanged` only fires on refresh boundaries, so the token held here
 * can go stale while a tab sits open — every call then 401s and the UI shows an
 * empty manuals list rather than an error. Asking Firebase per request keeps
 * the token live (the SDK returns a cached token until it is near expiry).
 */
export function setTokenRefresher(
  refresher: (() => Promise<string | null>) | null,
): void {
  tokenRefresher = refresher;
}

export function setAuthErrorHandler(
  handler: ((status: number) => void) | null,
): void {
  authErrorHandler = handler;
}

/** A `fetch` that attaches the bearer token and surfaces 401/403 to the UI. */
export async function authFetch(
  input: RequestInfo | URL,
  init: RequestInit = {},
): Promise<Response> {
  if (tokenRefresher) {
    const fresh = await tokenRefresher().catch(() => null);
    if (fresh) authToken = fresh;
  }
  const headers = new Headers(init.headers);
  if (authToken) headers.set("Authorization", `Bearer ${authToken}`);
  const res = await fetch(input, { ...init, headers });
  if (res.status === 401 || res.status === 403) {
    authErrorHandler?.(res.status);
  }
  return res;
}

// --- Vehicles --------------------------------------------------------------

export async function getModels(): Promise<{
  default: string;
  options: ModelOption[];
}> {
  const res = await authFetch(`${BACKEND_URL}/models`);
  if (!res.ok) throw new Error(await errorDetail(res));
  return res.json();
}

export async function getVehicles(): Promise<Vehicle[]> {
  const res = await authFetch(`${BACKEND_URL}/vehicles`);
  if (!res.ok) throw new Error(await errorDetail(res));
  return res.json();
}

export async function createVehicle(display_name: string): Promise<Vehicle> {
  const res = await authFetch(`${BACKEND_URL}/vehicles`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ display_name }),
  });
  if (!res.ok) throw new Error(await errorDetail(res));
  return res.json();
}

export async function renameVehicle(
  vehicle_id: string,
  display_name: string,
): Promise<Vehicle> {
  const res = await authFetch(`${BACKEND_URL}/vehicles/${vehicle_id}`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ display_name }),
  });
  if (!res.ok) throw new Error(await errorDetail(res));
  return res.json();
}

export async function deleteVehicle(vehicle_id: string): Promise<void> {
  const res = await authFetch(`${BACKEND_URL}/vehicles/${vehicle_id}`, {
    method: "DELETE",
  });
  if (!res.ok) throw new Error(await errorDetail(res));
}

// --- Manuals ---------------------------------------------------------------

export async function listManuals(): Promise<Manual[]> {
  const res = await authFetch(`${BACKEND_URL}/manuals`);
  if (!res.ok) throw new Error(await errorDetail(res));
  return res.json();
}

export async function getManual(manual_id: string): Promise<Manual> {
  const res = await authFetch(`${BACKEND_URL}/manuals/${manual_id}`);
  if (!res.ok) throw new Error(await errorDetail(res));
  return res.json();
}

export async function setManualEnabled(
  manual_id: string,
  enabled: boolean,
): Promise<Manual> {
  const res = await authFetch(`${BACKEND_URL}/manuals/${manual_id}`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ enabled }),
  });
  if (!res.ok) throw new Error(await errorDetail(res));
  return res.json();
}

export async function renameManual(
  manual_id: string,
  display_name: string,
): Promise<Manual> {
  const res = await authFetch(`${BACKEND_URL}/manuals/${manual_id}`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ display_name }),
  });
  if (!res.ok) throw new Error(await errorDetail(res));
  return res.json();
}

export async function deleteManual(manual_id: string): Promise<void> {
  const res = await authFetch(`${BACKEND_URL}/manuals/${manual_id}`, {
    method: "DELETE",
  });
  if (!res.ok) throw new Error(await errorDetail(res));
}

// The viewer loads a small window of pages around a cited page (DECISIONS V1).
// Both ends are inclusive 1-indexed PDF pages, e.g. `pages/80-84`.
export function manualPagesUrl(
  manualId: string,
  start: number,
  end: number,
): string {
  return `${BACKEND_URL}/manuals/${manualId}/pages/${start}-${end}`;
}

// The whole stored PDF, for the pane's whole-manual view (DECISIONS V2).
export function manualPdfUrl(manualId: string): string {
  return `${BACKEND_URL}/manuals/${manualId}/pdf`;
}

export async function uploadManual(input: {
  file: File;
  vehicleId: string;
  displayName: string;
}): Promise<Manual> {
  const form = new FormData();
  form.append("file", input.file);
  form.append("vehicle_id", input.vehicleId);
  form.append("display_name", input.displayName);
  const res = await authFetch(`${BACKEND_URL}/manuals`, {
    method: "POST",
    body: form,
  });
  if (!res.ok) throw new Error(await errorDetail(res));
  return res.json();
}

// --- Zip import (DEPLOYMENT M2) -------------------------------------------

export async function requestStagedUpload(
  name: string,
  size: number,
): Promise<StagedUpload> {
  const query = new URLSearchParams({ name, size: String(size) });
  const res = await authFetch(
    `${BACKEND_URL}/manuals/import/staged-url?${query}`,
    { method: "POST" },
  );
  if (!res.ok) throw new Error(await errorDetail(res));
  return res.json();
}

/** PUT bytes to a staged upload URL, reporting progress (fetch has none). */
export function putStagedBytes(
  url: string,
  file: File,
  onProgress?: (fraction: number) => void,
): Promise<void> {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open("PUT", url);
    xhr.setRequestHeader("Content-Type", "application/zip");
    xhr.upload.onprogress = (event) => {
      if (event.lengthComputable && onProgress) {
        onProgress(event.loaded / event.total);
      }
    };
    xhr.onload = () => {
      if (xhr.status >= 200 && xhr.status < 300) resolve();
      else reject(new Error(`Upload failed (${xhr.status})`));
    };
    xhr.onerror = () => reject(new Error("Upload failed"));
    xhr.send(file);
  });
}

/** Import a zip directly, or by `gcs_path` when it was staged first. */
export async function importManualZip(input: {
  vehicleId: string;
  file?: File;
  gcsPath?: string;
}): Promise<Manual> {
  const form = new FormData();
  form.append("vehicle_id", input.vehicleId);
  if (input.file) form.append("file", input.file);
  if (input.gcsPath) form.append("gcs_path", input.gcsPath);
  const res = await authFetch(`${BACKEND_URL}/manuals/import`, {
    method: "POST",
    body: form,
  });
  if (!res.ok) throw new Error(await errorDetail(res));
  return res.json();
}

// --- Chat ------------------------------------------------------------------

// Stream one chat turn as SSE events from `POST /chat/stream`. Each `data:`
// line is a JSON `ChatStreamEvent`; the generator yields them in order.
export async function* chatStream(
  input: { query: string; model?: string; vehicleId?: string },
  signal?: AbortSignal,
): AsyncGenerator<ChatStreamEvent, void> {
  const res = await authFetch(`${BACKEND_URL}/chat/stream`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      query: input.query,
      model: input.model,
      vehicle_id: input.vehicleId,
    }),
    signal,
  });
  if (!res.ok || !res.body) throw new Error(await errorDetail(res));

  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  const yieldLine = (line: string) => {
    const trimmed = line.trim();
    if (!trimmed.startsWith("data:")) return;
    const payload = trimmed.slice("data:".length).trim();
    if (!payload) return;
    return JSON.parse(payload) as ChatStreamEvent;
  };

  let buffer = "";
  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    const lines = buffer.split("\n");
    buffer = lines.pop() ?? "";
    for (const line of lines) {
      const event = yieldLine(line);
      if (event) yield event;
    }
  }
  // Flush a complete event that ended without a trailing newline.
  const event = yieldLine(buffer);
  if (event) yield event;
}
