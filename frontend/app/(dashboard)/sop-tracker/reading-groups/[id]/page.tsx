"use client";

import { useEffect, useMemo, useState } from "react";
import { useParams } from "next/navigation";
import Link from "next/link";
import {
  AlertCircle,
  Check,
  ChevronRight,
  FileText,
  Loader2,
  Search,
  Users,
} from "lucide-react";

import { cn } from "@/lib/utils";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { AccessDenied } from "@/components/shared/AccessDenied";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { useAppPermissions } from "@/lib/use-app-permissions";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { queryKeys } from "@/lib/query-keys";
import { displayName, getEmployees, type EmployeeListItem } from "@/lib/hr";
import {
  fetchAllPages,
  getAllDocuments,
  getReadingGroup,
  parseCode,
  setReadingGroupDocuments,
  setReadingGroupEmployees,
  type DocumentListItem,
} from "@/lib/sop-tracker";

export default function ReadingGroupDetailPage() {
  return (
    <PermissionGate appId="sop_tracker" action="manage_readings" fallback={<AccessDenied />}>
      <ReadingGroupDetail />
    </PermissionGate>
  );
}

function ReadingGroupDetail() {
  const { id } = useParams<{ id: string }>();
  // Membership changes (set employees / set documents) are gated on
  // `manage_readings`, not `update` — same mismatch as the list page.
  const { has } = useAppPermissions("sop_tracker");
  const canUpdate = has("manage_readings");
  const qc = useQueryClient();

  const { data: group, isLoading: groupLoading, error: groupError } = useQuery({
    queryKey: queryKeys.sopTracker.readingGroups.detail(id),
    queryFn: () => getReadingGroup(id),
    staleTime: 0,
  });

  const { data: employees = [], isLoading: empLoading } = useQuery({
    queryKey: [...queryKeys.hr.employees.all(), "active"],
    queryFn: () => fetchAllPages((page) => getEmployees({ status: "active", page, size: 100 })),
    staleTime: 5 * 60 * 1000,
    select: (data): EmployeeListItem[] => data,
  });

  const { data: documents = [], isLoading: docsLoading } = useQuery({
    queryKey: queryKeys.sopTracker.documents.list({ active: true }),
    queryFn: () => getAllDocuments({ active: true }),
    staleTime: 5 * 60 * 1000,
  });

  const loading = groupLoading || empLoading || docsLoading;

  if (loading) {
    return (
      <div className="flex items-center justify-center h-full">
        <Loader2 className="size-6 text-muted-foreground animate-spin" />
      </div>
    );
  }

  if (groupError || !group) {
    return (
      <div className="flex flex-col items-center justify-center h-full gap-3">
        <AlertCircle className="size-8 text-destructive/60" />
        <p className="text-sm text-muted-foreground">
          {groupError?.message ?? "Reading group not found"}
        </p>
        <Link href="/sop-tracker/reading-groups">
          <Button variant="outline">Back to Reading Groups</Button>
        </Link>
      </div>
    );
  }

  function invalidate() {
    qc.invalidateQueries({ queryKey: queryKeys.sopTracker.readingGroups.detail(id) });
  }

  return (
    <div className="flex flex-col h-full overflow-hidden">
      <div className="flex items-center px-4 py-2.5 border-b border-border bg-card/50 shrink-0 sm:px-6">
        <div className="flex items-center gap-1.5 text-xs text-muted-foreground min-w-0">
          <Link href="/sop-tracker/reading-groups" className="hover:text-foreground shrink-0">
            Reading Groups
          </Link>
          <ChevronRight className="size-3 shrink-0" />
          <span className="text-foreground font-medium truncate">{group.name}</span>
        </div>
      </div>

      <div className="flex-1 overflow-auto px-4 py-5 sm:px-6">
        <h1 className="text-xl font-bold text-foreground mb-1">{group.name}</h1>
        <p className="text-xs text-muted-foreground mb-5">
          {group.employee_count} employee{group.employee_count !== 1 ? "s" : ""} ·{" "}
          {group.document_count} document{group.document_count !== 1 ? "s" : ""}
        </p>

        <div className="grid gap-5 lg:grid-cols-2">
          <AssignmentPanel
            title="Employees"
            icon={Users}
            items={employees.map((e) => ({
              id: e.id,
              label: displayName(e.first_name, e.last_name, e.preferred_name),
              sub: e.job_title ?? e.work_email ?? undefined,
            }))}
            initialSelected={group.employee_ids}
            canEdit={canUpdate}
            emptyHint="No employees found. Add employees in the HR module first."
            onSave={async (ids) => {
              await setReadingGroupEmployees(id, ids);
              invalidate();
            }}
          />

          <AssignmentPanel
            title="Documents"
            icon={FileText}
            items={(documents as DocumentListItem[]).map((d) => ({
              id: d.id,
              label: d.name,
              sub: d.code,
              mono: true,
              badge: parseCode(d.code).isApproved ? undefined : "no approved version",
            }))}
            initialSelected={group.document_ids}
            canEdit={canUpdate}
            emptyHint="No active documents found."
            onSave={async (ids) => {
              await setReadingGroupDocuments(id, ids);
              invalidate();
            }}
          />
        </div>
      </div>
    </div>
  );
}

type PanelItem = {
  id: string;
  label: string;
  sub?: string;
  mono?: boolean;
  badge?: string;
};

function AssignmentPanel({
  title,
  icon: Icon,
  items,
  initialSelected,
  canEdit,
  emptyHint,
  onSave,
}: {
  title: string;
  icon: typeof Users;
  items: PanelItem[];
  initialSelected: string[];
  canEdit: boolean;
  emptyHint: string;
  onSave: (ids: string[]) => Promise<void>;
}) {
  const [selected, setSelected] = useState<Set<string>>(new Set(initialSelected));
  const [search, setSearch] = useState("");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [savedAt, setSavedAt] = useState(false);

  useEffect(() => {
    setSelected(new Set(initialSelected));
  }, [initialSelected]);

  const dirty = useMemo(() => {
    if (selected.size !== initialSelected.length) return true;
    return initialSelected.some((x) => !selected.has(x));
  }, [selected, initialSelected]);

  const filtered = useMemo(() => {
    const q = search.trim().toLowerCase();
    if (!q) return items;
    return items.filter(
      (i) =>
        i.label.toLowerCase().includes(q) || (i.sub?.toLowerCase().includes(q) ?? false),
    );
  }, [items, search]);

  function toggle(itemId: string) {
    if (!canEdit) return;
    setSavedAt(false);
    setSelected((prev) => {
      const next = new Set(prev);
      if (next.has(itemId)) next.delete(itemId);
      else next.add(itemId);
      return next;
    });
  }

  async function save() {
    setSaving(true);
    setError(null);
    try {
      await onSave([...selected]);
      setSavedAt(true);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to save.");
    } finally {
      setSaving(false);
    }
  }

  return (
    <div className="rounded-xl border border-border bg-card flex flex-col">
      <div className="flex items-center justify-between gap-2 px-4 py-2.5 border-b border-border bg-muted/30 rounded-t-xl">
        <h3 className="inline-flex items-center gap-1.5 text-sm font-semibold text-foreground">
          <Icon className="size-4 text-primary" />
          {title}
          <span className="text-xs font-normal text-muted-foreground">
            ({selected.size} selected)
          </span>
        </h3>
        {canEdit && (
          <Button size="sm" className="h-7 text-xs" onClick={save} disabled={!dirty || saving}>
            {saving ? (
              <Loader2 className="size-3.5 mr-1.5 animate-spin" />
            ) : savedAt && !dirty ? (
              <Check className="size-3.5 mr-1.5" />
            ) : null}
            {savedAt && !dirty ? "Saved" : "Save"}
          </Button>
        )}
      </div>

      {error && (
        <p className="px-4 pt-2 text-xs text-destructive">{error}</p>
      )}

      <div className="p-3 border-b border-border">
        <div className="relative">
          <Search className="absolute left-2.5 top-1/2 -translate-y-1/2 size-3.5 text-muted-foreground" />
          <Input
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder={`Search ${title.toLowerCase()}…`}
            className="pl-8 h-8 text-xs"
          />
        </div>
      </div>

      <div className="max-h-[24rem] overflow-auto divide-y divide-border">
        {filtered.length === 0 ? (
          <p className="px-4 py-8 text-center text-xs text-muted-foreground">
            {items.length === 0 ? emptyHint : "No matches."}
          </p>
        ) : (
          filtered.map((i) => {
            const checked = selected.has(i.id);
            return (
              <label
                key={i.id}
                className={cn(
                  "flex items-center gap-3 px-4 py-2.5 text-sm",
                  canEdit ? "cursor-pointer hover:bg-muted/40" : "cursor-default",
                )}
              >
                <input
                  type="checkbox"
                  checked={checked}
                  disabled={!canEdit}
                  onChange={() => toggle(i.id)}
                  className="size-4 rounded border-input"
                />
                <span className="min-w-0 flex-1">
                  <span className="block text-foreground truncate">{i.label}</span>
                  {i.sub && (
                    <span
                      className={cn(
                        "block text-xs text-muted-foreground truncate",
                        i.mono && "font-mono",
                      )}
                    >
                      {i.sub}
                    </span>
                  )}
                </span>
                {i.badge && (
                  <span className="shrink-0 text-[10px] font-semibold px-2 py-0.5 rounded-full bg-amber-500/10 text-amber-700 dark:text-amber-400">
                    {i.badge}
                  </span>
                )}
              </label>
            );
          })
        )}
      </div>
    </div>
  );
}
