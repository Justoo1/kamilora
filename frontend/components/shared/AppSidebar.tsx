"use client";

import { useState, useMemo, useCallback } from "react";
import Link from "next/link";
import { usePathname, useSearchParams } from "next/navigation";
import { ChevronDown, ChevronRight, Plus, LayoutGrid, ArrowLeft, X, Search, PanelLeftClose } from "lucide-react";
import { cn } from "@/lib/utils";
import {
  NAV_CONFIGS,
  type AppSidebarConfig,
  type NavEntry,
  type NavLeaf,
  type NavGroup,
  type NavGroupChild,
} from "@/lib/nav-configs";
import { useAuth } from "@/context/auth-context";
import {
  adminPermissions,
  resolvePermissions,
} from "@/lib/use-app-permissions";
import { useNavBadges } from "@/lib/use-nav-badges";
import { useQuery } from "@tanstack/react-query";
import { queryKeys } from "@/lib/query-keys";
import { getProductSettings } from "@/lib/products";
import { getInventorySettings } from "@/lib/inventory";
import { fetchAttendanceSettings } from "@/lib/attendance";

function isGroup(entry: NavEntry | NavGroupChild): entry is NavGroup {
  return entry.type === "group";
}

/** Every leaf href at or below these entries, flattened. */
function descendantHrefs(children: NavGroupChild[]): string[] {
  return children.flatMap((c) =>
    isGroup(c) ? descendantHrefs(c.children) : [c.href]
  );
}

/** Every href in the nav: the top-level links and every group's leaves. */
function allNavHrefs(nav: NavEntry[]): string[] {
  return nav.flatMap((entry) =>
    isGroup(entry) ? descendantHrefs(entry.children) : [entry.href]
  );
}

/** True when any leaf at or below these entries satisfies `pred`. */
function someLeaf(
  children: NavGroupChild[],
  pred: (leaf: NavLeaf) => boolean
): boolean {
  return children.some((c) =>
    isGroup(c) ? someLeaf(c.children, pred) : pred(c)
  );
}

/**
 * Groups are keyed by their path from the root ("Configuration/Warehouse
 * Management"), not by bare label — two groups at different depths may share a
 * label, and a bare label would collapse them onto one another's open state.
 */
function groupKey(prefix: string, label: string): string {
  return prefix ? `${prefix}/${label}` : label;
}

type VisibilityCtx = {
  isAdmin: boolean;
  permsForApp: (appId: string) => Set<string>;
  flagOn: (flag?: string, app?: "products" | "inventory" | "attendance") => boolean;
};

/**
 * Strips hidden entries at any depth, resolving `appId` down the chain: a child
 * without its own falls back to its nearest ancestor's. A group with nothing
 * visible under it is dropped entirely.
 *
 * Module-level and explicitly parameterised rather than a `useCallback` — a
 * hook that calls itself recursively trips `react-hooks/immutability`.
 */
function filterChildren(
  children: NavGroupChild[],
  inheritedAppId: string,
  ctx: VisibilityCtx
): NavGroupChild[] {
  return children.flatMap((child): NavGroupChild[] => {
    if (child.adminOnly && !ctx.isAdmin) return [];
    const childAppId = child.appId ?? inheritedAppId;
    const childPerms = ctx.permsForApp(childAppId);
    if (!ctx.isAdmin && childPerms.size === 0 && child.appId) return [];
    if (
      child.requiredPermissions &&
      !child.requiredPermissions.some((p) => childPerms.has(p))
    )
      return [];
    if (isGroup(child)) {
      const kids = filterChildren(child.children, childAppId, ctx);
      if (kids.length === 0) return [];
      return [{ ...child, children: kids }];
    }
    if (!ctx.flagOn(child.featureFlag, child.featureFlagApp)) return [];
    return [child];
  });
}

/**
 * Keeps a group whose own label matches (subtree intact), otherwise recurses
 * and keeps only the branches that match.
 */
function searchChildren(
  children: NavGroupChild[],
  q: string
): NavGroupChild[] {
  return children.flatMap((child): NavGroupChild[] => {
    if (child.label.toLowerCase().includes(q)) return [child];
    if (!isGroup(child)) return [];
    const kids = searchChildren(child.children, q);
    return kids.length > 0 ? [{ ...child, children: kids }] : [];
  });
}

function getDefaultOpen(
  pathname: string,
  config: AppSidebarConfig
): Set<string> {
  const open = new Set<string>(config.defaultOpen ?? []);
  // Opens every ancestor of the active route, not just its immediate parent:
  // a nested group is unreachable if the group above it is still collapsed.
  // Accepts top-level entries too, which may include NavLink — only groups
  // recurse, so links are simply skipped.
  const walk = (
    children: Array<NavEntry | NavGroupChild>,
    prefix: string
  ) => {
    for (const child of children) {
      if (!isGroup(child)) continue;
      const key = groupKey(prefix, child.label);
      if (descendantHrefs(child.children).some((h) => pathname.startsWith(h))) {
        open.add(key);
      }
      walk(child.children, key);
    }
  };
  walk(config.nav, "");
  return open;
}

export function AppSidebar({
  appId,
  mobileOpen = false,
  onMobileClose,
  collapsed = false,
  onToggleCollapse,
}: {
  appId: string;
  mobileOpen?: boolean;
  onMobileClose?: () => void;
  collapsed?: boolean;
  onToggleCollapse?: () => void;
}) {
  const config = NAV_CONFIGS[appId];
  const pathname = usePathname();
  const searchParams = useSearchParams();
  const navBadges = useNavBadges();

  /** Every href in this app's nav, flattened once. */
  const navHrefs = useMemo(() => allNavHrefs(config.nav), [config.nav]);

  /** True when `other` pins query params on `path` that the URL satisfies. */
  const queryVariantMatches = useCallback(
    (other: string, path: string): boolean => {
      const [otherPath, otherQuery] = other.split("?");
      if (!otherQuery || otherPath !== path) return false;
      for (const [k, v] of new URLSearchParams(otherQuery).entries()) {
        if (searchParams.get(k) !== v) return false;
      }
      return true;
    },
    [searchParams],
  );

  function isLinkActive(href: string): boolean {
    const [hrefPath, hrefQuery] = href.split("?");
    if (hrefQuery) {
      if (pathname !== hrefPath) return false;
      const hrefParams = new URLSearchParams(hrefQuery);
      for (const [k, v] of hrefParams.entries()) {
        if (searchParams.get(k) !== v) return false;
      }
      return true;
    }
    if (pathname === hrefPath) {
      // A bare-path link yields to a sibling that pins query params on the SAME
      // path and matches the URL — /partners vs /partners?role=customer.
      //
      // Only to those. This used to be `!searchParams.toString()`, which gave
      // the link up for *any* query string, so a page with its own filters in
      // the URL reported itself inactive — and that in turn defeated the
      // most-specific-wins check below, because the longer href no longer
      // claimed the route. The app-root link then won by prefix and lit up
      // beside the page you were actually on.
      return !navHrefs.some((other) => queryVariantMatches(other, hrefPath));
    }
    return pathname.startsWith(hrefPath + "/");
  }
  const { state } = useAuth();
  const isAdmin = state.status === "authenticated" && state.user.is_admin;

  const permsForApp = useCallback(
    (appId: string): Set<string> => {
      if (state.status !== "authenticated") return new Set<string>();
      // Shared with the pages, not a second copy of the list — keeping its own
      // is how `configure` went missing and the Configuration group vanished
      // for administrators. Two reasons this must stay shared: enumerating
      // verbs here rots (`configure` and `manage_readings` both arrived after
      // the list was written, and an admin ended up seeing LESS of a module
      // than a group-based admin of it), and resolvePermissions is what applies
      // the inventory→products equivalence, so inlining a plain Set here would
      // hide product screens from a user holding only an inventory grant.
      if (state.user.is_admin) return adminPermissions();
      return resolvePermissions(state.user.groups, appId);
    },
    [state],
  );

  const ctaAppId = config.cta?.appId ?? config.appId;
  const canCreate = isAdmin || permsForApp(ctaAppId).has("create");

  const [open, setOpen] = useState<Set<string>>(() =>
    getDefaultOpen(pathname, config)
  );
  const [search, setSearch] = useState("");

  function toggle(label: string) {
    setOpen((prev) => {
      const next = new Set(prev);
      if (next.has(label)) next.delete(label);
      else next.add(label);
      return next;
    });
  }

  const q = search.trim().toLowerCase();

  // Tenant feature flags gate SOME leaves (§13 — UI gate only). Each source is
  // fetched lazily and independently, so a sidebar that declares only products
  // flags never calls the inventory endpoint (and vice versa) — which matters
  // because the caller may hold rights to one app and not the other.
  const declaresFlagFrom = useCallback(
    (app: "products" | "inventory" | "attendance") =>
      someLeaf(
        config.nav.filter(isGroup).flatMap((g) => g.children),
        (c) => Boolean(c.featureFlag) && (c.featureFlagApp ?? "products") === app,
      ),
    [config.nav],
  );

  const { data: productFlags } = useQuery({
    queryKey: queryKeys.products.settings(),
    queryFn: getProductSettings,
    enabled: declaresFlagFrom("products"),
    staleTime: 60_000,
  });
  const { data: inventoryFlags } = useQuery({
    queryKey: queryKeys.inventory.settings(),
    queryFn: getInventorySettings,
    enabled: declaresFlagFrom("inventory"),
    staleTime: 60_000,
  });

  // Attendance's one flag, `lessons`: the school takes lesson registers.
  const { data: attendanceSettings } = useQuery({
    queryKey: queryKeys.attendance.settings(),
    queryFn: fetchAttendanceSettings,
    enabled: declaresFlagFrom("attendance"),
    staleTime: 60_000,
  });
  const attendanceFlags = useMemo(
    () =>
      attendanceSettings ? { lessons: attendanceSettings.mode !== "daily" } : undefined,
    [attendanceSettings],
  );

  const flagOn = useCallback(
    (flag?: string, app: "products" | "inventory" | "attendance" = "products") => {
      if (!flag) return true;
      const source =
        app === "inventory"
          ? inventoryFlags
          : app === "attendance"
            ? attendanceFlags
            : productFlags;
      const value = (source as Record<string, unknown> | undefined)?.[flag];
      // Anything that is not an explicit `false` leaves the leaf visible: while
      // the fetch is in flight, and also if it failed. Erring towards showing a
      // permission-gated screen is the safe direction — the endpoint refuses
      // the caller if they shouldn't be there, whereas erring the other way
      // would silently hide a screen the tenant has data in.
      return value !== false;
    },
    [productFlags, inventoryFlags, attendanceFlags],
  );

  // Strip admin-only / permission-gated entries, then apply search filter.
  // Each entry resolves its own effective appId — leaves can override their
  // parent group's appId, groups/links can override the sidebar's appId.
  const visibilityCtx: VisibilityCtx = useMemo(
    () => ({ isAdmin, permsForApp, flagOn }),
    [isAdmin, permsForApp, flagOn],
  );

  const visibleNav: NavEntry[] = useMemo(
    () =>
      config.nav.flatMap((entry): NavEntry[] => {
        if (entry.adminOnly && !isAdmin) return [];
        const entryAppId = entry.appId ?? config.appId;
        const alsoAppIds = entry.type === "link" ? (entry.alsoAppIds ?? []) : [];
        const entryPerms = alsoAppIds.length
          ? new Set(
              [entryAppId, ...alsoAppIds].flatMap((id) => [...permsForApp(id)]),
            )
          : permsForApp(entryAppId);
        if (!isAdmin && entryPerms.size === 0 && entry.appId) return [];
        if (
          !isAdmin &&
          entry.requiredPermissions &&
          !entry.requiredPermissions.some((p) => entryPerms.has(p))
        )
          return [];
        if (entry.type === "group") {
          const visibleChildren = filterChildren(
            entry.children,
            entryAppId,
            visibilityCtx,
          );
          if (visibleChildren.length === 0) return [];
          return [{ ...entry, children: visibleChildren }];
        }
        return [entry];
      }),
    [config.nav, config.appId, isAdmin, permsForApp, visibilityCtx],
  );

  const filteredNav: NavEntry[] = q
    ? visibleNav.flatMap((entry): NavEntry[] => {
        if (entry.type === "link") {
          return entry.label.toLowerCase().includes(q) ? [entry] : [];
        }
        // group: keep if group label OR any descendant label matches
        if (entry.label.toLowerCase().includes(q)) {
          return [{ ...entry, children: entry.children }];
        }
        const matchingChildren = searchChildren(entry.children, q);
        if (matchingChildren.length > 0) {
          return [{ ...entry, children: matchingChildren }];
        }
        return [];
      })
    : visibleNav;

  const AppIcon = config.appIcon;

  // Renders one level of a group's children, recursing for nested groups.
  // `keyPrefix` is the parent's path, so open/closed state is per-path rather
  // than per-label (see groupKey).
  function renderChildren(
    children: NavGroupChild[],
    keyPrefix: string
  ): React.ReactNode {
    // Longest-match-wins is scoped to LEAF siblings only: when one href is a
    // path-prefix of another ("/settings/users" vs "/settings/users/access-
    // rights"), only the most specific renders active. Nested groups have no
    // href of their own and never compete.
    const leafSiblings = children.filter((c): c is NavLeaf => !isGroup(c));

    return (
      <div className="ml-4 pl-3 border-l border-border mt-0.5 mb-1 space-y-0.5">
        {children.map((child) => {
          if (isGroup(child)) {
            const key = groupKey(keyPrefix, child.label);
            const childExpanded = q ? true : open.has(key);
            const childHasActive = someLeaf(child.children, (c) =>
              isLinkActive(c.href)
            );
            // Optional on a nested group — the label indents under its
            // parent already, and an icon there competes with the top-level
            // tabs rather than sitting inside one.
            const ChildIcon = child.icon;
            return (
              <div key={key}>
                <button
                  onClick={() => toggle(key)}
                  className={cn(
                    "w-full flex items-center gap-2 px-3 py-1.5 rounded-lg text-sm",
                    "transition-colors duration-150",
                    childHasActive && !childExpanded
                      ? "text-primary"
                      : "text-muted-foreground hover:bg-muted hover:text-foreground"
                  )}
                >
                  {/* No spacer when there is no icon. A leaf sibling starts
                      its label right after the padding, so holding the icon
                      column here would indent this group 22px further than
                      the Settings leaf above it and break the line they are
                      meant to share. */}
                  {ChildIcon && <ChildIcon className="size-3.5 shrink-0" />}
                  <span className="flex-1 text-left">{child.label}</span>
                  {!q &&
                    (childExpanded ? (
                      <ChevronDown className="size-3 text-muted-foreground/60" />
                    ) : (
                      <ChevronRight className="size-3 text-muted-foreground/60" />
                    ))}
                </button>
                {childExpanded && renderChildren(child.children, key)}
              </div>
            );
          }

          const isChildActive =
            isLinkActive(child.href) &&
            !leafSiblings.some(
              (other) =>
                other.href !== child.href &&
                other.href.length > child.href.length &&
                isLinkActive(other.href)
            );
          return (
            <Link
              key={child.href}
              href={child.href}
              aria-current={isChildActive ? "page" : undefined}
              className={cn(
                "flex items-center px-3 py-1.5 rounded-lg text-sm",
                "transition-colors duration-150",
                isChildActive
                  ? "bg-primary/10 dark:bg-primary/8 text-primary font-medium"
                  : "text-muted-foreground hover:bg-muted hover:text-foreground"
              )}
            >
              {child.label}
            </Link>
          );
        })}
      </div>
    );
  }

  return (
    <aside
      className={cn(
        "flex flex-col w-60 shrink-0 border-r border-border",
        // Scrolling lives on `nav` below, not here — two nested
        // `overflow-y-auto` regions on the same axis meant a wheel/touch
        // scroll could land on whichever one the browser picked, and without
        // `min-h-0` on `nav` (a flex child needs it to shrink below its own
        // content height) this outer one was the one actually engaging,
        // carrying the header/search/CTA along with it instead of just the
        // links.
        "bg-card h-[calc(100vh-3.5rem)]",
        // Desktop (md+): sticky, stays in the flex row
        "md:sticky md:top-14",
        // Mobile (below md): fixed overlay so it doesn't push content aside
        "max-md:fixed max-md:top-14 max-md:left-0 max-md:z-40",
        "max-md:transition-transform max-md:duration-300 max-md:ease-in-out",
        mobileOpen ? "max-md:translate-x-0" : "max-md:-translate-x-full",
        // Desktop: minimized to a slim rail (handled by SidebarLayout)
        collapsed && "md:hidden"
      )}
    >
      {/* ── Back to Apps ─────────────────────────────────────────── */}
      <Link
        href="/apps"
        className={cn(
          "flex items-center gap-2 px-4 py-2.5 border-b border-border shrink-0",
          "text-xs text-muted-foreground hover:text-primary hover:bg-primary/5 dark:hover:bg-primary/10",
          "transition-colors duration-150 group"
        )}
      >
        <ArrowLeft className="size-3 transition-transform duration-150 group-hover:-translate-x-0.5" />
        <LayoutGrid className="size-3" />
        <span className="font-medium">My Apps</span>
      </Link>

      {/* ── App identity ─────────────────────────────────────────── */}
      <div className="flex items-center gap-2.5 px-4 py-3.5 border-b border-border shrink-0">
        <div className="flex items-center justify-center size-8 rounded-lg bg-primary/10 dark:bg-primary/8">
          <AppIcon className="size-4 text-primary" />
        </div>
        <div className="min-w-0 flex-1">
          {/* Two lines before clipping: "Test System Management" is wider
              than the header and was cut to "Test System Ma…" (2026-11-10). */}
          <p className="text-sm font-bold text-foreground leading-tight line-clamp-2 break-words">
            {config.appName}
          </p>
          <p className="text-[10px] text-muted-foreground leading-tight truncate">
            {config.appSubtitle}
          </p>
        </div>
        {/* Minimize button — desktop only */}
        {onToggleCollapse && (
          <button
            onClick={onToggleCollapse}
            aria-label="Minimize sidebar"
            title="Minimize sidebar"
            className={cn(
              "hidden md:flex items-center justify-center size-7 rounded-lg shrink-0",
              "text-muted-foreground hover:text-primary hover:bg-primary/10",
              "transition-colors duration-150"
            )}
          >
            <PanelLeftClose className="size-4" />
          </button>
        )}
        {/* Close button — mobile only */}
        {onMobileClose && (
          <button
            onClick={onMobileClose}
            aria-label="Close navigation"
            className={cn(
              "md:hidden flex items-center justify-center size-7 rounded-lg shrink-0",
              "text-muted-foreground hover:text-foreground hover:bg-muted",
              "transition-colors duration-150"
            )}
          >
            <X className="size-4" />
          </button>
        )}
      </div>

      {/* ── Search ───────────────────────────────────────────────── */}
      <div className="px-3 py-2 border-b border-border shrink-0">
        <div className="relative">
          <Search className="absolute left-2.5 top-1/2 -translate-y-1/2 size-3.5 text-muted-foreground pointer-events-none" />
          <input
            type="text"
            placeholder="Search menu..."
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            className={cn(
              "w-full h-8 pl-8 pr-7 rounded-lg text-sm bg-muted/60",
              "border border-border focus:border-primary/50 focus:outline-none",
              "placeholder:text-muted-foreground text-foreground",
              "transition-colors duration-150"
            )}
          />
          {search && (
            <button
              onClick={() => setSearch("")}
              className="absolute right-2 top-1/2 -translate-y-1/2 text-muted-foreground hover:text-foreground transition-colors"
            >
              <X className="size-3.5" />
            </button>
          )}
        </div>
      </div>

      {/* ── Navigation ───────────────────────────────────────────── */}
      <nav className="flex-1 min-h-0 px-2 py-3 space-y-0.5 overflow-y-auto">
        {filteredNav.length === 0 && (
          <p className="px-3 py-4 text-xs text-muted-foreground text-center">
            No results for &ldquo;{search}&rdquo;
          </p>
        )}
        {filteredNav.map((entry) => {
          if (entry.type === "link") {
            // Only the most specific (longest) match anywhere in the nav is
            // active — a group's leaves included. "Overview" is /inventory, a
            // prefix of every inventory page, so comparing it with the other
            // top-level links alone lit it up beside Receipts or Warehouses.
            // The full config, not the search-filtered list, so typing in the
            // menu search cannot hand the highlight back to Overview.
            const isActive =
              isLinkActive(entry.href) &&
              !navHrefs.some(
                (other) =>
                  other !== entry.href &&
                  other.length > entry.href.length &&
                  isLinkActive(other)
              );
            const Icon = entry.icon;
            const badge = entry.badgeKey ? navBadges[entry.badgeKey] ?? 0 : 0;
            return (
              <Link
                key={entry.href}
                href={entry.href}
                aria-current={isActive ? "page" : undefined}
                className={cn(
                  "flex items-center gap-2.5 px-3 py-2 rounded-lg text-sm font-medium",
                  "transition-colors duration-150",
                  isActive
                    ? "bg-primary/10 dark:bg-primary/8 text-primary"
                    : "text-muted-foreground hover:bg-muted hover:text-foreground"
                )}
              >
                <Icon className="size-4 shrink-0" />
                <span className="flex-1">{entry.label}</span>
                {badge > 0 && (
                  <span className="ml-auto inline-flex min-w-5 items-center justify-center rounded-full bg-primary px-1.5 py-0.5 text-[11px] font-semibold leading-none text-primary-foreground">
                    {badge > 99 ? "99+" : badge}
                  </span>
                )}
              </Link>
            );
          }

          // NavGroup — auto-expand when searching
          const isExpanded = q ? true : open.has(entry.label);
          const hasActiveChild = someLeaf(entry.children, (c) =>
            isLinkActive(c.href)
          );
          const Icon = entry.icon;

          return (
            <div key={entry.label}>
              <button
                onClick={() => toggle(entry.label)}
                className={cn(
                  "w-full flex items-center gap-2.5 px-3 py-2 rounded-lg text-sm font-medium",
                  "transition-colors duration-150",
                  hasActiveChild && !isExpanded
                    ? "text-primary"
                    : "text-muted-foreground hover:bg-muted hover:text-foreground"
                )}
              >
                {Icon && <Icon className="size-4 shrink-0" />}
                <span className="flex-1 text-left">{entry.label}</span>
                {!q && (isExpanded ? (
                  <ChevronDown className="size-3.5 text-muted-foreground/60" />
                ) : (
                  <ChevronRight className="size-3.5 text-muted-foreground/60" />
                ))}
              </button>

              {isExpanded && renderChildren(entry.children, entry.label)}
            </div>
          );
        })}
      </nav>

      {/* ── CTA button ───────────────────────────────────────────── */}
      {config.cta && canCreate && (
        <div className="p-3 border-t border-border shrink-0">
          <Link
            href={config.cta.href}
            className={cn(
              "flex items-center justify-center gap-2 w-full h-10 rounded-xl",
              "bg-primary hover:bg-primary/85 active:bg-primary/70",
              "text-white text-sm font-semibold",
              "transition-colors duration-150 shadow-sm"
            )}
          >
            <Plus className="size-4" />
            {config.cta.label}
          </Link>
        </div>
      )}
    </aside>
  );
}
