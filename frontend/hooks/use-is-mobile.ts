"use client";

import { useSyncExternalStore } from "react";

// Matches Tailwind's `lg` breakpoint (min-width 1024px). Below it the app
// shows one fullscreen panel at a time instead of the three-column layout.
// Phones in landscape (up to ~930px) stay in the mobile layout.
const MOBILE_QUERY = "(max-width: 1023px)";

function subscribe(onChange: () => void): () => void {
  const query = window.matchMedia(MOBILE_QUERY);
  query.addEventListener("change", onChange);
  return () => query.removeEventListener("change", onChange);
}

// A media query read synchronously on the first client render, so a panel that
// mounts on a tap never paints one frame at its desktop width. The server
// snapshot is `false`, matching the prerendered HTML.
export function useIsMobile(): boolean {
  return useSyncExternalStore(
    subscribe,
    () => window.matchMedia(MOBILE_QUERY).matches,
    () => false,
  );
}
