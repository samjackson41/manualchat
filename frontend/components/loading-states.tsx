"use client";

import { Loader2Icon } from "lucide-react";
import { useEffect, useState } from "react";
import { Skeleton } from "@/components/ui/skeleton";
import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";
import { SLOW_HINT_MS } from "@/lib/load-state";

// The shapes every loading list uses. They mirror the rows each surface draws,
// so the space the list will take is taken before the data arrives and nothing
// jumps when it does.

type SkeletonRowProps = {
  className?: string;
};

/** One vehicle list row. */
export function VehicleRowSkeleton({ className }: SkeletonRowProps) {
  return (
    <Skeleton
      aria-hidden="true"
      className={cn("h-3.5 w-full motion-reduce:animate-none", className)}
    />
  );
}

/** A manual row: an icon chip, a title line, and a shorter detail line. */
export function ManualRowSkeleton({ className }: SkeletonRowProps) {
  return (
    <div
      aria-hidden="true"
      className={cn("flex items-center gap-3 rounded-md border p-2", className)}
    >
      <Skeleton className="size-8 shrink-0 rounded motion-reduce:animate-none" />
      <div className="min-w-0 flex-1 space-y-1.5">
        <Skeleton className="h-3.5 w-2/3 motion-reduce:animate-none" />
        <Skeleton className="h-3 w-2/5 motion-reduce:animate-none" />
      </div>
    </div>
  );
}

/** A PDF page block at the pane's aspect ratio. */
export function PageSkeleton({ className }: SkeletonRowProps) {
  return (
    <Skeleton
      aria-hidden="true"
      className={cn(
        "w-full rounded-md motion-reduce:animate-none",
        "aspect-[8.5/11]",
        className,
      )}
    />
  );
}

/**
 * A spinner with a label, plus an honest hint once a wait runs long.
 *
 * `role="status"` announces the label to a screen reader, so the wait is not a
 * silent blank for a reader who cannot see the spinner.
 */
export function LoadingLabel({ label }: { label: string }) {
  const slow = useSlowHint();
  return (
    <div
      role="status"
      className="text-muted-foreground flex items-center justify-center gap-2 text-sm"
    >
      <Loader2Icon className="size-4 animate-spin motion-reduce:animate-none" />
      <span>{label}</span>
      {slow && (
        <span className="text-muted-foreground/80 text-xs">
          (still starting up)
        </span>
      )}
    </div>
  );
}

/**
 * True once a load has been in flight longer than a healthy one takes. A cold
 * start is the normal cause; the hint says so instead of spinning forever.
 */
export function useSlowHint(): boolean {
  const [slow, setSlow] = useState(false);
  useEffect(() => {
    setSlow(false);
    const timer = setTimeout(() => setSlow(true), SLOW_HINT_MS);
    return () => clearTimeout(timer);
  }, []);
  return slow;
}

/**
 * A failed load, said plainly, with one way out: try again.
 *
 * This is the state that used to be a bare `.catch(() => {})`. An empty list
 * after a failure is indistinguishable from a real empty list, so the failure
 * gets its own message and its own control.
 */
export function LoadError({
  message,
  onRetry,
  retrying = false,
  compact = false,
}: {
  message: string;
  onRetry: () => void;
  retrying?: boolean;
  compact?: boolean;
}) {
  return (
    <div
      role="alert"
      className={cn(
        "border-border bg-muted/40 flex flex-col items-center gap-2 rounded-lg border border-dashed p-3 text-center",
        compact ? "text-xs" : "text-sm",
      )}
    >
      <p className="text-destructive font-medium">{message}</p>
      <Button
        type="button"
        variant="outline"
        size={compact ? "xs" : "sm"}
        onClick={onRetry}
        disabled={retrying}
      >
        {retrying && <Loader2Icon className="animate-spin motion-reduce:animate-none" />}
        {retrying ? "Retrying…" : "Retry"}
      </Button>
    </div>
  );
}
