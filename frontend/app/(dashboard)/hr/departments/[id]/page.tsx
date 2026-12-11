"use client";

import { PermissionGate } from "@/components/shared/PermissionGate";
import { AccessDenied } from "@/components/shared/AccessDenied";
import { useAppPermissions } from "@/lib/use-app-permissions";

import { useState } from "react";
import { useParams, useRouter } from "next/navigation";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import {
  Loader2,
  AlertCircle,
  Pencil,
  X,
  Check,
  Trash2,
  Building2,
  Users,
  UserCheck,
} from "lucide-react";
import { cn } from "@/lib/utils";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import {
  getDepartmentDetail,
  updateDepartment,
  deleteDepartment,
  getDepartments,
  getEmployees,
  fetchAllPages,
  displayName,
  DEPARTMENT_PAGER_SCOPE,
  type DepartmentListItem,
  type EmployeeListItem,
} from "@/lib/hr";
import { queryKeys } from "@/lib/query-keys";
import { RecordNotFound } from "@/components/shared/RecordNotFound";
import { RecordPager } from "@/components/shared/RecordPager";
import { SearchableSelect } from "@/components/shared/SearchableSelect";
import { clearField, fieldErrorsFrom, formErrorFrom, isNotFound, type FieldErrors } from "@/lib/api-errors";
import { toast } from "@/lib/toast";
import { useUnsavedChanges } from "@/lib/use-unsaved-changes";

/** Plain red message under an input (QA CB-18). */
function FieldErr({ message }: { message?: string }) {
  if (!message) return null;
  return <p className="mt-1 text-[11px] text-destructive">{message}</p>;
}

// ── Helpers ───────────────────────────────────────────────────────────────────

function Label({ children }: { children: React.ReactNode }) {
  return (
    <p className="text-[11px] font-medium text-muted-foreground uppercase tracking-wide mb-1">
      {children}
    </p>
  );
}

function Value({ children }: { children: React.ReactNode }) {
  return <p className="text-sm text-foreground">{children ?? "—"}</p>;
}

function StatusDot({ status }: { status: string }) {
  const colors: Record<string, string> = {
    active:   "bg-emerald-500",
    inactive: "bg-gray-400",
    on_leave: "bg-amber-400",
  };
  return (
    <span className={cn("inline-block size-1.5 rounded-full shrink-0 mt-0.75", colors[status] ?? "bg-gray-400")} />
  );
}

// ── Page ──────────────────────────────────────────────────────────────────────

export default function DepartmentDetailPage() {
  return (
    <PermissionGate appId="hr_departments" action="read" fallback={<AccessDenied />}>
      <DepartmentDetailPageContent />
    </PermissionGate>
  );
}

function DepartmentDetailPageContent() {
  const { id } = useParams<{ id: string }>();
  const router = useRouter();
  const { canUpdate: canEditDept, canDelete: canDeleteDept } = useAppPermissions("hr_departments");

  const qc = useQueryClient();
  const deptKey = queryKeys.hr.departments.detail(id);

  // Edit state
  const [editing, setEditing] = useState(false);
  const [saving, setSaving] = useState(false);
  const [saveError, setSaveError] = useState<string | null>(null);
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [parentId, setParentId] = useState("");
  const [managerId, setManagerId] = useState("");
  const [fieldErrors, setFieldErrors] = useState<FieldErrors>({});
  const clearErr = (field: string) => setFieldErrors((f) => clearField(f, field));
  const [initialSnapshot, setInitialSnapshot] = useState("");
  const isDirty = editing && JSON.stringify([name, description, parentId, managerId]) !== initialSnapshot;
  const { guard, dialog: unsavedDialog } = useUnsavedChanges(isDirty && !saving);

  // Reference data loaded lazily when editing starts
  const [departments, setDepartments] = useState<DepartmentListItem[]>([]);
  const [managers, setManagers] = useState<EmployeeListItem[]>([]);
  const [refLoaded, setRefLoaded] = useState(false);

  // Delete confirm
  const [confirmDelete, setConfirmDelete] = useState(false);
  const [deleting, setDeleting] = useState(false);
  const [deleteError, setDeleteError] = useState<string | null>(null);

  const {
    data: dept,
    isLoading: loading,
    error: queryError,
  } = useQuery({
    queryKey: deptKey,
    queryFn: () => getDepartmentDetail(id),
    staleTime: 0,
    retry: (count, err) => !isNotFound(err) && count < 3,
  });

  async function loadRefData() {
    if (refLoaded) return;
    const [depts, emps] = await Promise.all([
      fetchAllPages((p) => getDepartments({ page: p, size: 100 })),
      fetchAllPages((p) => getEmployees({ status: "active", page: p, size: 100 })),
    ]);
    // Exclude self from parent options to prevent circular hierarchy
    setDepartments(depts.filter((d) => d.id !== id));
    setManagers(emps);
    setRefLoaded(true);
  }

  function startEdit() {
    if (!dept) return;
    setName(dept.name);
    setDescription(dept.description ?? "");
    setParentId(dept.parent_id ?? "");
    setManagerId(dept.manager_id ?? "");
    setInitialSnapshot(
      JSON.stringify([dept.name, dept.description ?? "", dept.parent_id ?? "", dept.manager_id ?? ""]),
    );
    setSaveError(null);
    setFieldErrors({});
    setEditing(true);
    loadRefData();
  }

  function cancelEdit() {
    guard(() => {
      setEditing(false);
      setSaveError(null);
      setFieldErrors({});
    });
  }

  async function saveEdit() {
    if (!name.trim()) { setFieldErrors({ name: "Name is required." }); return; }
    setSaving(true);
    setSaveError(null);
    setFieldErrors({});
    try {
      const updated = await updateDepartment(id, {
        name: name.trim(),
        description: description.trim() || null,
        parent_id: parentId || null,
        manager_id: managerId || null,
      });
      qc.setQueryData(deptKey, updated);
      qc.invalidateQueries({ queryKey: queryKeys.hr.departments.all() });
      setEditing(false);
      toast("Saved");
    } catch (err) {
      setFieldErrors(fieldErrorsFrom(err));
      setSaveError(formErrorFrom(err, "Couldn't save changes. Please try again."));
    } finally {
      setSaving(false);
    }
  }

  async function handleDelete() {
    setDeleting(true);
    setDeleteError(null);
    try {
      await deleteDepartment(id);
      qc.invalidateQueries({ queryKey: queryKeys.hr.departments.all() });
      router.push("/hr/departments");
    } catch (err) {
      // Keep the confirmation open so the reason (e.g. "used by 3 employees")
      // is visible — it renders inside that panel.
      setDeleteError(formErrorFrom(err, "Couldn't delete the department. Please try again."));
    } finally {
      setDeleting(false);
    }
  }

  // ── Loading / error ────────────────────────────────────────────────────────

  if (loading) {
    return (
      <div className="flex items-center justify-center h-full">
        <Loader2 className="size-6 text-muted-foreground animate-spin" />
      </div>
    );
  }

  if (isNotFound(queryError)) {
    return <RecordNotFound listHref="/hr/departments" listLabel="Departments" what="department" />;
  }

  const error = queryError ? (queryError instanceof Error ? queryError.message : "Failed to load department.") : null;

  if (error || !dept) {
    return (
      <div className="flex flex-col items-center justify-center h-full gap-3">
        <AlertCircle className="size-8 text-destructive/60" />
        <p className="text-sm text-muted-foreground">{error ?? "Department not found."}</p>
        <Button variant="outline" size="sm" onClick={() => router.push("/hr/departments")}>
          Back to Departments
        </Button>
      </div>
    );
  }

  const canDelete = dept.headcount === 0;

  return (
    <div className="flex flex-col h-full">
      {/* Header */}
      <div className="flex items-center justify-between gap-3 px-6 py-3 border-b border-border bg-card/50 shrink-0">
        <div className="flex items-center gap-1.5 text-xs text-muted-foreground min-w-0">
          <Link href="/hr/departments" className="hover:text-foreground transition-colors shrink-0">
            Departments
          </Link>
          <span className="shrink-0">/</span>
          <span className="text-foreground font-medium truncate" title={dept.name}>{dept.name}</span>
        </div>

        <div className="flex flex-wrap items-center justify-end gap-2">
          <RecordPager
            scope={DEPARTMENT_PAGER_SCOPE}
            id={id}
            hrefFor={(deptId) => `/hr/departments/${deptId}`}
            className="mr-1"
          />
          {!editing ? (
            <>
              {canDeleteDept && (
                <Button
                  variant="outline"
                  size="sm"
                  className={cn(
                    "h-8 text-xs",
                    canDelete
                      ? "text-destructive border-destructive/30 hover:bg-destructive/5"
                      : "opacity-40 cursor-not-allowed"
                  )}
                  onClick={() => canDelete && setConfirmDelete(true)}
                  title={canDelete ? undefined : "Cannot delete a department with employees"}
                >
                  <Trash2 className="size-3.5 mr-1.5" />
                  Delete
                </Button>
              )}
              {canEditDept && (
                <Button size="sm" className="h-8 text-xs" onClick={startEdit}>
                  <Pencil className="size-3.5 mr-1.5" />
                  Edit
                </Button>
              )}
            </>
          ) : (
            <>
              <Button variant="outline" size="sm" className="h-8 text-xs" onClick={cancelEdit} disabled={saving}>
                <X className="size-3.5 mr-1" />
                Cancel
              </Button>
              <Button size="sm" className="h-8 text-xs" onClick={saveEdit} disabled={saving || !isDirty} title={!isDirty ? "No changes to save" : undefined}>
                {saving ? <Loader2 className="size-3.5 mr-1.5 animate-spin" /> : <Check className="size-3.5 mr-1.5" />}
                Save
              </Button>
            </>
          )}
        </div>
      </div>

      <div className="flex-1 overflow-auto px-6 py-6">
        {saveError && (
          <div className="flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 mb-5 text-sm text-destructive">
            <AlertCircle className="size-4 shrink-0" />
            {saveError}
          </div>
        )}

        {confirmDelete && (
          <div className="rounded-xl border border-destructive/30 bg-destructive/5 px-5 py-4 mb-5 flex items-start justify-between gap-4">
            <div>
              <p className="text-sm font-semibold text-destructive">Delete {dept.name}?</p>
              <p className="text-xs text-muted-foreground mt-0.5">This action cannot be undone.</p>
              {deleteError && (
                <p className="text-xs text-destructive mt-1">{deleteError}</p>
              )}
            </div>
            <div className="flex items-center gap-2 shrink-0">
              <Button variant="outline" size="sm" className="h-7 text-xs" onClick={() => setConfirmDelete(false)} disabled={deleting}>
                Cancel
              </Button>
              <Button size="sm" className="h-7 text-xs bg-destructive hover:bg-destructive/90" onClick={handleDelete} disabled={deleting}>
                {deleting && <Loader2 className="size-3 mr-1.5 animate-spin" />}
                Delete
              </Button>
            </div>
          </div>
        )}

        <div className="max-w-3xl mx-auto">
          {/* Hero */}
          <div className="flex items-center gap-4 mb-8">
            <div className="flex items-center justify-center size-14 rounded-2xl bg-primary/10 shrink-0">
              <Building2 className="size-7 text-primary" />
            </div>
            <div>
              <h1 className="text-xl font-bold text-foreground truncate" title={dept.name}>{dept.name}</h1>
              <p className="text-xs text-muted-foreground mt-0.5">
                {dept.headcount} employee{dept.headcount !== 1 ? "s" : ""}
              </p>
            </div>
          </div>

          {/* Details */}
          <div className="grid grid-cols-1 md:grid-cols-2 gap-6 mb-8">
            <div>
              <Label>Name</Label>
              {editing
                ? <><Input value={name} onChange={(e) => { setName(e.target.value); clearErr("name"); }} disabled={saving} maxLength={255} aria-invalid={!!fieldErrors.name} /><FieldErr message={fieldErrors.name} /></>
                : <Value>{dept.name}</Value>
              }
            </div>
            <div>
              <Label>Description</Label>
              {editing
                ? <><Input value={description} onChange={(e) => { setDescription(e.target.value); clearErr("description"); }} placeholder="Optional" disabled={saving} /><FieldErr message={fieldErrors.description} /></>
                : <Value>{dept.description}</Value>
              }
            </div>
            <div>
              <Label>Manager</Label>
              {editing ? (
                <>
                  <SearchableSelect
                    value={managerId}
                    onChange={(v) => { setManagerId(v); clearErr("manager_id"); }}
                    disabled={saving}
                    placeholder="— None —"
                    options={[
                      { value: "", label: "—" },
                      ...managers.map((m) => ({
                        value: m.id,
                        label: `${displayName(m.first_name, m.last_name, m.preferred_name)}${m.job_title ? ` — ${m.job_title}` : ""}`,
                      })),
                    ]}
                  />
                  <FieldErr message={fieldErrors.manager_id} />
                </>
              ) : dept.manager ? (
                <Link href={`/hr/employees/${dept.manager.id}`} className="text-sm text-primary hover:underline">
                  {dept.manager.name}
                </Link>
              ) : (
                <Value>—</Value>
              )}
            </div>
            <div>
              <Label>Parent Department</Label>
              {editing ? (
                <>
                  <SearchableSelect
                    value={parentId}
                    onChange={(v) => { setParentId(v); clearErr("parent_id"); }}
                    disabled={saving}
                    placeholder="— None —"
                    options={[{ value: "", label: "—" }, ...departments.map((d) => ({ value: d.id, label: d.name }))]}
                  />
                  <FieldErr message={fieldErrors.parent_id} />
                </>
              ) : dept.parent ? (
                <Link href={`/hr/departments/${dept.parent.id}`} className="text-sm text-primary hover:underline">
                  {dept.parent.name}
                </Link>
              ) : (
                <Value>—</Value>
              )}
            </div>
          </div>

          {/* Employee list */}
          {!editing && dept.employees && dept.employees.length > 0 && (
            <div>
              <div className="flex items-center gap-2 mb-3">
                <Users className="size-4 text-muted-foreground" />
                <h2 className="text-sm font-semibold text-foreground">
                  Employees ({dept.employees.length})
                </h2>
              </div>
              <div className="rounded-xl border border-border overflow-hidden">
                {dept.employees.map((emp, idx) => (
                  <Link
                    key={emp.id}
                    href={`/hr/employees/${emp.id}`}
                    className={cn(
                      "flex items-center gap-3 px-4 py-3 hover:bg-muted/50 transition-colors",
                      idx !== 0 && "border-t border-border"
                    )}
                  >
                    <div className="flex items-center justify-center size-8 rounded-full bg-primary/10 shrink-0">
                      <span className="text-xs font-bold text-primary">
                        {emp.name.split(" ").map((n) => n[0]).slice(0, 2).join("").toUpperCase()}
                      </span>
                    </div>
                    <div className="flex items-center gap-2 min-w-0 flex-1">
                      <p className="text-sm font-medium text-foreground truncate">{emp.name}</p>
                    </div>
                    <div className="flex items-center gap-1.5 shrink-0">
                      <StatusDot status={emp.status} />
                      <span className="text-xs text-muted-foreground capitalize">
                        {emp.status.replace("_", " ")}
                      </span>
                    </div>
                  </Link>
                ))}
              </div>
            </div>
          )}

          {!editing && (!dept.employees || dept.employees.length === 0) && (
            <div className="flex flex-col items-center justify-center py-16 gap-2 text-center rounded-xl border border-dashed border-border">
              <UserCheck className="size-10 text-primary/20" />
              <p className="text-sm font-medium text-foreground">No employees in this department.</p>
            </div>
          )}
        </div>
      </div>
      {unsavedDialog}
    </div>
  );
}
