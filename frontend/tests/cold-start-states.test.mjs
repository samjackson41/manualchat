// A slow cold start must not render as "no data".
//
// The backend scales to zero and loads its models on the first request after
// idle, so /vehicles and /manuals can take tens of seconds. Before this, a
// single failed request was swallowed and the list rendered empty, which looks
// exactly like an account with nothing in it.
//
// Every surface derives what it draws from `surfaceView` and runs its load
// through `withRetry`, so this drives that real code. `loadSurface` runs the
// same sequence the components run: loading, then the settled state.

import { test } from "node:test";
import assert from "node:assert/strict";

const {
  initialLoadState,
  loadReducer,
  surfaceView,
  withRetry,
  isLoadFailure,
  isAttemptTimeout,
  shouldShowSlowHint,
  LOAD_ATTEMPTS,
  SLOW_HINT_MS,
} = await import("../lib/load-state.ts");

async function loadSurface(load, options) {
  let state = initialLoadState([]);
  const firstPaint = surfaceView(state, (rows) => rows.length > 0);
  try {
    const data = await withRetry(load, options);
    state = loadReducer(state, { type: "success", data });
  } catch {
    state = loadReducer(state, { type: "failure" });
  }
  return { firstPaint, view: surfaceView(state, (rows) => rows.length > 0) };
}

function failsThenSucceeds(failures) {
  let calls = 0;
  return {
    load: async () => {
      calls += 1;
      if (calls <= failures) throw new Error("503");
      return ["manual"];
    },
    calls: () => calls,
  };
}

test("shows loading before data resolves", async () => {
  const loader = failsThenSucceeds(2);
  const surface = await loadSurface(loader.load, { backoffMs: 1 });
  assert.equal(surface.firstPaint, "loading");
  assert.equal(surface.view, "content");
});

test("renders empty only after a successful empty response", async () => {
  const surface = await loadSurface(async () => [], { backoffMs: 1 });
  assert.equal(surface.firstPaint, "loading");
  assert.equal(surface.view, "empty");
});

test("a failure is never rendered as empty", async () => {
  const surface = await loadSurface(
    async () => {
      throw new Error("offline");
    },
    { backoffMs: 1 },
  );
  assert.equal(surface.firstPaint, "loading");
  assert.equal(surface.view, "error");
});

test("a cold start that resolves on the third attempt ends in content", async () => {
  const loader = failsThenSucceeds(2);
  const surface = await loadSurface(loader.load, { backoffMs: 1 });
  assert.equal(loader.calls(), 3);
  assert.equal(surface.view, "content");
});

test("retries stop after the bound and the surface shows an error", async () => {
  let calls = 0;
  const surface = await loadSurface(
    async () => {
      calls += 1;
      throw new Error("offline");
    },
    { backoffMs: 1 },
  );
  assert.equal(calls, LOAD_ATTEMPTS);
  assert.equal(surface.view, "error");
});

test("the retry control runs the load again and can end in content", async () => {
  const loader = failsThenSucceeds(LOAD_ATTEMPTS);
  const failed = await loadSurface(loader.load, { backoffMs: 1 });
  assert.equal(failed.view, "error");
  // Retry calls the same loader with a fresh attempt budget.
  const retried = await loadSurface(loader.load, { backoffMs: 1 });
  assert.equal(retried.view, "content");
});

test("withRetry: a successful first attempt does not retry", async () => {
  let calls = 0;
  const value = await withRetry(
    async () => {
      calls += 1;
      return "ok";
    },
    { backoffMs: 1 },
  );
  assert.equal(calls, 1);
  assert.equal(value, "ok");
});

test("withRetry: an abort stops the wait instead of retrying", async () => {
  const controller = new AbortController();
  let calls = 0;
  await assert.rejects(
    withRetry(
      async () => {
        calls += 1;
        controller.abort();
        return new Promise(() => {});
      },
      { backoffMs: 1, signal: controller.signal },
    ),
  );
  assert.equal(calls, 1);
});

test("a failed refresh keeps the rows already shown", () => {
  const loaded = loadReducer(initialLoadState([]), {
    type: "success",
    data: ["a"],
  });
  const failed = loadReducer(loaded, { type: "failure" });
  assert.equal(failed.status, "error");
  assert.deepEqual(failed.data, ["a"]);
});

test("the slow hint waits for a cold start, not a warm request", () => {
  assert.equal(shouldShowSlowHint(SLOW_HINT_MS - 1), false);
  assert.equal(shouldShowSlowHint(SLOW_HINT_MS), true);
});

// A request that outlives its attempt budget is a slow cold instance, not a
// cancelled load. It must spend an attempt and try again; treating it as an
// abort both stopped the retry loop and made every caller swallow the error,
// which put the bare empty pane back.
test("an attempt that times out retries instead of ending the load", async () => {
  let calls = 0;
  const slow = () =>
    new Promise((resolve) => {
      calls += 1;
      setTimeout(() => resolve("ok"), 60);
    });
  const value = await withRetry(slow, {
    attempts: 3,
    backoffMs: 1,
    attemptTimeoutMs: 10,
  }).catch((error) => error);
  assert.equal(value.name, "TimeoutError");
  assert.equal(calls, 3, "every attempt in the budget is spent");
});

test("a timed-out load ends in error, never in empty", async () => {
  const surface = await loadSurface(
    () => new Promise((resolve) => setTimeout(() => resolve([]), 60)),
    { attempts: 2, backoffMs: 1, attemptTimeoutMs: 10 },
  );
  assert.equal(surface.view, "error");
});

test("only a caller abort is treated as a cancellation", () => {
  const timeout = Object.assign(new Error("timeout"), { name: "TimeoutError" });
  const abort = Object.assign(new Error("aborted"), { name: "AbortError" });
  assert.equal(isAttemptTimeout(timeout), true);
  assert.equal(isLoadFailure(timeout), true, "a timeout must show an error");
  assert.equal(isLoadFailure(abort), false, "an abort must stay silent");
  assert.equal(isLoadFailure(new Error("503")), true);
});
