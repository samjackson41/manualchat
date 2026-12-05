"use client";

import { useEffect, useState } from "react";

// Matches Tailwind's `lg` breakpoint (min-width 1024px). Below it the app
// shows one fullscreen panel at a time instead of the three-column layout.
// Phones in landscape (up to ~930px) stay in the mobile layout.
const MOBILE_QUERY = "(max-width: 1023px)";

export function useIsMobile(): boolean {
  const [isMobile, setIsMobile] = useState(false);

  useEffect(() => {
    const query = window.matchMedia(MOBILE_QUERY);
    const onChange = () => setIsMobile(query.matches);
    onChange();
    query.addEventListener("change", onChange);
    return () => query.removeEventListener("change", onChange);
  }, []);

  return isMobile;
}