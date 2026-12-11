"use client";

import { PermissionGate } from "@/components/shared/PermissionGate";
import { AccessDenied } from "@/components/shared/AccessDenied";
import { useState, useMemo } from "react";
import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { queryKeys } from "@/lib/query-keys";
import { useRouter } from "next/navigation";
import { useAppPermissions } from "@/lib/use-app-permissions";
import {
  Search,
  Filter,
  LayoutGrid,
  List,
  ChevronDown,
  Mail,
  Phone,
  MessageSquare,
  Users,
  UserCheck,
  Building2,
  UserPlus,
  AlertCircle,
  Loader2,
  Layers,
  Check,
  Plus,
  Trash2,
  X,
} from "lucide-react";
import Image from "next/image";
import { cn } from "@/lib/utils";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import {
  getEmployees,
  getEmployeeSummary,
  getDepartments,
  getEmployeeReportAccess,
  fetchAllPages,
  fetchHandsonReportPreview,
  fetchSessionReportPreview,
  fetchJobDescriptionReportPreview,
  fetchCvReportPreview,
  fetchCurriculumReportPreview,
  bulkDeleteEmployees,
  EMPLOYEE_PAGER_SCOPE,
  displayName,
  isNewThisMonth,
  type EmployeeListItem,
  type EmploymentType,
} from "@/lib/hr";
import { openBlobInline } from "@/components/hr/document-signoff";
import { fetchSopReadPdf } from "@/lib/sop-tracker";
import { conversationHref, openDm } from "@/lib/synapse";
import { ApiError, API_BASE } from "@/lib/api-client";
import { useSynapseStore, selectOnlineUserIds } from "@/store/synapse-store";
import { Modal } from "@/components/shared/Modal";
import { SortHeader } from "@/components/shared/SortHeader";
import { useUrlFilters } from "@/lib/use-url-filters";
import { useDebouncedValue } from "@/lib/use-list-state";
import { ariaSort, nextSort, sortParam, type SortDir } from "@/lib/list-sort";
import { ListPager } from "@/components/hr/ListKit";
import { rememberRecordList } from "@/lib/record-pager";
import { toast } from "@/lib/toast";

// ── Types ────────────────────────────────────────────────────────────────────

type EmployeeStatus = "active" | "inactive" | "on_leave";

type Employee = {
  id: string;
  name: string;
  title: string;
  email: string;
  phone: string;
  department: string;
  status: EmployeeStatus;
  employmentType: EmploymentType;
  userId: string | null;
  picture: string | null;
  isNew?: boolean;
};

// ── Helpers ──────────────────────────────────────────────────────────────────

function toEmployee(item: EmployeeListItem): Employee {
  return {
    id: item.id,
    name: displayName(item.first_name, item.last_name, item.preferred_name),
    title: item.job_title ?? "",
    email: item.work_email ?? "",
    phone: item.work_phone ?? "",
    department: item.department?.name ?? "",
    status: item.status,
    employmentType: item.employment_type,
    userId: item.user_id,
    picture: item.user_picture,
    isNew: isNewThisMonth(item.created_at),
  };
}

function getInitials(name: string): string {
  return name
    .split(" ")
    .filter(Boolean)
    .slice(0, 2)
    .map((w) => w[0].toUpperCase())
    .join("");
}

/** Employment status combined with the linked user's live online-ness (from the
 *  Synapse presence store): "On Leave"/"Inactive" always come from the employee
 *  record, but "Active" only shows green when that user actually has an open
 *  session right now — otherwise it reads as offline, even if still employed. */
function getStatusDisplay(
  status: EmployeeStatus,
  online: boolean,
): { color: string; label: string } {
  if (status === "on_leave") return { color: "bg-amber-400", label: "On Leave" };
  if (status === "inactive") return { color: "bg-muted-foreground/40", label: "Inactive" };
  return online
    ? { color: "bg-emerald-500", label: "Active" }
    : { color: "bg-muted-foreground/40", label: "Offline" };
}

// ── Custom filters ───────────────────────────────────────────────────────────
// Odoo-style "Add Custom Filter", same interaction as the Procedures documents
// board (frontend/components/sop-tracker/CustomFilterBuilder.tsx). The payload
// is sent to the API as JSON and applied in SQL (services._custom_filter_clause)
// so it works over the server-paged register.

type FilterField = "department" | "status" | "employment_type" | "job_title";
type FilterOperator = "is" | "is_not" | "contains" | "not_contains";
type FieldType = "select" | "text";

interface FilterCondition {
  field: FilterField;
  operator: FilterOperator;
  value: string;
}

interface FilterPayload {
  conditions: FilterCondition[];
  combinator: "and" | "or";
}

type GroupByField = "none" | "department" | "status" | "employment_type";

const FILTER_FIELD_OPTIONS: { value: FilterField; label: string; type: FieldType }[] = [
  { value: "department", label: "Department", type: "select" },
  { value: "status", label: "Status", type: "select" },
  { value: "employment_type", label: "Employment Type", type: "select" },
  { value: "job_title", label: "Job Title", type: "text" },
];

const STATUS_OPTIONS: { value: EmployeeStatus; label: string }[] = [
  { value: "active", label: "Active" },
  { value: "on_leave", label: "On Leave" },
  { value: "inactive", label: "Inactive" },
];

const EMPLOYMENT_TYPE_OPTIONS: { value: EmploymentType; label: string }[] = [
  { value: "full_time", label: "Full Time" },
  { value: "part_time", label: "Part Time" },
  { value: "contractor", label: "Contractor" },
  { value: "intern", label: "Intern" },
];

const FILTER_OPERATOR_OPTIONS: Record<FieldType, { value: FilterOperator; label: string }[]> = {
  select: [
    { value: "is", label: "is" },
    { value: "is_not", label: "is not" },
  ],
  text: [
    { value: "contains", label: "contains" },
    { value: "not_contains", label: "doesn't contain" },
  ],
};

function filterFieldType(field: FilterField): FieldType {
  return FILTER_FIELD_OPTIONS.find((f) => f.value === field)?.type ?? "text";
}

function emptyFilterCondition(): FilterCondition {
  return { field: "department", operator: "is", value: "" };
}

function EmployeeFilterBuilder({
  value,
  onChange,
  onClose,
  departmentNames,
  statusOptions,
}: {
  value: FilterPayload | null;
  onChange: (payload: FilterPayload | null) => void;
  onClose: () => void;
  departmentNames: string[];
  statusOptions: { value: EmployeeStatus; label: string }[];
}) {
  const [draft, setDraft] = useState<FilterPayload>(
    () => value ?? { conditions: [emptyFilterCondition()], combinator: "and" },
  );

  function updateCondition(index: number, patch: Partial<FilterCondition>) {
    setDraft((prev) => ({
      ...prev,
      conditions: prev.conditions.map((c, i) => (i === index ? { ...c, ...patch } : c)),
    }));
  }

  function setConditionField(index: number, field: FilterField) {
    const type = filterFieldType(field);
    updateCondition(index, { field, operator: FILTER_OPERATOR_OPTIONS[type][0].value, value: "" });
  }

  function addCondition() {
    setDraft((prev) => ({ ...prev, conditions: [...prev.conditions, emptyFilterCondition()] }));
  }

  function removeCondition(index: number) {
    setDraft((prev) => ({ ...prev, conditions: prev.conditions.filter((_, i) => i !== index) }));
  }

  function apply() {
    onChange(draft.conditions.some((c) => c.value) ? draft : null);
    onClose();
  }

  function clear() {
    onChange(null);
    onClose();
  }

  return (
    <div className="border-b border-border bg-card/30 px-4 py-3 sm:px-6">
      <div className="flex items-center justify-between gap-3 mb-3">
        <div className="flex items-center gap-2 text-xs">
          <span className="font-medium text-foreground">Match</span>
          <div className="flex items-center rounded-md border border-border overflow-hidden h-7">
            {(["and", "or"] as const).map((c) => (
              <button
                key={c}
                onClick={() => setDraft((prev) => ({ ...prev, combinator: c }))}
                className={cn(
                  "px-2.5 h-full text-xs font-medium transition-colors",
                  draft.combinator === c
                    ? "bg-primary text-white"
                    : "text-muted-foreground hover:bg-muted",
                )}
              >
                {c === "and" ? "All conditions" : "Any condition"}
              </button>
            ))}
          </div>
        </div>
        <button
          onClick={onClose}
          className="text-muted-foreground hover:text-foreground"
          aria-label="Close filter panel"
        >
          <X className="size-4" />
        </button>
      </div>

      <div className="flex flex-col gap-2">
        {draft.conditions.map((condition, index) => {
          const type = filterFieldType(condition.field);
          const inputClass =
            "h-8 rounded-md border border-input bg-background px-2 text-xs text-foreground focus:outline-none focus:ring-2 focus:ring-ring";
          return (
            <div key={index} className="flex items-center gap-2 flex-wrap">
              <select
                value={condition.field}
                onChange={(e) => setConditionField(index, e.target.value as FilterField)}
                className={inputClass}
              >
                {FILTER_FIELD_OPTIONS.map((f) => (
                  <option key={f.value} value={f.value}>{f.label}</option>
                ))}
              </select>

              <select
                value={condition.operator}
                onChange={(e) => updateCondition(index, { operator: e.target.value as FilterOperator })}
                className={inputClass}
              >
                {FILTER_OPERATOR_OPTIONS[type].map((op) => (
                  <option key={op.value} value={op.value}>{op.label}</option>
                ))}
              </select>

              {condition.field === "department" ? (
                <select
                  value={condition.value}
                  onChange={(e) => updateCondition(index, { value: e.target.value })}
                  className={inputClass}
                >
                  <option value="">— Select —</option>
                  {departmentNames.map((name) => (
                    <option key={name} value={name}>{name}</option>
                  ))}
                </select>
              ) : condition.field === "status" ? (
                <select
                  value={condition.value}
                  onChange={(e) => updateCondition(index, { value: e.target.value })}
                  className={inputClass}
                >
                  <option value="">— Select —</option>
                  {statusOptions.map((s) => (
                    <option key={s.value} value={s.value}>{s.label}</option>
                  ))}
                </select>
              ) : condition.field === "employment_type" ? (
                <select
                  value={condition.value}
                  onChange={(e) => updateCondition(index, { value: e.target.value })}
                  className={inputClass}
                >
                  <option value="">— Select —</option>
                  {EMPLOYMENT_TYPE_OPTIONS.map((t) => (
                    <option key={t.value} value={t.value}>{t.label}</option>
                  ))}
                </select>
              ) : (
                <input
                  type="text"
                  value={condition.value}
                  onChange={(e) => updateCondition(index, { value: e.target.value })}
                  placeholder="Value"
                  className={cn(inputClass, "w-40")}
                />
              )}

              <button
                onClick={() => removeCondition(index)}
                className="text-muted-foreground hover:text-destructive"
                aria-label="Remove condition"
              >
                <Trash2 className="size-3.5" />
              </button>
            </div>
          );
        })}
      </div>

      <div className="mt-3 flex items-center justify-between">
        <button
          onClick={addCondition}
          className="inline-flex items-center gap-1.5 text-xs font-medium text-primary hover:text-primary/80"
        >
          <Plus className="size-3.5" />
          Add condition
        </button>
        <div className="flex items-center gap-2">
          <button
            onClick={clear}
            className="rounded-md border border-border px-3 py-1.5 text-xs font-medium text-foreground hover:bg-muted/50 transition-colors"
          >
            Clear
          </button>
          <button
            onClick={apply}
            className="rounded-md bg-primary px-3 py-1.5 text-xs font-medium text-primary-foreground hover:bg-primary/90 transition-colors"
          >
            Apply
          </button>
        </div>
      </div>
    </div>
  );
}

// ── Avatar ───────────────────────────────────────────────────────────────────

/** Shows the linked user's profile picture when available, falling back to
 *  initials — mirrors the Avatar pattern on the account Profile page. */
function EmployeeAvatar({
  picture,
  name,
  size,
}: {
  picture: string | null;
  name: string;
  size: "lg" | "sm";
}) {
  const dims = size === "lg" ? 64 : 36;
  const sizeClasses =
    size === "lg"
      ? "size-16 text-lg shadow-md"
      : "size-9 text-xs";

  if (picture) {
    return (
      <Image
        src={picture.startsWith("http") ? picture : `${API_BASE}${picture}`}
        alt={name}
        width={dims}
        height={dims}
        unoptimized
        className={cn("rounded-full object-cover shrink-0", sizeClasses)}
      />
    );
  }

  return (
    <div
      className={cn(
        "rounded-full bg-primary flex items-center justify-center text-white font-bold shrink-0",
        sizeClasses,
      )}
    >
      {getInitials(name)}
    </div>
  );
}

// ── Message button ────────────────────────────────────────────────────────────

/** Opens (or reuses) a DM with the employee's linked user and navigates to it.
 *  Disabled when the employee has no linked user account. Stops propagation so
 *  it doesn't trigger the surrounding card/row navigation. */
function MessageButton({
  userId,
  className,
}: {
  userId: string | null;
  className?: string;
}) {
  const router = useRouter();
  const [busy, setBusy] = useState(false);
  const disabled = !userId || busy;

  async function handleClick(e: React.MouseEvent) {
    e.stopPropagation();
    if (!userId || busy) return;
    setBusy(true);
    try {
      const channel = await openDm(userId);
      router.push(conversationHref(channel.id, "dm"));
    } catch {
      setBusy(false);
    }
  }

  return (
    <button
      type="button"
      onClick={handleClick}
      disabled={disabled}
      title={userId ? "Send message" : "No linked user account"}
      className={cn(
        "flex items-center justify-center rounded-full transition-colors duration-150",
        userId
          ? "cursor-pointer text-muted-foreground hover:text-primary hover:bg-primary/10"
          : "cursor-not-allowed text-muted-foreground/30",
        busy && "opacity-60",
        className,
      )}
    >
      <MessageSquare className="size-3.5" />
    </button>
  );
}

// ── Skeleton ──────────────────────────────────────────────────────────────────

function SkeletonCard() {
  return (
    <div className="flex flex-col items-center gap-3 rounded-xl border border-border bg-card px-4 pt-5 pb-4 animate-pulse">
      <div className="size-16 rounded-full bg-muted shrink-0" />
      <div className="w-full space-y-2 text-center">
        <div className="h-3 bg-muted rounded w-3/4 mx-auto" />
        <div className="h-2.5 bg-muted rounded w-1/2 mx-auto" />
        <div className="h-5 bg-muted rounded-full w-1/3 mx-auto mt-1" />
      </div>
      <div className="w-full space-y-1.5 border-t border-border pt-3 mt-1">
        <div className="h-2.5 bg-muted rounded w-full" />
        <div className="h-2.5 bg-muted rounded w-2/3" />
      </div>
    </div>
  );
}

function SkeletonRow({ selectable }: { selectable: boolean }) {
  return (
    <tr className="border-b border-border animate-pulse">
      {selectable && (
        <td className="px-4 py-3"><div className="size-3.5 rounded bg-muted" /></td>
      )}
      <td className="px-4 py-3">
        <div className="flex items-center gap-3">
          <div className="size-9 rounded-full bg-muted shrink-0" />
          <div className="h-3 bg-muted rounded w-28" />
        </div>
      </td>
      <td className="px-4 py-3"><div className="h-3 bg-muted rounded w-36" /></td>
      <td className="px-4 py-3"><div className="h-5 bg-muted rounded-full w-24" /></td>
      <td className="px-4 py-3"><div className="h-3 bg-muted rounded w-40" /></td>
      <td className="px-4 py-3"><div className="h-3 bg-muted rounded w-24" /></td>
      <td className="px-4 py-3"><div className="h-3 bg-muted rounded w-14" /></td>
      <td className="px-4 py-3" />
    </tr>
  );
}

// ── Stat Card ─────────────────────────────────────────────────────────────────

function StatCard({
  icon: Icon,
  label,
  value,
  sub,
  accent,
}: {
  icon: React.ElementType;
  label: string;
  value: string | number;
  sub?: string;
  accent?: string;
}) {
  return (
    <div className="flex items-center gap-4 rounded-xl border border-border bg-card px-5 py-4">
      <div
        className={cn(
          "flex items-center justify-center size-11 rounded-xl shrink-0",
          accent ?? "bg-primary/10 dark:bg-primary/8"
        )}
      >
        <Icon
          className={cn(
            "size-5",
            accent ? "text-white" : "text-primary"
          )}
        />
      </div>
      <div>
        <p className="text-2xl font-bold text-foreground leading-none">{value}</p>
        <p className="text-xs text-muted-foreground mt-1">{label}</p>
        {sub && <p className="text-[11px] text-emerald-500 mt-0.5">{sub}</p>}
      </div>
    </div>
  );
}

// ── Print link (report preview) ───────────────────────────────────────────────

function PrintLinkButton({
  label,
  fetchPdf,
}: {
  label: string;
  fetchPdf: () => Promise<Blob>;
}) {
  const [printing, setPrinting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function handleClick(e: React.MouseEvent) {
    e.stopPropagation();
    if (printing) return;
    setPrinting(true);
    setError(null);
    try {
      await openBlobInline(await fetchPdf());
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not open the report");
    } finally {
      setPrinting(false);
    }
  }

  return (
    <button
      type="button"
      onClick={handleClick}
      disabled={printing}
      title={error ?? label}
      className={cn(
        "flex items-center gap-1 text-[11px] font-medium text-primary hover:underline disabled:opacity-60 disabled:no-underline",
        error && "text-destructive",
      )}
    >
      {printing && <Loader2 className="size-3 animate-spin" />}
      {error ? "Failed" : label}
    </button>
  );
}

// ── Employee Card (Grid view) ─────────────────────────────────────────────────

function EmployeeCard({
  emp,
  canPrintReports,
  selectable,
  selected,
  onToggleSelect,
  onOpen,
}: {
  emp: Employee;
  canPrintReports: boolean;
  selectable: boolean;
  selected: boolean;
  onToggleSelect: (id: string) => void;
  onOpen: (id: string) => void;
}) {
  const online = useSynapseStore(selectOnlineUserIds).has(emp.userId ?? "");
  const status = getStatusDisplay(emp.status, online);

  return (
    <div
      onClick={() => onOpen(emp.id)}
      className={cn(
        "relative flex flex-col items-center gap-3 rounded-xl border border-border bg-card",
        "px-4 pt-5 pb-4 cursor-pointer transition-all duration-200",
        "hover:border-primary/40 hover:shadow-[0_0_20px_rgba(239,84,37,0.12)]",
        "hover:bg-primary/2 dark:hover:bg-primary/8"
      )}
    >
      {/* Selection checkbox */}
      {selectable && (
        <input
          type="checkbox"
          checked={selected}
          onChange={() => onToggleSelect(emp.id)}
          onClick={(e) => e.stopPropagation()}
          className="absolute top-2.5 left-2.5 size-3.5 rounded border-border accent-primary z-10"
        />
      )}

      {/* Status dot */}
      <span
        className={cn(
          "absolute top-3 right-3 size-2.5 rounded-full ring-2 ring-card",
          status.color
        )}
        title={status.label}
      />

      {/* New badge */}
      {emp.isNew && (
        <span className={cn(
          "absolute top-2.5 text-[10px] font-semibold text-primary bg-primary/10 dark:bg-primary/8 px-1.5 py-0.5 rounded-md",
          selectable ? "left-8" : "left-3",
        )}>
          New
        </span>
      )}

      {/* Avatar */}
      <EmployeeAvatar picture={emp.picture} name={emp.name} size="lg" />

      {/* Name + title */}
      <div className="text-center w-full min-w-0">
        <p className="font-semibold text-sm text-foreground leading-tight truncate">
          {emp.name}
        </p>
        <p className="text-[11px] text-muted-foreground mt-0.5 leading-tight line-clamp-2 text-center">
          {emp.title}
        </p>
        <span className="inline-block mt-1.5 text-[10px] font-medium text-primary/80 bg-primary/8 dark:bg-primary/10 px-2 py-0.5 rounded-full">
          {emp.department}
        </span>
      </div>

      {/* Contact info */}
      <div className="w-full space-y-1 border-t border-border pt-3 mt-1">
        {emp.email && (
          <div className="flex items-center gap-1.5 min-w-0">
            <Mail className="size-3 text-muted-foreground shrink-0" />
            <span className="text-[11px] text-muted-foreground truncate">{emp.email}</span>
          </div>
        )}
        {emp.phone && (
          <div className="flex items-center gap-1.5">
            <Phone className="size-3 text-muted-foreground shrink-0" />
            <span className="text-[11px] text-muted-foreground">{emp.phone}</span>
          </div>
        )}
      </div>

      {/* Action row */}
      <div className="w-full flex items-start justify-between gap-2 mt-1">
        <div className="flex flex-col items-start gap-1">
          {canPrintReports && (
            <>
              <PrintLinkButton label="SOPs Read" fetchPdf={() => fetchSopReadPdf(emp.id)} />
              <PrintLinkButton
                label="Print Hands-on Training"
                fetchPdf={() => fetchHandsonReportPreview(emp.id)}
              />
              <PrintLinkButton
                label="Print Training Sessions Attended"
                fetchPdf={() => fetchSessionReportPreview(emp.id)}
              />
              <PrintLinkButton
                label="Print Job Description"
                fetchPdf={() => fetchJobDescriptionReportPreview(emp.id)}
              />
              <PrintLinkButton label="Print CV" fetchPdf={() => fetchCvReportPreview(emp.id)} />
              <PrintLinkButton
                label="Print Curriculum"
                fetchPdf={() => fetchCurriculumReportPreview(emp.id)}
              />
            </>
          )}
        </div>
        <MessageButton userId={emp.userId} className="size-6 shrink-0" />
      </div>
    </div>
  );
}

// ── Employee Row (List view) ──────────────────────────────────────────────────

function EmployeeRow({
  emp,
  selectable,
  selected,
  onToggleSelect,
  onOpen,
}: {
  emp: Employee;
  selectable: boolean;
  selected: boolean;
  onToggleSelect: (id: string) => void;
  onOpen: (id: string) => void;
}) {
  const online = useSynapseStore(selectOnlineUserIds).has(emp.userId ?? "");
  const status = getStatusDisplay(emp.status, online);
  return (
    <tr
      onClick={() => onOpen(emp.id)}
      className={cn(
        "border-b border-border transition-colors duration-150",
        "hover:bg-primary/3 dark:hover:bg-primary/8 cursor-pointer"
      )}
    >
      {selectable && (
        <td className="px-4 py-3" onClick={(e) => e.stopPropagation()}>
          <input
            type="checkbox"
            checked={selected}
            onChange={() => onToggleSelect(emp.id)}
            className="size-3.5 rounded border-border accent-primary"
          />
        </td>
      )}
      <td className="px-4 py-3">
        <div className="flex items-center gap-3">
          <EmployeeAvatar picture={emp.picture} name={emp.name} size="sm" />
          <div className="min-w-0">
            <p className="text-sm font-medium text-foreground truncate">{emp.name}</p>
            {emp.isNew && (
              <span className="text-[10px] font-semibold text-primary">New</span>
            )}
          </div>
        </div>
      </td>
      <td className="px-4 py-3 text-sm text-muted-foreground">{emp.title}</td>
      <td className="px-4 py-3">
        <span className="text-[11px] font-medium text-primary/80 bg-primary/8 dark:bg-primary/10 px-2 py-0.5 rounded-full whitespace-nowrap">
          {emp.department}
        </span>
      </td>
      <td className="px-4 py-3 text-[12px] text-muted-foreground">{emp.email}</td>
      <td className="px-4 py-3 text-[12px] text-muted-foreground whitespace-nowrap">{emp.phone}</td>
      <td className="px-4 py-3">
        <div className="flex items-center gap-1.5">
          <span
            className={cn("size-2 rounded-full shrink-0", status.color)}
          />
          <span className="text-xs text-muted-foreground">{status.label}</span>
        </div>
      </td>
      <td className="px-4 py-3">
        <MessageButton userId={emp.userId} className="size-7" />
      </td>
    </tr>
  );
}

// ── Page ─────────────────────────────────────────────────────────────────────

export default function EmployeesPage() {
  return (
    <PermissionGate appId="hr_employees" action="read" fallback={<AccessDenied />}>
      <EmployeesPageContent />
    </PermissionGate>
  );
}

const GROUP_BY_OPTIONS: { value: GroupByField; label: string }[] = [
  { value: "none", label: "None" },
  { value: "department", label: "Department" },
  { value: "status", label: "Status" },
  { value: "employment_type", label: "Employment Type" },
];

const STATUS_GROUP_LABELS: Record<EmployeeStatus, string> = {
  active: "Active",
  on_leave: "On Leave",
  inactive: "Inactive",
};

const EMPLOYMENT_TYPE_LABELS: Record<EmploymentType, string> = {
  full_time: "Full Time",
  part_time: "Part Time",
  contractor: "Contractor",
  intern: "Intern",
};

function groupLabelFor(emp: Employee, groupBy: GroupByField): string {
  if (groupBy === "department") return emp.department || "No Department";
  if (groupBy === "status") return STATUS_GROUP_LABELS[emp.status];
  if (groupBy === "employment_type") return EMPLOYMENT_TYPE_LABELS[emp.employmentType];
  return "";
}

// Search, department tab, view, grouping and sort live in the URL so a filtered
// or sorted register is a shareable link (QA CB-16).
const FILTER_DEFAULTS = {
  q: "",
  dept: "All",
  view: "grid",
  group: "none",
  sort: "",
  dir: "asc" as SortDir,
  cf: "",
  page: 1,
};

const EMPLOYEE_PAGE_SIZE = 50;

// Column heading → API sort key (services.EMPLOYEE_SORT_COLUMNS).
const EMPLOYEE_SORT_API_KEYS: Record<string, string> = {
  name: "name",
  title: "job_title",
  department: "department",
  email: "work_email",
  phone: "work_phone",
  status: "status",
};


const SORTABLE_TH = "px-4 py-3 text-xs font-semibold text-muted-foreground uppercase tracking-wide";

function EmployeesPageContent() {
  const router = useRouter();
  const qc = useQueryClient();
  const perms = useAppPermissions("hr_employees");
  // Filtering for inactive employees is the Employee Inactive Viewer group's
  // alone (the API refuses everyone else), so only they are offered it.
  const statusOptions = perms.has("view_inactive")
    ? STATUS_OPTIONS
    : STATUS_OPTIONS.filter((s) => s.value !== "inactive");
  const { filters, setFilters } = useUrlFilters(FILTER_DEFAULTS);
  const view: "grid" | "list" = filters.view === "list" ? "list" : "grid";
  const setView = (v: "grid" | "list") => setFilters({ view: v });
  const search = filters.q;
  const setSearch = (q: string) => setFilters({ q, page: 1 });
  const activeDept = filters.dept;
  const setActiveDept = (dept: string) => setFilters({ dept, page: 1 });
  const groupBy: GroupByField = GROUP_BY_OPTIONS.some((o) => o.value === filters.group)
    ? (filters.group as GroupByField)
    : "none";
  const setGroupBy = (group: GroupByField) => setFilters({ group, page: 1 });
  const sortState = { sort: filters.sort, dir: filters.dir };
  const onSort = (field: string) => setFilters({ ...nextSort(sortState, field), page: 1 });
  const page = Math.max(1, filters.page);
  const setPage = (p: number) => {
    setSelectedIds(new Set());
    setFilters({ page: p });
  };
  const [filtersOpen, setFiltersOpen] = useState(false);
  // The custom filter lives in the URL too (JSON), so a filtered register is
  // a shareable link and the server can apply it while paging.
  const customFilter = useMemo<FilterPayload | null>(() => {
    if (!filters.cf) return null;
    try {
      return JSON.parse(filters.cf) as FilterPayload;
    } catch {
      return null;
    }
  }, [filters.cf]);
  const setCustomFilter = (payload: FilterPayload | null) =>
    setFilters({ cf: payload ? JSON.stringify(payload) : "", page: 1 });
  // Selection is scoped to the current page; it's cleared whenever the page,
  // filters or grouping change so "N selected" never counts hidden rows.
  const [selectedIds, setSelectedIds] = useState<Set<string>>(new Set());
  const [deleteTargets, setDeleteTargets] = useState<Employee[] | null>(null);

  const { data: departments = [], isLoading: deptLoading, error: deptError } = useQuery({
    queryKey: queryKeys.hr.departments.all(),
    queryFn: () => fetchAllPages((p) => getDepartments({ page: p, size: 100 })),
    staleTime: 5 * 60 * 1000,
  });

  // Deactivated employees are hidden by default — "delete" on this list means
  // deactivate, not remove the row, so without this they'd linger in the
  // default view looking exactly like active ones. They only reappear once
  // someone explicitly filters on status (e.g. "Status is Inactive").
  const hasExplicitStatusFilter =
    customFilter?.conditions.some((c) => c.field === "status" && c.value) ?? false;

  const activeDeptId =
    activeDept === "All" ? undefined : departments.find((d) => d.name === activeDept)?.id;
  // The box shows every keystroke at once; the request waits until typing
  // pauses, so a fast typist doesn't send one per letter.
  const debouncedSearch = useDebouncedValue(search);
  const serverFilters = {
    q: debouncedSearch.trim() || undefined,
    department_id: activeDeptId,
    include_inactive: hasExplicitStatusFilter ? undefined : false,
    filter: customFilter && customFilter.conditions.some((c) => c.value) ? filters.cf : undefined,
  };
  const serverSort = sortParam(
    filters.sort ? (EMPLOYEE_SORT_API_KEYS[filters.sort] ?? "") : "",
    filters.dir,
  );
  const groupParam = groupBy === "none" ? undefined : groupBy;

  // Server-paged: the register grows with the company (QA list rules).
  const {
    data: empPage,
    isLoading: empLoading,
    error: empError,
  } = useQuery({
    queryKey: queryKeys.hr.employees.list({
      ...serverFilters,
      sort: serverSort,
      group_by: groupParam,
      page,
    }),
    queryFn: () =>
      getEmployees({
        ...serverFilters,
        sort: serverSort,
        group_by: groupParam,
        page,
        size: EMPLOYEE_PAGE_SIZE,
      }),
    // Wait for the department list before resolving a department tab's id.
    enabled: activeDept === "All" || !deptLoading,
    placeholderData: keepPreviousData,
    staleTime: 30 * 1000,
  });

  const { data: summary } = useQuery({
    queryKey: queryKeys.hr.employees.list({ summary: true, ...serverFilters }),
    queryFn: () => getEmployeeSummary(serverFilters),
    enabled: activeDept === "All" || !deptLoading,
    placeholderData: keepPreviousData,
    staleTime: 30 * 1000,
  });

  // The card's print links work for any employee once the caller is staff
  // (linked to an employee record) or an External User — the server decides.
  const { data: reportAccess } = useQuery({
    queryKey: queryKeys.hr.reportAccess(),
    queryFn: () => getEmployeeReportAccess(),
    staleTime: 5 * 60 * 1000,
  });
  const canPrintReports = reportAccess?.can_print ?? false;

  const loading = empLoading || deptLoading;
  const error = empError
    ? (empError instanceof Error ? empError.message : "Failed to load employees")
    : deptError
    ? (deptError instanceof Error ? deptError.message : "Failed to load departments")
    : null;

  // The rows on this page — already filtered, sorted and grouped by the API.
  const filtered = useMemo(() => (empPage?.items ?? []).map(toEmployee), [empPage]);
  const totalMatching = empPage?.total ?? 0;

  // Opening an employee saves this page and its query, so the employee page's
  // ‹ › step through the register in this order, loading further pages as needed.
  function openEmployee(empId: string) {
    rememberRecordList(
      EMPLOYEE_PAGER_SCOPE,
      {
        total: totalMatching,
        pageSize: EMPLOYEE_PAGE_SIZE,
        pages: { [empPage?.page ?? page]: filtered.map((e) => e.id) },
        query: { ...serverFilters, sort: serverSort, group_by: groupParam },
      },
      empId,
    );
    router.push(`/hr/employees/${empId}`);
  }

  const deptNames = useMemo(
    () => ["All", ...departments.map((d) => d.name).sort()],
    [departments],
  );

  const deptCounts = useMemo(() => {
    const counts: Record<string, number> = {};
    for (const d of departments) {
      const n = summary?.by_department[d.id];
      if (n !== undefined) counts[d.name] = n;
    }
    return counts;
  }, [departments, summary]);

  const activeFilterCount = customFilter?.conditions.filter((c) => c.value).length ?? 0;

  function toggleSelected(id: string) {
    setSelectedIds((ids) => {
      const next = new Set(ids);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  }

  const allVisibleSelected =
    filtered.length > 0 && filtered.every((e) => selectedIds.has(e.id));

  function toggleSelectAllVisible() {
    setSelectedIds((ids) => {
      if (allVisibleSelected) return new Set();
      const next = new Set(ids);
      filtered.forEach((e) => next.add(e.id));
      return next;
    });
  }

  const {
    mutate: runBulkDelete,
    isPending: deleting,
    data: deleteResult,
    error: deleteError,
    reset: resetDeleteResult,
  } = useMutation({
    mutationFn: (ids: string[]) => bulkDeleteEmployees(ids),
    onSuccess: (result) => {
      qc.invalidateQueries({ queryKey: queryKeys.hr.employees.all() });
      if (result.deleted_ids.length > 0) {
        toast(`${result.deleted_ids.length} deactivated`);
      }
      setSelectedIds(new Set());
      if (result.failed.length === 0) setDeleteTargets(null);
    },
  });

  function openDeleteModal(targets: Employee[]) {
    resetDeleteResult();
    setDeleteTargets(targets);
  }

  function handleDeleteConfirm() {
    if (!deleteTargets) return;
    runBulkDelete(deleteTargets.map((e) => e.id));
  }

  // Build the render groups (single unnamed group when ungrouped).
  const groups = useMemo(() => {
    if (groupBy === "none") return [{ key: "__all__", label: "", rows: filtered }];
    const buckets = new Map<string, Employee[]>();
    for (const emp of filtered) {
      const label = groupLabelFor(emp, groupBy);
      const arr = buckets.get(label) ?? [];
      arr.push(emp);
      buckets.set(label, arr);
    }
    // The API already orders by the group column, so keep its order.
    return [...buckets.entries()].map(([label, rows]) => ({ key: label, label, rows }));
  }, [groupBy, filtered]);

  // Header figures cover every matching row, not just this page.
  const activeCount = summary?.active ?? 0;
  const newCount = summary?.new_this_month ?? 0;
  const deptCount = summary?.department_count ?? 0;

  return (
    <div className="flex flex-col h-full">
      {/* ── Inner page header ──────────────────────────────────── */}
      <div className="flex flex-col gap-2 px-4 py-2.5 border-b border-border bg-card/50 shrink-0 sm:flex-row sm:items-center sm:gap-3 sm:px-6 sm:py-3">
        {/* Breadcrumb */}
        <div className="flex-1 min-w-0">
          <div className="flex items-center gap-1.5 text-xs text-muted-foreground">
            <span className="text-foreground font-medium">Employees</span>
            <span>/</span>
            <span>All Employees</span>
          </div>
        </div>

        {/* Controls row */}
        <div className="flex items-center gap-2 shrink-0">
          <div className="relative flex items-center flex-1 sm:flex-none">
            <Search className="absolute left-2.5 size-3.5 text-muted-foreground pointer-events-none" />
            <Input
              type="search"
              placeholder="Search employees…"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              maxLength={255}
              aria-label="Search employees"
              className="pl-8 h-8 w-full sm:w-52 text-sm bg-muted/40"
            />
          </div>
          <Button
            variant="outline"
            size="sm"
            onClick={() => setFiltersOpen((o) => !o)}
            className={cn(
              "hidden sm:flex h-8 gap-1.5 text-xs",
              (filtersOpen || activeFilterCount > 0) && "border-primary text-primary",
            )}
          >
            <Filter className="size-3.5" />
            Filters
            {activeFilterCount > 0 && (
              <span className="rounded-full bg-primary px-1.5 py-0.5 text-[10px] font-semibold leading-none text-white">
                {activeFilterCount}
              </span>
            )}
          </Button>
          <DropdownMenu>
            <DropdownMenuTrigger asChild>
              <Button
                variant="outline"
                size="sm"
                className={cn("hidden sm:flex h-8 gap-1.5 text-xs", groupBy !== "none" && "border-primary text-primary")}
              >
                <Layers className="size-3.5" />
                {groupBy === "none"
                  ? "Group By"
                  : `Grouped: ${GROUP_BY_OPTIONS.find((o) => o.value === groupBy)?.label}`}
                <ChevronDown className="size-3.5" />
              </Button>
            </DropdownMenuTrigger>
            <DropdownMenuContent align="start" className="w-48">
              {GROUP_BY_OPTIONS.map((opt) => (
                <DropdownMenuItem
                  key={opt.value}
                  onSelect={() => setGroupBy(opt.value)}
                  className="flex items-center justify-between"
                >
                  <span>{opt.label}</span>
                  {groupBy === opt.value && <Check className="size-3.5 text-primary" />}
                </DropdownMenuItem>
              ))}
            </DropdownMenuContent>
          </DropdownMenu>
          <span className="hidden sm:inline text-xs text-muted-foreground whitespace-nowrap">
            {summary?.total ?? totalMatching} found
          </span>

          {/* View toggle */}
          <div className="flex items-center rounded-md border border-border overflow-hidden">
            <button
              onClick={() => setView("grid")}
              className={cn(
                "flex items-center justify-center px-2 h-8 transition-colors",
                view === "grid"
                  ? "bg-primary text-white"
                  : "text-muted-foreground hover:bg-muted"
              )}
              title="Grid view"
            >
              <LayoutGrid className="size-3.5" />
            </button>
            <button
              onClick={() => setView("list")}
              className={cn(
                "flex items-center justify-center px-2 h-8 transition-colors",
                view === "list"
                  ? "bg-primary text-white"
                  : "text-muted-foreground hover:bg-muted"
              )}
              title="List view"
            >
              <List className="size-3.5" />
            </button>
          </div>
        </div>
      </div>

      {/* ── Custom filter panel ────────────────────────────────── */}
      {filtersOpen && (
        <EmployeeFilterBuilder
          value={customFilter}
          onChange={setCustomFilter}
          onClose={() => setFiltersOpen(false)}
          departmentNames={departments.map((d) => d.name)}
          statusOptions={statusOptions}
        />
      )}

      {/* ── Selection toolbar ──────────────────────────────────── */}
      {perms.canDelete && selectedIds.size > 0 && (
        <div className="flex items-center justify-between px-4 py-2 border-b border-border bg-muted/30 shrink-0 sm:px-6">
          <span className="text-xs font-medium text-foreground">
            {selectedIds.size} selected
          </span>
          <div className="flex items-center gap-3">
            <button
              onClick={() => setSelectedIds(new Set())}
              className="text-xs font-medium text-muted-foreground hover:text-foreground transition-colors"
            >
              Clear
            </button>
            <Button
              variant="destructive"
              size="sm"
              className="h-7 text-xs gap-1.5"
              onClick={() =>
                openDeleteModal(filtered.filter((e) => selectedIds.has(e.id)))
              }
            >
              <Trash2 className="size-3.5" />
              Delete Selected
            </Button>
          </div>
        </div>
      )}

      {/* ── Scrollable content ─────────────────────────────────── */}
      <div className="flex-1 overflow-auto px-3 py-4 space-y-4 sm:px-6 sm:py-5 sm:space-y-5">

        {/* Error banner */}
        {error && (
          <div className="flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
            <AlertCircle className="size-4 shrink-0" />
            {error}
          </div>
        )}

        {/* Stats row */}
        <div className="grid grid-cols-2 lg:grid-cols-4 gap-3">
          <StatCard icon={Users}     label="Total Employees"  value={loading ? "—" : (summary?.total ?? totalMatching)} />
          <StatCard icon={UserCheck} label="Active"           value={loading ? "—" : activeCount} />
          <StatCard icon={Building2} label="Departments"      value={loading ? "—" : deptCount} />
          <StatCard icon={UserPlus}  label="New This Month"   value={loading ? "—" : newCount} sub={newCount > 0 ? "Recently joined" : undefined} />
        </div>

        {/* Department filter pills */}
        <div className="flex items-center gap-2 flex-wrap">
          {deptNames.map((dept) => (
            <button
              key={dept}
              onClick={() => setActiveDept(dept)}
              className={cn(
                "text-xs px-3 py-1.5 rounded-full border transition-colors duration-150 font-medium",
                activeDept === dept
                  ? "bg-primary border-primary text-white"
                  : "border-border text-muted-foreground hover:border-primary/50 hover:text-foreground"
              )}
            >
              {dept}
              {dept !== "All" && deptCounts[dept] !== undefined && (
                <span className={cn("ml-1.5", activeDept === dept ? "text-white/70" : "text-muted-foreground/60")}>
                  {deptCounts[dept]}
                </span>
              )}
            </button>
          ))}
        </div>

        {/* Grid view */}
        {view === "grid" && (
          loading ? (
            <div className="grid grid-cols-1 sm:grid-cols-2 md:grid-cols-3 lg:grid-cols-4 xl:grid-cols-5 gap-3">
              {Array.from({ length: 12 }).map((_, i) => <SkeletonCard key={i} />)}
            </div>
          ) : (
            <div className="flex flex-col gap-5">
              {groups.map((g) => (
                <div key={g.key}>
                  {groupBy !== "none" && (
                    <div className="flex items-center gap-1.5 mb-2 text-xs font-semibold text-foreground uppercase tracking-wide">
                      {g.label}
                      <span className="font-normal normal-case text-muted-foreground">({g.rows.length})</span>
                    </div>
                  )}
                  <div className="grid grid-cols-1 sm:grid-cols-2 md:grid-cols-3 lg:grid-cols-4 xl:grid-cols-5 gap-3">
                    {g.rows.map((emp) => (
                      <EmployeeCard
                        key={emp.id}
                        emp={emp}
                        canPrintReports={canPrintReports}
                        selectable={perms.canDelete}
                        selected={selectedIds.has(emp.id)}
                        onToggleSelect={toggleSelected}
                        onOpen={openEmployee}
                      />
                    ))}
                  </div>
                </div>
              ))}
            </div>
          )
        )}

        {/* List view */}
        {view === "list" && (
          <div className="rounded-xl border border-border overflow-hidden bg-card overflow-x-auto">
            <table className="w-full text-left min-w-160">
              <thead>
                <tr className="border-b border-border bg-muted/30">
                  {perms.canDelete && (
                    <th className="px-4 py-3 w-8">
                      <input
                        type="checkbox"
                        checked={allVisibleSelected}
                        onChange={toggleSelectAllVisible}
                        className="size-3.5 rounded border-border accent-primary"
                      />
                    </th>
                  )}
                  {(
                    [
                      ["name", "Employee"],
                      ["title", "Job Title"],
                      ["department", "Department"],
                      ["email", "Email"],
                      ["phone", "Phone"],
                      ["status", "Status"],
                    ] as const
                  ).map(([field, label]) => (
                    <th key={field} aria-sort={ariaSort(field, sortState)} className={SORTABLE_TH}>
                      <SortHeader field={field} state={sortState} onSort={onSort}>
                        {label}
                      </SortHeader>
                    </th>
                  ))}
                  <th className="px-4 py-3" />
                </tr>
              </thead>
              <tbody>
                {loading
                  ? Array.from({ length: 8 }).map((_, i) => (
                      <SkeletonRow key={i} selectable={perms.canDelete} />
                    ))
                  : groups.flatMap((g) => [
                      groupBy !== "none" && (
                        <tr key={`group-${g.key}`} className="bg-muted/40 border-b border-border">
                          <td colSpan={perms.canDelete ? 8 : 7} className="px-4 py-2 text-xs font-semibold text-foreground uppercase tracking-wide">
                            {g.label}
                            <span className="ml-1.5 font-normal normal-case text-muted-foreground">({g.rows.length})</span>
                          </td>
                        </tr>
                      ),
                      ...g.rows.map((emp) => (
                        <EmployeeRow
                          key={emp.id}
                          emp={emp}
                          selectable={perms.canDelete}
                          selected={selectedIds.has(emp.id)}
                          onToggleSelect={toggleSelected}
                          onOpen={openEmployee}
                        />
                      )),
                    ]).filter(Boolean)
                }
              </tbody>
            </table>
          </div>
        )}

        {!loading && (
          <ListPager
            page={page}
            pageSize={EMPLOYEE_PAGE_SIZE}
            total={totalMatching}
            onPage={setPage}
          />
        )}

        {/* Empty state */}
        {!loading && filtered.length === 0 && !error && (
          <div className="flex flex-col items-center justify-center py-24 gap-3 text-center">
            <Users className="size-12 text-primary/20" />
            <p className="text-sm font-semibold text-foreground">No employees found</p>
            <p className="text-xs text-muted-foreground">Try a different search or department filter.</p>
            <Button variant="ghost" size="sm" onClick={() => setFilters({ q: "", dept: "All", cf: "", page: 1 })}>
              Clear filters
            </Button>
          </div>
        )}
      </div>

      <Modal
        open={!!deleteTargets}
        onClose={() => setDeleteTargets(null)}
        title={
          deleteTargets && deleteTargets.length === 1
            ? "Deactivate Employee"
            : `Deactivate ${deleteTargets?.length ?? 0} Employees`
        }
      >
        <p className="text-sm text-muted-foreground">
          Are you sure you want to deactivate{" "}
          <strong>{deleteTargets?.map((e) => e.name).join(", ")}</strong>? Anyone
          reporting to them will be left without a manager.
        </p>

        {deleteError && (
          <div className="mt-3 flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-3 py-2 text-sm text-destructive">
            <AlertCircle className="size-4 shrink-0" />
            {deleteError instanceof ApiError ? deleteError.message : "Failed to deactivate."}
          </div>
        )}

        {deleteResult && deleteResult.failed.length > 0 && (
          <div className="mt-3 flex flex-col gap-1.5 rounded-lg border border-destructive/30 bg-destructive/5 px-3 py-2.5 text-xs text-destructive">
            <span className="font-medium">
              {deleteResult.deleted_ids.length} deactivated, {deleteResult.failed.length} could not be deactivated:
            </span>
            <ul className="flex flex-col gap-0.5 pl-4 list-disc">
              {deleteResult.failed.map((f) => {
                const target = deleteTargets?.find((e) => e.id === f.id);
                return (
                  <li key={f.id}>
                    {target?.name ?? f.id} — {f.reason}
                  </li>
                );
              })}
            </ul>
          </div>
        )}

        <div className="mt-5 flex justify-end gap-2">
          <button
            onClick={() => setDeleteTargets(null)}
            className="rounded-lg border border-border px-3 py-1.5 text-xs font-medium text-foreground hover:bg-muted/50 transition-colors"
          >
            {deleteResult ? "Close" : "Cancel"}
          </button>
          {!deleteResult && (
            <button
              onClick={handleDeleteConfirm}
              disabled={deleting}
              className="flex items-center gap-1.5 rounded-lg border border-destructive/40 px-3 py-1.5 text-xs font-medium text-destructive hover:bg-destructive/5 disabled:opacity-60 transition-colors"
            >
              {deleting && <Loader2 className="size-3.5 animate-spin" />}
              Deactivate
            </button>
          )}
        </div>
      </Modal>
    </div>
  );
}
