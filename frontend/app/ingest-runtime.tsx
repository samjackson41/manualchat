"use client";

import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
  type ReactNode,
} from "react";
import { getManual, type Manual } from "@/lib/api";

// One ingest can be tracked and surfaced from anywhere in the app: a fresh
// upload in the upload dialog, or a retry from the manage-vehicle dialog. This
// context holds that single trace so the floating "in progress" link and the
// loading screen always reflect the same manual.
const POLL_MS = 3000;

type IngestTrace = {
  watched: Manual | null;
  watching: boolean;
  watch: (manualId: string, initial?: Manual) => void;
  stop: () => void;
};

const IngestContext = createContext<IngestTrace | null>(null);

export function useIngestTrace(): IngestTrace {
  const ctx = useContext(IngestContext);
  if (!ctx) {
    throw new Error("useIngestTrace must be used inside IngestProvider");
  }
  return ctx;
}

export function IngestProvider({ children }: { children: ReactNode }) {
  const [watchingId, setWatchingId] = useState<string | null>(null);
  const [watched, setWatched] = useState<Manual | null>(null);

  const watch = useCallback((manualId: string, initial?: Manual) => {
    setWatchingId(manualId);
    setWatched(initial ?? null);
  }, []);

  const stop = useCallback(() => {
    setWatchingId(null);
    setWatched(null);
  }, []);

  // The watched manual is polled on its own, so the link and the loading
  // screen stay current while every dialog is closed.
  useEffect(() => {
    if (!watchingId) return;
    let cancelled = false;
    const refresh = () => {
      getManual(watchingId)
        .then((record) => {
          if (!cancelled) setWatched(record);
        })
        .catch(() => {
          // Keep the last known record when a refresh fails.
        });
    };
    refresh();
    const timer = setInterval(refresh, POLL_MS);
    return () => {
      cancelled = true;
      clearInterval(timer);
    };
  }, [watchingId]);

  const watching = watched?.status === "processing";

  const value = useMemo<IngestTrace>(
    () => ({ watched, watching, watch, stop }),
    [watched, watching, watch, stop],
  );

  return (
    <IngestContext.Provider value={value}>{children}</IngestContext.Provider>
  );
}