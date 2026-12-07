"use client";

import { BookOpenIcon, HistoryIcon, MessageCircleIcon } from "lucide-react";

import { cn } from "@/lib/utils";

export type MobilePanel = "history" | "chat" | "viewer";

const ITEMS = [
  { id: "history", label: "History", Icon: HistoryIcon },
  { id: "chat", label: "Chat", Icon: MessageCircleIcon },
  { id: "viewer", label: "Manual", Icon: BookOpenIcon },
] as const;

export function MobileNav({
  panel,
  onSelect,
}: {
  panel: MobilePanel;
  onSelect: (panel: MobilePanel) => void;
}) {
  return (
    <nav
      aria-label="Primary"
      className="bg-topbar border-border flex shrink-0 border-t pr-[env(safe-area-inset-right)] pb-[env(safe-area-inset-bottom)] pl-[env(safe-area-inset-left)] lg:hidden"
    >
      {ITEMS.map(({ id, label, Icon }) => (
        <button
          key={id}
          type="button"
          aria-current={panel === id ? "page" : undefined}
          onClick={() => onSelect(id)}
          className={cn(
            "flex min-h-16 flex-1 flex-col items-center justify-center gap-0.5 py-2 text-xs font-medium transition-colors",
            panel === id
              ? "text-primary"
              : "text-muted-foreground active:text-foreground",
          )}
        >
          <Icon className="size-5" aria-hidden />
          {label}
        </button>
      ))}
    </nav>
  );
}