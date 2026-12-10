// Four states for every screen that fetches a list.
//
// The backend scales to zero and spends its first request after idle loading
// the embedding models, so `/vehicles` and `/manuals` can take tens of seconds
// before the port opens. One attempt turns that into a blank pane that looks
// exactly like "there is no data". These helpers let a surface tell the
// difference and say so.

export const LOAD_ATTEMPTS = 3;
export const LOAD_BACKOFF_MS = 1000;
// A cold start can be slow without being broken; past this, say so.
export const SLOW_HINT_MS = 10_000;

export type LoadStatus = "loading" | "ready" | "error";

/** What a surface shows for a list it loads. */
export type SurfaceView = "loading" | "content" | "empty" | "error";

export type LoadState<T> = {
  status: LoadStatus;
  data: T;
};

export type LoadAction<T> =
  | { type: "start" }
  | { type: "success"; data: T }
  | { type: "failure" };

export function initialLoadState<T>(data: T): LoadState<T> {
  return { status: "loading", data };
}

export function loadReducer<T>(
  state: LoadState<T>,
  action: LoadAction<T>,
): LoadState<T> {
  switch (action.type) {
    case "start":
      return { status: "loading", data: state.data };
    case "success":
      return { status: "ready", data: action.data };
    case "failure":
      // A failed refresh keeps what was already shown: losing the list would
      // blame the data for a network problem.
      return { status: "error", data: state.data };
  }
}

/**
 * Which of the four states a surface renders.
 *
 * The order matters: "loading" wins over an empty list, because an empty list
 * is only empty once the request came back. Only a `ready` state with no rows
 * may say "nothing here".
 */
export function surfaceView<T>(
  state: LoadState<T>,
  isContent: (data: T) => boolean,
): SurfaceView {
  if (state.status === "loading") return "loading";
  if (state.status === "error") return "error";
  return isContent(state.data) ? "content" : "empty";
}

export function shouldShowSlowHint(elapsedMs: number): boolean {
  return elapsedMs >= SLOW_HINT_MS;
}

const ABORTED = "aborted";

/** The caller aborted the load; no more attempts are wanted. */
export function isAbortError(error: unknown): boolean {
  if (error === ABORTED) return true;
  return error instanceof Error && error.name === "AbortError";
}

/**
 * One attempt ran out of time. The instance may still be starting, so this is
 * worth another attempt — unlike an abort, it is not the caller hanging up.
 */
export function isAttemptTimeout(error: unknown): boolean {
  return error instanceof Error && error.name === "TimeoutError";
}

/** Ended because this surface gave up, whether by timeout or by failure. */
export function isLoadFailure(error: unknown): boolean {
  return isAttemptTimeout(error) || (!isAbortError(error) && error !== ABORTED);
}

/** Where an attempt failed, in the reader's words. */
export function loadErrorMessage(attempts: number): string {
  const tries = attempts === 1 ? "try" : "tries";
  return `Could not reach the server after ${attempts} ${tries}. It may still be starting up.`;
}

export type RetryOptions = {
  attempts?: number;
  backoffMs?: number;
  attemptTimeoutMs?: number;
  signal?: AbortSignal;
};

function sleep(ms: number, signal?: AbortSignal): Promise<void> {
  return new Promise((resolve, reject) => {
    if (signal?.aborted) {
      reject(ABORTED);
      return;
    }
    const onAbort = () => {
      clearTimeout(timer);
      reject(ABORTED);
    };
    const timer = setTimeout(() => {
      signal?.removeEventListener("abort", onAbort);
      resolve();
    }, ms);
    signal?.addEventListener("abort", onAbort, { once: true });
  });
}

/**
 * Runs `load` until it succeeds or the attempt budget is spent.
 *
 * Waits double between attempts, so a server that is still starting gets
 * longer to open its port. A timeout abandons one stalled attempt and counts
 * it as a spent attempt; the abandoned request still reaches the instance,
 * which is what warms it.
 */
export async function withRetry<T>(
  load: () => Promise<T>,
  options: RetryOptions = {},
): Promise<T> {
  const attempts = options.attempts ?? LOAD_ATTEMPTS;
  const backoffMs = options.backoffMs ?? LOAD_BACKOFF_MS;
  for (let attempt = 1; ; attempt += 1) {
    try {
      if (options.signal?.aborted) throw ABORTED;
      return await raceWithAbandon(load(), options);
    } catch (error) {
      // Only the caller hanging up stops the loop early. An attempt that timed
      // out is a slow instance, not a cancelled load, so it retries.
      if (isAbortError(error) || attempt >= attempts) throw error;
      await sleep(backoffMs * 2 ** (attempt - 1), options.signal);
    }
  }
}

// Resolves with `work`, or rejects early on abort or timeout. The work itself is
// never cancelled — the request must still reach a starting instance to warm it
// — so only the waiting stops.
function raceWithAbandon<T>(
  work: Promise<T>,
  options: RetryOptions,
): Promise<T> {
  const { signal, attemptTimeoutMs } = options;
  if (!signal && !attemptTimeoutMs) return work;
  return new Promise((resolve, reject) => {
    let settled = false;
    const finish = (fn: () => void) => {
      if (settled) return;
      settled = true;
      timers.forEach(clearTimeout);
      signal?.removeEventListener("abort", onAbort);
      fn();
    };
    const onAbort = () => finish(() => reject(ABORTED));
    const timers = attemptTimeoutMs
      ? [
          setTimeout(
            () =>
              finish(() =>
                reject(
                  Object.assign(new Error("timeout"), {
                    name: "TimeoutError",
                  }),
                ),
              ),
            attemptTimeoutMs,
          ),
        ]
      : [];
    if (signal?.aborted) {
      onAbort();
      return;
    }
    signal?.addEventListener("abort", onAbort, { once: true });
    work.then(
      (value) => finish(() => resolve(value)),
      (error) => finish(() => reject(error)),
    );
  });
}
