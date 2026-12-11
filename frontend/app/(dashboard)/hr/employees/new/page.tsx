"use client";

import { PermissionGate } from "@/components/shared/PermissionGate";
import { AccessDenied } from "@/components/shared/AccessDenied";

import { useState } from "react";
import { useRouter } from "next/navigation";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { Loader2, AlertCircle, ChevronLeft } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import {
  createEmployee,
  getDepartments,
  getJobPositions,
  getJobTitles,
  getEmployees,
  getLinkableUsers,
  fetchAllPages,
  displayName,
} from "@/lib/hr";
import { queryKeys } from "@/lib/query-keys";
import { SearchableSelect } from "@/components/shared/SearchableSelect";
import { clearField, fieldErrorsFrom, formErrorFrom, type FieldErrors } from "@/lib/api-errors";
import { toast } from "@/lib/toast";
import { useUnsavedChanges } from "@/lib/use-unsaved-changes";

/** Plain red message under an input (QA CB-18). */
function FieldErr({ message }: { message?: string }) {
  if (!message) return null;
  return <p className="mt-1 text-[11px] text-destructive">{message}</p>;
}

const NONE = { value: "", label: "—" };

// ── Field helpers ─────────────────────────────────────────────────────────────

function Label({ children }: { children: React.ReactNode }) {
  return (
    <label className="block text-xs font-medium text-muted-foreground mb-1">
      {children}
    </label>
  );
}

function Select({
  value,
  onChange,
  children,
  disabled,
}: {
  value: string;
  onChange: (v: string) => void;
  children: React.ReactNode;
  disabled?: boolean;
}) {
  return (
    <select
      value={value}
      onChange={(e) => onChange(e.target.value)}
      disabled={disabled}
      className="w-full h-9 rounded-md border border-input bg-background px-3 text-sm text-foreground focus:outline-none focus:ring-2 focus:ring-ring disabled:opacity-50"
    >
      {children}
    </select>
  );
}

// ── Page ──────────────────────────────────────────────────────────────────────

export default function NewEmployeePage() {
  return (
    <PermissionGate appId="hr_employees" action="create" fallback={<AccessDenied />}>
      <NewEmployeePageContent />
    </PermissionGate>
  );
}

function NewEmployeePageContent() {
  const router = useRouter();
  const qc = useQueryClient();

  // Form fields
  const [firstName, setFirstName] = useState("");
  const [lastName, setLastName] = useState("");
  const [jobTitle, setJobTitle] = useState("");
  const [employmentType, setEmploymentType] = useState("full_time");
  const [departmentId, setDepartmentId] = useState("");
  const [jobPositionId, setJobPositionId] = useState("");
  const [managerId, setManagerId] = useState("");
  const [jobFunction, setJobFunction] = useState("");
  const [jobFunctionManagerId, setJobFunctionManagerId] = useState("");
  const [userId, setUserId] = useState("");
  const [workEmail, setWorkEmail] = useState("");
  const [workPhone, setWorkPhone] = useState("");

  // Reference data
  const { data: departments = [], isLoading: deptsLoading } = useQuery({
    queryKey: queryKeys.hr.departments.all(),
    queryFn: () => fetchAllPages((p) => getDepartments({ page: p, size: 100 })),
    staleTime: 5 * 60 * 1000,
  });

  const { data: jobTitles = [], isLoading: titlesLoading } = useQuery({
    queryKey: queryKeys.hr.jobTitles(),
    queryFn: () => fetchAllPages((p) => getJobTitles({ page: p, size: 100 })),
    staleTime: 5 * 60 * 1000,
  });

  const { data: jobPositions = [], isLoading: positionsLoading } = useQuery({
    queryKey: queryKeys.hr.jobPositions(),
    queryFn: () => fetchAllPages((p) => getJobPositions({ page: p, size: 100 })),
    staleTime: 5 * 60 * 1000,
  });

  const { data: managers = [], isLoading: managersLoading } = useQuery({
    queryKey: [...queryKeys.hr.employees.all(), "active"],
    queryFn: () => fetchAllPages((p) => getEmployees({ status: "active", page: p, size: 100 })),
    staleTime: 5 * 60 * 1000,
  });

  // The backend enforces one-user-per-employee uniqueness; this list isn't
  // pre-filtered to exclude already-linked users.
  const { data: users = [], isLoading: usersLoading } = useQuery({
    queryKey: queryKeys.hr.linkableUsers(),
    queryFn: getLinkableUsers,
    staleTime: 5 * 60 * 1000,
  });

  const dataLoading = deptsLoading || titlesLoading || positionsLoading || managersLoading || usersLoading;

  // Submit state
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [fieldErrors, setFieldErrors] = useState<FieldErrors>({});
  const clearErr = (field: string) => setFieldErrors((f) => clearField(f, field));

  const isDirty =
    [firstName, lastName, jobTitle, departmentId, jobPositionId, managerId, userId, workEmail, workPhone,
      jobFunction, jobFunctionManagerId]
      .some((v) => v.trim() !== "") || employmentType !== "full_time";
  const { guard, dialog: unsavedDialog } = useUnsavedChanges(isDirty && !submitting);

  // Filter job positions to chosen department
  const filteredPositions = departmentId
    ? jobPositions.filter((jp) => jp.department_id === departmentId)
    : jobPositions;

  async function handleSubmit() {
    const errs: FieldErrors = {};
    if (!firstName.trim()) errs.first_name = "First name is required.";
    if (!lastName.trim()) errs.last_name = "Last name is required.";
    if (Object.keys(errs).length > 0) {
      setFieldErrors(errs);
      return;
    }
    setSubmitting(true);
    setError(null);
    setFieldErrors({});
    try {
      const emp = await createEmployee({
        first_name: firstName.trim(),
        last_name: lastName.trim(),
        job_title: jobTitle.trim() || null,
        employment_type: employmentType as "full_time" | "part_time" | "contractor" | "intern",
        department_id: departmentId || null,
        job_position_id: jobPositionId || null,
        manager_id: managerId || null,
        job_function: jobFunction.trim() || null,
        job_function_manager_id: jobFunctionManagerId || null,
        user_id: userId || null,
        work_email: workEmail.trim() || null,
        work_phone: workPhone.trim() || null,
      });
      qc.invalidateQueries({ queryKey: queryKeys.hr.employees.all() });
      toast("Saved");
      router.push(`/hr/employees/${emp.id}`);
    } catch (err) {
      setFieldErrors(fieldErrorsFrom(err));
      setError(formErrorFrom(err, "Couldn't create the employee. Please try again."));
      setSubmitting(false);
    }
  }

  return (
    <div className="flex flex-col h-full">
      {/* Header */}
      <div className="flex items-center justify-between px-6 py-3 border-b border-border bg-card/50 shrink-0">
        <div className="flex items-center gap-1.5 text-xs text-muted-foreground">
          <Link href="/hr/employees" className="hover:text-foreground transition-colors">
            Employees
          </Link>
          <span>/</span>
          <span className="text-foreground font-medium">New Employee</span>
        </div>
        <div className="flex items-center gap-2">
          <Button
            variant="outline"
            size="sm"
            className="h-8 text-xs"
            onClick={() => guard(() => router.back())}
            disabled={submitting}
          >
            <ChevronLeft className="size-3.5 mr-1" />
            Cancel
          </Button>
          <Button
            size="sm"
            className="h-8 text-xs"
            onClick={handleSubmit}
            disabled={submitting || dataLoading}
          >
            {submitting && <Loader2 className="size-3.5 mr-1.5 animate-spin" />}
            Create Employee
          </Button>
        </div>
      </div>

      <div className="flex-1 overflow-auto px-6 py-6">
        <div className="max-w-2xl mx-auto">
          {error && (
            <div className="flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 mb-6 text-sm text-destructive">
              <AlertCircle className="size-4 shrink-0" />
              {error}
            </div>
          )}

          <div className="space-y-6">
            {/* Identity */}
            <div>
              <h3 className="text-sm font-semibold text-foreground mb-4">Identity</h3>
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
                <div>
                  <Label>First Name <span className="text-destructive">*</span></Label>
                  <Input
                    value={firstName}
                    onChange={(e) => { setFirstName(e.target.value); clearErr("first_name"); }}
                    placeholder="Jane"
                    disabled={submitting}
                    maxLength={128}
                    aria-invalid={!!fieldErrors.first_name}
                  />
                  <FieldErr message={fieldErrors.first_name} />
                </div>
                <div>
                  <Label>Last Name <span className="text-destructive">*</span></Label>
                  <Input
                    value={lastName}
                    onChange={(e) => { setLastName(e.target.value); clearErr("last_name"); }}
                    placeholder="Smith"
                    disabled={submitting}
                    maxLength={128}
                    aria-invalid={!!fieldErrors.last_name}
                  />
                  <FieldErr message={fieldErrors.last_name} />
                </div>
              </div>
            </div>

            {/* Role */}
            <div>
              <h3 className="text-sm font-semibold text-foreground mb-4">Role</h3>
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
                <div>
                  <Label>Job Title</Label>
                  <SearchableSelect
                    value={jobTitle}
                    onChange={(v) => { setJobTitle(v); clearErr("job_title"); }}
                    disabled={submitting || dataLoading}
                    placeholder="— None —"
                    options={[NONE, ...jobTitles.map((jt) => ({ value: jt.name, label: jt.name }))]}
                  />
                  <FieldErr message={fieldErrors.job_title} />
                </div>
                <div>
                  <Label>Employment Type</Label>
                  <Select value={employmentType} onChange={setEmploymentType} disabled={submitting}>
                    <option value="full_time">Full Time</option>
                    <option value="part_time">Part Time</option>
                    <option value="contractor">Contractor</option>
                    <option value="intern">Intern</option>
                  </Select>
                </div>
                <div>
                  <Label>Department</Label>
                  <SearchableSelect
                    value={departmentId}
                    onChange={(v) => { setDepartmentId(v); setJobPositionId(""); clearErr("department_id"); }}
                    disabled={submitting || dataLoading}
                    placeholder="— None —"
                    options={[NONE, ...departments.map((d) => ({ value: d.id, label: d.name }))]}
                  />
                  <FieldErr message={fieldErrors.department_id} />
                </div>
                <div>
                  <Label>Job Position</Label>
                  <SearchableSelect
                    value={jobPositionId}
                    onChange={(v) => { setJobPositionId(v); clearErr("job_position_id"); }}
                    disabled={submitting || dataLoading}
                    placeholder="— None —"
                    options={[NONE, ...filteredPositions.map((jp) => ({ value: jp.id, label: jp.name }))]}
                  />
                  <FieldErr message={fieldErrors.job_position_id} />
                </div>
                <div className="sm:col-span-2">
                  <Label>Reports To</Label>
                  <SearchableSelect
                    value={managerId}
                    onChange={(v) => { setManagerId(v); clearErr("manager_id"); }}
                    disabled={submitting || dataLoading}
                    placeholder="— None —"
                    options={[
                      NONE,
                      ...managers.map((m) => ({
                        value: m.id,
                        label: `${displayName(m.first_name, m.last_name, m.preferred_name)}${m.job_title ? ` — ${m.job_title}` : ""}`,
                      })),
                    ]}
                  />
                  <FieldErr message={fieldErrors.manager_id} />
                </div>
                {/* Drawn on the org chart's Job Function view, under the Job
                    Function Manager (a reporting line separate from Reports To). */}
                <div>
                  <Label>Job Function</Label>
                  <Input
                    value={jobFunction}
                    onChange={(e) => { setJobFunction(e.target.value); clearErr("job_function"); }}
                    disabled={submitting}
                    maxLength={255}
                    placeholder="e.g. Study Director – Toxicology"
                    aria-invalid={!!fieldErrors.job_function}
                  />
                  <FieldErr message={fieldErrors.job_function} />
                </div>
                <div>
                  <Label>Job Function Manager</Label>
                  <SearchableSelect
                    value={jobFunctionManagerId}
                    onChange={(v) => { setJobFunctionManagerId(v); clearErr("job_function_manager_id"); }}
                    disabled={submitting || dataLoading}
                    placeholder="— None —"
                    options={[
                      NONE,
                      ...managers.map((m) => ({
                        value: m.id,
                        label: `${displayName(m.first_name, m.last_name, m.preferred_name)}${m.job_title ? ` — ${m.job_title}` : ""}`,
                      })),
                    ]}
                  />
                  <FieldErr message={fieldErrors.job_function_manager_id} />
                </div>
              </div>
            </div>

            {/* Work Contact */}
            <div>
              <h3 className="text-sm font-semibold text-foreground mb-4">Work Contact</h3>
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
                <div>
                  <Label>Work Email</Label>
                  <Input
                    type="email"
                    value={workEmail}
                    onChange={(e) => { setWorkEmail(e.target.value); clearErr("work_email"); }}
                    placeholder="jane@company.com"
                    disabled={submitting}
                    maxLength={255}
                  />
                  <FieldErr message={fieldErrors.work_email} />
                </div>
                <div>
                  <Label>Work Phone</Label>
                  <Input
                    value={workPhone}
                    onChange={(e) => { setWorkPhone(e.target.value); clearErr("work_phone"); }}
                    placeholder="+1 555 000 0000"
                    disabled={submitting}
                    maxLength={64}
                  />
                  <FieldErr message={fieldErrors.work_phone} />
                </div>
              </div>
            </div>

            {/* System Account */}
            <div>
              <h3 className="text-sm font-semibold text-foreground mb-1">System Account</h3>
              <p className="text-xs text-muted-foreground mb-4">
                Optionally link this employee to an existing platform user account.
              </p>
              <div className="max-w-sm">
                <Label>Link User Account</Label>
                <SearchableSelect
                  value={userId}
                  onChange={(v) => { setUserId(v); clearErr("user_id"); }}
                  disabled={submitting || dataLoading}
                  placeholder="— None —"
                  options={[
                    NONE,
                    ...users.map((u) => ({
                      value: u.id,
                      label: u.full_name ? `${u.full_name} (${u.email})` : (u.email ?? u.id),
                    })),
                  ]}
                />
                <FieldErr message={fieldErrors.user_id} />
              </div>
            </div>
          </div>
        </div>
      </div>
      {unsavedDialog}
    </div>
  );
}
