"use client";

// Backup of the pre-redesign app launcher (2026-10-13). Nothing imports this
// folder. To revert, point the two imports in app/(dashboard)/apps/page.tsx at
// @/components/app-launcher-legacy/ instead of @/components/app-launcher/.

import { useState, useEffect, useMemo } from "react";
import Link from "next/link";
import { LayoutGrid, LayoutList } from "lucide-react";
import { AppSearch } from "@/components/app-launcher-legacy/AppSearch";
import { AppGrid } from "@/components/app-launcher-legacy/AppGrid";
import { ALL_APPS, type AppModule } from "@/lib/apps-registry";
import { cn } from "@/lib/utils";

type ViewMode = "grid" | "list";

const RECENT_KEY = "kamilora_recent_apps";
const MAX_RECENT = 6;

function readRecentIds(): string[] {
  try {
    return JSON.parse(localStorage.getItem(RECENT_KEY) ?? "[]");
  } catch {
    return [];
  }
}

type AppLauncherClientProps = {
  apps: AppModule[];
  userName?: string;
  currentAppId?: string;
};

export function AppLauncherClient({
  apps: accessibleApps,
  userName,
  currentAppId,
}: AppLauncherClientProps) {
  const [search, setSearch] = useState("");
  const [recentIds, setRecentIds] = useState<string[]>(() => {
    if (typeof window === "undefined") return [];
    return readRecentIds();
  });
  const [viewMode, setViewMode] = useState<ViewMode>(() => {
    if (typeof window === "undefined") return "grid";
    try {
      return (localStorage.getItem("kamilora_app_view") as ViewMode) ?? "grid";
    } catch {
      return "grid";
    }
  });

  useEffect(() => {
    const handleStorage = () => setRecentIds(readRecentIds());
    window.addEventListener("storage", handleStorage);
    return () => window.removeEventListener("storage", handleStorage);
  }, []);

  function handleSetViewMode(mode: ViewMode) {
    setViewMode(mode);
    try { localStorage.setItem("kamilora_app_view", mode); } catch {}
  }

  const filteredApps = useMemo(() => {
    const q = search.toLowerCase().trim();
    const matched = q
      ? accessibleApps.filter(
          (app) =>
            app.name.toLowerCase().includes(q) ||
            app.description.toLowerCase().includes(q) ||
            app.tags.some((t) => t.includes(q))
        )
      : accessibleApps;
    return [...matched].sort((a, b) => a.name.localeCompare(b.name));
  }, [search, accessibleApps]);

  const recentApps = useMemo(() => {
    const appMap = new Map(ALL_APPS.map((a) => [a.id, a]));
    return recentIds
      .map((id) => appMap.get(id))
      .filter((a): a is AppModule =>
        Boolean(a) && accessibleApps.some((acc) => acc.id === a!.id)
      );
  }, [recentIds, accessibleApps]);

  // Navigation itself is handled by each tile's own <Link href> (AppGrid/AppCard) —
  // this only records "recent apps". It used to also call router.push(app.href),
  // racing the Link's own navigation; harmless for a plain destination, but for
  // an href that itself resolves through a redirect (e.g. /sop-tracker ->
  // /sop-tracker/documents) the duplicate push could interrupt the in-flight
  // redirect and land back on this page.
  function handleAppClick(appId: string) {
    const next = [appId, ...readRecentIds().filter((id) => id !== appId)].slice(0, MAX_RECENT);
    localStorage.setItem(RECENT_KEY, JSON.stringify(next));
    setRecentIds(next);
  }

  const firstName = userName?.split(" ")[0] ?? "there";

  return (
    <div className="min-h-screen bg-background">
      <div className="max-w-screen-xl mx-auto px-4 py-4 sm:py-8">
      {/* ── Page header ─────────────────────────────────────────── */}
      <div className="flex flex-col gap-3 sm:flex-row sm:items-start sm:justify-between mb-4 sm:mb-8">
        <div>
          <h1 className="text-3xl font-bold tracking-tight text-foreground">
            Applications
          </h1>
          <p className="mt-1 text-sm text-muted-foreground">
            Welcome back,{" "}
            <span className="text-foreground font-medium">{firstName}</span>.
            Select an app to continue.
          </p>
        </div>

        <div className="flex items-center gap-2">
          <div className="flex items-center rounded-lg border border-border bg-muted/40 p-1">
            {(["grid", "list"] as ViewMode[]).map((mode) => {
              const Icon = mode === "grid" ? LayoutGrid : LayoutList;
              return ( 
                <button
                  key={mode}
                  onClick={() => handleSetViewMode(mode)} 
                  aria-label={`${mode} view`}
                  className={cn(
                    "rounded-md p-1.5 transition-colors cursor-pointer",
                    viewMode === mode
                      ? "bg-card text-foreground shadow-sm"
                      : "text-muted-foreground hover:text-foreground"
                  )}
                >
                  <Icon className="size-4" />
                </button>
              );
            })}
          </div>
          <AppSearch
            value={search}
            onChange={setSearch}
            resultCount={filteredApps.length}
          />
        </div>
      </div>

      {/* ── Recently visited ─────────────────────────────────────── */}
      {recentApps.length > 0 && !search && (
        <section className="mb-4 sm:mb-8" aria-label="Recently visited">
          <h2 className="text-xs font-semibold uppercase tracking-widest text-muted-foreground mb-3">
            Recently Visited
          </h2>
          <div className="flex gap-2 overflow-x-auto pb-1">
            {recentApps.map((app) => {
              const Icon = app.icon;
              return (
                <Link
                  key={app.id}
                  href={app.href}
                  onClick={() => handleAppClick(app.id)}
                  className={cn(
                    "flex items-center gap-2 px-3 py-2 rounded-lg border border-border",
                    "bg-card hover:bg-primary/5 dark:hover:bg-primary/8 hover:border-primary/40",
                    "text-sm font-medium text-foreground whitespace-nowrap cursor-pointer",
                    "transition-all duration-150 focus-visible:outline-none",
                    "focus-visible:ring-1 focus-visible:ring-primary/50"
                  )}
                >
                  <Icon className="size-4 text-primary" aria-hidden />
                  {app.name}
                </Link>
              );
            })}
          </div>
        </section>
      )}

      {/* ── App grid ─────────────────────────────────────────────── */}
      <AppGrid
        apps={filteredApps}
        currentAppId={currentAppId}
        searchQuery={search}
        onClearSearch={() => setSearch("")}
        onAppClick={handleAppClick}
        viewMode={viewMode}
      />

      {/* ── Footer note ──────────────────────────────────────────── */}
      <p className="mt-8 sm:mt-12 text-center text-xs text-muted-foreground/50">
        Contact your administrator to request access to additional modules.
      </p>
      </div>
    </div>
  );
}
