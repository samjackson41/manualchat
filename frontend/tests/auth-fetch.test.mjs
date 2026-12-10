// Static checks for the authorization boundary, run without a browser.
//
// The backend is gated by Firebase Auth (DECISIONS R12 alternative): every API
// call and the PDF byte cache must go through the single `authFetch` wrapper so
// the bearer token is attached in exactly one place. We assert that here by
// inspecting the source, because the repo has no frontend test runner.

import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { dirname, join } from "node:path";

const root = join(dirname(fileURLToPath(import.meta.url)), "..");
const apiSrc = readFileSync(join(root, "lib", "api.ts"), "utf8");
const cacheSrc = readFileSync(join(root, "lib", "pdf-cache.ts"), "utf8");

const failures = [];

// Every exported fetch-taking client must call authFetch. We list the names
// explicitly and verify a `authFetch(` call appears after each declaration.
function assertUsesAuthFetch(label, source, name) {
  let fn = source.indexOf(`function ${name}`);
  if (fn === -1) fn = source.indexOf(`function* ${name}`);
  if (fn === -1) {
    failures.push(`${label}: could not locate ${name}`);
    return;
  }
  // Look at the function's own region up to the next top-level export.
  const next = source.indexOf("\nexport", fn);
  const region = source.slice(fn, next === -1 ? undefined : next);
  if (!/\bauthFetch\(/.test(region)) {
    failures.push(`${label}: ${name} does not call authFetch`);
  }
  // A bare fetch( in that region (other than inside authFetch's own body) is
  // a defect. authFetch is excluded from this list.
  if (name !== "authFetch" && /\bfetch\(/.test(region.replace(/\bauthFetch\(/g, ""))) {
    failures.push(`${label}: ${name} contains a bare fetch()`);
  }
}

const apiFunctions = [
  "getModels",
  "getVehicles",
  "createVehicle",
  "renameVehicle",
  "deleteVehicle",
  "listManuals",
  "getManual",
  "setManualEnabled",
  "renameManual",
  "deleteManual",
  "uploadManual",
  "requestStagedUpload",
  "importManualZip",
  "chatStream",
];
for (const name of apiFunctions) assertUsesAuthFetch("api", apiSrc, name);

// URL builders must not fetch at all.
for (const name of ["manualPagesUrl", "manualPdfUrl"]) {
  const fn = apiSrc.indexOf(`function ${name}`);
  const next = apiSrc.indexOf("\nexport", fn === -1 ? undefined : fn);
  const region = fn === -1 ? "" : apiSrc.slice(fn, next === -1 ? undefined : next);
  if (/\bfetch\(/.test(region)) failures.push(`api: ${name} must not fetch`);
}

// pdf-cache loads bytes through authFetch, never bare fetch.
for (const name of ["loadSliceBytes", "loadWholeManualBytes"]) {
  assertUsesAuthFetch("pdf-cache", cacheSrc, name);
}

// authFetch is where the single bare fetch() lives.
if (!apiSrc.includes("export async function authFetch")) {
  failures.push("api: authFetch is missing");
}
const authFetchDef = apiSrc.indexOf("export async function authFetch");
const afterAuthFetch = apiSrc.slice(authFetchDef);
const authFetchEnd = afterAuthFetch.indexOf("\n}");
const authFetchBody = afterAuthFetch.slice(0, authFetchEnd);
if (!/\bfetch\(/.test(authFetchBody)) {
  failures.push("api: authFetch does not contain the single bare fetch()");
}

// No other bare fetch may remain anywhere in the api surface.
const apiWithoutAuthFetch = apiSrc.replace(authFetchBody, "");
if (/\bfetch\(/.test(apiWithoutAuthFetch.replace(/\bauthFetch\(/g, ""))) {
  failures.push("api: a bare fetch() exists outside authFetch");
}
const cacheWithoutAuthFetch = cacheSrc.replace(/\bauthFetch\(/g, "");
// Signed GCS URLs authorize themselves. Keep this the only unauthenticated
// exception, and never attach the Firebase token to a storage origin.
const signedFetchDef = cacheSrc.indexOf("function fetchSignedUrl");
const afterSignedFetch = cacheSrc.slice(signedFetchDef);
const signedFetchEnd = afterSignedFetch.indexOf("\n}");
const signedFetchBody = afterSignedFetch.slice(0, signedFetchEnd);
if (!/return fetch\(url\)/.test(signedFetchBody)) {
  failures.push("pdf-cache: fetchSignedUrl must contain the signed-URL fetch");
}
if (/\bfetch\(/.test(cacheWithoutAuthFetch.replace(signedFetchBody, ""))) {
  failures.push("pdf-cache: a bare fetch() exists outside the two fetch wrappers");
}

if (failures.length > 0) {
  console.error("static auth checks failed:");
  for (const f of failures) console.error("  - " + f);
  process.exit(1);
}
console.log("static auth checks passed");
