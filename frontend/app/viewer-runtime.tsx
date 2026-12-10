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
import { listManuals, type Manual } from "@/lib/api";
import { PANE_WIDTH_DEFAULT, clampPaneWidth } from "@/lib/viewer-config";
import {
  isLoadFailure,
  LOAD_ATTEMPTS,
  loadErrorMessage,
  withRetry,
} from "@/lib/load-state";
import { useVehicles } from "./vehicle-runtime";

// The viewer shows the pages an answer cites. The cited page and which manual
// to render are app-wide, so a context carries them from the citation badges
// in the chat to the viewer pane.

const LOAD_ATTEMPT_TIMEOUT_MS = 45_000;

type ViewerState = {
  open: boolean;
  citedPage: number | null;
  manualId: string | null;
  // The width the reader set for the pane, in pixels (DECISIONS V4).
  paneWidth: number;
  // True while the pane fills the row and the chat is hidden (DECISIONS V4).
  chatHidden: boolean;
  // The active vehicle's enabled, fully-ingested manuals, newest first.
  manuals: Manual[];
  loading: boolean;
  // Why the last manual load failed, or null. The pane shows it with a retry.
  error: string | null;
  // Load the manual list again after a failure.
  reloadManuals: () => void;
  openPage: (page: number, manualId?: string) => void;
  selectManual: (id: string) => void;
  clearCitation: () => void;
  setPaneWidth: (width: number) => void;
  setChatHidden: (hidden: boolean) => void;
  toggle: () => void;
  close: () => void;
};

// The reader's pane width survives reloads, as the theme and the thread list do.
const PANE_WIDTH_KEY = "manualchat.viewer.paneWidth";

const ViewerContext = createContext<ViewerState | null>(null);

export function useViewer(): ViewerState {
  const ctx = useContext(ViewerContext);
  if (!ctx) {
    throw new Error("useViewer must be used inside ViewerProvider");
  }
  return ctx;
}

export function ViewerProvider({ children }: { children: ReactNode }) {
  const { activeVehicleId } = useVehicles();
  const [open, setOpen] = useState(false);
  const [citedPage, setCitedPage] = useState<number | null>(null);
  const [manualId, setManualId] = useState<string | null>(null);
  const [paneWidth, setPaneWidthState] = useState(PANE_WIDTH_DEFAULT);
  const [chatHidden, setChatHidden] = useState(false);
  const [manuals, setManuals] = useState<Manual[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [loadAttempt, setLoadAttempt] = useState(0);

  // The stored width is read after mount, so the server and the first client
  // render agree.
  useEffect(() => {
    const stored = Number(window.localStorage.getItem(PANE_WIDTH_KEY));
    if (Number.isFinite(stored) && stored > 0) {
      setPaneWidthState(clampPaneWidth(stored));
    }
  }, []);

  const setPaneWidth = useCallback((width: number) => {
    const next = clampPaneWidth(Math.round(width));
    setPaneWidthState(next);
    window.localStorage.setItem(PANE_WIDTH_KEY, String(next));
  }, []);

  useEffect(() => {
    if (!activeVehicleId) {
      setManuals([]);
      setManualId(null);
      setLoading(false);
      setError(null);
      return;
    }
    const controller = new AbortController();
    setManuals([]);
    setManualId(null);
    setLoading(true);
    setError(null);
    withRetry(() => listManuals(), {
      signal: controller.signal,
      attemptTimeoutMs: LOAD_ATTEMPT_TIMEOUT_MS,
    })
      .then((all) => {
        if (controller.signal.aborted) return;
        const viewable = all.filter(
          (manual) =>
            manual.vehicle_id === activeVehicleId &&
            manual.enabled &&
            manual.status === "ready",
        );
        setManuals(viewable);
        // Keep the current choice when it is still viewable; otherwise fall
        // back to the first manual.
        setManualId((current) =>
          viewable.some((manual) => manual.manual_id === current)
            ? current
            : (viewable[0]?.manual_id ?? null),
        );
      })
      .catch((err) => {
        // The viewer reads only, so a failure leaves the chat alone, but it is
        // said out loud here: a silent empty list reads as "no manuals".
        if (controller.signal.aborted || !isLoadFailure(err)) return;
        setError(loadErrorMessage(LOAD_ATTEMPTS));
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoading(false);
      });
    return () => controller.abort();
  }, [activeVehicleId, open, loadAttempt]);

  const reloadManuals = useCallback(() => setLoadAttempt((n) => n + 1), []);

  const openPage = useCallback((page: number, manualId?: string) => {
    if (manualId) setManualId(manualId);
    setCitedPage(page);
    setOpen(true);
  }, []);

  const selectManual = useCallback((id: string) => setManualId(id), []);

  const clearCitation = useCallback(() => setCitedPage(null), []);

  const toggle = useCallback(() => setOpen((current) => !current), []);

  const close = useCallback(() => setOpen(false), []);

  // Closing the pane ends the cited view, so a slice and a browsed manual
  // never mix and browsing starts clean on the next open. The chat returns,
  // because a hidden chat with no pane would leave nothing to read.
  useEffect(() => {
    if (!open) {
      setCitedPage(null);
      setChatHidden(false);
    }
  }, [open]);

  const value = useMemo<ViewerState>(
    () => ({
      open,
      citedPage,
      manualId,
      paneWidth,
      chatHidden,
      manuals,
      loading,
      error,
      reloadManuals,
      openPage,
      selectManual,
      clearCitation,
      setPaneWidth,
      setChatHidden,
      toggle,
      close,
    }),
    [
      open,
      citedPage,
      manualId,
      paneWidth,
      chatHidden,
      manuals,
      loading,
      error,
      reloadManuals,
      openPage,
      selectManual,
      clearCitation,
      setPaneWidth,
      setChatHidden,
      toggle,
      close,
    ],
  );

  return (
    <ViewerContext.Provider value={value}>{children}</ViewerContext.Provider>
  );
}