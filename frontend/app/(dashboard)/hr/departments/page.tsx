"use client";

import { PermissionGate } from "@/components/shared/PermissionGate";
import { AccessDenied } from "@/components/shared/AccessDenied";

import { useState, useEffect } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { queryKeys } from "@/lib/query-keys";
import { useRouter } from "next/navigation";
import { Building2, Users, ChevronRight, Plus, AlertCircle, Loader2, Search } from "lucide-react";
import { cn } from "@/lib/utils";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { useAppPermissions } from "@/lib/use-app-permissions";
import { Modal } from "@/components/shared/Modal";
import { SearchableSelect } from "@/components/shared/SearchableSelect";
import { useUrlFilters } from "@/lib/use-url-filters";
import { clearField, fieldErrorsFrom, formErrorFrom, type FieldErrors } from "@/lib/api-errors";
import { toast } from "@/lib/toast";
import { rememberRecordIds } from "@/lib/record-pager";
import {
  BulkDeleteControl,
  ListPager,
  RowCheckbox,
  SelectAllCheckbox,
  pageSlice,
} from "@/components/hr/ListKit";
import {
  getDepartments,
  getDepartmentDetail,
  createDepartment,
  deleteDepartment,
  bulkDeleteEach,
  getEmployees,
  fetchAllPages,
  displayName,
  DEPARTMENT_PAGER_SCOPE,
  type DepartmentDetail,
  type EmployeeListItem,
  type DepartmentListItem,
} from "@/lib/hr";

/** Matches departments.name (String(255)). */
const NAME_MAX = 255;

const FILTER_DEFAULTS = { q: "", page: 1 };

// Deterministic color map for known department names; falls back to primary.
const DEPT_COLOR_MAP: Record<string, string> = {
  Administration:   "bg-blue-500",
  Analytical:       "bg-violet-500",
  "Animal Care":    "bg-emerald-500",
  Necropsy:         "bg-amber-500",
  Pharmacokinetics: "bg-sky-500",
  Pharmacology:     "bg-pink-500",
  Toxicology:       "bg-orange-500",
};

function deptColor(name: string): string {
  return DEPT_COLOR_MAP[name] ?? "bg-primary";
}

function SkeletonCard() {
  return (
    <div className="rounded-xl border border-border bg-card p-4 animate-pulse">
      <div className="flex items-start justify-between gap-2">
        <div className="size-10 rounded-lg bg-muted shrink-0" />
        <div className="size-4 bg-muted rounded mt-1" />
      </div>
      <div className="mt-3 space-y-2">
        <div className="h-3 bg-muted rounded w-2/3" />
        <div className="h-2.5 bg-muted rounded w-1/2" />
      </div>
      <div className="flex items-center gap-1.5 mt-3 pt-3 border-t border-border">
        <div className="h-3 bg-muted rounded w-24" />
      </div>
    </div>
  );
}

// ── New Department Modal ───────────────────────────────────────────────────────

function NewDepartmentModal({
  open,
  onClose,
  onCreated,
}: {
  open: boolean;
  onClose: () => void;
  onCreated: (dept: DepartmentDetail) => void;
}) {
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [parentId, setParentId] = useState("");
  const [managerId, setManagerId] = useState("");
  const [departments, setDepartments] = useState<DepartmentListItem[]>([]);
  const [managers, setManagers] = useState<EmployeeListItem[]>([]);
  const [refLoading, setRefLoading] = useState(true);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [fieldErrors, setFieldErrors] = useState<FieldErrors>({});

  useEffect(() => {
    if (!open) return;
    let cancelled = false;
    async function load() {
      setRefLoading(true);
      try {
        const [depts, emps] = await Promise.all([
          fetchAllPages((p) => getDepartments({ page: p, size: 100 })),
          fetchAllPages((p) => getEmployees({ status: "active", page: p, size: 100 })),
        ]);
        if (cancelled) return;
        setDepartments(depts);
        setManagers(emps);
      } finally {
        if (!cancelled) setRefLoading(false);
      }
    }
    load();
    return () => { cancelled = true; };
  }, [open]);

  function reset() {
    setName("");
    setDescription("");
    setParentId("");
    setManagerId("");
    setError(null);
    setFieldErrors({});
  }

  function handleClose() {
    reset();
    onClose();
  }

  async function handleSubmit() {
    if (!name.trim()) { setFieldErrors({ name: "Name is required." }); return; }
    setSubmitting(true);
    setError(null);
    setFieldErrors({});
    try {
      const dept = await createDepartment({
        name: name.trim(),
        description: description.trim() || null,
        parent_id: parentId || null,
        manager_id: managerId || null,
      });
      reset();
      toast("Saved");
      onCreated(dept);
    } catch (err) {
      setFieldErrors(fieldErrorsFrom(err));
      setError(formErrorFrom(err));
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <Modal open={open} onClose={handleClose} title="New Department">
      <div className="space-y-4">
        {error && (
          <div className="flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-3 py-2 text-xs text-destructive">
            <AlertCircle className="size-3.5 shrink-0" />
            {error}
          </div>
        )}
        <div className="space-y-1.5">
          <label className="text-xs font-medium text-muted-foreground">
            Name <span className="text-destructive">*</span>
          </label>
          <Input
            value={name}
            onChange={(e) => { setName(e.target.value); setFieldErrors((f) => clearField(f, "name")); }}
            placeholder="e.g. Pharmacology"
            disabled={submitting}
            maxLength={NAME_MAX}
            aria-invalid={!!fieldErrors.name}
          />
          {fieldErrors.name && <p className="text-[11px] text-destructive">{fieldErrors.name}</p>}
        </div>
        <div className="space-y-1.5">
          <label className="text-xs font-medium text-muted-foreground">Description</label>
          <Input
            value={description}
            onChange={(e) => setDescription(e.target.value)}
            placeholder="Optional"
            disabled={submitting}
          />
        </div>
        <div className="space-y-1.5">
          <label className="text-xs font-medium text-muted-foreground">Parent Department</label>
          <SearchableSelect
            value={parentId}
            onChange={(v) => { setParentId(v); setFieldErrors((f) => clearField(f, "parent_id")); }}
            disabled={submitting || refLoading}
            placeholder="— None —"
            options={[{ value: "", label: "—" }, ...departments.map((d) => ({ value: d.id, label: d.name }))]}
          />
          {fieldErrors.parent_id && <p className="text-[11px] text-destructive">{fieldErrors.parent_id}</p>}
        </div>
        <div className="space-y-1.5">
          <label className="text-xs font-medium text-muted-foreground">Manager</label>
          <SearchableSelect
            value={managerId}
            onChange={(v) => { setManagerId(v); setFieldErrors((f) => clearField(f, "manager_id")); }}
            disabled={submitting || refLoading}
            placeholder="— None —"
            options={[
              { value: "", label: "—" },
              ...managers.map((m) => ({
                value: m.id,
                label: `${displayName(m.first_name, m.last_name, m.preferred_name)}${m.job_title ? ` — ${m.job_title}` : ""}`,
              })),
            ]}
          />
          {fieldErrors.manager_id && <p className="text-[11px] text-destructive">{fieldErrors.manager_id}</p>}
        </div>
        <div className="flex justify-end gap-2 pt-1">
          <Button variant="outline" size="sm" onClick={handleClose} disabled={submitting}>
            Cancel
          </Button>
          <Button size="sm" onClick={handleSubmit} disabled={submitting}>
            {submitting && <Loader2 className="size-3.5 mr-1.5 animate-spin" />}
            Create
          </Button>
        </div>
      </div>
    </Modal>
  );
}

// ── Page ──────────────────────────────────────────────────────────────────────

export default function DepartmentsPage() {
  return (
    <PermissionGate appId="hr_departments" action="read" fallback={<AccessDenied />}>
      <DepartmentsPageContent />
    </PermissionGate>
  );
}

function DepartmentsPageContent() {
  const router = useRouter();
  const qc = useQueryClient();
  const { canCreate, canDelete } = useAppPermissions("hr_departments");
  const [showNew, setShowNew] = useState(false);
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const { filters, setFilters } = useUrlFilters(FILTER_DEFAULTS);
  const search = filters.q.trim();

  const { data: departments = [], isLoading: loading, error: queryError } = useQuery({
    // Under departments.all(), so create/delete invalidation still reaches it.
    queryKey: queryKeys.hr.departments.list({ view: "cards", q: search }),
    queryFn: () =>
      fetchAllPages((p) => getDepartments({ q: search || undefined, page: p, size: 100 })),
    staleTime: 5 * 60 * 1000,
  });

  // Paged on the client (a config-sized list); manager names come from the
  // detail endpoint, fetched for the cards on this page only.
  const paged = pageSlice(departments, filters.page);
  const pageIds = paged.rows.map((d) => d.id);
  const { data: details = [] } = useQuery({
    queryKey: queryKeys.hr.departments.list({ view: "cards-managers", ids: pageIds }),
    queryFn: () => Promise.all(pageIds.map((id) => getDepartmentDetail(id))),
    enabled: pageIds.length > 0,
    staleTime: 5 * 60 * 1000,
  });
  const managerName = new Map(details.map((d) => [d.id, d.manager?.name ?? null]));

  const error = queryError instanceof Error ? queryError.message : null;
  const totalHeadcount = departments.reduce((s, d) => s + d.headcount, 0);

  // Saves every matching department in display order (all client pages, not
  // just this one), so the department page's ‹ › step through the whole list.
  function openDepartment(deptId: string) {
    rememberRecordIds(DEPARTMENT_PAGER_SCOPE, departments.map((d) => d.id), deptId);
    router.push(`/hr/departments/${deptId}`);
  }

  // eslint-disable-next-line @typescript-eslint/no-unused-vars
  function handleCreated(_: DepartmentDetail) {
    qc.invalidateQueries({ queryKey: queryKeys.hr.departments.all() });
    setShowNew(false);
  }

  return (
    <div className="flex flex-col h-full">
      {/* Header */}
      <div className="flex items-center justify-between px-6 py-3 border-b border-border bg-card/50 shrink-0">
        <div className="flex items-center gap-1.5 text-xs text-muted-foreground">
          <span className="text-foreground font-medium">Employees</span>
          <span>/</span>
          <span>Departments</span>
        </div>
        {canCreate && (
          <Button size="sm" className="h-8 gap-1.5 text-xs" onClick={() => setShowNew(true)}>
            <Plus className="size-3.5" />
            New Department
          </Button>
        )}
      </div>

      <div className="flex-1 overflow-auto px-6 py-5">
        {error && (
          <div className="flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 mb-5 text-sm text-destructive">
            <AlertCircle className="size-4 shrink-0" />
            {error}
          </div>
        )}

        {/* Summary */}
        <div className="flex items-center gap-3 mb-5">
          <div className="flex items-center justify-center size-10 rounded-xl bg-primary/10 dark:bg-primary/8">
            <Building2 className="size-5 text-primary" />
          </div>
          <div>
            <p className="text-lg font-bold text-foreground">
              {loading ? "—" : `${departments.length} Department${departments.length !== 1 ? "s" : ""}`}
            </p>
            <p className="text-xs text-muted-foreground">
              {loading ? "Loading…" : `${totalHeadcount} employees total`}
            </p>
          </div>
        </div>

        <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
          <div className="relative w-full max-w-xs">
            <Search className="absolute left-3 top-1/2 -translate-y-1/2 size-3.5 text-muted-foreground pointer-events-none" />
            <Input
              type="search"
              value={filters.q}
              onChange={(e) => setFilters({ q: e.target.value, page: 1 })}
              placeholder="Search departments…"
              aria-label="Search departments"
              maxLength={255}
              className="pl-8 h-8 text-xs"
            />
          </div>
          <div className="flex items-center gap-3">
            {canDelete && paged.rows.length > 0 && (
              <label className="flex items-center gap-1.5 text-xs text-muted-foreground">
                <SelectAllCheckbox ids={pageIds} selected={selected} onChange={setSelected} />
                Select page
              </label>
            )}
            <BulkDeleteControl
              appId="hr_departments"
              selectedCount={selected.size}
              noun="departments"
              onDelete={() => bulkDeleteEach([...selected], deleteDepartment)}
              onDone={(outcome) => {
                setSelected(new Set(outcome.failed.map((f) => f.id)));
                qc.invalidateQueries({ queryKey: queryKeys.hr.departments.all() });
                if (outcome.deleted.length > 0) toast(`${outcome.deleted.length} deleted`);
              }}
            />
          </div>
        </div>

        {/* Department cards */}
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4 gap-3">
          {loading
            ? Array.from({ length: 8 }).map((_, i) => <SkeletonCard key={i} />)
            : paged.rows.map((dept) => {
                const color = deptColor(dept.name);
                return (
                  <div
                    key={dept.id}
                    onClick={() => openDepartment(dept.id)}
                    className={cn(
                      "rounded-xl border border-border bg-card p-4 cursor-pointer",
                      "hover:border-primary/40 hover:shadow-[0_0_16px_rgba(239,84,37,0.10)]",
                      "transition-all duration-200 group"
                    )}
                  >
                    <div className="flex items-start justify-between gap-2">
                      <div
                        className={cn(
                          "flex items-center justify-center size-10 rounded-lg shrink-0",
                          color + "/15"
                        )}
                      >
                        <Building2 className={cn("size-5", color.replace("bg-", "text-"))} />
                      </div>
                      <div className="flex items-center gap-2 mt-1">
                        {canDelete && (
                          <RowCheckbox id={dept.id} label={dept.name} selected={selected} onChange={setSelected} />
                        )}
                        <ChevronRight className="size-4 text-muted-foreground/40 group-hover:text-primary transition-colors" />
                      </div>
                    </div>

                    <div className="mt-3">
                      <p className="font-semibold text-sm text-foreground truncate" title={dept.name}>{dept.name}</p>
                      <p className="text-[11px] text-muted-foreground mt-0.5">
                        Manager: {managerName.get(dept.id) ?? "—"}
                      </p>
                    </div>

                    <div className="flex items-center gap-1.5 mt-3 pt-3 border-t border-border">
                      <Users className="size-3.5 text-muted-foreground" />
                      <span className="text-xs text-muted-foreground">
                        {dept.headcount} employee{dept.headcount !== 1 ? "s" : ""}
                      </span>
                    </div>
                  </div>
                );
              })
          }
        </div>

        {!loading && (
          <ListPager page={paged.page} total={paged.total} onPage={(p) => setFilters({ page: p })} />
        )}

        {!loading && departments.length === 0 && !error && (
          <div className="flex flex-col items-center justify-center py-24 gap-2 text-center">
            <Building2 className="size-12 text-primary/20" />
            <p className="text-sm font-semibold text-foreground">
              {search ? `No departments match "${search}".` : "No departments yet."}
            </p>
            {!search && (
              <p className="text-xs text-muted-foreground">Create a department to get started.</p>
            )}
          </div>
        )}
      </div>

      <NewDepartmentModal
        open={showNew}
        onClose={() => setShowNew(false)}
        onCreated={handleCreated}
      />
    </div>
  );
}
