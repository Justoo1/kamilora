"use client";

import { AppCard } from "@/components/app-launcher/AppCard";
import { AppListRow } from "@/components/app-launcher/AppListRow";
import type { LauncherGroup } from "@/components/app-launcher/launcher-groups";
import type { AppModule } from "@/lib/apps-registry";

export type AppGroupSection = LauncherGroup & { apps: AppModule[] };

type AppGridProps = {
  groups: AppGroupSection[];
  currentAppId?: string;
  searchQuery?: string;
  onClearSearch?: () => void;
  onLaunch: (app: AppModule, e: React.MouseEvent<HTMLElement>) => void;
  viewMode?: "grid" | "list";
};

export function AppGrid({
  groups,
  currentAppId,
  searchQuery,
  onClearSearch,
  onLaunch,
  viewMode = "grid",
}: AppGridProps) {
  if (groups.length === 0) {
    return (
      <div className="flex flex-col items-center gap-2.5 py-20 text-center animate-launcher-fade">
        <p className="text-lg font-semibold text-foreground">
          {searchQuery ? <>No apps match &ldquo;{searchQuery}&rdquo;</> : "No apps in this category"}
        </p>
        {searchQuery && (
          <button
            type="button"
            onClick={onClearSearch}
            className="cursor-pointer text-sm text-primary underline underline-offset-3 hover:opacity-75"
          >
            Clear search
          </button>
        )}
      </div>
    );
  }

  // One running index across sections so the stagger flows top to bottom.
  const offsets = groups.map((_, gi) =>
    groups.slice(0, gi).reduce((n, g) => n + g.apps.length, 0),
  );
  const delayFor = (gi: number, ai: number) => Math.min((offsets[gi] + ai) * 22, 600);

  return (
    <div className="flex flex-col gap-9">
      {groups.map((group, gi) => (
        <section key={group.id} aria-label={group.name} className="flex flex-col gap-4">
          <div className="flex flex-wrap items-baseline gap-x-2.5 gap-y-0.5">
            <h3 className="text-[17px] font-semibold tracking-tight text-foreground">{group.name}</h3>
            <span className="text-[13px] text-muted-foreground">{group.blurb}</span>
          </div>

          {viewMode === "grid" ? (
            <div role="list" className="grid grid-cols-[repeat(auto-fill,5.125rem)] gap-3 sm:grid-cols-[repeat(auto-fill,6rem)]">
              {group.apps.map((app, ai) => (
                <div key={app.id} role="listitem" className="grid">
                  <AppCard
                    app={app}
                    isActive={app.id === currentAppId}
                    delayMs={delayFor(gi, ai)}
                    onLaunch={onLaunch}
                  />
                </div>
              ))}
            </div>
          ) : (
            <div role="list" className="grid grid-cols-1 gap-2.5 sm:grid-cols-[repeat(auto-fill,minmax(340px,1fr))]">
              {group.apps.map((app, ai) => (
                <div key={app.id} role="listitem" className="grid">
                  <AppListRow
                    app={app}
                    isActive={app.id === currentAppId}
                    delayMs={delayFor(gi, ai)}
                    onLaunch={onLaunch}
                  />
                </div>
              ))}
            </div>
          )}
        </section>
      ))}
    </div>
  );
}
