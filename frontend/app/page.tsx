"use client";

import dynamic from "next/dynamic";
import { useEffect, useState } from "react";
import { Thread } from "@/components/assistant-ui/elements/thread.aui";
import { ThreadList } from "@/components/assistant-ui/elements/thread-list.aui";
import { MobileNav, type MobilePanel } from "@/components/mobile-nav";
import { TopBar } from "@/components/top-bar";
import { cn } from "@/lib/utils";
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
  const { vehicles, activeVehicleId } = useVehicles();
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