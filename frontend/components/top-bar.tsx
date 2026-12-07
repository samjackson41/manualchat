"use client";

import Image from "next/image";
import { BookOpenIcon } from "lucide-react";
import logo from "@/assets/manualchat-logo.svg";
import { useModelSelection } from "@/app/chat-runtime";
import { Button } from "@/components/ui/button";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { ManualUpload } from "@/components/manual-upload";
import { ThemeToggle } from "@/components/theme-toggle";
import { VehicleSelector } from "@/components/vehicle-selector";
import { APP_COMMIT, APP_VERSION } from "@/lib/version";

export function TopBar({
  viewerOpen,
  onToggleViewer,
}: {
  viewerOpen: boolean;
  onToggleViewer: () => void;
}) {
  const { models, model, setModel } = useModelSelection();

  return (
    <header className="bg-topbar border-border flex flex-col border-b pt-[env(safe-area-inset-top)] pr-[env(safe-area-inset-right)] pl-[env(safe-area-inset-left)]">
      <div className="flex items-center justify-between gap-2 px-3 py-2.5 sm:gap-3 sm:px-4">
        <div className="flex min-w-0 flex-1 items-center gap-2 sm:gap-3">
          <Image
            src={logo}
            alt="ManualChat"
            width={32}
            height={32}
            unoptimized
            className="size-8 shrink-0"
          />
          <VehicleSelector />
        </div>

        <div className="flex shrink-0 items-center gap-2">
          <ManualUpload />
          <Button
            variant={viewerOpen ? "secondary" : "outline"}
            aria-pressed={viewerOpen}
            onClick={onToggleViewer}
            className="hidden lg:inline-flex"
          >
            <BookOpenIcon /> Manual viewer
          </Button>
          <div className="hidden lg:block">
            <Select
              value={model}
              items={models.map((option) => ({
                value: option.id,
                label: option.label,
              }))}
              onValueChange={(value) => {
                if (value) setModel(value);
              }}
            >
              <SelectTrigger aria-label="Model selector" className="w-44">
                <SelectValue placeholder="Pick a model" />
              </SelectTrigger>
              <SelectContent>
                {models.map((option) => (
                  <SelectItem key={option.id} value={option.id}>
                    <span className="block truncate">{option.label}</span>
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </div>
          <ThemeToggle />
        </div>
      </div>
      <div
        aria-hidden="true"
        className="from-primary via-primary/40 h-0.5 bg-linear-to-r to-transparent"
      />
      {/* Which build is serving this page. Short SHA, so a screenshot can be
          matched to a revision without opening Cloud Run. */}
      <p
        className="text-muted-foreground px-4 pb-1 text-right text-[10px] tabular-nums select-text"
        title={`version ${APP_VERSION}`}
      >
        v{APP_VERSION}
        {APP_COMMIT && APP_COMMIT !== "dev"
          ? ` · ${APP_COMMIT.slice(0, 7)}`
          : ""}
      </p>
    </header>
  );
}
