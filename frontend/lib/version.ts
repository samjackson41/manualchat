// The version the bundle was built from, inlined at build time. next.config.mjs
// reads the repo-root VERSION file and defines NEXT_PUBLIC_APP_VERSION, so a
// deployed export reports what it is without a network call. The fallback only
// shows if the config were bypassed.
export const APP_VERSION =
  process.env.NEXT_PUBLIC_APP_VERSION ?? "0.0.0-unknown";

// The commit this bundle was built from. Set by CI; absent in a local build.
export const APP_COMMIT = process.env.NEXT_PUBLIC_APP_COMMIT ?? "dev";
