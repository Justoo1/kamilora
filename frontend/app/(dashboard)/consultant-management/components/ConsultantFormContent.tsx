"use client";

import { useState, useEffect, useRef } from "react";
import { useRouter } from "next/navigation";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { Loader2, AlertCircle, Plus, X, Tag } from "lucide-react";

import {
  CONSULTANT_LIMITS,
  CONSULTANT_STATUS_LABELS,
  CONSULTANT_STATUSES,
  CONTRACT_DATE_MESSAGE,
  createConsultant,
  updateConsultant,
  getConsultants,
  getConsultantLinkableUsers,
  getConsultantTags,
  createConsultantTag,
  setConsultantTags,
  type ConsultantResponse,
  type ConsultantStatus,
  type TagSummary,
} from "@/lib/consultant-management";
import {
  clearField,
  fieldErrorsFrom,
  formErrorFrom,
  type FieldErrors,
} from "@/lib/api-errors";
import { toast } from "@/lib/toast";
import { useUnsavedChanges } from "@/lib/use-unsaved-changes";
import { SearchableSelect } from "@/components/shared/SearchableSelect";
import { getEmployees, fetchAllPages, displayName } from "@/lib/hr";
import { getPartners } from "@/lib/partners";
import { queryKeys } from "@/lib/query-keys";
import { cn } from "@/lib/utils";
import { useSettings } from "@/context/settings-context";
import { useAppPermissions } from "@/lib/use-app-permissions";

// ── helpers ────────────────────────────────────────────────────────────────

function Field({
  label,
  required,
  children,
}: {
  label: string;
  required?: boolean;
  children: React.ReactNode;
}) {
  return (
    <div className="flex flex-col gap-1">
      <label className="text-xs font-medium text-muted-foreground">
        {label}
        {required && <span className="text-destructive ml-0.5">*</span>}
      </label>
      {children}
    </div>
  );
}

const inputClass =
  "rounded-lg border border-border bg-background px-3 py-2 text-sm text-foreground placeholder:text-muted-foreground focus:outline-none focus:ring-1 focus:ring-primary";

function SectionCard({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <div className="rounded-xl border border-border bg-card">
      <div className="px-4 py-3 border-b border-border bg-muted/20 rounded-t-xl">
        <h2 className="text-xs font-semibold text-muted-foreground uppercase tracking-wide">{title}</h2>
      </div>
      <div className="px-4">{children}</div>
    </div>
  );
}

// ── Tag selector (mirrors partners/components/PartnerFormContent.tsx) ──────

const TAG_COLORS = [
  "#ef4444", "#f97316", "#f59e0b", "#22c55e",
  "#14b8a6", "#3b82f6", "#8b5cf6", "#ec4899",
];

function TagSelector({
  selectedTags,
  onChange,
}: {
  selectedTags: TagSummary[];
  onChange: (tags: TagSummary[]) => void;
}) {
  const [search, setSearch] = useState("");
  const [open, setOpen] = useState(false);
  const [newColor, setNewColor] = useState<string | null>(null);
  const [createError, setCreateError] = useState<string | null>(null);
  const containerRef = useRef<HTMLDivElement>(null);

  // Creating a tag is governed by `consultant_tags`, attaching one by
  // `consultants:update` — so search/select stays available to anyone who can
  // open the form; only the create affordance is gated.
  const tagPerms = useAppPermissions("consultant_tags");

  const qc = useQueryClient();
  const { data: allTags = [] } = useQuery({
    queryKey: queryKeys.consultantManagement.tags(),
    queryFn: () => getConsultantTags(),
    staleTime: 5 * 60 * 1000,
  });

  const { mutate: doCreateTag, isPending: creating } = useMutation({
    mutationFn: (params: { name: string; color?: string | null }) => createConsultantTag(params),
    onSuccess: (tag) => {
      qc.invalidateQueries({ queryKey: queryKeys.consultantManagement.tags() });
      onChange([...selectedTags, tag]);
      setSearch("");
      setNewColor(null);
      setCreateError(null);
      setOpen(false);
    },
    // Someone else may have created the same-named tag first — attach theirs
    // instead of surfacing a confusing duplicate-name error.
    onError: async (err) => {
      const fresh = await getConsultantTags().catch(() => allTags);
      const existing = fresh.find(
        (t) => t.name.toLowerCase() === search.trim().toLowerCase(),
      );
      if (existing && !selectedTags.some((s) => s.id === existing.id)) {
        onChange([...selectedTags, existing]);
        setSearch("");
        setCreateError(null);
        setOpen(false);
        return;
      }
      setCreateError(
        err instanceof Error ? err.message : "Failed to create the tag.",
      );
    },
  });

  useEffect(() => {
    function handleClick(e: MouseEvent) {
      if (containerRef.current && !containerRef.current.contains(e.target as Node)) {
        setOpen(false);
      }
    }
    document.addEventListener("mousedown", handleClick);
    return () => document.removeEventListener("mousedown", handleClick);
  }, []);

  const filtered = allTags.filter(
    (t) =>
      t.name.toLowerCase().includes(search.toLowerCase()) &&
      !selectedTags.some((s) => s.id === t.id),
  );

  const exactMatch = allTags.some(
    (t) => t.name.toLowerCase() === search.trim().toLowerCase(),
  );

  function select(tag: TagSummary) {
    onChange([...selectedTags, tag]);
    setSearch("");
    setOpen(false);
  }

  function remove(id: string) {
    onChange(selectedTags.filter((s) => s.id !== id));
  }

  function handleCreate() {
    const trimmed = search.trim();
    if (!trimmed || creating) return;
    doCreateTag({ name: trimmed, color: newColor });
  }

  return (
    <div className="sm:col-span-2" ref={containerRef}>
      {selectedTags.length > 0 && (
        <div className="flex flex-wrap gap-1.5 mb-2">
          {selectedTags.map((tag) => (
            <span
              key={tag.id}
              style={tag.color ? { borderColor: tag.color + "40", color: tag.color } : undefined}
              className="inline-flex items-center gap-1 rounded-full border border-border px-2.5 py-0.5 text-xs font-medium text-muted-foreground"
            >
              {tag.name}
              <button
                type="button"
                onClick={() => remove(tag.id)}
                className="hover:opacity-70 leading-none"
                aria-label={`Remove ${tag.name}`}
              >
                <X className="size-3" />
              </button>
            </span>
          ))}
        </div>
      )}

      <div className="relative">
        <div className="flex items-center gap-2 rounded-lg border border-border bg-background px-3 py-2 focus-within:ring-1 focus-within:ring-primary">
          <Tag className="size-3.5 text-muted-foreground shrink-0" />
          <input
            value={search}
            onChange={(e) => { setSearch(e.target.value); setCreateError(null); setOpen(true); }}
            onFocus={() => setOpen(true)}
            placeholder="Search or create a tag…"
            maxLength={CONSULTANT_LIMITS.tagName}
            aria-label="Search or create a tag"
            className="flex-1 bg-transparent text-sm text-foreground placeholder:text-muted-foreground focus:outline-none"
          />
        </div>

        {open && (search || filtered.length > 0) && (
          <div className="absolute z-20 mt-1 w-full rounded-lg border border-border bg-card shadow-lg">
            {filtered.length > 0 && (
              <div className="max-h-40 overflow-y-auto py-1">
                {filtered.map((tag) => (
                  <button
                    key={tag.id}
                    type="button"
                    onMouseDown={(e) => { e.preventDefault(); select(tag); }}
                    className="w-full flex items-center gap-2 px-3 py-2 text-sm hover:bg-muted/50 text-left"
                  >
                    <span
                      className="size-2.5 rounded-full shrink-0 border border-border/50"
                      style={{ background: tag.color ?? "var(--muted)" }}
                    />
                    {tag.name}
                  </button>
                ))}
              </div>
            )}

            {search.trim() && !exactMatch && !tagPerms.canCreate && (
              <div className={cn("p-2", filtered.length > 0 && "border-t border-border")}>
                <div className="flex items-start gap-2 rounded-md border border-destructive/30 bg-destructive/5 px-3 py-2 text-xs text-destructive">
                  <AlertCircle className="size-3.5 shrink-0 mt-0.5" />
                  <span>
                    You do not have permission to create tags. You can attach an
                    existing tag, or ask an administrator to add
                    &ldquo;{search.trim()}&rdquo;.
                  </span>
                </div>
              </div>
            )}

            {search.trim() && !exactMatch && tagPerms.canCreate && (
              <div className={cn("p-2", filtered.length > 0 && "border-t border-border")}>
                <div className="flex items-center gap-2 px-1 mb-2">
                  <span className="text-[11px] text-muted-foreground">Color:</span>
                  {TAG_COLORS.map((c) => (
                    <button
                      key={c}
                      type="button"
                      onMouseDown={(e) => { e.preventDefault(); setNewColor(newColor === c ? null : c); }}
                      className="size-4 rounded-full border-2 transition-transform hover:scale-110"
                      style={{
                        background: c,
                        borderColor: newColor === c ? "var(--foreground)" : "transparent",
                      }}
                      aria-label={c}
                    />
                  ))}
                </div>
                <button
                  type="button"
                  onMouseDown={(e) => { e.preventDefault(); handleCreate(); }}
                  disabled={creating}
                  className="w-full flex items-center gap-2 rounded-md px-3 py-2 text-sm text-primary hover:bg-muted/50 disabled:opacity-60 text-left"
                >
                  {creating
                    ? <Loader2 className="size-3.5 animate-spin" />
                    : <Plus className="size-3.5" />}
                  Create &ldquo;{search.trim()}&rdquo;
                  {newColor && (
                    <span className="size-2.5 rounded-full ml-1" style={{ background: newColor }} />
                  )}
                </button>
                {createError && (
                  <div className="mt-2 flex items-start gap-2 rounded-md border border-destructive/30 bg-destructive/5 px-3 py-2 text-xs text-destructive">
                    <AlertCircle className="size-3.5 shrink-0 mt-0.5" />
                    <span>{createError}</span>
                  </div>
                )}
              </div>
            )}

            {filtered.length === 0 && !search.trim() && (
              <p className="px-3 py-3 text-sm text-muted-foreground">
                Type to search or create a tag.
              </p>
            )}
          </div>
        )}
      </div>
    </div>
  );
}

// Mirrors the CURRENCIES list used across the accounting "new" forms
// (invoices/bills/payments/credit-notes) — no shared constant exists yet.
const CURRENCIES = ["USD", "EUR", "GBP", "CAD", "AUD", "JPY", "CHF"];

const STATUS_OPTIONS = CONSULTANT_STATUSES.map((value) => ({
  value,
  label: CONSULTANT_STATUS_LABELS[value],
}));

const RATE_LABELS = { hourly_rate: "Hourly rate", daily_rate: "Daily rate" } as const;

/** Mirrors the backend's rate rules (CB-06/07/08/09): refuse, never coerce. */
function rateError(raw: string, field: keyof typeof RATE_LABELS): string | null {
  const label = RATE_LABELS[field];
  const text = raw.trim();
  if (text === "") return null;
  if (!/^-?\d*(\.\d*)?$/.test(text) || text === "-" || text === ".") {
    return `${label} must be a number.`;
  }
  const value = Number(text);
  if (Number.isNaN(value)) return `${label} must be a number.`;
  if (value < 0) return `${label} can't be negative.`;
  if (value > CONSULTANT_LIMITS.maxRate) {
    return `${label} must be ${CONSULTANT_LIMITS.maxRate.toLocaleString()} or less.`;
  }
  if ((text.split(".")[1] ?? "").length > 2) return `${label} can have at most 2 decimal places.`;
  return null;
}

function FieldErrorText({ children }: { children: React.ReactNode }) {
  return <p className="text-xs text-destructive">{children}</p>;
}

// ── component ──────────────────────────────────────────────────────────────

export function ConsultantFormContent({
  mode,
  initial,
  onSaved,
  onCancel,
}: {
  mode: "create" | "edit";
  initial?: ConsultantResponse;
  onSaved?: (updated: ConsultantResponse) => void;
  onCancel?: () => void;
}) {
  const router = useRouter();
  const qc = useQueryClient();
  const isEdit = mode === "edit" && !!initial;

  const [name, setName] = useState(initial?.name ?? "");
  const [workEmail, setWorkEmail] = useState(initial?.work_email ?? "");
  const [workPhone, setWorkPhone] = useState(initial?.work_phone ?? "");
  const [jobTitle, setJobTitle] = useState(initial?.job_title ?? "");
  const [managerType, setManagerType] = useState<"employee" | "consultant">(
    initial?.consultant_manager_id ? "consultant" : "employee",
  );
  const [managerId, setManagerId] = useState(initial?.manager_id ?? "");
  const [consultantManagerId, setConsultantManagerId] = useState(
    initial?.consultant_manager_id ?? "",
  );
  const [partnerId, setPartnerId] = useState(initial?.partner_id ?? "");
  // Optional links to this person's user account / employee record — their
  // photo becomes the consultant's photo.
  const [userId, setUserId] = useState(initial?.user_id ?? "");
  const [employeeId, setEmployeeId] = useState(initial?.employee_id ?? "");
  const [hourlyRate, setHourlyRate] = useState(initial?.hourly_rate?.toString() ?? "");
  const [dailyRate, setDailyRate] = useState(initial?.daily_rate?.toString() ?? "");
  const { defaultCurrency } = useSettings();
  // Edit: pin to the consultant's saved currency. Create: track only an
  // explicit override so the field stays in sync if defaultCurrency loads
  // in after mount, same pattern as the accounting "new" forms.
  const [currencyOverride, setCurrencyOverride] = useState<string | null>(
    initial?.currency ?? null,
  );
  const currency = currencyOverride ?? defaultCurrency;
  const [startDate, setStartDate] = useState(initial?.start_date ?? "");
  const [endDate, setEndDate] = useState(initial?.end_date ?? "");
  const [status, setStatus] = useState<ConsultantStatus>(initial?.status ?? "onboarding");
  const [notes, setNotes] = useState(initial?.notes ?? "");
  const [selectedTags, setSelectedTags] = useState<TagSummary[]>(initial?.tags ?? []);
  const [formError, setFormError] = useState<string | null>(null);
  const [fieldErrors, setFieldErrors] = useState<FieldErrors>({});
  const [saved, setSaved] = useState(false);

  // Dirty = anything differs from what the form opened with (CB-21/22).
  const snapshot = JSON.stringify([
    name, workEmail, workPhone, jobTitle, managerType, managerId, consultantManagerId,
    partnerId, userId, employeeId, hourlyRate, dailyRate, currencyOverride, startDate, endDate,
    status, notes,
    selectedTags.map((t) => t.id),
  ]);
  const [initialSnapshot] = useState(snapshot);
  const isDirty = snapshot !== initialSnapshot;

  /** Wrap a setter so editing a field clears that field's error (CB-20). */
  function edit<T>(field: string, setter: (v: T) => void) {
    return (v: T) => {
      setter(v);
      setFieldErrors((errs) => clearField(errs, field));
    };
  }

  const { data: employees = [] } = useQuery({
    queryKey: ["consultant-management", "manager-picker"],
    queryFn: () => fetchAllPages((p) => getEmployees({ status: "active", page: p, size: 100 })),
    staleTime: 5 * 60 * 1000,
  });

  const { data: linkableUsers = [] } = useQuery({
    queryKey: ["consultant-management", "linkable-users"],
    queryFn: getConsultantLinkableUsers,
    staleTime: 5 * 60 * 1000,
  });

  const { data: consultants = [] } = useQuery({
    queryKey: ["consultant-management", "consultant-manager-picker"],
    queryFn: () => fetchAllPages((p) => getConsultants({ page: p, size: 100 })),
    staleTime: 5 * 60 * 1000,
  });
  const consultantManagerOptions = consultants.filter((c) => c.id !== initial?.id);

  const { data: partners = [] } = useQuery({
    queryKey: ["consultant-management", "partner-picker"],
    queryFn: () => fetchAllPages((p) => getPartners({ page: p, size: 100 })),
    staleTime: 5 * 60 * 1000,
    enabled: !isEdit,
  });

  const { mutate: save, isPending: saving } = useMutation({
    mutationFn: async () => {
      const payload = {
        name: name.trim(),
        work_email: workEmail.trim() || null,
        work_phone: workPhone.trim() || null,
        job_title: jobTitle.trim() || null,
        manager_id: managerType === "employee" ? managerId || null : null,
        consultant_manager_id: managerType === "consultant" ? consultantManagerId || null : null,
        user_id: userId || null,
        employee_id: employeeId || null,
        hourly_rate: hourlyRate.trim() ? Number(hourlyRate) : null,
        daily_rate: dailyRate.trim() ? Number(dailyRate) : null,
        currency,
        start_date: startDate || null,
        end_date: endDate || null,
        status,
        notes: notes.trim() || null,
      };
      const saved = isEdit
        ? await updateConsultant(initial!.id, payload)
        : await createConsultant({ ...payload, partner_id: partnerId || null });
      // Persist the tag assignment via the dedicated endpoint (set semantics);
      // the consultant create/update payload does not handle tags.
      return setConsultantTags(saved.id, selectedTags.map((t) => t.id));
    },
    onSuccess: (result) => {
      setSaved(true);
      setFieldErrors({});
      setFormError(null);
      toast("Saved");
      qc.invalidateQueries({ queryKey: queryKeys.consultantManagement.consultants.all() });
      if (isEdit) {
        onSaved?.(result);
      } else {
        router.push(`/consultant-management/${result.id}`);
      }
    },
    onError: (err) => {
      setFieldErrors(fieldErrorsFrom(err));
      setFormError(formErrorFrom(err));
    },
  });

  const { guard, dialog } = useUnsavedChanges(isDirty && !saving && !saved);

  /** Every client-side rule at once, mirroring the API (CB-18). */
  function validate(): FieldErrors {
    const errs: FieldErrors = {};
    if (!name.trim()) errs.name = "Name is required.";
    if (workEmail.trim() && !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(workEmail.trim())) {
      errs.work_email = "Work email must be a valid email address.";
    }
    if (startDate && endDate && endDate < startDate) errs.end_date = CONTRACT_DATE_MESSAGE;
    const hourly = rateError(hourlyRate, "hourly_rate");
    if (hourly) errs.hourly_rate = hourly;
    const daily = rateError(dailyRate, "daily_rate");
    if (daily) errs.daily_rate = daily;
    return errs;
  }

  function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    const errs = validate();
    setFieldErrors(errs);
    if (Object.keys(errs).length > 0) {
      setFormError(null);
      return;
    }
    setFormError(null);
    save();
  }

  function handleCancel() {
    guard(() => {
      setFieldErrors({});
      setFormError(null);
      if (onCancel) onCancel();
      else router.back();
    });
  }

  return (
    <form onSubmit={handleSubmit} noValidate className="flex flex-col h-full">
      {dialog}
      {/* sticky header */}
      <div className="flex flex-wrap items-center justify-between gap-2 px-5 py-3.5 border-b border-border bg-card/50 shrink-0">
        <div className="min-w-0">
          <p className="text-[11px] text-muted-foreground">
            Consultant Management / {isEdit ? "Edit" : "New"}
          </p>
          <h1
            className="text-base font-semibold text-foreground leading-tight truncate"
            title={isEdit ? initial!.name : undefined}
          >
            {isEdit ? initial!.name : "New Consultant"}
          </h1>
        </div>
        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={handleCancel}
            className="rounded-lg border border-border px-3 py-1.5 text-xs font-medium text-foreground hover:bg-muted/50 transition-colors"
          >
            Cancel
          </button>
          <button
            type="submit"
            disabled={saving || (isEdit && !isDirty)}
            title={isEdit && !isDirty ? "Nothing has changed yet" : undefined}
            className="flex items-center gap-1.5 rounded-lg bg-primary px-3 py-1.5 text-xs font-medium text-primary-foreground hover:bg-primary/90 disabled:opacity-60 transition-colors"
          >
            {saving && <Loader2 className="size-3.5 animate-spin" />}
            {isEdit ? "Save Changes" : "Save"}
          </button>
        </div>
      </div>

      {/* scrollable body */}
      <div className="flex-1 overflow-auto px-4 py-5 flex flex-col gap-5 max-w-4xl mx-auto w-full">
        {formError && (
          <div className="flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
            <AlertCircle className="size-4 shrink-0" />
            {formError}
          </div>
        )}

        <SectionCard title="General Information">
          <div className="py-4 grid grid-cols-1 sm:grid-cols-2 gap-4">
            <Field label="Name" required>
              <input
                value={name}
                onChange={(e) => edit("name", setName)(e.target.value)}
                placeholder="Consultant name"
                maxLength={CONSULTANT_LIMITS.name}
                aria-invalid={!!fieldErrors.name}
                className={inputClass}
              />
              {fieldErrors.name && <FieldErrorText>{fieldErrors.name}</FieldErrorText>}
            </Field>
            <Field label="Job Title">
              <input
                value={jobTitle}
                onChange={(e) => edit("job_title", setJobTitle)(e.target.value)}
                placeholder="e.g. Interim CFO"
                maxLength={CONSULTANT_LIMITS.jobTitle}
                className={inputClass}
              />
              {fieldErrors.job_title && <FieldErrorText>{fieldErrors.job_title}</FieldErrorText>}
            </Field>
            <Field label="Work Email">
              <input
                type="email"
                value={workEmail}
                onChange={(e) => edit("work_email", setWorkEmail)(e.target.value)}
                maxLength={CONSULTANT_LIMITS.workEmail}
                aria-invalid={!!fieldErrors.work_email}
                className={inputClass}
              />
              {fieldErrors.work_email && <FieldErrorText>{fieldErrors.work_email}</FieldErrorText>}
            </Field>
            <Field label="Work Phone">
              <input
                value={workPhone}
                onChange={(e) => edit("work_phone", setWorkPhone)(e.target.value)}
                maxLength={CONSULTANT_LIMITS.workPhone}
                className={inputClass}
              />
              {fieldErrors.work_phone && <FieldErrorText>{fieldErrors.work_phone}</FieldErrorText>}
            </Field>
            <Field label="Reports To">
              <div className="flex flex-col gap-2">
                <div className="flex items-center gap-1 rounded-lg border border-border bg-muted/40 p-1 w-fit">
                  {[
                    { value: "employee" as const, label: "Employee" },
                    { value: "consultant" as const, label: "Consultant" },
                  ].map((opt) => (
                    <button
                      key={opt.value}
                      type="button"
                      onClick={() => {
                        setManagerType(opt.value);
                        setFieldErrors((errs) =>
                          clearField(clearField(errs, "manager_id"), "consultant_manager_id"),
                        );
                      }}
                      className={cn(
                        "rounded-md px-3 py-1 text-xs font-medium transition-colors",
                        managerType === opt.value
                          ? "bg-card text-foreground shadow-sm"
                          : "text-muted-foreground hover:text-foreground",
                      )}
                    >
                      {opt.label}
                    </button>
                  ))}
                </div>
                {managerType === "employee" ? (
                  <SearchableSelect
                    value={managerId}
                    onChange={edit("manager_id", setManagerId)}
                    placeholder="No manager"
                    options={[
                      { value: "", label: "No manager" },
                      ...employees.map((emp) => ({
                        value: emp.id,
                        label: displayName(emp.first_name, emp.last_name, emp.preferred_name),
                      })),
                    ]}
                  />
                ) : (
                  <SearchableSelect
                    value={consultantManagerId}
                    onChange={edit("consultant_manager_id", setConsultantManagerId)}
                    placeholder="No manager"
                    options={[
                      { value: "", label: "No manager" },
                      ...consultantManagerOptions.map((c) => ({ value: c.id, label: c.name })),
                    ]}
                  />
                )}
                {(fieldErrors.manager_id || fieldErrors.consultant_manager_id) && (
                  <FieldErrorText>
                    {fieldErrors.manager_id ?? fieldErrors.consultant_manager_id}
                  </FieldErrorText>
                )}
              </div>
            </Field>
            {!isEdit && (
              <Field label="Vendor / Partner">
                <SearchableSelect
                  value={partnerId}
                  onChange={edit("partner_id", setPartnerId)}
                  placeholder="None"
                  options={[
                    { value: "", label: "None" },
                    ...partners.map((p) => ({ value: p.id, label: p.name })),
                  ]}
                />
                {fieldErrors.partner_id && <FieldErrorText>{fieldErrors.partner_id}</FieldErrorText>}
              </Field>
            )}
            <Field label="Status">
              <SearchableSelect
                value={status}
                onChange={(v) => edit("status", setStatus)(v as ConsultantStatus)}
                options={STATUS_OPTIONS}
              />
              {fieldErrors.status && <FieldErrorText>{fieldErrors.status}</FieldErrorText>}
            </Field>
            <Field label="Tags">
              <TagSelector
                selectedTags={selectedTags}
                onChange={edit("tag_ids", setSelectedTags)}
              />
              {fieldErrors.tag_ids && <FieldErrorText>{fieldErrors.tag_ids}</FieldErrorText>}
            </Field>
            <Field label="Linked User">
              <SearchableSelect
                value={userId}
                onChange={edit("user_id", setUserId)}
                placeholder="None"
                options={[
                  { value: "", label: "None" },
                  // Keep the saved link listed even if the account is now inactive.
                  ...(initial?.linked_user && !linkableUsers.some((u) => u.id === initial.linked_user!.id)
                    ? [{ value: initial.linked_user.id, label: initial.linked_user.name }]
                    : []),
                  ...linkableUsers.map((u) => ({
                    value: u.id,
                    label: u.name === u.email ? u.email : `${u.name} (${u.email})`,
                  })),
                ]}
              />
              {fieldErrors.user_id ? (
                <FieldErrorText>{fieldErrors.user_id}</FieldErrorText>
              ) : (
                <p className="text-[11px] text-muted-foreground">
                  Their profile picture becomes the consultant&apos;s photo.
                </p>
              )}
            </Field>
            <Field label="Linked Employee">
              <SearchableSelect
                value={employeeId}
                onChange={edit("employee_id", setEmployeeId)}
                placeholder="None"
                options={[
                  { value: "", label: "None" },
                  ...(initial?.linked_employee && !employees.some((e) => e.id === initial.linked_employee!.id)
                    ? [{ value: initial.linked_employee.id, label: initial.linked_employee.name }]
                    : []),
                  ...employees.map((e) => ({
                    value: e.id,
                    label: displayName(e.first_name, e.last_name, e.preferred_name),
                  })),
                ]}
              />
              {fieldErrors.employee_id ? (
                <FieldErrorText>{fieldErrors.employee_id}</FieldErrorText>
              ) : (
                <p className="text-[11px] text-muted-foreground">
                  Their photo is used when no linked user has one.
                </p>
              )}
            </Field>
          </div>
        </SectionCard>

        <SectionCard title="Contract Details">
          <div className="py-4 grid grid-cols-1 sm:grid-cols-2 gap-4">
            <Field label="Contract Start Date">
              <input
                type="date"
                value={startDate ?? ""}
                onChange={(e) => {
                  edit("start_date", setStartDate)(e.target.value);
                  setFieldErrors((errs) => clearField(errs, "end_date"));
                }}
                className={inputClass}
              />
              {fieldErrors.start_date && <FieldErrorText>{fieldErrors.start_date}</FieldErrorText>}
            </Field>
            <Field label="Contract End Date">
              <input
                type="date"
                value={endDate ?? ""}
                onChange={(e) => edit("end_date", setEndDate)(e.target.value)}
                min={startDate || undefined}
                aria-invalid={!!fieldErrors.end_date}
                className={inputClass}
              />
              {fieldErrors.end_date && <FieldErrorText>{fieldErrors.end_date}</FieldErrorText>}
            </Field>
            <Field label="Currency">
              <SearchableSelect
                value={currency}
                onChange={edit("currency", (v: string) => setCurrencyOverride(v))}
                options={Array.from(new Set([...CURRENCIES, currency])).map((c) => ({
                  value: c,
                  label: c,
                }))}
              />
              {fieldErrors.currency && <FieldErrorText>{fieldErrors.currency}</FieldErrorText>}
            </Field>
            <Field label={`Hourly Rate (${currency})`}>
              <input
                type="text"
                inputMode="decimal"
                placeholder="0.00"
                value={hourlyRate}
                onChange={(e) => edit("hourly_rate", setHourlyRate)(e.target.value)}
                aria-invalid={!!fieldErrors.hourly_rate}
                className={inputClass}
              />
              {fieldErrors.hourly_rate && <FieldErrorText>{fieldErrors.hourly_rate}</FieldErrorText>}
            </Field>
            <Field label={`Daily Rate (${currency})`}>
              <input
                type="text"
                inputMode="decimal"
                placeholder="0.00"
                value={dailyRate}
                onChange={(e) => edit("daily_rate", setDailyRate)(e.target.value)}
                aria-invalid={!!fieldErrors.daily_rate}
                className={inputClass}
              />
              {fieldErrors.daily_rate && <FieldErrorText>{fieldErrors.daily_rate}</FieldErrorText>}
            </Field>
          </div>
        </SectionCard>

        <SectionCard title="Notes">
          <div className="py-4">
            <textarea
              value={notes}
              onChange={(e) => edit("notes", setNotes)(e.target.value)}
              rows={4}
              aria-label="Notes"
              className={cn(inputClass, "w-full resize-none")}
            />
            {fieldErrors.notes && <FieldErrorText>{fieldErrors.notes}</FieldErrorText>}
          </div>
        </SectionCard>
      </div>
    </form>
  );
}
