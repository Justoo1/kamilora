"use client";

import Link from "next/link";
import { Ghost } from "lucide-react";
import { Button } from "@/components/ui/button";
import { AppCard } from "@/components/app-launcher-legacy/AppCard";
import { CATEGORIES, type AppModule } from "@/lib/apps-registry";
import { cn } from "@/lib/utils";

type AppGridProps = {
  apps: AppModule[];
  currentAppId?: string;
  searchQuery?: string;
  onClearSearch?: () => void;
  onAppClick: (appId: string) => void;
  viewMode?: "grid" | "list";
};

export function AppGrid({
  apps,
  currentAppId,
  searchQuery,
  onClearSearch,
  onAppClick,
  viewMode = "grid",
}: AppGridProps) {
  if (apps.length === 0) {
    return (
      <div className="flex flex-col items-center justify-center py-24 gap-4 text-center">
        <Ghost className="size-12 text-primary/30" />
        <div>
          <p className="text-sm font-semibold text-foreground">
            No apps match &ldquo;{searchQuery}&rdquo;
          </p>
          <p className="text-xs text-muted-foreground mt-1">
            Try a different keyword or browse all modules.
          </p>
        </div>
        <Button variant="ghost" size="sm" onClick={onClearSearch}>
          Clear search
        </Button>
      </div>
    );
  }

  if (viewMode === "list") {
    return (
      <div
        className="rounded-xl border border-border bg-card overflow-hidden"
        role="list"
        aria-label="Applications"
      >
        {apps.map((app, i) => {
          const Icon = app.icon;
          const isActive = app.id === currentAppId;
          return (
            <Link
              key={app.id}
              href={app.href}
              role="listitem"
              onClick={() => onAppClick(app.id)}
              className={cn(
                "flex items-center gap-3 px-4 py-3 border-b border-border last:border-0",
                "hover:bg-muted/20 transition-colors animate-fade-up"
              )}
              style={{ animationDelay: `${i * 20}ms` }}
            >
              <div
                className={cn(
                  "flex items-center justify-center size-9 rounded-lg shrink-0",
                  isActive ? "bg-primary" : "bg-primary/10"
                )}
              >
                <Icon
                  className={cn(
                    "size-4",
                    isActive ? "text-white" : "text-primary"
                  )}
                  aria-hidden
                />
              </div>
              <div className="flex-1 min-w-0">
                <p className="text-sm font-medium text-foreground truncate">
                  {app.name}
                </p>
                <p className="text-xs text-muted-foreground truncate">
                  {app.description}
                </p>
              </div>
              <span
                className={cn(
                  "text-[10px] font-medium shrink-0",
                  CATEGORIES[app.category].color
                )}
              >
                {CATEGORIES[app.category].label}
              </span>
            </Link>
          );
        })}
      </div>
    );
  }

  return (
    <div
      className="grid grid-cols-3 md:grid-cols-4 lg:grid-cols-6 xl:grid-cols-6 gap-2 sm:gap-3 justify-items-center"
      role="list"
      aria-label="Applications"
    >
      {apps.map((app, i) => (
        <div key={app.id} role="listitem">
          <AppCard
            app={app}
            isActive={app.id === currentAppId}
            index={i}
            onClick={() => onAppClick(app.id)}
          />
        </div>
      ))}
    </div>
  );
}
