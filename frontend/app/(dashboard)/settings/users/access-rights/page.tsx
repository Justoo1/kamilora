"use client";

import { useState, useMemo } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { ShieldCheck, Loader2, RefreshCw, Search, ChevronLeft, ChevronRight } from "lucide-react";
import { cn } from "@/lib/utils";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { fetchAllSecurityGroups } from "@/lib/security-groups";
import { queryKeys } from "@/lib/query-keys";

// ── Types ─────────────────────────────────────────────────────────────────────

type AccessLevel = "full" | "read-write" | "read-only" | "none";

type ApiSecurityGroup = {
  id: string;
  name: string;
  app_name: string;
  permissions: string | string[];
};

// ── Helpers ───────────────────────────────────────────────────────────────────

const APP_DISPLAY_NAMES: Record<string, string> = {
  users:       "Users",
  hr:          "HR",
  studies:     "Study Tracker",
  study:       "Study Tracker",
  animal_care: "Animal Care",
  animals:     "Animal Care",
  compliance:  "Compliance",
  settings:    "Settings",
  accounting:  "Accounting",
  chemical:    "Chemical",
  inventory:   "Inventory",
};

function displayApp(app: string) {
  return APP_DISPLAY_NAMES[app] ?? app.charAt(0).toUpperCase() + app.slice(1).replace(/_/g, " ");
}

function normalizePerms(v: string | string[]): string[] {
  if (Array.isArray(v)) return v.map((p) => p.trim()).filter(Boolean);
  return v.split(",").map((p) => p.trim()).filter(Boolean);
}

function deriveAccess(perms: string[]): AccessLevel {
  const has = (p: string) => perms.includes(p);
  if (has("delete") || (has("read") && has("create") && has("update"))) return "full";
  if (has("create") || has("update")) return "read-write";
  if (has("read")) return "read-only";
  return "none";
}

// Membership in this group flips the user's `is_admin` flag (see
// api/v1/users/services.py), which bypasses the permission system entirely —
// its APP_PERMISSIONS row only covers "users" because that's the sole app the
// group system itself models, not the actual grant. Show Full everywhere.
const ADMINISTRATOR_GROUP_NAME = "Administrator";

// ── Access Cell ───────────────────────────────────────────────────────────────

const LEVEL_STYLES: Record<AccessLevel, string> = {
  full:         "bg-violet-500/15 text-violet-500 border-violet-500/20",
  "read-write": "bg-emerald-500/15 text-emerald-500 border-emerald-500/20",
  "read-only":  "bg-sky-500/15 text-sky-500 border-sky-500/20",
  none:         "bg-muted/30 text-muted-foreground/40 border-transparent",
};

const LEVEL_LABELS: Record<AccessLevel, string> = {
  full:         "Full",
  "read-write": "R/W",
  "read-only":  "Read",
  none:         "—",
};

function AccessCell({ level }: { level: AccessLevel }) {
  return (
    <span className={cn("inline-flex items-center justify-center px-2 py-0.5 rounded-md border text-[11px] font-semibold min-w-[42px]", LEVEL_STYLES[level])}>
      {LEVEL_LABELS[level]}
    </span>
  );
}

// ── Legend ────────────────────────────────────────────────────────────────────

function Legend() {
  const items: { level: AccessLevel; label: string; detail: string }[] = [
    { level: "full",        label: "Full",       detail: "read, create, update, delete" },
    { level: "read-write",  label: "Read/Write",  detail: "read + create/update" },
    { level: "read-only",   label: "Read Only",   detail: "read only" },
    { level: "none",        label: "No Access",   detail: "not assigned" },
  ];
  return (
    <div className="flex flex-wrap gap-4">
      {items.map(({ level, label, detail }) => (
        <div key={level} className="flex items-center gap-2">
          <AccessCell level={level} />
          <span className="text-xs text-muted-foreground">{label} — <span className="text-muted-foreground/60">{detail}</span></span>
        </div>
      ))}
    </div>
  );
}

// ── Page ──────────────────────────────────────────────────────────────────────

const PAGE_SIZE = 15;

export default function AccessRightsPage() {
  const qc = useQueryClient();
  const [search, setSearch] = useState("");
  const [page, setPage] = useState(0);

  const { data: raw = [], isLoading: loading, error: queryError } = useQuery({
    queryKey: queryKeys.settings.accessRights(),
    queryFn: () => fetchAllSecurityGroups<ApiSecurityGroup>(),
    staleTime: 5 * 60 * 1000,
  });
  const error = queryError instanceof Error ? queryError.message : queryError ? "Failed to load access rights." : null;

  // Build matrix: groupName → appName → AccessLevel
  const allGroupNames = useMemo(
    () => Array.from(new Set(raw.map((r) => r.name))).sort(),
    [raw],
  );
  const appNames = useMemo(
    () => Array.from(new Set(raw.map((r) => r.app_name))).sort(),
    [raw],
  );
  const matrix = useMemo(() => {
    const m: Record<string, Record<string, AccessLevel>> = {};
    for (const g of allGroupNames) m[g] = {};
    for (const row of raw) {
      const perms = normalizePerms(row.permissions);
      m[row.name][row.app_name] = deriveAccess(perms);
    }
    if (m[ADMINISTRATOR_GROUP_NAME]) {
      for (const app of appNames) m[ADMINISTRATOR_GROUP_NAME][app] = "full";
    }
    return m;
  }, [raw, allGroupNames, appNames]);

  const filteredGroups = useMemo(() => {
    const q = search.toLowerCase();
    return q ? allGroupNames.filter((g) => g.toLowerCase().includes(q)) : allGroupNames;
  }, [allGroupNames, search]);

  const totalPages = Math.ceil(filteredGroups.length / PAGE_SIZE);
  const pagedGroups = filteredGroups.slice(page * PAGE_SIZE, (page + 1) * PAGE_SIZE);


  return (
    <div className="flex flex-col h-full">
      {/* Header */}
      <div className="flex items-center gap-3 px-6 py-3 border-b border-border bg-card/50 shrink-0">
        <div className="flex-1 min-w-0">
          <div className="flex items-center gap-1.5 text-xs text-muted-foreground">
            <span className="text-foreground font-medium">Settings</span>
            <span>/</span>
            <span>Users</span>
            <span>/</span>
            <span>Access Rights</span>
          </div>
        </div>
        {!loading && !error && allGroupNames.length > 0 && (
          <div className="relative w-52">
            <Search className="absolute left-2.5 top-1/2 -translate-y-1/2 size-3.5 text-muted-foreground pointer-events-none" />
            <Input
              placeholder="Search groups…"
              value={search}
              onChange={(e) => { setSearch(e.target.value); setPage(0); }}
              className="h-8 pl-8 text-xs"
            />
          </div>
        )}
        <Button variant="outline" size="sm" className="h-8 gap-1.5 text-xs" onClick={() => qc.invalidateQueries({ queryKey: queryKeys.settings.accessRights() })} disabled={loading}>
          <RefreshCw className={cn("size-3.5", loading && "animate-spin")} />
          Refresh
        </Button>
      </div>

      {/* Content */}
      <div className="flex-1 overflow-auto px-6 py-5 space-y-6">

        {/* Description */}
        <div className="rounded-xl border border-border bg-card px-5 py-4 space-y-3">
          <div className="flex items-center gap-2">
            <ShieldCheck className="size-4 text-primary" />
            <p className="text-sm font-semibold text-foreground">Permission Matrix</p>
          </div>
          <p className="text-xs text-muted-foreground leading-relaxed">
            This matrix shows each security group&apos;s access level across all configured app modules.
            Manage groups in the <span className="text-foreground font-medium">Groups</span> tab to change permissions.
          </p>
          {!loading && !error && <Legend />}
        </div>

        {/* Loading */}
        {loading && (
          <div className="rounded-xl border border-border overflow-hidden">
            <Skeleton className="h-10 w-full rounded-none" />
            {Array.from({ length: 5 }).map((_, i) => (
              <Skeleton key={i} className="h-12 w-full rounded-none border-t border-border" />
            ))}
          </div>
        )}

        {/* Error */}
        {!loading && error && (
          <div className="flex flex-col items-center justify-center py-20 gap-3">
            <p className="text-sm text-destructive">{error}</p>
            <Button variant="outline" size="sm" onClick={() => qc.invalidateQueries({ queryKey: queryKeys.settings.accessRights() })}>
              <Loader2 className="size-3.5 mr-1.5" />
              Retry
            </Button>
          </div>
        )}

        {/* Matrix table */}
        {!loading && !error && allGroupNames.length > 0 && (
          <>
            {filteredGroups.length === 0 ? (
              <div className="flex flex-col items-center justify-center py-16 gap-2 text-center">
                <p className="text-sm text-muted-foreground">No groups match &ldquo;{search}&rdquo;.</p>
              </div>
            ) : (
              <>
                <div className="rounded-xl border border-border overflow-hidden overflow-x-auto bg-card">
                  <table className="w-full text-left">
                    <thead>
                      <tr className="border-b border-border bg-muted/30">
                        <th className="px-4 py-3 text-xs font-semibold text-muted-foreground uppercase tracking-wide whitespace-nowrap sticky left-0 bg-muted/30 min-w-36">
                          Group
                        </th>
                        {appNames.map((app) => (
                          <th key={app} className="px-4 py-3 text-xs font-semibold text-muted-foreground uppercase tracking-wide whitespace-nowrap text-center">
                            {displayApp(app)}
                          </th>
                        ))}
                      </tr>
                    </thead>
                    <tbody>
                      {pagedGroups.map((group, i) => (
                        <tr key={group} className={cn("border-b border-border last:border-0 transition-colors hover:bg-muted/20", i % 2 === 0 ? "" : "bg-muted/5")}>
                          <td className="px-4 py-3 sticky left-0 bg-card">
                            <div className="flex items-center gap-2">
                              <ShieldCheck className="size-3.5 text-primary/60 shrink-0" />
                              <span className="text-sm font-medium text-foreground whitespace-nowrap">{group}</span>
                            </div>
                          </td>
                          {appNames.map((app) => (
                            <td key={app} className="px-4 py-3 text-center">
                              <AccessCell level={matrix[group][app] ?? "none"} />
                            </td>
                          ))}
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>

                {/* Pagination */}
                {totalPages > 1 && (
                  <div className="flex items-center justify-between text-xs text-muted-foreground">
                    <span>
                      Showing {page * PAGE_SIZE + 1}–{Math.min((page + 1) * PAGE_SIZE, filteredGroups.length)} of {filteredGroups.length} groups
                    </span>
                    <div className="flex items-center gap-1">
                      <Button
                        variant="outline"
                        size="sm"
                        className="h-7 w-7 p-0"
                        onClick={() => setPage((p) => p - 1)}
                        disabled={page === 0}
                      >
                        <ChevronLeft className="size-3.5" />
                      </Button>
                      <span className="px-2">{page + 1} / {totalPages}</span>
                      <Button
                        variant="outline"
                        size="sm"
                        className="h-7 w-7 p-0"
                        onClick={() => setPage((p) => p + 1)}
                        disabled={page >= totalPages - 1}
                      >
                        <ChevronRight className="size-3.5" />
                      </Button>
                    </div>
                  </div>
                )}
              </>
            )}
          </>
        )}

        {/* Empty state */}
        {!loading && !error && allGroupNames.length === 0 && (
          <div className="flex flex-col items-center justify-center py-24 gap-3 text-center">
            <ShieldCheck className="size-12 text-primary/20" />
            <p className="text-sm font-semibold text-foreground">No access rights configured</p>
            <p className="text-xs text-muted-foreground">
              Create security groups in the <span className="font-medium">Groups</span> tab to define access rights.
            </p>
          </div>
        )}
      </div>
    </div>
  );
}
