// The staging channel must talk to the staging revision.
//
// A Firebase preview channel (`<project>--staging-<hash>.web.app`) is served
// from the same bundle as production, so the backend URL is resolved at load
// from `window.location.hostname`. Without this, staging called the production
// URL: it worked only while production happened to allow the staging origin,
// and an ordinary promotion silently pointed staging back at production, which
// is how staging showed no manuals while production was fine.
//
// `resolveBackendUrl` is imported directly so this runs the real code rather
// than matching its source.

import { test } from "node:test";
import assert from "node:assert/strict";

const { resolveBackendUrl } = await import("../lib/api.ts");

const PROD = "https://manualchat-api-jox7caakiq-ue.a.run.app";
const STAGING = "https://staging---manualchat-api-jox7caakiq-ue.a.run.app";

test("a preview channel calls the tagged revision", () => {
  assert.equal(
    resolveBackendUrl("manualchat-516620--staging-gtoeff13.web.app", PROD),
    STAGING,
  );
});

test("the live channel keeps calling production", () => {
  assert.equal(resolveBackendUrl("manualchat-516620.web.app", PROD), PROD);
});

test("a localhost default is never rewritten", () => {
  assert.equal(
    resolveBackendUrl(
      "manualchat-516620--staging-gtoeff13.web.app",
      "http://localhost:8000",
    ),
    "http://localhost:8000",
  );
});

test("an already-tagged URL is left alone", () => {
  assert.equal(
    resolveBackendUrl("manualchat-516620--staging-gtoeff13.web.app", STAGING),
    STAGING,
  );
});

test("no hostname (prerender) keeps production", () => {
  assert.equal(resolveBackendUrl("", PROD), PROD);
});
