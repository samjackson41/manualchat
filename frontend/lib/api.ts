// Typed calls to the ManualChat backend. Field names stay snake_case to match
// the wire format exactly, so there is no mapping layer to drift.

const BACKEND_URL =
  process.env.NEXT_PUBLIC_BACKEND_URL || "http://localhost:8000";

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

type ChatResponse = { reply: string; model: string };

async function errorDetail(res: Response): Promise<string> {
  const data = await res.json().catch(() => null);
  return typeof data?.detail === "string"
    ? data.detail
    : `Request failed (${res.status})`;
}

export async function getModels(): Promise<{
  default: string;
  options: ModelOption[];
}> {
  const res = await fetch(`${BACKEND_URL}/models`);
  if (!res.ok) throw new Error(await errorDetail(res));
  return res.json();
}

export async function getVehicles(): Promise<Vehicle[]> {
  const res = await fetch(`${BACKEND_URL}/vehicles`);
  if (!res.ok) throw new Error(await errorDetail(res));
  return res.json();
}

export async function createVehicle(display_name: string): Promise<Vehicle> {
  const res = await fetch(`${BACKEND_URL}/vehicles`, {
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
  const res = await fetch(`${BACKEND_URL}/vehicles/${vehicle_id}`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ display_name }),
  });
  if (!res.ok) throw new Error(await errorDetail(res));
  return res.json();
}

export async function deleteVehicle(vehicle_id: string): Promise<void> {
  const res = await fetch(`${BACKEND_URL}/vehicles/${vehicle_id}`, {
    method: "DELETE",
  });
  if (!res.ok) throw new Error(await errorDetail(res));
}

export async function listManuals(): Promise<Manual[]> {
  const res = await fetch(`${BACKEND_URL}/manuals`);
  if (!res.ok) throw new Error(await errorDetail(res));
  return res.json();
}

export async function getManual(manual_id: string): Promise<Manual> {
  const res = await fetch(`${BACKEND_URL}/manuals/${manual_id}`);
  if (!res.ok) throw new Error(await errorDetail(res));
  return res.json();
}

export async function setManualEnabled(
  manual_id: string,
  enabled: boolean,
): Promise<Manual> {
  const res = await fetch(`${BACKEND_URL}/manuals/${manual_id}`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ enabled }),
  });
  if (!res.ok) throw new Error(await errorDetail(res));
  return res.json();
}

export async function deleteManual(manual_id: string): Promise<void> {
  const res = await fetch(`${BACKEND_URL}/manuals/${manual_id}`, {
    method: "DELETE",
  });
  if (!res.ok) throw new Error(await errorDetail(res));
}

export async function reingestManual(manual_id: string): Promise<Manual> {
  const res = await fetch(`${BACKEND_URL}/manuals/${manual_id}/reingest`, {
    method: "POST",
  });
  if (!res.ok) throw new Error(await errorDetail(res));
  return res.json();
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
  description?: string;
}): Promise<Manual> {
  const form = new FormData();
  form.append("file", input.file);
  form.append("vehicle_id", input.vehicleId);
  form.append("display_name", input.displayName);
  if (input.description) form.append("description", input.description);
  const res = await fetch(`${BACKEND_URL}/manuals`, {
    method: "POST",
    body: form,
  });
  if (!res.ok) throw new Error(await errorDetail(res));
  return res.json();
}

export async function chat(
  input: { query: string; model?: string; vehicleId?: string },
  signal?: AbortSignal,
): Promise<ChatResponse> {
  const res = await fetch(`${BACKEND_URL}/chat`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      query: input.query,
      model: input.model,
      vehicle_id: input.vehicleId,
    }),
    signal,
  });
  if (!res.ok) throw new Error(await errorDetail(res));
  return res.json();
}