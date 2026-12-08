/** @type {import('next').NextConfig} */
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

// The repo-root VERSION file is the source of truth, but this build context only
// holds `frontend/` (Docker copies nothing else), so the bundler reads the copy
// that scripts/version.py writes into package.json — backend/tests/test_version.py
// fails if that copy drifts from VERSION. The export bakes it in so a deployed
// bundle can report what it is without a network call. CI overrides the commit
// with the git SHA it actually built.
const version = JSON.parse(
  readFileSync(fileURLToPath(new URL("./package.json", import.meta.url)), "utf8"),
).version;

const nextConfig = {
  reactStrictMode: true,
  // The export bakes the version in; `env` values reach the client bundle only
  // because they are read at build time from a public file, never a secret.
  env: {
    NEXT_PUBLIC_APP_VERSION: version,
    // An explicit value wins so a local build can be labelled; GITHUB_SHA is
    // what CI has. Config `env` overrides process.env, hence the lookup here.
    NEXT_PUBLIC_APP_COMMIT:
      process.env.NEXT_PUBLIC_APP_COMMIT ?? process.env.GITHUB_SHA ?? "",
  },
  // Static export to `out/` so Firebase Hosting can serve the app (DEPLOYMENT 9).
  output: "export",
  // The export has no Next image optimizer.
  images: { unoptimized: true },
  // react-pdf ships an ES-module PDF.js worker; the SWC minifier (default on
  // Next < 15) cannot minify it, so fall back to Terser here (react-pdf docs).
  swcMinify: false,
  webpack: (config) => {
    // pdfjs-dist's node build references the `canvas` package, which the
    // browser bundle never uses. Alias it out so the build resolves (react-pdf).
    config.resolve.alias.canvas = false;
    return config;
  },
};

export default nextConfig;