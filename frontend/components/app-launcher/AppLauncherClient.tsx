"use client";

import { useState, useEffect, useMemo } from "react";
import Link from "next/link";
import { LayoutGrid, List } from "lucide-react";

import { AppSearch } from "@/components/app-launcher/AppSearch";
import { AppGrid, type AppGroupSection } from "@/components/app-launcher/AppGrid";
import { CategoryTabs, type CategoryTab } from "@/components/app-launcher/CategoryTabs";
import { LaunchOverlay, type LaunchState } from "@/components/app-launcher/LaunchOverlay";
import { LAUNCHER_GROUPS, groupOf, launcherApps } from "@/components/app-launcher/launcher-groups";
import type { AppModule } from "@/lib/apps-registry";

import { cn } from "@/lib/utils";
import { PRODUCT_NAME } from "@/lib/product";

type ViewMode = "grid" | "list";

const RECENT_KEY = "kamilora_recent_apps";
const MAX_RECENT = 6;
// The overlay normally disappears with this page once the next route renders;
// this only stops it from sticking if navigation stalls or is cancelled.
const LAUNCH_OVERLAY_MAX_MS = 4000;

function readRecentIds(): string[] {
  try {
    return JSON.parse(localStorage.getItem(RECENT_KEY) ?? "[]");
  } catch {
    return [];
  }
}

function greetingFor(hour: number): string {
  if (hour < 12) return "Good morning";
  if (hour < 18) return "Good afternoon";
  return "Good evening";
}

function prefersReducedMotion(): boolean {
  return window.matchMedia?.("(prefers-reduced-motion: reduce)").matches ?? false;
}

type AppLauncherClientProps = {
  apps: AppModule[];
  userName?: string;
  currentAppId?: string;
  /** A line under the greeting, e.g. why only some apps are shown. */
  notice?: string;
  /** Something to do first, under the header (a new school's "Finish setting up"). */
  banner?: React.ReactNode;
};

export function AppLauncherClient({
  apps,
  userName,
  currentAppId,
  notice,
  banner,
}: AppLauncherClientProps) {
  const accessibleApps = useMemo(() => launcherApps(apps), [apps]);
  const [search, setSearch] = useState("");
  const [activeGroup, setActiveGroup] = useState<string>("all");
  const [launch, setLaunch] = useState<LaunchState | null>(null);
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

  // Coming back to this page from the bfcache must not show a stale overlay.
  useEffect(() => {
    const handlePageShow = () => setLaunch(null);
    window.addEventListener("pageshow", handlePageShow);
    return () => window.removeEventListener("pageshow", handlePageShow);
  }, []);

  useEffect(() => {
    if (!launch) return;
    const t = setTimeout(() => setLaunch(null), LAUNCH_OVERLAY_MAX_MS);
    return () => clearTimeout(t);
  }, [launch]);

  function handleSetViewMode(mode: ViewMode) {
    setViewMode(mode);
    try { localStorage.setItem("kamilora_app_view", mode); } catch {}
  }

  const matchedApps = useMemo(() => {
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

  const tabs: CategoryTab[] = useMemo(
    () => [
      { id: "all", name: "All apps", count: matchedApps.length },
      ...LAUNCHER_GROUPS.map((g) => ({
        id: g.id,
        name: g.name,
        count: matchedApps.filter((a) => groupOf(a) === g.id).length,
      })),
    ],
    [matchedApps],
  );

  const groups: AppGroupSection[] = useMemo(
    () =>
      LAUNCHER_GROUPS.filter((g) => activeGroup === "all" || g.id === activeGroup)
        .map((g) => ({ ...g, apps: matchedApps.filter((a) => groupOf(a) === g.id) }))
        .filter((g) => g.apps.length > 0),
    [matchedApps, activeGroup],
  );

  const recentApps = useMemo(() => {
    const appMap = new Map(accessibleApps.map((a) => [a.id, a]));
    return recentIds
      .map((id) => appMap.get(id))
      .filter((a): a is AppModule => Boolean(a));
  }, [recentIds, accessibleApps]);

  // Navigation itself is handled by each tile's own <Link href> (AppGrid/AppCard) —
  // this only records "recent apps" and starts the launch overlay. It used to also
  // call router.push(app.href), racing the Link's own navigation; harmless for a
  // plain destination, but for an href that itself resolves through a redirect
  // (e.g. /sop-tracker -> /sop-tracker/documents) the duplicate push could
  // interrupt the in-flight redirect and land back on this page.
  function handleLaunch(app: AppModule, e: React.MouseEvent<HTMLElement>) {
    const next = [app.id, ...readRecentIds().filter((id) => id !== app.id)].slice(0, MAX_RECENT);
    try { localStorage.setItem(RECENT_KEY, JSON.stringify(next)); } catch {}
    setRecentIds(next);

    // A modified click opens a new tab and this page stays put — no overlay.
    if (e.metaKey || e.ctrlKey || e.shiftKey || e.altKey || e.button !== 0) return;
    if (prefersReducedMotion()) return;
    const r = e.currentTarget.getBoundingClientRect();
    setLaunch({ app, x: `${r.left + r.width / 2}px`, y: `${r.top + r.height / 2}px` });
  }

  const firstName = userName?.split(" ")[0] ?? "there";
  const greeting = greetingFor(new Date().getHours());

  return (
    <div className="relative min-h-screen overflow-hidden bg-background">
      {/* ── Ambient brand blobs ──────────────────────────────────── */}
      <div aria-hidden className="pointer-events-none absolute inset-0 overflow-hidden">
        <div className="absolute -top-65 -right-30 size-155 rounded-full bg-[radial-gradient(circle,color-mix(in_oklch,var(--primary)_16%,transparent)_0%,transparent_70%)] animate-launcher-drift-1" />
        <div className="absolute -bottom-55 -left-40 size-130 rounded-full bg-[radial-gradient(circle,color-mix(in_oklch,var(--primary)_11%,transparent)_0%,transparent_70%)] animate-launcher-drift-2" />
      </div>

      <div className="relative mx-auto flex max-w-310 flex-col gap-9 px-4 pt-8 pb-20 sm:px-8 sm:pt-12">
        {/* ── Page header ─────────────────────────────────────────── */}
        <header className="flex flex-wrap items-end justify-between gap-6 animate-launcher-fade">
          <div className="flex flex-col gap-2">
            <div className="flex items-center gap-2 font-mono text-xs tracking-widest text-primary uppercase">
              <span className="size-1.5 rounded-full bg-primary animate-launcher-pulse" aria-hidden />
              <span>{PRODUCT_NAME}</span>
            </div>
            <h1 className="text-3xl font-semibold leading-[1.05] tracking-tight text-foreground sm:text-[40px]">
              {greeting}, {firstName}
            </h1>
            <p className="text-[15px] text-muted-foreground">
              {accessibleApps.length} application{accessibleApps.length !== 1 ? "s" : ""} available.
              Pick one to continue.
            </p>
            {notice && <p className="text-sm text-muted-foreground">{notice}</p>}
          </div>

          <div className="flex flex-wrap items-center gap-2.5">
            <div className="flex gap-0.5 rounded-xl border border-border bg-card p-1">
              {(["grid", "list"] as ViewMode[]).map((mode) => {
                const Icon = mode === "grid" ? LayoutGrid : List;
                const active = viewMode === mode;
                return (
                  <button
                    key={mode}
                    type="button"
                    onClick={() => handleSetViewMode(mode)}
                    aria-label={`${mode} view`}
                    aria-pressed={active}
                    className={cn(
                      "flex h-7.5 w-8.5 cursor-pointer items-center justify-center rounded-lg outline-none transition-all duration-200",
                      "focus-visible:ring-2 focus-visible:ring-primary/50",
                      active ? "bg-primary/12 text-primary" : "text-muted-foreground hover:text-foreground"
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
              resultCount={matchedApps.length}
            />
          </div>
        </header>

        {banner}

        {/* ── Jump back in ─────────────────────────────────────────── */}
        {recentApps.length > 0 && !search && (
          <section
            aria-label="Recently visited"
            className="flex flex-col gap-3.5 animate-launcher-fade"
            style={{ animationDelay: "100ms" }}
          >
            <h2 className="font-mono text-xs font-medium tracking-widest text-muted-foreground uppercase">
              Jump back in
            </h2>
            <div className="flex flex-wrap gap-2.5">
              {recentApps.map((app, i) => {
                const Icon = app.icon;
                return (
                  <Link
                    key={app.id}
                    href={app.href}
                    onClick={(e) => handleLaunch(app, e)}
                    className={cn(
                      "flex h-11 items-center gap-2.5 rounded-full border border-border bg-card pr-4 pl-1.5",
                      "text-sm font-medium whitespace-nowrap text-foreground outline-none animate-launcher-rise",
                      "transition-all duration-250 ease-[cubic-bezier(.2,.8,.2,1)]",
                      "hover:border-primary/35 motion-safe:hover:-translate-y-0.5",
                      "hover:shadow-[0_8px_20px_-10px_color-mix(in_oklch,var(--primary)_45%,transparent)]",
                      "focus-visible:ring-2 focus-visible:ring-primary/50"
                    )}
                    style={{ animationDelay: `${i * 50}ms`, animationDuration: "500ms" }}
                  >
                    <span className="flex size-8 items-center justify-center rounded-full bg-primary/12 text-primary">
                      <Icon className="size-4.25" strokeWidth={1.75} aria-hidden />
                    </span>
                    {app.name}
                  </Link>
                );
              })}
            </div>
          </section>
        )}

        {/* ── Category tabs ────────────────────────────────────────── */}
        <CategoryTabs tabs={tabs} activeId={activeGroup} onChange={setActiveGroup} />

        {/* ── Grouped apps ─────────────────────────────────────────── */}
        <AppGrid
          groups={groups}
          currentAppId={currentAppId}
          searchQuery={search}
          onClearSearch={() => setSearch("")}
          onLaunch={handleLaunch}
          viewMode={viewMode}
        />

        {/* ── Footer note ──────────────────────────────────────────── */}
        <p className="text-center text-xs text-muted-foreground/60">
          Contact your administrator to request access to additional modules.
        </p>
      </div>

      {launch && <LaunchOverlay launch={launch} />}
    </div>
  );
}
