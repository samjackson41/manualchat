"use client";

import {
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
  type MutableRefObject,
  type RefObject,
} from "react";
import { Document, Page, pdfjs } from "react-pdf";
import "react-pdf/dist/Page/TextLayer.css";
import "react-pdf/dist/Page/AnnotationLayer.css";
import { BookOpenIcon, LoaderCircleIcon, XIcon, ZoomInIcon, ZoomOutIcon } from "lucide-react";

import { useViewer } from "@/app/viewer-runtime";
import { useIsMobile } from "@/hooks/use-is-mobile";
import { PageSkeleton, useSlowHint } from "@/components/loading-states";
import { loadSliceBytes, loadWholeManualBytes } from "@/lib/pdf-cache";
import {
  CHAT_RESTORE_TRAVEL,
  PAGE_ASPECT,
  PANE_WIDTH_MIN,
  SLICE_PAGES_AFTER,
  SLICE_PAGES_BEFORE,
  VIEWER_CLOSE_TRAVEL,
  clampVisiblePaneWidth,
  visiblePaneMax,
  ZOOM_MAX,
  ZOOM_MIN,
  ZOOM_STEP,
} from "@/lib/viewer-config";
import { cn } from "@/lib/utils";
import { Button } from "@/components/ui/button";
import {
  Tooltip,
  TooltipContent,
  TooltipTrigger,
} from "@/components/ui/tooltip";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";

pdfjs.GlobalWorkerOptions.workerSrc = new URL(
  "pdfjs-dist/build/pdf.worker.min.mjs",
  import.meta.url,
).toString();

// A window of pages from one stored PDF: the bytes plus, for each page of the
// document, the physical PDF page number it holds. A window is either the
// cited slice (DECISIONS V1) or the whole manual (DECISIONS V2). The bytes are
// a Blob, which react-pdf can read more than once.
type PdfWindow = {
  // Names one fetched window. A new key mounts a new <Document>, so a live
  // document never has its `file` swapped for another window.
  key: string;
  manualId: string;
  pages: number[];
  data: Blob;
};

// The 1px border on each side of a page wrapper, taken off the pane width so a
// page fits without a horizontal scrollbar.
const PAGE_BORDER = 2;

function EmptyState({ children }: { children: React.ReactNode }) {
  return (
    <div className="border-border bg-muted/40 flex h-full flex-col items-center justify-center gap-2 rounded-lg border border-dashed p-6 text-center">
      <BookOpenIcon className="text-gold size-8" />
      {children}
    </div>
  );
}

// Renders a pane's own work (pdf.js, page slicing). A slow one here is a large
// document, not a cold instance, so it does not borrow the startup hint.
function Loader({ label }: { label: string }) {
  return (
    <div className="text-muted-foreground flex h-full items-center justify-center gap-2 text-sm">
      <LoaderCircleIcon className="size-4 animate-spin motion-reduce:animate-none" />
      {label}
    </div>
  );
}

// A first load after idle can take tens of seconds; the hint keeps that wait
// from reading as a stuck pane.
function SlowHint() {
  const slow = useSlowHint();
  if (!slow) return null;
  return (
    <p className="text-muted-foreground text-xs">
      Still starting up. The first request after idle loads the models.
    </p>
  );
}

// Measures an element's content width so pages can be rendered to fit the pane.
function useElementWidth<T extends HTMLElement>(): [RefObject<T>, number] {
  const ref = useRef<T>(null);
  const [width, setWidth] = useState(0);

  useEffect(() => {
    const node = ref.current;
    if (!node) return;
    const observer = new ResizeObserver((entries) => {
      const entry = entries[0];
      if (entry) setWidth(entry.contentRect.width);
    });
    observer.observe(node);
    return () => observer.disconnect();
  }, []);

  return [ref, width];
}

// Measures the row that holds the chat and the pane, so the pane can grow to
// the whole row and hide the chat (DECISIONS V4).
function useRowWidth<T extends HTMLElement>(ref: RefObject<T>): number {
  const [width, setWidth] = useState(0);

  useEffect(() => {
    const row = ref.current?.parentElement;
    if (!row) return;
    const observer = new ResizeObserver((entries) => {
      const entry = entries[0];
      if (entry) setWidth(entry.contentRect.width);
    });
    observer.observe(row);
    setWidth(row.clientWidth);
    return () => observer.disconnect();
  }, [ref]);

  return width;
}

// One page in a lazy list: a placeholder holds the page's place until it comes
// near the viewport, then the real <Page> mounts. This keeps a 500-page manual
// responsive instead of rasterising every page at once.
function LazyPage({
  pageNumber,
  label,
  width,
  isCited,
  root,
  citedRef,
}: {
  pageNumber: number;
  label: number;
  width: number;
  isCited: boolean;
  root: RefObject<HTMLElement>;
  citedRef?: MutableRefObject<HTMLDivElement | null>;
}) {
  const holder = useRef<HTMLDivElement | null>(null);
  const [visible, setVisible] = useState(false);

  useEffect(() => {
    const node = holder.current;
    if (!node) return;
    const observer = new IntersectionObserver(
      (entries) => {
        if (entries.some((entry) => entry.isIntersecting)) {
          setVisible(true);
          observer.disconnect();
        }
      },
      { root: root.current, rootMargin: "800px 0px" },
    );
    observer.observe(node);
    return () => observer.disconnect();
  }, [root]);

  return (
    <div
      ref={(node) => {
        holder.current = node;
        if (isCited && citedRef) citedRef.current = node;
      }}
      style={visible ? { width } : { width, height: width * PAGE_ASPECT }}
      className={cn(
        "mx-auto mb-3 w-fit rounded-md border",
        isCited ? "border-primary ring-primary/30 ring-2" : "border-border",
      )}
    >
      {visible && (
        <Page
          pageNumber={pageNumber}
          width={width}
          renderAnnotationLayer={false}
          renderTextLayer
        />
      )}
      {visible && (
        <p className="text-muted-foreground mt-1 text-center text-xs">{label}</p>
      )}
    </div>
  );
}

// Renders a fetched window. Pages render at the pane width, so the reader never
// scrolls sideways at the default zoom.
function PageList({
  doc,
  width,
  citedPage,
  root,
  citedRef,
  onReady,
}: {
  doc: PdfWindow;
  width: number;
  citedPage: number | null;
  root: RefObject<HTMLElement>;
  citedRef?: MutableRefObject<HTMLDivElement | null>;
  onReady?: () => void;
}) {
  return (
    <Document
      key={doc.key}
      file={doc.data}
      loading={<Loader label="Rendering…" />}
      onLoadSuccess={onReady}
    >
      {doc.pages.map((page, index) => (
        <LazyPage
          key={page}
          pageNumber={index + 1}
          label={page}
          width={width}
          isCited={page === citedPage}
          root={root}
          citedRef={citedRef}
        />
      ))}
    </Document>
  );
}

export function ManualViewerPanel() {
  const {
    citedPage,
    manualId,
    manuals,
    loading: manualsLoading,
    error: manualsError,
    reloadManuals,
    selectManual,
    clearCitation,
    close,
    paneWidth,
    setPaneWidth,
    chatHidden,
    setChatHidden,
  } = useViewer();
  const [slice, setSlice] = useState<PdfWindow | null>(null);
  const [whole, setWhole] = useState<PdfWindow | null>(null);
  const [wholeRequested, setWholeRequested] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [wholeError, setWholeError] = useState<string | null>(null);
  const [scrollRef, containerWidth] = useElementWidth<HTMLDivElement>();
  const [zoom, setZoom] = useState(1);
  const citedRef = useRef<HTMLDivElement | null>(null);
  const paneRef = useRef<HTMLElement | null>(null);
  const rowWidth = useRowWidth(paneRef);
  const isMobile = useIsMobile();

  const manual = manuals.find((item) => item.manual_id === manualId) ?? null;
  const manualKey = manual?.manual_id ?? null;
  const pageCount = manual?.page_count ?? 0;
  // Pages render at the pane width times the zoom, so a page fits without a
  // sideways scroll at the default zoom.
  const pageWidth = Math.max(80, (containerWidth - PAGE_BORDER) * zoom);

  const stepZoom = (delta: number) =>
    setZoom((current) =>
      Math.min(ZOOM_MAX, Math.max(ZOOM_MIN, Number((current + delta).toFixed(2)))),
    );

  // A new manual drops the manual that was loaded whole, so its pages never
  // show under another manual's name.
  useEffect(() => {
    setWhole(null);
    setWholeError(null);
    setWholeRequested(false);
  }, [manualKey]);

  // A citation replaces the whole-manual view, so a slice and a browsed manual
  // never mix.
  useEffect(() => {
    if (citedPage !== null) setWholeRequested(false);
  }, [citedPage]);

  // The window a citation opens: the cited page plus the configured pages on
  // each side (DECISIONS V1). It keys off primitives so a refresh of the manual
  // list does not recompute it.
  const sliceWindow = useMemo(() => {
    if (!manualKey || citedPage === null) return null;
    const start = Math.max(1, citedPage - SLICE_PAGES_BEFORE);
    const end = Math.min(pageCount, citedPage + SLICE_PAGES_AFTER);
    return start <= end ? { start, end } : null;
  }, [manualKey, pageCount, citedPage]);

  const sliceLabel = sliceWindow
    ? sliceWindow.start === sliceWindow.end
      ? `Pg. ${sliceWindow.start}`
      : `Pg. ${sliceWindow.start}-${sliceWindow.end}`
    : "";

  useEffect(() => {
    if (!manualKey || !sliceWindow) {
      setSlice(null);
      return;
    }
    const { start, end } = sliceWindow;

    let cancelled = false;
    setError(null);
    const key = `${manualKey}:${start}-${end}`;
    loadSliceBytes(manualKey, start, end)
      .then((buffer) => {
        if (cancelled) return;
        // A window that is already open keeps its document: react-pdf reloads
        // on a new `file` object, and a reload of a window whose pages are
        // mounted is unsafe.
        setSlice((current) =>
          current?.key === key
            ? current
            : {
                key,
                manualId: manualKey,
                pages: Array.from(
                  { length: end - start + 1 },
                  (_, index) => start + index,
                ),
                data: buffer,
              },
        );
      })
      .catch((err) => {
        if (!cancelled) {
          setError(err instanceof Error ? err.message : "Could not load pages");
        }
      });
    return () => {
      cancelled = true;
    };
  }, [manualKey, sliceWindow]);

  // Hides the pages of another manual while the replacement window loads.
  const shownSlice = slice && slice.manualId === manualKey ? slice : null;

  // A slice opens at the cited page. The buffer holds pages before it, so the
  // pane scrolls past them (DECISIONS V1).
  const alignCited = useCallback(() => {
    const container = scrollRef.current;
    const target = citedRef.current;
    if (!container || !target) return;
    const delta =
      target.getBoundingClientRect().top - container.getBoundingClientRect().top;
    if (delta !== 0) container.scrollTop += delta;
  }, [scrollRef]);

  // The whole manual loads only when the reader asks for it (DECISIONS V2).
  useEffect(() => {
    if (!wholeRequested || !manualKey || pageCount === 0) {
      // A dismissed document is dropped, so a stale window never reappears
      // while its replacement loads.
      setWhole(null);
      return;
    }
    let cancelled = false;
    setWholeError(null);
    const key = `whole:${manualKey}`;
    loadWholeManualBytes(manualKey)
      .then((buffer) => {
        if (cancelled) return;
        // Keep an open document: react-pdf reloads on a new `file` object, and
        // a reload while its pages are mounted is unsafe.
        setWhole((current) =>
          current?.key === key
            ? current
            : {
                key,
                manualId: manualKey,
                pages: Array.from(
                  { length: pageCount },
                  (_, index) => index + 1,
                ),
                data: buffer,
              },
        );
      })
      .catch((err) => {
        if (!cancelled) {
          setWholeError(
            err instanceof Error ? err.message : "Could not load the manual",
          );
        }
      });
    return () => {
      cancelled = true;
    };
  }, [wholeRequested, manualKey, pageCount]);

  const shownWhole = whole && whole.manualId === manualKey ? whole : null;

  // A document that is not the slice opens at its top; the slice moves on to
  // the cited page.
  const shownKey = shownSlice?.key ?? shownWhole?.key ?? null;

  useEffect(() => {
    if (!shownKey) return;
    const container = scrollRef.current;
    if (!container) return;
    container.scrollTop = 0;
    alignCited();
    const frame = requestAnimationFrame(alignCited);
    // The pages above the cited one swap a placeholder for a rendered page,
    // which shifts the layout, so settle once more.
    const timer = setTimeout(alignCited, 350);
    return () => {
      cancelAnimationFrame(frame);
      clearTimeout(timer);
    };
  }, [shownKey, alignCited]);

  // A PDF is on screen whenever a citation is showing or the whole manual is
  // open. The floating X dismisses it without closing the pane.
  const viewingPdf = citedPage !== null || wholeRequested;

  const closePdf = () => {
    if (citedPage !== null) {
      clearCitation();
    } else {
      setWholeRequested(false);
    }
  };

  // Dragging the left edge sets the chat/pane split. The pane grows past the
  // chat's minimum width by hiding the chat and filling the row, and a short
  // pull back brings the chat home (DECISIONS V4). The keyboard nudges the same
  // split, so the handle needs no pointer.
  const dragStart = useRef<{ x: number; width: number } | null>(null);

  // The width a drag or a key press works from. A hidden chat fills the row, so
  // its drag resumes from the width the pane had before it collapsed.
  const paneBasis = () =>
    chatHidden
      ? clampVisiblePaneWidth(paneWidth, rowWidth)
      : paneRef.current?.getBoundingClientRect().width ?? paneWidth;

  const showChat = () => {
    setChatHidden(false);
    setPaneWidth(clampVisiblePaneWidth(paneWidth, rowWidth));
  };

  const nudgePane = (delta: number) => {
    const wanted = paneBasis() + delta;
    if (rowWidth > 0 && wanted > visiblePaneMax(rowWidth)) {
      setChatHidden(true);
      return;
    }
    setChatHidden(false);
    setPaneWidth(clampVisiblePaneWidth(wanted, rowWidth));
  };

  const onResizePointerDown = (event: React.PointerEvent<HTMLDivElement>) => {
    event.currentTarget.setPointerCapture(event.pointerId);
    dragStart.current = { x: event.clientX, width: paneBasis() };
  };

  const onResizePointerMove = (event: React.PointerEvent<HTMLDivElement>) => {
    const start = dragStart.current;
    if (!start) return;
    const travelled = event.clientX - start.x;

    if (chatHidden) {
      // A short pull right returns the chat, so restoring it takes little
      // travel rather than the width the pane took from it.
      if (travelled < CHAT_RESTORE_TRAVEL) return;
      setChatHidden(false);
      setPaneWidth(clampVisiblePaneWidth(start.width - travelled, rowWidth));
      return;
    }

    const wanted = start.width - travelled;
    if (rowWidth > 0 && wanted > visiblePaneMax(rowWidth)) {
      setChatHidden(true);
      return;
    }
    if (wanted <= PANE_WIDTH_MIN - VIEWER_CLOSE_TRAVEL) {
      dragStart.current = null;
      close();
      return;
    }
    setPaneWidth(clampVisiblePaneWidth(wanted, rowWidth));
  };

  const onResizePointerUp = (event: React.PointerEvent<HTMLDivElement>) => {
    dragStart.current = null;
    event.currentTarget.releasePointerCapture(event.pointerId);
  };

  const onResizeKeyDown = (event: React.KeyboardEvent<HTMLDivElement>) => {
    const step = event.shiftKey ? 96 : 24;
    if (event.key === "ArrowLeft") {
      if (chatHidden) return;
      nudgePane(step);
    } else if (event.key === "ArrowRight") {
      if (chatHidden) showChat();
      else nudgePane(-step);
    } else {
      return;
    }
    event.preventDefault();
  };

  return (
    <aside
      ref={paneRef}
      aria-label="Manual viewer"
      style={
        isMobile || chatHidden
          ? undefined
          : { width: clampVisiblePaneWidth(paneWidth, rowWidth) }
      }
      className={cn(
        "bg-card border-border relative flex flex-col lg:border-l",
        isMobile || chatHidden ? "flex-1" : "shrink-0",
      )}
    >
      <div
        role="separator"
        aria-orientation="vertical"
        aria-label="Resize manual viewer"
        tabIndex={0}
        onPointerDown={onResizePointerDown}
        onPointerMove={onResizePointerMove}
        onPointerUp={onResizePointerUp}
        onKeyDown={onResizeKeyDown}
        className="hover:bg-primary/40 focus-visible:bg-primary/40 absolute top-0 left-0 z-20 h-full w-1.5 -translate-x-1/2 cursor-col-resize touch-none select-none hidden lg:block"
      />
      <header className="border-border flex items-center justify-between gap-2 border-b px-3 py-2">
        <div className="flex min-w-0 items-center gap-2">
          <BookOpenIcon className="text-primary size-4 shrink-0" />
          <h2 className="shrink-0 text-sm font-semibold">Manual viewer</h2>
          {citedPage !== null && manual ? (
            <span className="text-muted-foreground min-w-0 truncate text-sm">
              {manual.display_name}, {sliceLabel}
            </span>
          ) : (
            <Select
              value={manualId ?? undefined}
              items={manuals.map((item) => ({
                value: item.manual_id,
                label: item.display_name,
              }))}
              onValueChange={(value) => {
                if (value) selectManual(value);
              }}
            >
              <SelectTrigger
                aria-label="Manual selector"
                className="w-40"
                disabled={manuals.length === 0}
              >
                <SelectValue placeholder="Pick a manual" />
              </SelectTrigger>
              <SelectContent className="w-72">
                {manuals.map((item) => (
                  <SelectItem key={item.manual_id} value={item.manual_id}>
                    <span className="block truncate">{item.display_name}</span>
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          )}
        </div>
        <Tooltip>
          <TooltipTrigger
            render={
              <Button
                variant="ghost"
                size="icon-sm"
                aria-label="Close manual viewer"
                onClick={close}
              />
            }
          >
            <XIcon />
          </TooltipTrigger>
          <TooltipContent>Close Manual Viewer</TooltipContent>
        </Tooltip>
      </header>

      {viewingPdf && (
        <div className="absolute top-12 right-2 z-10">
          <Tooltip>
            <TooltipTrigger
              render={
                <Button
                  variant="secondary"
                  size="icon-sm"
                  aria-label="Close PDF"
                  onClick={closePdf}
                />
              }
            >
              <XIcon />
            </TooltipTrigger>
            <TooltipContent>Close PDF</TooltipContent>
          </Tooltip>
        </div>
      )}

      {viewingPdf && (
        <div className="bg-card/95 border-border absolute right-2 bottom-2 z-10 flex items-center gap-1 rounded-md border p-1 shadow-sm">
          <Button
            variant="ghost"
            size="icon-sm"
            aria-label="Zoom out"
            disabled={zoom <= ZOOM_MIN}
            onClick={() => stepZoom(-ZOOM_STEP)}
          >
            <ZoomOutIcon />
          </Button>
          <button
            type="button"
            aria-label="Reset zoom"
            onClick={() => setZoom(1)}
            className="text-muted-foreground min-w-10 text-center text-xs tabular-nums"
          >
            {Math.round(zoom * 100)}%
          </button>
          <Button
            variant="ghost"
            size="icon-sm"
            aria-label="Zoom in"
            disabled={zoom >= ZOOM_MAX}
            onClick={() => stepZoom(ZOOM_STEP)}
          >
            <ZoomInIcon />
          </Button>
        </div>
      )}

      <div ref={scrollRef} className="min-h-0 flex-1 overflow-auto p-3">
        {!manual && manualsLoading && (
          <div role="status" aria-busy="true" className="flex flex-col gap-2">
            <span className="sr-only">Loading manuals</span>
            <PageSkeleton className="max-h-[70vh]" />
            <SlowHint />
          </div>
        )}

        {!manual && !manualsLoading && manualsError && (
          <EmptyState>
            <p className="text-sm font-medium text-destructive">
              Could not load manuals
            </p>
            <p className="text-muted-foreground max-w-xs text-sm">
              {manualsError}
            </p>
            <Button
              type="button"
              variant="outline"
              size="sm"
              className="mt-1"
              onClick={reloadManuals}
            >
              Retry
            </Button>
          </EmptyState>
        )}

        {!manual && !manualsLoading && !manualsError && (
          <EmptyState>
            <p className="text-sm font-medium">No manual to show</p>
            <p className="text-muted-foreground max-w-xs text-sm">
              Upload a manual and finish its ingest to view pages here.
            </p>
          </EmptyState>
        )}

        {manual && citedPage === null && !wholeRequested && (
          <EmptyState>
            <p className="text-sm font-medium">Cited pages load here</p>
            <p className="text-muted-foreground max-w-xs text-sm">
              Click a [Page N] badge in the chat to open that page in this pane.
            </p>
            <Tooltip>
              <TooltipTrigger
                render={
                  <Button
                    variant="outline"
                    size="sm"
                    className="mt-1"
                    onClick={() => setWholeRequested(true)}
                  />
                }
              >
                <BookOpenIcon /> View whole manual
              </TooltipTrigger>
              <TooltipContent>Whole manual may be slow to load</TooltipContent>
            </Tooltip>
          </EmptyState>
        )}

        {manual && citedPage === null && wholeRequested && wholeError && (
          <EmptyState>
            <p className="text-sm font-medium text-destructive">
              Could not load the manual
            </p>
            <p className="text-muted-foreground max-w-xs text-sm">
              {wholeError}
            </p>
          </EmptyState>
        )}

        {manual &&
          citedPage === null &&
          wholeRequested &&
          !wholeError &&
          (!shownWhole || containerWidth === 0) && (
            <Loader label="Loading manual…" />
          )}

        {manual &&
          citedPage === null &&
          wholeRequested &&
          shownWhole &&
          containerWidth > 0 && (
            <>
              <p className="text-muted-foreground mb-2 text-xs">
                {manual.display_name} · {pageCount} pages
              </p>
              <PageList
                doc={shownWhole}
                width={pageWidth}
                citedPage={null}
                root={scrollRef}
              />
            </>
          )}

        {manual && citedPage !== null && error && (
          <EmptyState>
            <p className="text-sm font-medium text-destructive">
              Could not load the page
            </p>
            <p className="text-muted-foreground max-w-xs text-sm">{error}</p>
          </EmptyState>
        )}

        {manual && citedPage !== null && !error && !sliceWindow && (
          <EmptyState>
            <p className="text-sm font-medium">
              Page {citedPage} is not in this manual
            </p>
            <p className="text-muted-foreground max-w-xs text-sm">
              {manual.display_name} has {pageCount} pages. Pick the manual the
              citation came from, or open the whole manual.
            </p>
          </EmptyState>
        )}

        {manual &&
          citedPage !== null &&
          !error &&
          sliceWindow &&
          (!shownSlice || containerWidth === 0) && (
            <Loader label="Loading pages…" />
          )}

        {manual && citedPage !== null && shownSlice && containerWidth > 0 && (
          <>
            <p className="text-muted-foreground mb-2 text-xs">
              Page {citedPage} of {pageCount}
            </p>
            <PageList
              doc={shownSlice}
              width={pageWidth}
              citedPage={citedPage}
              root={scrollRef}
              citedRef={citedRef}
              onReady={alignCited}
            />
          </>
        )}
      </div>
    </aside>
  );
}