"use client";

import dynamic from "next/dynamic";
import { useEffect, useState, type FormEvent } from "react";
import { Thread } from "@/components/assistant-ui/elements/thread.aui";
import { ThreadList } from "@/components/assistant-ui/elements/thread-list.aui";
import { MobileNav, type MobilePanel } from "@/components/mobile-nav";
import { TopBar } from "@/components/top-bar";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { cn } from "@/lib/utils";
import {
  LoadingLabel,
  LoadError,
  ManualRowSkeleton,
  VehicleRowSkeleton,
  useSlowHint,
} from "@/components/loading-states";
import { Skeleton } from "@/components/ui/skeleton";
import type { Vehicle } from "@/lib/api";
import { useViewer } from "./viewer-runtime";
import { useVehicles } from "./vehicle-runtime";

// pdf.js and react-pdf are about 1.4 MB of the initial load and the reader
// needs them only for the manual pane. Load that pane on first open so the
// chat renders fast on a phone; the fallback holds the pane's place.
const ManualViewerPanel = dynamic(
  () => import("@/components/manual-viewer").then((m) => m.ManualViewerPanel),
  {
    ssr: false,
    loading: () => (
      <div
        aria-label="Manual viewer"
        aria-busy="true"
        className="bg-card border-border flex min-h-0 flex-1 flex-col lg:border-l"
      />
    ),
  },
);

export default function Home() {
  const {
    open: viewerOpen,
    toggle: onToggleViewer,
    chatHidden,
  } = useViewer();
  const {
    vehicles,
    activeVehicleId,
    loading: vehiclesLoading,
    error: vehiclesError,
    reloadVehicles,
    selectVehicle,
    addVehicle,
  } = useVehicles();
  const activeVehicleName = vehicles.find(
    (v) => v.vehicle_id === activeVehicleId,
  )?.display_name;

  // Below the `lg` breakpoint the three columns become three fullscreen
  // panels; `panel` says which one shows. Desktop ignores it.
  const [panel, setPanel] = useState<MobilePanel>("chat");

  // Opening the viewer (a citation or the Manual tab) jumps to it; closing it
  // returns to the chat.
  useEffect(() => {
    if (viewerOpen) setPanel("viewer");
  }, [viewerOpen]);

  useEffect(() => {
    if (!viewerOpen && panel === "viewer") setPanel("chat");
  }, [viewerOpen, panel]);

  const selectPanel = (next: MobilePanel) => {
    // Jumping to Chat or History closes the viewer, so a fullscreen viewer
    // never sits beside the chat; opening Manual opens it if needed.
    if (next === "viewer") {
      if (!viewerOpen) onToggleViewer();
    } else if (viewerOpen) {
      onToggleViewer();
    }
    setPanel(next);
  };

  // The shell needs a vehicle to scope the chat and the history to. While that
  // loads, and if it fails, the page says so instead of rendering empty
  // sections that look like an account with no data.
  if (vehiclesLoading || vehiclesError) {
    return (
      <main className="flex h-dvh flex-col">
        <TopBar viewerOpen={false} onToggleViewer={onToggleViewer} />
        <AppShellState
          loading={vehiclesLoading}
          error={vehiclesError}
          onRetry={reloadVehicles}
        />
        <MobileNav panel={panel} onSelect={selectPanel} />
      </main>
    );
  }

  // Loaded, and there really are no vehicles. This is a real empty state, so it
  // offers the one action that resolves it.
  if (vehicles.length === 0) {
    return (
      <main className="flex h-dvh flex-col">
        <TopBar viewerOpen={false} onToggleViewer={onToggleViewer} />
        <div className="flex min-h-0 flex-1 items-center justify-center p-6">
          <div className="w-full max-w-md">
            <NoVehiclesState
              onAdded={(vehicle) => selectVehicle(vehicle.vehicle_id)}
              addVehicle={addVehicle}
            />
          </div>
        </div>
        <MobileNav panel={panel} onSelect={selectPanel} />
      </main>
    );
  }

  return (
    <main className="flex h-dvh flex-col">
      <TopBar viewerOpen={viewerOpen} onToggleViewer={onToggleViewer} />

      <div className="flex min-h-0 flex-1 pr-[env(safe-area-inset-right)] pl-[env(safe-area-inset-left)]">
        <aside
          className={cn(
            "bg-sidebar border-sidebar-border flex-col border-r",
            "lg:flex lg:w-64 lg:shrink-0",
            panel === "history" ? "flex w-full" : "hidden",
          )}
        >
          <div className="text-muted-foreground border-sidebar-border border-b px-2.5 py-2 text-xs font-medium">
            {activeVehicleName
              ? `${activeVehicleName} Chat History`
              : "Chat History"}
          </div>
          <div className="min-h-0 flex-1 overflow-y-auto px-2 pt-2 pb-2">
            <ThreadList onActivate={() => setPanel("chat")} />
          </div>
        </aside>

        <section
          className={cn(
            "flex min-h-0 min-w-0 flex-1",
            panel === "history" && "hidden lg:flex",
          )}
        >
          <div
            className={cn(
              "min-h-0 min-w-0 flex-1",
              panel === "chat" ? "block" : "hidden",
              chatHidden ? "lg:hidden" : "lg:block",
            )}
          >
            <Thread />
          </div>
          {viewerOpen && <ManualViewerPanel />}
        </section>
      </div>

      <MobileNav panel={panel} onSelect={selectPanel} />
    </main>
  );
}

// The page before any vehicle is available. It holds the sidebar width and the
// chat column, so the first real paint does not shift the layout.
function AppShellState({
  loading,
  error,
  onRetry,
}: {
  loading: boolean;
  error: string | null;
  onRetry: () => void;
}) {
  return (
    <div className="flex min-h-0 flex-1 pr-[env(safe-area-inset-right)] pl-[env(safe-area-inset-left)]">
      <aside className="bg-sidebar border-sidebar-border hidden flex-col border-r lg:flex lg:w-64 lg:shrink-0">
        <div className="text-muted-foreground border-sidebar-border border-b px-2.5 py-2 text-xs font-medium">
          Chat History
        </div>
        <div className="flex min-h-0 flex-1 flex-col gap-0.5 overflow-hidden px-2 pt-2 pb-2">
          {Array.from({ length: 6 }, (_, i) => (
            <div key={i} className="flex h-8 items-center px-2.5">
              <VehicleRowSkeleton className="w-4/5" />
            </div>
          ))}
        </div>
      </aside>

      <section className="flex min-h-0 min-w-0 flex-1 items-center justify-center p-6">
        {loading ? (
          <div
            role="status"
            aria-busy="true"
            className="w-full max-w-md space-y-3"
          >
            <span className="sr-only">Loading vehicles</span>
            <Skeleton className="h-5 w-2/5 motion-reduce:animate-none" />
            <ManualRowSkeleton />
            <ManualRowSkeleton />
            <LoadingLabel label="Loading vehicles" />
            <SlowHint />
          </div>
        ) : (
          <div className="w-full max-w-md">
            <LoadError
              message={error ?? "Could not load vehicles"}
              onRetry={onRetry}
            />
          </div>
        )}
      </section>
    </div>
  );
}

// The first load after idle is the slow one; saying so stops a spinner from
// looking like a hang.
function SlowHint() {
  const slow = useSlowHint();
  if (!slow) return null;
  return (
    <p className="text-muted-foreground pt-1 text-center text-sm">
      Still starting up. The first request after idle loads the models.
    </p>
  );
}

// No vehicles loaded and none exist. The chat and the viewer both need one, so
// this state asks for the action that creates the first.
function NoVehiclesState({
  onAdded,
  addVehicle,
}: {
  onAdded: (vehicle: Vehicle) => void;
  addVehicle: (displayName: string) => Promise<Vehicle>;
}) {
  const [name, setName] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function submit(event: FormEvent) {
    event.preventDefault();
    const trimmed = name.trim();
    if (!trimmed) return;
    setBusy(true);
    setError(null);
    try {
      onAdded(await addVehicle(trimmed));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not add vehicle");
      setBusy(false);
    }
  }

  return (
    <form onSubmit={submit} className="flex flex-col items-center gap-3 text-center">
      <p className="text-sm font-medium">No vehicles yet</p>
      <p className="text-muted-foreground text-sm">
        Add a vehicle to scope the chat and the manuals to it.
      </p>
      <div className="flex w-full items-center gap-2">
        <Input
          value={name}
          onChange={(event) => setName(event.target.value)}
          placeholder="e.g. 2023 Civic"
          aria-label="New vehicle name"
        />
        <Button type="submit" disabled={busy || !name.trim()}>
          Add
        </Button>
      </div>
      {error && <p className="text-destructive text-sm">{error}</p>}
    </form>
  );
}
