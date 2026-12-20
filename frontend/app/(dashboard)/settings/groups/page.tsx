"use client";

import { useState, useMemo, useEffect, useRef } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import {
  Search,
  ShieldCheck,
  Users,
  Crown,
  UserCog,
  FlaskConical,
  ClipboardCheck,
  Microscope,
  Eye,
  Pencil,
  Plus,
  ChevronRight,
  Loader2,
  X,
  Trash2,
  Check,
  UserPlus,
} from "lucide-react";
import type { LucideIcon } from "lucide-react";
import { cn } from "@/lib/utils";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { apiClient } from "@/lib/api-client";
import { fetchAllSecurityGroups } from "@/lib/security-groups";
import { fetchAllUsers } from "@/lib/users";
import { ALL_APPS } from "@/lib/apps-registry";
import { queryKeys } from "@/lib/query-keys";
import { useAuth } from "@/context/auth-context";
import { useRouter } from "next/navigation";

// ── Types ────────────────────────────────────────────────────────────────────

type AccessLevel = "full" | "read-write" | "read-only" | "none";

type Permission = {
  module: string;
  access: AccessLevel;
};

type GroupMember = {
  id: string;
  name: string;
  email: string;
};

type Group = {
  id: string;
  name: string;
  description: string;
  icon: LucideIcon;
  color: string;
  memberCount: number;
  permissions: Permission[];
  isSystem: boolean;
  members: GroupMember[];
  // raw API fields for editing
  app_name: string;
  raw_permissions: string[];
};

// ── API type ──────────────────────────────────────────────────────────────────

type ApiSecurityGroup = {
  id: string;
  name: string;
  app_name: string;
  permissions: string | string[];
  /** From the apps themselves, shared by every school: can't be changed. */
  built_in?: boolean;
};

type ApiResponse = ApiSecurityGroup[] | { items?: ApiSecurityGroup[]; data?: ApiSecurityGroup[] };

type ApiUser = {
  id: string;
  email: string;
  profile?: { full_name?: string; first_name?: string; last_name?: string };
  groups?: Array<{ id: string; name: string; app_name: string; permissions: string[] }>;
};

// ── Data mapping ──────────────────────────────────────────────────────────────

function titleCase(s: string): string {
  return s.replace(/_/g, " ").replace(/\b\w/g, (c) => c.toUpperCase());
}

/** Friendly label for an `app_name`, given the module it belongs to. */
function appLabel(appName: string, moduleId?: string): string {
  const mod = ALL_APPS.find((a) => a.id === (moduleId ?? appName));
  if (mod && mod.id === appName) return mod.name;
  if (moduleId && appName.startsWith(`${moduleId}_`)) {
    return titleCase(appName.slice(moduleId.length + 1));
  }
  return titleCase(appName);
}

/** The module (top-level app) that owns a given `app_name`. */
function moduleForApp(appName: string): string {
  const direct = ALL_APPS.find((a) => a.id === appName);
  if (direct) return direct.id;
  const owner = ALL_APPS.find((a) => a.subAppIds?.includes(appName));
  return owner?.id ?? appName;
}

/** The catalog `app_name`s a module can grant access to (itself + its sub-apps). */
function targetsForModule(moduleId: string, catalog: Record<string, string[]>): string[] {
  const mod = ALL_APPS.find((a) => a.id === moduleId);
  const targets: string[] = [];
  if (catalog[moduleId]) targets.push(moduleId);
  for (const sub of mod?.subAppIds ?? []) {
    if (catalog[sub] && !targets.includes(sub)) targets.push(sub);
  }
  return targets;
}

function getDisplayModule(appName: string): string {
  const found = ALL_APPS.find((a) => a.id === appName);
  if (found) return found.name;
  const owner = ALL_APPS.find((a) => a.subAppIds?.includes(appName));
  if (owner) return `${owner.name} · ${appLabel(appName, owner.id)}`;
  return titleCase(appName);
}

function normalizePermissions(v: string | string[]): string[] {
  if (Array.isArray(v)) return v.map((p) => p.trim()).filter(Boolean);
  return v.split(",").map((p) => p.trim()).filter(Boolean);
}

/** Verbs that are a duty in their own right rather than a CRUD level.
 *
 *  Without these, every add-on and scoped-reader group rendered as "No access":
 *  `Reading Admin` (manage_readings), `SOP Approver` (approve), the two SOP
 *  document readers (read_external / read_internal_only), `SOP Configuration
 *  Admin` (configure). An administrator reading that badge would reasonably
 *  conclude the group was broken and stop trusting the screen. */
const DUTY_VERBS = [
  "configure",
  "manage_readings",
  "manage_index_snapshots",
  "approve",
  "archive",
  "submit",
  "seepersonaldata",
  "read_cost",
  "update_cost",
  "read_external",
  "read_internal_only",
];

function deriveAccess(perms: string[]): AccessLevel {
  const has = (p: string) => perms.includes(p);
  if (has("delete") || (has("read") && has("create") && has("update"))) return "full";
  if (has("create") || has("update")) return "read-write";
  if (has("read")) return "read-only";
  // A duty-only group grants real access, just not a CRUD tier. Anything else
  // genuinely grants nothing.
  if (DUTY_VERBS.some((v) => has(v))) return "read-only";
  return "none";
}

const ICON_MAP: Record<string, LucideIcon> = {
  Administrator:    Crown,
  Manager:          UserCog,
  "QA Manager":     ClipboardCheck,
  Researcher:       Microscope,
  "Lab Technician": FlaskConical,
  Viewer:           Eye,
};

const COLOR_MAP: Record<string, string> = {
  Administrator:    "text-violet-500 bg-violet-500/10 dark:bg-violet-500/15",
  Manager:          "text-blue-500 bg-blue-500/10 dark:bg-blue-500/15",
  "QA Manager":     "text-amber-500 bg-amber-500/10 dark:bg-amber-500/15",
  Researcher:       "text-emerald-500 bg-emerald-500/10 dark:bg-emerald-500/15",
  "Lab Technician": "text-sky-500 bg-sky-500/10 dark:bg-sky-500/15",
  Viewer:           "text-muted-foreground bg-muted",
};

function mapApiGroup(sg: ApiSecurityGroup): Group {
  const perms = normalizePermissions(sg.permissions);
  return {
    id: String(sg.id),
    name: sg.name,
    description: `${sg.name} — ${getDisplayModule(sg.app_name)} (${perms.join(", ") || "no permissions"})`,
    icon: ICON_MAP[sg.name] ?? ShieldCheck,
    color: COLOR_MAP[sg.name] ?? "text-muted-foreground bg-muted",
    memberCount: 0,
    permissions: [{ module: getDisplayModule(sg.app_name), access: deriveAccess(perms) }],
    isSystem: sg.built_in ?? true,
    members: [],
    app_name: sg.app_name,
    raw_permissions: perms,
  };
}

function mapApiGroups(raw: ApiSecurityGroup[]): Group[] {
  const grouped = new Map<string, Group>();
  for (const sg of raw) {
    const key = sg.name;
    if (!grouped.has(key)) {
      grouped.set(key, mapApiGroup(sg));
    } else {
      const existing = grouped.get(key)!;
      const perms = normalizePermissions(sg.permissions);
      existing.permissions.push({ module: getDisplayModule(sg.app_name), access: deriveAccess(perms) });
      existing.description = `${sg.name} — manages access across ${existing.permissions.length} module${existing.permissions.length !== 1 ? "s" : ""}.`;
    }
  }
  return Array.from(grouped.values());
}

function extractItems(data: ApiResponse): ApiSecurityGroup[] {
  if (Array.isArray(data)) return data;
  if (data.items) return data.items;
  if (data.data) return data.data;
  return [];
}

// ── Constants ─────────────────────────────────────────────────────────────────

const PERMISSION_OPTIONS = ["read", "create", "update", "delete"];

// Canonical display order for actions; unknown actions sort to the end.
const ACTION_ORDER = ["read", "create", "update", "delete", "seepersonaldata"];
const ACTION_LABELS: Record<string, string> = { seepersonaldata: "See personal data" };

function actionLabel(a: string): string {
  return ACTION_LABELS[a] ?? a;
}

function orderActions(actions: string[]): string[] {
  return [...actions].sort((a, b) => {
    const ia = ACTION_ORDER.indexOf(a);
    const ib = ACTION_ORDER.indexOf(b);
    return (ia === -1 ? 99 : ia) - (ib === -1 ? 99 : ib) || a.localeCompare(b);
  });
}

const ACCESS_COLORS: Record<AccessLevel, string> = {
  full:         "text-violet-500 bg-violet-500/10 dark:bg-violet-500/15",
  "read-write": "text-emerald-500 bg-emerald-500/10 dark:bg-emerald-500/15",
  "read-only":  "text-sky-500 bg-sky-500/10 dark:bg-sky-500/15",
  none:         "text-muted-foreground bg-muted",
};

const ACCESS_LABELS: Record<AccessLevel, string> = {
  full:         "Full Access",
  "read-write": "Read & Write",
  "read-only":  "Read Only",
  none:         "No Access",
};

// ── Modal ─────────────────────────────────────────────────────────────────────

function Modal({
  open,
  onClose,
  title,
  children,
}: {
  open: boolean;
  onClose: () => void;
  title: string;
  children: React.ReactNode;
}) {
  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, onClose]);

  if (!open) return null;

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center">
      <div className="absolute inset-0 bg-black/60" onClick={onClose} />
      <div className="relative z-10 w-full max-w-md bg-card border border-border rounded-2xl shadow-2xl p-6 mx-4">
        <div className="flex items-center justify-between mb-5">
          <h2 className="text-base font-semibold text-foreground">{title}</h2>
          <button
            onClick={onClose}
            className="flex items-center justify-center size-7 rounded-full text-muted-foreground hover:text-foreground hover:bg-muted transition-colors"
          >
            <X className="size-4" />
          </button>
        </div>
        {children}
      </div>
    </div>
  );
}

// ── Module Select (single) ─────────────────────────────────────────────────────

function ModuleSelect({
  moduleId,
  onSelect,
}: {
  moduleId: string;
  onSelect: (id: string) => void;
}) {
  const [query, setQuery] = useState("");
  const [open, setOpen] = useState(false);
  const containerRef = useRef<HTMLDivElement>(null);

  const selectedApp = ALL_APPS.find((a) => a.id === moduleId);
  const options = ALL_APPS.filter(
    (a) =>
      a.name.toLowerCase().includes(query.toLowerCase()) ||
      a.id.toLowerCase().includes(query.toLowerCase()),
  );

  useEffect(() => {
    if (!open) return;
    const handler = (e: MouseEvent) => {
      if (containerRef.current && !containerRef.current.contains(e.target as Node)) {
        setOpen(false);
        setQuery("");
      }
    };
    document.addEventListener("mousedown", handler);
    return () => document.removeEventListener("mousedown", handler);
  }, [open]);

  function choose(id: string) {
    onSelect(id);
    setQuery("");
    setOpen(false);
  }

  return (
    <div ref={containerRef} className="space-y-2">
      {/* Selected module */}
      {selectedApp && (
        <div className="flex flex-wrap gap-1.5">
          <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-xs font-medium bg-primary/10 text-primary border border-primary/20">
            {selectedApp.name}
          </span>
        </div>
      )}

      {/* Search input */}
      <div className="relative">
        <Search className="absolute left-2.5 top-1/2 -translate-y-1/2 size-3.5 text-muted-foreground pointer-events-none" />
        <input
          type="text"
          placeholder={selectedApp ? "Change module…" : "Search modules…"}
          value={query}
          onChange={(e) => { setQuery(e.target.value); setOpen(true); }}
          onFocus={() => setOpen(true)}
          className="w-full pl-8 pr-3 h-9 rounded-md border border-input bg-background text-sm placeholder:text-muted-foreground focus:outline-none focus:ring-2 focus:ring-ring/50 focus:border-ring transition-[color,box-shadow]"
        />
      </div>

      {/* Dropdown */}
      {open && options.length > 0 && (
        <div className="rounded-xl border border-border bg-card shadow-lg overflow-hidden max-h-48 overflow-y-auto">
          {options.map((app) => (
            <button
              key={app.id}
              type="button"
              onMouseDown={(e) => { e.preventDefault(); choose(app.id); }}
              className="flex items-center gap-2.5 w-full px-3 py-2 text-left hover:bg-muted/50 transition-colors"
            >
              <span className="text-sm font-medium text-foreground">{app.name}</span>
              <span className="text-xs text-muted-foreground">{app.description}</span>
            </button>
          ))}
        </div>
      )}

      {open && options.length === 0 && query.trim() && (
        <p className="text-xs text-muted-foreground px-1">No matching modules found.</p>
      )}
    </div>
  );
}

// ── Group Form (shared by Create & Edit) ──────────────────────────────────────

function GroupForm({
  name,
  setName,
  moduleId,
  setModuleId,
  targetApp,
  setTargetApp,
  selectedPerms,
  setSelectedPerms,
  catalog,
  error,
  loading,
  submitLabel,
  onSubmit,
  onCancel,
}: {
  name: string;
  setName: (v: string) => void;
  moduleId: string;
  setModuleId: (v: string) => void;
  targetApp: string;
  setTargetApp: (v: string) => void;
  selectedPerms: Set<string>;
  setSelectedPerms: (v: Set<string>) => void;
  catalog: Record<string, string[]>;
  error: string | null;
  loading: boolean;
  submitLabel: string;
  onSubmit: () => void;
  onCancel: () => void;
}) {
  const targets = moduleId ? targetsForModule(moduleId, catalog) : [];
  const validActions = orderActions(catalog[targetApp] ?? PERMISSION_OPTIONS);

  // Picking a module resets the target to its first option and clears perms.
  function chooseModule(id: string) {
    setModuleId(id);
    const next = targetsForModule(id, catalog);
    setTargetApp(next[0] ?? "");
    setSelectedPerms(new Set());
  }

  // Switching target prunes any perms not valid for the new sub-app.
  function chooseTarget(app: string) {
    setTargetApp(app);
    const valid = new Set(catalog[app] ?? PERMISSION_OPTIONS);
    setSelectedPerms(new Set(Array.from(selectedPerms).filter((p) => valid.has(p))));
  }

  function togglePerm(p: string) {
    const next = new Set(selectedPerms);
    if (next.has(p)) { next.delete(p); } else { next.add(p); }
    setSelectedPerms(next);
  }

  return (
    <div className="space-y-4">
      <div className="space-y-1.5">
        <label className="text-xs font-medium text-muted-foreground">Group Name</label>
        <Input
          placeholder="e.g. Researcher"
          value={name}
          onChange={(e) => setName(e.target.value)}
          className="h-9 text-sm"
        />
      </div>

      <div className="space-y-1.5">
        <label className="text-xs font-medium text-muted-foreground">App / Module</label>
        <ModuleSelect moduleId={moduleId} onSelect={chooseModule} />
      </div>

      {/* Sub-app / part of the module this group applies to */}
      {moduleId && (
        targets.length === 0 ? (
          <p className="text-xs text-destructive">
            This module has no configurable access targets.
          </p>
        ) : (
          <div className="space-y-1.5">
            <label className="text-xs font-medium text-muted-foreground">Access applies to</label>
            <select
              value={targetApp}
              onChange={(e) => chooseTarget(e.target.value)}
              className="w-full h-9 rounded-md border border-input bg-background px-3 text-sm text-foreground focus:outline-none focus:ring-2 focus:ring-ring/50 focus:border-ring transition-[color,box-shadow]"
            >
              {targets.map((t) => (
                <option key={t} value={t}>{appLabel(t, moduleId)}</option>
              ))}
            </select>
            <p className="text-[11px] text-muted-foreground">
              Choose the part of the module this group grants access to.
            </p>
          </div>
        )
      )}

      <div className="space-y-2">
        <label className="text-xs font-medium text-muted-foreground">Permissions</label>
        <div className="flex flex-wrap gap-2">
          {validActions.map((p) => {
            const on = selectedPerms.has(p);
            return (
              <button
                key={p}
                type="button"
                onClick={() => togglePerm(p)}
                className={cn(
                  "flex items-center gap-1.5 px-3 py-1.5 rounded-full border text-xs font-medium transition-colors",
                  on ? "border-primary bg-primary/10 text-primary" : "border-border text-muted-foreground hover:border-primary/40"
                )}
              >
                {on && <Check className="size-3" />}
                {actionLabel(p)}
              </button>
            );
          })}
        </div>
      </div>

      {error && <p className="text-xs text-destructive">{error}</p>}
      <div className="flex justify-end gap-2 pt-1">
        <Button variant="outline" size="sm" onClick={onCancel} disabled={loading}>
          Cancel
        </Button>
        <Button size="sm" onClick={onSubmit} disabled={loading}>
          {loading && <Loader2 className="size-3.5 mr-1.5 animate-spin" />}
          {submitLabel}
        </Button>
      </div>
    </div>
  );
}

// ── Permission Badge ──────────────────────────────────────────────────────────

function PermBadge({ access }: { access: AccessLevel }) {
  return (
    <span className={cn("text-[10px] font-medium px-1.5 py-0.5 rounded-full whitespace-nowrap", ACCESS_COLORS[access])}>
      {ACCESS_LABELS[access]}
    </span>
  );
}

// ── Stat Box ──────────────────────────────────────────────────────────────────

function StatBox({ icon: Icon, label, value }: { icon: LucideIcon; label: string; value: number | string }) {
  return (
    <div className="flex items-center gap-4 rounded-xl border border-border bg-card px-5 py-4">
      <div className="flex items-center justify-center size-11 rounded-xl shrink-0 bg-primary/10 dark:bg-primary/20">
        <Icon className="size-5 text-primary" />
      </div>
      <div>
        <p className="text-2xl font-bold text-foreground leading-none">{value}</p>
        <p className="text-xs text-muted-foreground mt-1">{label}</p>
      </div>
    </div>
  );
}

// ── Group Card ────────────────────────────────────────────────────────────────

function GroupCard({
  group,
  expanded,
  onToggle,
  onEdit,
  onDelete,
  onAssign,
}: {
  group: Group;
  expanded: boolean;
  onToggle: () => void;
  onEdit: (g: Group) => void;
  onDelete: (g: Group) => void;
  onAssign: (g: Group) => void;
}) {
  const Icon = group.icon;

  return (
    <div className={cn("rounded-xl border border-border bg-card overflow-hidden transition-all duration-200", expanded && "border-primary/30 shadow-[0_0_20px_rgba(0,0,0,0.1)]")}>
      {/* Header row */}
      <div
        className="flex items-center gap-4 px-5 py-4 cursor-pointer hover:bg-primary/[0.02] transition-colors"
        onClick={onToggle}
      >
        <div className={cn("flex items-center justify-center size-10 rounded-xl shrink-0", group.color)}>
          <Icon className="size-5" />
        </div>

        <div className="flex-1 min-w-0">
          <div className="flex items-center gap-2">
            <p className="text-sm font-semibold text-foreground">{group.name}</p>
            {group.isSystem && (
              <span className="text-[10px] font-medium text-muted-foreground bg-muted px-1.5 py-0.5 rounded-md">
                Built-in
              </span>
            )}
          </div>
          <p className="text-xs text-muted-foreground mt-0.5 line-clamp-1">{group.description}</p>
        </div>

        {/* Actions */}
        <button
          onClick={(e) => { e.stopPropagation(); onAssign(group); }}
          className="flex items-center justify-center size-7 rounded-full shrink-0 text-muted-foreground hover:text-primary hover:bg-primary/10 transition-colors"
          title="Assign users"
        >
          <UserPlus className="size-3.5" />
        </button>
        <button
          onClick={(e) => { e.stopPropagation(); onEdit(group); }}
          disabled={group.isSystem}
          className="flex items-center justify-center size-7 rounded-full shrink-0 text-muted-foreground hover:text-primary hover:bg-primary/10 transition-colors disabled:opacity-40 disabled:pointer-events-none"
          title={group.isSystem ? "Built-in groups can't be changed. Make a group of your own instead." : "Edit group"}
          aria-label="Edit group"
        >
          <Pencil className="size-3.5" />
        </button>
        <button
          onClick={(e) => { e.stopPropagation(); onDelete(group); }}
          disabled={group.isSystem}
          className="flex items-center justify-center size-7 rounded-full shrink-0 text-muted-foreground hover:text-destructive hover:bg-destructive/10 transition-colors disabled:opacity-40 disabled:pointer-events-none"
          title={group.isSystem ? "Built-in groups can't be deleted." : "Delete group"}
          aria-label="Delete group"
        >
          <Trash2 className="size-3.5" />
        </button>

        <ChevronRight className={cn("size-4 text-muted-foreground/60 transition-transform duration-200 shrink-0", expanded && "rotate-90")} />
      </div>

      {/* Expanded permissions + members */}
      {expanded && (
        <div className="border-t border-border px-5 py-4 space-y-5">
          {/* Module Permissions */}
          <div>
            <p className="text-xs font-semibold text-muted-foreground uppercase tracking-wide mb-3">Module Permissions</p>
            <div className="grid grid-cols-2 sm:grid-cols-3 gap-2">
              {group.permissions.map((perm) => (
                <div key={perm.module} className="flex items-center justify-between gap-2 rounded-lg border border-border bg-muted/20 px-3 py-2">
                  <span className="text-xs font-medium text-foreground truncate">{perm.module}</span>
                  <PermBadge access={perm.access} />
                </div>
              ))}
            </div>
          </div>

          {/* Assigned Members */}
          <div>
            <p className="text-xs font-semibold text-muted-foreground uppercase tracking-wide mb-3">
              Assigned Members ({group.members.length})
            </p>
            {group.members.length === 0 ? (
              <p className="text-xs text-muted-foreground italic">No users assigned to this group.</p>
            ) : (
              <div className="flex flex-wrap gap-2">
                {group.members.map((m) => {
                  const display = m.name || m.email.split("@")[0];
                  const initial = display[0]?.toUpperCase() ?? "?";
                  return (
                    <div
                      key={m.id}
                      className="flex items-center gap-2 px-2.5 py-1.5 rounded-lg border border-border bg-muted/20"
                    >
                      <span className="flex items-center justify-center size-5 rounded-full bg-primary/10 text-primary text-[10px] font-bold shrink-0">
                        {initial}
                      </span>
                      <div className="min-w-0">
                        <p className="text-xs font-medium text-foreground leading-none">{display}</p>
                        <p className="text-[10px] text-muted-foreground mt-0.5 truncate">{m.email}</p>
                      </div>
                    </div>
                  );
                })}
              </div>
            )}
          </div>
        </div>
      )}
    </div>
  );
}

// ── Assign Users Modal Content ────────────────────────────────────────────────

function AssignUsersContent({
  group,
  onDone,
}: {
  group: Group;
  onDone: () => void;
}) {
  const [users, setUsers] = useState<ApiUser[]>([]);
  const [query, setQuery] = useState("");
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [selected, setSelected] = useState<Set<string>>(new Set());

  useEffect(() => {
    setLoading(true);
    fetchAllUsers<ApiUser>()
      .then((items) => {
        setUsers(items);
        // Pre-select users already in this group
        const pre = new Set(
          items
            .filter((u) => u.groups?.some((g) => String(g.id) === group.id))
            .map((u) => String(u.id))
        );
        setSelected(pre);
      })
      .catch(() => setError("Failed to load users."))
      .finally(() => setLoading(false));
  }, [group.id]);

  function toggle(id: string) {
    setSelected((prev) => {
      const next = new Set(prev);
      if (next.has(id)) { next.delete(id); } else { next.add(id); }
      return next;
    });
  }

  async function save() {
    setSaving(true);
    setError(null);
    try {
      // For each user, set their groups to include/exclude this group
      await Promise.all(
        users.map((u) => {
          const currentGroupIds = (u.groups ?? []).map((g) => String(g.id));
          const shouldBeIn = selected.has(String(u.id));
          const isIn = currentGroupIds.includes(group.id);
          if (shouldBeIn === isIn) return Promise.resolve();
          const newIds = shouldBeIn
            ? [...currentGroupIds, group.id]
            : currentGroupIds.filter((id) => id !== group.id);
          return apiClient.patch(`/users/set-groups/${u.id}`, { group_ids: newIds });
        })
      );
      onDone();
    } catch {
      setError("Failed to save assignments.");
    } finally {
      setSaving(false);
    }
  }

  function userName(u: ApiUser) {
    return u.profile?.full_name
      || [u.profile?.first_name, u.profile?.last_name].filter(Boolean).join(" ")
      || u.email.split("@")[0];
  }

  const visibleUsers = query.trim()
    ? users.filter((u) => {
        const q = query.toLowerCase();
        return userName(u).toLowerCase().includes(q) || u.email.toLowerCase().includes(q);
      })
    : users;

  if (loading) return <div className="flex justify-center py-8"><Loader2 className="size-5 animate-spin text-muted-foreground" /></div>;

  return (
    <div className="space-y-4">
      {error && <p className="text-xs text-destructive">{error}</p>}
      <p className="text-xs text-muted-foreground">Select which users belong to <span className="font-semibold text-foreground">{group.name}</span>.</p>

      {/* Search */}
      <div className="relative">
        <Search className="absolute left-2.5 top-1/2 -translate-y-1/2 size-3.5 text-muted-foreground pointer-events-none" />
        <input
          type="text"
          placeholder="Search by name or email…"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          className="w-full pl-8 pr-3 h-9 rounded-md border border-input bg-background text-sm placeholder:text-muted-foreground focus:outline-none focus:ring-2 focus:ring-ring/50 focus:border-ring transition-[color,box-shadow]"
        />
      </div>

      <div className="space-y-1.5 max-h-64 overflow-y-auto pr-1">
        {visibleUsers.length === 0 && (
          <p className="text-sm text-muted-foreground text-center py-4">
            {query.trim() ? "No users match your search." : "No users found."}
          </p>
        )}
        {visibleUsers.map((u) => {
          const on = selected.has(String(u.id));
          return (
            <button
              key={u.id}
              onClick={() => toggle(String(u.id))}
              className={cn(
                "flex items-center gap-3 w-full rounded-lg border px-3 py-2.5 text-left transition-colors",
                on ? "border-primary/50 bg-primary/5" : "border-border hover:bg-muted/40"
              )}
            >
              <span className={cn("flex items-center justify-center size-4 rounded border shrink-0 transition-colors", on ? "bg-primary border-primary" : "border-border")}>
                {on && <Check className="size-3 text-primary-foreground" />}
              </span>
              <div className="min-w-0">
                <p className="text-sm font-medium text-foreground truncate">{userName(u)}</p>
                <p className="text-[11px] text-muted-foreground truncate">{u.email}</p>
              </div>
            </button>
          );
        })}
      </div>
      <div className="flex justify-end gap-2 pt-1">
        <Button variant="outline" size="sm" onClick={onDone} disabled={saving}>Cancel</Button>
        <Button size="sm" onClick={save} disabled={saving}>
          {saving && <Loader2 className="size-3.5 mr-1.5 animate-spin" />}
          Save
        </Button>
      </div>
    </div>
  );
}

// ── Page ─────────────────────────────────────────────────────────────────────

export default function GroupsPage() {
  const { state } = useAuth();
  const router = useRouter();
  const qc = useQueryClient();

  useEffect(() => {
    if (state.status === "unauthenticated") router.replace("/login");
    else if (state.status === "authenticated" && !state.user.is_admin) router.replace("/apps");
  }, [state, router]);

  const [search, setSearch] = useState("");
  const [expandedId, setExpandedId] = useState<string | null>(null);

  // ── Server data ──────────────────────────────────────────────────────────────

  const {
    data: groupsData,
    isLoading: loading,
    error: queryError,
  } = useQuery({
    queryKey: queryKeys.settings.groupsDetail(),
    queryFn: async () => {
      const [groupsRaw, allUsers] = await Promise.all([
        fetchAllSecurityGroups<ApiSecurityGroup>(),
        fetchAllUsers<ApiUser>(),
      ]);
      const mappedGroups = mapApiGroups(extractItems(groupsRaw));
      const groupsWithMembers = mappedGroups.map((g) => ({
        ...g,
        members: allUsers
          .filter((u) => u.groups?.some((ug) => ug.name === g.name))
          .map((u) => ({
            id: String(u.id),
            name: u.profile?.full_name
              || [u.profile?.first_name, u.profile?.last_name].filter(Boolean).join(" ")
              || "",
            email: u.email,
          })),
      }));
      return { groups: groupsWithMembers };
    },
    staleTime: 0,
  });

  const groups = useMemo(() => groupsData?.groups ?? [], [groupsData]);
  const error = queryError instanceof Error ? queryError.message : queryError ? "Failed to load groups." : null;

  // Catalog of registered app_names → valid actions (drives the modal pickers).
  const { data: catalog = {} } = useQuery({
    queryKey: [...queryKeys.settings.groupsDetail(), "catalog"],
    queryFn: () => apiClient.get<Record<string, string[]>>("/security_groups/catalog"),
    staleTime: 10 * 60 * 1000,
  });

  // ── New Group modal ──────────────────────────────────────────────────────────
  const [newOpen, setNewOpen] = useState(false);
  const [newName, setNewName] = useState("");
  const [newModule, setNewModule] = useState("");
  const [newTarget, setNewTarget] = useState("");
  const [newPerms, setNewPerms] = useState<Set<string>>(new Set());
  const [newLoading, setNewLoading] = useState(false);
  const [newError, setNewError] = useState<string | null>(null);

  // ── Edit Group modal ─────────────────────────────────────────────────────────
  const [editGroup, setEditGroup] = useState<Group | null>(null);
  const [editName, setEditName] = useState("");
  const [editModule, setEditModule] = useState("");
  const [editTarget, setEditTarget] = useState("");
  const [editPerms, setEditPerms] = useState<Set<string>>(new Set());
  const [editLoading, setEditLoading] = useState(false);
  const [editError, setEditError] = useState<string | null>(null);

  // ── Delete modal ─────────────────────────────────────────────────────────────
  const [deleteGroup, setDeleteGroup] = useState<Group | null>(null);
  const [deleteLoading, setDeleteLoading] = useState(false);

  // ── Assign Users modal ───────────────────────────────────────────────────────
  const [assignGroup, setAssignGroup] = useState<Group | null>(null);

  // ── Invalidate helper ────────────────────────────────────────────────────────

  function refreshGroups() {
    qc.invalidateQueries({ queryKey: queryKeys.settings.groupsDetail() });
    qc.invalidateQueries({ queryKey: queryKeys.settings.groups() });
  }

  const filtered = useMemo(() => {
    if (!search.trim()) return groups;
    const q = search.toLowerCase();
    return groups.filter((g) => g.name.toLowerCase().includes(q) || g.description.toLowerCase().includes(q));
  }, [groups, search]);

  const systemGroupCount = filtered.filter((g) => g.isSystem).length;
  const totalAssignments = useMemo(
    () => filtered.reduce((sum, g) => sum + g.members.length, 0),
    [filtered],
  );

  function toggle(id: string) {
    setExpandedId((prev) => (prev === id ? null : id));
  }

  // ── New Group ────────────────────────────────────────────────────────────────

  function openNew() {
    setNewName(""); setNewModule(""); setNewTarget(""); setNewPerms(new Set()); setNewError(null);
    setNewOpen(true);
  }

  async function submitNew() {
    if (!newName.trim() || !newTarget) { setNewError("Name and an access target are required."); return; }
    if (newPerms.size === 0) { setNewError("Select at least one permission."); return; }
    setNewLoading(true); setNewError(null);
    try {
      await apiClient.post("/security_groups/groups", {
        name: newName.trim(),
        app_name: newTarget,
        permissions: Array.from(newPerms),
      });
      setNewOpen(false);
      refreshGroups();
    } catch (e: unknown) {
      const msg = (e as Error).message;
      setNewError(msg || "Failed to create group.");
    } finally {
      setNewLoading(false);
    }
  }

  // ── Edit Group ───────────────────────────────────────────────────────────────

  function openEdit(g: Group) {
    setEditGroup(g);
    setEditName(g.name);
    setEditModule(moduleForApp(g.app_name));
    setEditTarget(g.app_name);
    setEditPerms(new Set(g.raw_permissions));
    setEditError(null);
  }

  async function submitEdit() {
    if (!editGroup) return;
    if (!editName.trim() || !editTarget) { setEditError("Name and an access target are required."); return; }
    if (editPerms.size === 0) { setEditError("Select at least one permission."); return; }
    setEditLoading(true); setEditError(null);
    try {
      await apiClient.patch(`/security_groups/groups/${editGroup.id}`, {
        name: editName.trim(),
        app_name: editTarget,
        permissions: Array.from(editPerms),
      });
      setEditGroup(null);
      refreshGroups();
    } catch (e: unknown) {
      const msg = (e as Error).message;
      setEditError(msg || "Failed to update group.");
    } finally {
      setEditLoading(false);
    }
  }

  // ── Delete Group ─────────────────────────────────────────────────────────────

  async function submitDelete() {
    if (!deleteGroup) return;
    setDeleteLoading(true);
    try {
      await apiClient.delete(`/security_groups/groups/${deleteGroup.id}`);
      setDeleteGroup(null);
      refreshGroups();
    } catch {
      // keep modal open on failure
    } finally {
      setDeleteLoading(false);
    }
  }

  // ── Render ───────────────────────────────────────────────────────────────────

  if (state.status === "loading" || state.status !== "authenticated" || !state.user.is_admin) {
    return null;
  }

  return (
    <div className="flex flex-col h-full">
      {/* ── Header ──────────────────────────────────────────────── */}
      <div className="flex items-center gap-3 px-6 py-3 border-b border-border bg-card/50 shrink-0">
        <div className="flex-1 min-w-0">
          <div className="flex items-center gap-1.5 text-xs text-muted-foreground">
            <span className="text-foreground font-medium">Settings</span>
            <span>/</span>
            <span>Groups</span>
          </div>
        </div>
        <div className="flex items-center gap-2 shrink-0">
          <div className="relative flex items-center">
            <Search className="absolute left-2.5 size-3.5 text-muted-foreground pointer-events-none" />
            <Input
              type="search"
              placeholder="Search groups…"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              className="pl-8 h-8 w-48 text-sm bg-muted/40"
            />
          </div>
          <Button
            size="sm"
            className="h-8 gap-1.5 text-xs bg-primary hover:bg-primary/85 text-primary-foreground"
            onClick={openNew}
          >
            <Plus className="size-3.5" />
            New Group
          </Button>
        </div>
      </div>

      {/* ── Scrollable content ──────────────────────────────────── */}
      <div className="flex-1 overflow-auto px-6 py-5 space-y-5">

        <div className="grid grid-cols-2 lg:grid-cols-3 gap-3">
          <StatBox icon={ShieldCheck} label="Total Groups"      value={loading ? "—" : filtered.length} />
          <StatBox icon={Users}       label="Total Assignments" value={loading ? "—" : totalAssignments} />
          <StatBox icon={Crown}       label="Built-in Groups"     value={loading ? "—" : systemGroupCount} />
        </div>

        {loading && (
          <div className="space-y-2.5">
            {Array.from({ length: 5 }).map((_, i) => <Skeleton key={i} className="h-16 rounded-xl" />)}
          </div>
        )}

        {!loading && error && (
          <div className="flex flex-col items-center justify-center py-20 gap-3">
            <p className="text-sm text-destructive">{error}</p>
            <Button variant="outline" size="sm" onClick={refreshGroups}>
              <Loader2 className="size-3.5 mr-1.5" />
              Retry
            </Button>
          </div>
        )}

        {!loading && !error && (() => {
          const byModule = new Map<string, Group[]>();
          for (const g of filtered) {
            if (!byModule.has(g.app_name)) byModule.set(g.app_name, []);
            byModule.get(g.app_name)!.push(g);
          }
          return Array.from(byModule.entries()).map(([appName, moduleGroups], sectionIdx) => (
            <div key={appName} className={sectionIdx > 0 ? "mt-5" : undefined}>
              <p className="text-[10px] font-semibold uppercase tracking-widest text-muted-foreground px-1 mb-2">
                {getDisplayModule(appName)}
              </p>
              <div className="space-y-2.5">
                {moduleGroups.map((group) => (
                  <GroupCard
                    key={group.id}
                    group={group}
                    expanded={expandedId === group.id}
                    onToggle={() => toggle(group.id)}
                    onEdit={openEdit}
                    onDelete={setDeleteGroup}
                    onAssign={setAssignGroup}
                  />
                ))}
              </div>
            </div>
          ));
        })()}

        {!loading && !error && filtered.length === 0 && (
          <div className="flex flex-col items-center justify-center py-24 gap-3 text-center">
            <ShieldCheck className="size-12 text-primary/20" />
            <p className="text-sm font-semibold text-foreground">No groups found</p>
            <p className="text-xs text-muted-foreground">
              {search ? "Try a different search term." : "No security groups have been configured yet."}
            </p>
            {search && <Button variant="ghost" size="sm" onClick={() => setSearch("")}>Clear search</Button>}
          </div>
        )}
      </div>

      {/* ── New Group Modal ──────────────────────────────────────── */}
      <Modal open={newOpen} onClose={() => setNewOpen(false)} title="New Group">
        <GroupForm
          name={newName} setName={setNewName}
          moduleId={newModule} setModuleId={setNewModule}
          targetApp={newTarget} setTargetApp={setNewTarget}
          selectedPerms={newPerms} setSelectedPerms={setNewPerms}
          catalog={catalog}
          error={newError} loading={newLoading}
          submitLabel="Create Group"
          onSubmit={submitNew}
          onCancel={() => setNewOpen(false)}
        />
      </Modal>

      {/* ── Edit Group Modal ─────────────────────────────────────── */}
      <Modal open={!!editGroup} onClose={() => setEditGroup(null)} title={`Edit — ${editGroup?.name ?? ""}`}>
        <GroupForm
          name={editName} setName={setEditName}
          moduleId={editModule} setModuleId={setEditModule}
          targetApp={editTarget} setTargetApp={setEditTarget}
          selectedPerms={editPerms} setSelectedPerms={setEditPerms}
          catalog={catalog}
          error={editError} loading={editLoading}
          submitLabel="Save Changes"
          onSubmit={submitEdit}
          onCancel={() => setEditGroup(null)}
        />
      </Modal>

      {/* ── Delete Confirm Modal ─────────────────────────────────── */}
      <Modal open={!!deleteGroup} onClose={() => setDeleteGroup(null)} title="Delete Group">
        <div className="space-y-4">
          <p className="text-sm text-muted-foreground">
            Are you sure you want to delete{" "}
            <span className="font-semibold text-foreground">{deleteGroup?.name}</span>? All user assignments to this group will be removed.
          </p>
          <div className="flex justify-end gap-2 pt-1">
            <Button variant="outline" size="sm" onClick={() => setDeleteGroup(null)} disabled={deleteLoading}>Cancel</Button>
            <Button
              size="sm"
              className="bg-destructive hover:bg-destructive/90 text-destructive-foreground"
              onClick={submitDelete}
              disabled={deleteLoading}
            >
              {deleteLoading && <Loader2 className="size-3.5 mr-1.5 animate-spin" />}
              Delete
            </Button>
          </div>
        </div>
      </Modal>

      {/* ── Assign Users Modal ───────────────────────────────────── */}
      <Modal open={!!assignGroup} onClose={() => setAssignGroup(null)} title={`Assign Users — ${assignGroup?.name ?? ""}`}>
        {assignGroup && (
          <AssignUsersContent group={assignGroup} onDone={() => { setAssignGroup(null); refreshGroups(); }} />
        )}
      </Modal>
    </div>
  );
}
