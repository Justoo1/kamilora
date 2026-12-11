"use client";

import { PermissionGate } from "@/components/shared/PermissionGate";
import { AccessDenied } from "@/components/shared/AccessDenied";
import { useAppPermissions } from "@/lib/use-app-permissions";
import { useAuth } from "@/context/auth-context";
import { useState, useEffect } from "react";
import { useParams, useRouter, useSearchParams } from "next/navigation";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import Image from "next/image";
import {
  Loader2, AlertCircle, Pencil, X, Check, UserMinus,
  Mail, Phone, Building2, Briefcase, Users, CalendarDays,
  FileText, User, Lock, Settings, GraduationCap, Award,
  Link2, UserCheck, LayoutDashboard, ChevronRight, Globe,
  ClipboardList, CheckCircle2, Circle, BookOpen, CalendarClock,
  Clock,
} from "lucide-react";
import { cn } from "@/lib/utils";
import { SearchableSelect } from "@/components/shared/SearchableSelect";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import {
  Tooltip, TooltipContent, TooltipProvider, TooltipTrigger,
} from "@/components/ui/tooltip";
import {
  getEmployee, updateEmployee, deactivateEmployee, activateEmployee,
  linkUser, unlinkUser, linkPartner, unlinkPartner,
  getDepartments, getJobPositions, getJobTitles, getEmployees, getOrgTree,
  getLinkableUsers,
  fetchAllPages, displayName,
  getEmployeeOnboarding, startOnboarding, toggleOnboardingTask,
  completeOnboarding, cancelOnboarding, getOnboardingTemplates,
  PHASE_LABELS, PHASE_ORDER,
  type DepartmentListItem,
  type JobPosition,
  type JobTitle,
  type EmployeeListItem,
  type OrgTreeResponse,
  type OrgTreeNode,
  type EmploymentType,
  type EmployeeStatus,
  type OnboardingChecklist,
  type OnboardingTemplateSummary,
  type OnboardingPhase,
  type LinkableUser,
  ARCHIVED_EMPLOYEE_REASON,
  EMPLOYEE_PAGER_SCOPE,
  fetchEmployeePagerPage,
} from "@/lib/hr";
import { getPartners, type PartnerListItem } from "@/lib/partners";
import { queryKeys } from "@/lib/query-keys";
import { API_BASE } from "@/lib/api-client";
import { useSynapseStore, selectOnlineUserIds } from "@/store/synapse-store";
import { Chatter } from "@/components/shared/Chatter/Chatter";
import { TrainingTab } from "@/components/hr/TrainingTab";
import { CurriculumTab } from "@/components/hr/CurriculumTab";
import { CvTab } from "@/components/hr/CvTab";
import { PrintMenu } from "@/components/hr/document-signoff";
import { JobDescriptionSection } from "@/components/hr/JobDescriptionSection";
import { SopReadingTab } from "@/components/hr/SopReadingTab";
import { FacilityScheduleTab } from "@/components/hr/FacilityScheduleTab";
import { isAppEnabledForRegion } from "@/lib/apps-registry";
import { RecordNotFound } from "@/components/shared/RecordNotFound";
import { RecordPager } from "@/components/shared/RecordPager";
import { useSettings } from "@/context/settings-context";
import { todayIsoInZone } from "@/lib/format";
import { clearField, fieldErrorsFrom, formErrorFrom, isNotFound, type FieldErrors } from "@/lib/api-errors";
import { toast } from "@/lib/toast";
import { useUnsavedChanges } from "@/lib/use-unsaved-changes";
import { SYNAPSE_CHATTER_EVENT } from "@/lib/use-synapse-events";

// ── Types ────────────────────────────────────────────────────────────────────

type Tab = "overview" | "job" | "cv" | "training" | "curriculum" | "sop" | "facility" | "onboarding" | "personal" | "settings";

// Tabs a link may open directly (`?tab=`) — e.g. the sign-off emails, which
// point an approver at the tab holding the document awaiting their signature.
const LINKABLE_TABS: readonly Tab[] = ["overview", "job", "cv", "training", "curriculum", "sop"];

// ── Constants ─────────────────────────────────────────────────────────────────

const OFFLINE_STYLE = { dot: "bg-gray-400", label: "Offline", badge: "bg-gray-400/10 text-gray-500 border-gray-400/20" };

const STATUS_STYLES: Record<string, { dot: string; label: string; badge: string }> = {
  active:   { dot: "bg-emerald-500", label: "Active",   badge: "bg-emerald-500/10 text-emerald-700 border-emerald-500/20" },
  inactive: { dot: "bg-gray-400",    label: "Inactive", badge: "bg-gray-400/10 text-gray-500 border-gray-400/20" },
  on_leave: { dot: "bg-amber-400",   label: "On Leave", badge: "bg-amber-400/10 text-amber-700 border-amber-400/20" },
};

/** Employment status combined with the linked user's live online-ness (from the
 *  Synapse presence store): "On Leave"/"Inactive" always come from the employee
 *  record, but "Active" only shows green when that user actually has an open
 *  session right now — otherwise it reads as offline, even if still employed. */
function getStatusStyles(status: string, online: boolean) {
  if (status !== "active") return STATUS_STYLES[status] ?? STATUS_STYLES.inactive;
  return online ? STATUS_STYLES.active : OFFLINE_STYLE;
}

const EMPLOYMENT_TYPE_LABELS: Record<string, string> = {
  full_time:  "Full Time",
  part_time:  "Part Time",
  contractor: "Contractor",
  intern:     "Intern",
};

const AVATAR_COLORS = [
  "bg-violet-500", "bg-sky-500", "bg-emerald-500", "bg-amber-500",
  "bg-pink-500", "bg-teal-500", "bg-indigo-500", "bg-rose-500",
];

// ── Helpers ───────────────────────────────────────────────────────────────────

function avatarBg(name: string): string {
  let h = 0;
  for (const c of name) h = (h * 31 + c.charCodeAt(0)) % AVATAR_COLORS.length;
  return AVATAR_COLORS[Math.abs(h)];
}

function initials(first: string, last: string): string {
  return `${first[0] ?? ""}${last[0] ?? ""}`.toUpperCase();
}

function initialsFromName(name: string): string {
  const parts = name.trim().split(/\s+/);
  if (parts.length === 1) return (parts[0][0] ?? "?").toUpperCase();
  return `${parts[0][0] ?? ""}${parts[parts.length - 1][0] ?? ""}`.toUpperCase();
}

/** Plain red message under an input (QA CB-18). */
function FieldErr({ message }: { message?: string }) {
  if (!message) return null;
  return <p className="mt-1 text-[11px] text-destructive">{message}</p>;
}

// Column lengths (models.py::Employee) — inputs stop at the same limit the API enforces.
const MAX_LEN = {
  name: 128,
  email: 255,
  phone: 64,
  jobFunction: 255,
  gender: 32,
  nationality: 128,
} as const;

// ── Shared micro-components ───────────────────────────────────────────────────

function FieldLabel({ children }: { children: React.ReactNode }) {
  return (
    <p className="text-[11px] font-medium text-muted-foreground uppercase tracking-wide mb-1">
      {children}
    </p>
  );
}

function FieldValue({ children, className }: { children?: React.ReactNode; className?: string }) {
  return (
    <p className={cn("text-sm text-foreground", className)}>
      {children ?? "—"}
    </p>
  );
}

// Shown inside a tab that everyone can open but only authorized users can view —
// keeps the tab visible (per "every user sees all tabs") while gating its data.
function RestrictedNotice({ message }: { message: string }) {
  return (
    <div className="flex flex-col items-center justify-center py-24 gap-3">
      <div className="size-16 rounded-full bg-muted flex items-center justify-center">
        <Lock className="size-7 text-muted-foreground/30" />
      </div>
      <p className="text-sm font-medium text-foreground">Restricted</p>
      <p className="text-xs text-muted-foreground max-w-xs text-center">{message}</p>
    </div>
  );
}

function SectionCard({
  title, icon: Icon, children, className,
}: {
  title?: string;
  icon?: React.ElementType;
  children: React.ReactNode;
  className?: string;
}) {
  return (
    <div className={cn("rounded-xl border border-border bg-card p-5", className)}>
      {title && (
        <div className="flex items-center gap-2 mb-4">
          {Icon && <Icon className="size-4 text-primary" />}
          <h3 className="text-sm font-semibold text-foreground">{title}</h3>
        </div>
      )}
      {children}
    </div>
  );
}

function StyledSelect({
  value, onChange, children, disabled,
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

function QuickStat({
  icon: Icon, label, value, href,
}: {
  icon: React.ElementType;
  label: string;
  value?: string | null;
  href?: string;
}) {
  return (
    <div className="rounded-xl border border-border bg-card p-4 hover:shadow-sm transition-shadow">
      <div className="flex items-center gap-2 mb-2.5">
        <div className="size-7 rounded-lg bg-primary/10 flex items-center justify-center shrink-0">
          <Icon className="size-3.5 text-primary" />
        </div>
        <p className="text-[11px] font-medium text-muted-foreground uppercase tracking-wide">{label}</p>
      </div>
      {href && value ? (
        <Link href={href} className="text-sm font-semibold text-primary hover:underline truncate block">
          {value}
        </Link>
      ) : (
        <p className="text-sm font-semibold text-foreground truncate">{value ?? "—"}</p>
      )}
    </div>
  );
}

// ── Link Picker Modal ─────────────────────────────────────────────────────────

function LinkPickerModal({
  title,
  items,
  loading,
  saving,
  error,
  onClose,
  onSelect,
}: {
  title: string;
  items: { id: string; primary: string; secondary?: string | null }[];
  loading: boolean;
  saving: boolean;
  error?: string | null;
  onClose: () => void;
  onSelect: (id: string) => void;
}) {
  const [search, setSearch] = useState("");
  const [selected, setSelected] = useState<string | null>(null);

  const filtered = search.trim()
    ? items.filter(
        (it) =>
          it.primary.toLowerCase().includes(search.toLowerCase()) ||
          (it.secondary?.toLowerCase().includes(search.toLowerCase()) ?? false),
      )
    : items;

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 backdrop-blur-sm">
      <div className="w-full max-w-md mx-4 rounded-2xl bg-card border border-border shadow-2xl flex flex-col max-h-[80vh]">
        <div className="flex items-center justify-between px-5 pt-5 pb-3 border-b border-border shrink-0">
          <h3 className="text-sm font-semibold text-foreground">{title}</h3>
          <button
            onClick={onClose}
            className="rounded-md p-1 text-muted-foreground hover:text-foreground hover:bg-muted/50 transition-colors"
          >
            <X className="size-4" />
          </button>
        </div>

        <div className="px-4 py-3 border-b border-border shrink-0">
          <Input
            placeholder="Search…"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            className="h-8 text-sm"
            autoFocus
          />
        </div>

        {error && (
          <div className="mx-4 mt-3 flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-3 py-2 text-xs text-destructive shrink-0">
            <AlertCircle className="size-3.5 shrink-0" />
            {error}
          </div>
        )}

        <div className="overflow-y-auto flex-1 py-1">
          {loading ? (
            <div className="flex items-center justify-center py-8">
              <Loader2 className="size-5 animate-spin text-muted-foreground" />
            </div>
          ) : filtered.length === 0 ? (
            <p className="text-sm text-muted-foreground text-center py-8">No results found.</p>
          ) : (
            filtered.map((item) => (
              <button
                key={item.id}
                onClick={() => setSelected(item.id)}
                className={cn(
                  "w-full flex items-center gap-3 px-4 py-2.5 text-left transition-colors",
                  selected === item.id
                    ? "bg-primary/10 text-primary"
                    : "hover:bg-muted/50 text-foreground",
                )}
              >
                <div className={cn(
                  "size-2 rounded-full shrink-0",
                  selected === item.id ? "bg-primary" : "bg-border",
                )} />
                <div className="min-w-0">
                  <p className="text-sm font-medium truncate">{item.primary}</p>
                  {item.secondary && (
                    <p className="text-xs text-muted-foreground truncate">{item.secondary}</p>
                  )}
                </div>
              </button>
            ))
          )}
        </div>

        <div className="flex items-center justify-end gap-2 px-4 py-3 border-t border-border shrink-0">
          <Button variant="outline" size="sm" className="h-8 text-xs" onClick={onClose} disabled={saving}>
            Cancel
          </Button>
          <Button
            size="sm" className="h-8 text-xs"
            disabled={!selected || saving}
            onClick={() => selected && onSelect(selected)}
          >
            {saving && <Loader2 className="size-3 mr-1.5 animate-spin" />}
            Confirm
          </Button>
        </div>
      </div>
    </div>
  );
}

// ── Org Chain ─────────────────────────────────────────────────────────────────

function OrgNode({
  node, isCurrent = false, count,
}: {
  node: OrgTreeNode;
  isCurrent?: boolean;
  count?: number;
}) {
  const bg = avatarBg(node.name);
  const inits = initialsFromName(node.name);

  const inner = (
    <div className={cn(
      "flex items-center gap-3 rounded-xl px-3 py-3 transition-all",
      isCurrent
        ? "bg-primary/10 border border-primary/20"
        : "hover:bg-muted/40 cursor-pointer",
    )}>
      <div className={cn(
        "size-10 rounded-full flex items-center justify-center text-white text-sm font-bold shrink-0",
        bg,
        isCurrent && "ring-2 ring-primary ring-offset-2 ring-offset-background",
      )}>
        {inits}
      </div>

      <div className="flex-1 min-w-0">
        <p className={cn(
          "text-sm font-semibold truncate",
          isCurrent ? "text-primary" : "text-foreground",
        )}>
          {node.name}
        </p>
        {node.job_title && (
          <p className={cn(
            "text-xs truncate font-medium",
            isCurrent ? "text-primary/70" : "text-primary/80",
          )}>
            {node.job_title}
          </p>
        )}
      </div>

      {count !== undefined ? (
        <Tooltip>
          <TooltipTrigger asChild>
            <div className="size-8 rounded-full border border-border bg-background flex items-center justify-center shrink-0 cursor-default hover:border-primary/50 hover:bg-primary/5 transition-colors">
              <span className="text-xs font-semibold text-muted-foreground">{count}</span>
            </div>
          </TooltipTrigger>
          <TooltipContent
            side="left"
            sideOffset={10}
            arrowClassName="hidden"
            className="flex flex-col items-stretch gap-0 p-0 bg-card border border-border text-foreground shadow-lg rounded-xl overflow-hidden w-52"
          >
            {/* Header */}
            <div className="flex items-center gap-2.5 px-3 py-2.5 border-b border-border">
              <div className={cn(
                "size-7 rounded-full flex items-center justify-center text-white text-[11px] font-bold shrink-0",
                bg,
              )}>
                {inits}
              </div>
              <p className="text-xs font-semibold text-foreground truncate">{node.name}</p>
            </div>
            {/* Stats */}
            <div className="px-3 py-2.5">
              <div className="flex items-center justify-between gap-4">
                <span className="text-xs text-muted-foreground">Direct reports</span>
                <span className="text-sm font-bold text-primary">{count}</span>
              </div>
            </div>
          </TooltipContent>
        </Tooltip>
      ) : isCurrent ? (
        <span className="text-[10px] font-semibold text-primary bg-primary/15 px-2.5 py-1 rounded-full shrink-0">
          You
        </span>
      ) : null}
    </div>
  );

  if (isCurrent) return inner;
  return <Link href={`/hr/employees/${node.id}`} className="block">{inner}</Link>;
}

function OrgChain({ tree, currentDirectReportsCount }: {
  tree: OrgTreeResponse;
  currentDirectReportsCount: number;
}) {
  const chain = [...tree.manager_chain].reverse();

  if (chain.length === 0 && tree.direct_reports.length === 0) {
    return (
      <p className="text-sm text-muted-foreground text-center py-4 italic">
        No hierarchy information found.
      </p>
    );
  }

  return (
    <TooltipProvider delayDuration={200}>
      <div>
        {chain.map((node) => (
          <div key={node.id}>
            <OrgNode node={node} />
            {/* Solid vertical connector */}
            <div className="ml-[20px] h-5 w-[2px] bg-border/70" />
          </div>
        ))}

        <OrgNode node={tree.employee} isCurrent count={currentDirectReportsCount} />

        {tree.direct_reports.length > 0 && (
          <div className="ml-[20px] mt-0">
            {/* Vertical stem from current employee down */}
            <div className="w-[2px] h-5 bg-border/70" />
            {/* Indented block with left border */}
            <div className="border-l-2 border-border/70 pl-5 space-y-0">
              {tree.direct_reports.map((report, i) => (
                <div key={report.id} className="relative">
                  {/* Horizontal branch to each report */}
                  <div className="absolute -left-5 top-[22px] w-5 h-[2px] bg-border/70" />
                  <OrgNode node={report} count={report.direct_reports_count} />
                  {i < tree.direct_reports.length - 1 && <div className="h-1" />}
                </div>
              ))}
            </div>
          </div>
        )}
      </div>
    </TooltipProvider>
  );
}

// ── Page ──────────────────────────────────────────────────────────────────────

export default function EmployeeDetailPage() {
  return (
    <PermissionGate appId="hr_employees" action="read" fallback={<AccessDenied />}>
      <EmployeeDetailPageContent />
    </PermissionGate>
  );
}

function EmployeeDetailPageContent() {
  const { id } = useParams<{ id: string }>();
  const router = useRouter();
  const { state } = useAuth();
  const { canUpdate, canDelete, canSeePersonalData } = useAppPermissions("hr_employees");
  const trainingPerms = useAppPermissions("hr_training");
  const curriculumPerms = useAppPermissions("hr_curriculum");
  // ERP-536 — staffing someone onto facility work is a Facility duty, so it is
  // gated on the Facility app alone and deliberately NOT OR'd with "this is my
  // own profile": the ticket excludes self-service assignment without a role.
  const facilityPerms = useAppPermissions("facility");
  const canAssignFacilityWork = facilityPerms.canUpdate || facilityPerms.canCreate;
  // Plain read OR any approval/signing duty grants visibility of the records —
  // you can't approve or sign what you can't see. Training and curriculum
  // approvals are SEPARATE duties (separate apps), so they're checked separately:
  // a Training Approver is not a Curriculum Approver. Mirrors the backend
  // `TRAINING_RECORD_VIEW_GRANTS` / `CURRICULUM_VIEW_GRANTS` guards.
  const canViewTraining =
    trainingPerms.canRead ||
    trainingPerms.has("approve_perform") ||
    trainingPerms.has("approve_train") ||
    trainingPerms.has("approve_session") ||
    trainingPerms.has("sign_approver");
  // Curriculum records are managed under hr_training CRUD (so an hr_training
  // reader sees them) but approved under the dedicated hr_curriculum duty.
  const canViewCurriculum =
    trainingPerms.canRead ||
    curriculumPerms.has("approve_perform") ||
    curriculumPerms.has("approve_train") ||
    curriculumPerms.has("sign_approver");
  const myUserId = state.status === "authenticated" ? state.user.id : null;
  // Some deployments (e.g. the Kenya region) don't offer the Facility module
  // at all — its router isn't even mounted there — so the tab must be hidden
  // outright rather than just permission-locked. Reuses the same
  // ENABLED_APPS-driven signal the App Launcher already filters on.
  const enabledApps = state.status === "authenticated" ? state.user.enabled_apps : null;
  const facilityModuleEnabled = isAppEnabledForRegion("facility", enabledApps);
  const onlineUserIds = useSynapseStore(selectOnlineUserIds);

  const qc = useQueryClient();
  const employeeKey = queryKeys.hr.employees.detail(id);

  const searchParams = useSearchParams();
  const [activeTab, setActiveTab] = useState<Tab>(() => {
    const requested = searchParams.get("tab") as Tab | null;
    return requested && LINKABLE_TABS.includes(requested) ? requested : "overview";
  });

  // Edit state
  const [editing, setEditing] = useState(false);
  const [saving, setSaving] = useState(false);
  const [saveError, setSaveError] = useState<string | null>(null);
  const [fieldErrors, setFieldErrors] = useState<FieldErrors>({});
  const clearErr = (field: string) => setFieldErrors((f) => clearField(f, field));
  const { formatDate, settings } = useSettings();
  const todayIso = todayIsoInZone(settings.timezone);

  // Job tab fields
  const [firstName, setFirstName] = useState("");
  const [lastName, setLastName] = useState("");
  const [jobTitle, setJobTitle] = useState("");
  const [employmentType, setEmploymentType] = useState("");
  const [status, setStatus] = useState("");
  const [departmentId, setDepartmentId] = useState("");
  const [jobPositionId, setJobPositionId] = useState("");
  const [managerId, setManagerId] = useState("");
  const [jobFunction, setJobFunction] = useState("");
  const [jobFunctionManagerId, setJobFunctionManagerId] = useState("");
  const [workEmail, setWorkEmail] = useState("");
  const [workPhone, setWorkPhone] = useState("");
  const [maxDailyHours, setMaxDailyHours] = useState("");
  const [maxWeeklyHours, setMaxWeeklyHours] = useState("");

  // CV tab fields
  const [notes, setNotes] = useState("");

  // Personal tab fields
  const [dateOfBirth, setDateOfBirth] = useState("");
  const [gender, setGender] = useState("");
  const [nationality, setNationality] = useState("");
  const [personalEmail, setPersonalEmail] = useState("");
  const [personalPhone, setPersonalPhone] = useState("");

  // Unsaved-changes guard (QA CB-22): the form is dirty once any field differs
  // from the snapshot taken when editing started.
  const formSnapshot = JSON.stringify([
    firstName, lastName, jobTitle, employmentType, status, departmentId, jobPositionId,
    managerId, workEmail, workPhone, maxDailyHours, maxWeeklyHours, notes, dateOfBirth,
    gender, nationality, personalEmail, personalPhone, jobFunction, jobFunctionManagerId,
  ]);
  const [initialSnapshot, setInitialSnapshot] = useState("");
  const isDirty = editing && formSnapshot !== initialSnapshot;
  const { guard, dialog: unsavedDialog } = useUnsavedChanges(isDirty && !saving);

  // Reference data loaded lazily when editing starts
  const [refLoaded, setRefLoaded] = useState(false);
  const [departments, setDepartments] = useState<DepartmentListItem[]>([]);
  const [jobTitles, setJobTitles] = useState<JobTitle[]>([]);
  const [jobPositions, setJobPositions] = useState<JobPosition[]>([]);
  const [managers, setManagers] = useState<EmployeeListItem[]>([]);

  // Deactivate confirm
  const [confirmDeactivate, setConfirmDeactivate] = useState(false);
  const [deactivating, setDeactivating] = useState(false);

  // Activate confirm
  const [confirmActivate, setConfirmActivate] = useState(false);
  const [activating, setActivating] = useState(false);

  // Link user modal
  const [showLinkUser, setShowLinkUser] = useState(false);
  const [allUsers, setAllUsers] = useState<LinkableUser[]>([]);
  const [usersLoaded, setUsersLoaded] = useState(false);
  const [linkUsersError, setLinkUsersError] = useState<string | null>(null);
  const [linkingUser, setLinkingUser] = useState(false);
  const [confirmUnlinkUser, setConfirmUnlinkUser] = useState(false);
  const [unlinkingUser, setUnlinkingUser] = useState(false);

  // Link partner modal
  const [showLinkPartner, setShowLinkPartner] = useState(false);
  const [allPartners, setAllPartners] = useState<PartnerListItem[]>([]);
  const [partnersLoaded, setPartnersLoaded] = useState(false);
  const [linkingPartner, setLinkingPartner] = useState(false);
  const [confirmUnlinkPartner, setConfirmUnlinkPartner] = useState(false);
  const [unlinkingPartner, setUnlinkingPartner] = useState(false);

  // Onboarding tab UI state
  const [showStartOnboarding, setShowStartOnboarding] = useState(false);
  const [startingOnboarding, setStartingOnboarding] = useState(false);
  const [selectedTemplateId, setSelectedTemplateId] = useState<string>("");
  const [togglingTaskId, setTogglingTaskId] = useState<string | null>(null);
  const [completingOnboarding, setCompletingOnboarding] = useState(false);
  const [cancellingOnboarding, setCancellingOnboarding] = useState(false);
  const [expandedPhases, setExpandedPhases] = useState<Set<OnboardingPhase>>(
    new Set(["pre_arrival", "day_one", "first_week", "first_month"]),
  );

  // ── Data queries ──────────────────────────────────────────────────────────

  const {
    data: employee,
    isLoading: loading,
    error: queryError,
  } = useQuery({
    queryKey: employeeKey,
    queryFn: () => getEmployee(id),
    staleTime: 0,
    // A deleted/unknown employee shows the not-found state at once (QA CB-23).
    retry: (count, err) => !isNotFound(err) && count < 3,
  });

  // Field changes are tracked into the Chatter thread server-side; nudge the
  // panel to reload after each mutation so the new entry shows (QA CB-25).
  function refreshAuditTrail() {
    window.dispatchEvent(
      new CustomEvent(SYNAPSE_CHATTER_EVENT, { detail: { res_model: "employees", res_id: id } }),
    );
  }

  // Org tree — fetched lazily when Overview tab is open and employee is loaded
  const {
    data: orgTree,
    isLoading: orgLoading,
  } = useQuery({
    queryKey: queryKeys.hr.orgChart.tree(id),
    queryFn: () => getOrgTree(id),
    enabled: activeTab === "overview" && !!employee,
    staleTime: 5 * 60 * 1000,
  });

  // Job positions for the Job tab (description display) — lazy
  const { data: jobPositionsForTab = [] } = useQuery({
    queryKey: queryKeys.hr.jobPositions(),
    queryFn: () => fetchAllPages((p) => getJobPositions({ page: p, size: 100 })),
    enabled: activeTab === "job" && !!employee,
    staleTime: 5 * 60 * 1000,
  });

  // Onboarding checklist — fetched lazily when Onboarding tab is open
  const onboardingKey = queryKeys.hr.employeeOnboarding(id);
  const {
    data: onboarding,
    isLoading: onboardingLoading,
  } = useQuery({
    queryKey: onboardingKey,
    queryFn: () => getEmployeeOnboarding(id).catch(() => null),
    enabled: activeTab === "onboarding",
    staleTime: 0,
  });

  // Onboarding templates — fetched lazily when Onboarding tab is open
  const {
    data: templates = [],
  } = useQuery({
    queryKey: queryKeys.hr.onboardingTemplates(),
    queryFn: () => getOnboardingTemplates().catch(() => [] as OnboardingTemplateSummary[]),
    enabled: activeTab === "onboarding",
    staleTime: 5 * 60 * 1000,
  });

  // Seed selectedTemplateId from templates on first load
  // (UI-only effect — watches derived template data, not triggering a fetch)
  useEffect(() => {
    if (templates.length > 0 && !selectedTemplateId) {
      setSelectedTemplateId(templates.find((t) => t.is_default)?.id ?? templates[0].id);
    }
  }, [templates, selectedTemplateId]);

  async function loadRefData() {
    if (refLoaded) return;
    const [depts, titles, positions, emps] = await Promise.all([
      fetchAllPages((p) => getDepartments({ page: p, size: 100 })),
      fetchAllPages((p) => getJobTitles({ page: p, size: 100 })),
      fetchAllPages((p) => getJobPositions({ page: p, size: 100 })),
      fetchAllPages((p) => getEmployees({ status: "active", page: p, size: 100 })),
    ]);
    setDepartments(depts);
    setJobTitles(titles);
    setJobPositions(positions);
    setManagers(emps.filter((m) => m.id !== id));
    setRefLoaded(true);
  }

  // ── Edit actions ──────────────────────────────────────────────────────────

  function startEdit() {
    if (!employee) return;
    setInitialSnapshot(
      JSON.stringify([
        employee.first_name, employee.last_name, employee.job_title ?? "", employee.employment_type,
        employee.status, employee.department_id ?? "", employee.job_position_id ?? "",
        employee.manager_id ?? "", employee.work_email ?? "", employee.work_phone ?? "",
        employee.max_daily_hours, employee.max_weekly_hours, employee.notes ?? "",
        employee.date_of_birth ?? "", employee.gender ?? "", employee.nationality ?? "",
        employee.personal_email ?? "", employee.personal_phone ?? "",
      ]),
    );
    setFieldErrors({});
    setFirstName(employee.first_name);
    setLastName(employee.last_name);
    setJobTitle(employee.job_title ?? "");
    setEmploymentType(employee.employment_type);
    setStatus(employee.status);
    setDepartmentId(employee.department_id ?? "");
    setJobPositionId(employee.job_position_id ?? "");
    setManagerId(employee.manager_id ?? "");
    setJobFunction(employee.job_function ?? "");
    setJobFunctionManagerId(employee.job_function_manager_id ?? "");
    setWorkEmail(employee.work_email ?? "");
    setWorkPhone(employee.work_phone ?? "");
    setMaxDailyHours(employee.max_daily_hours);
    setMaxWeeklyHours(employee.max_weekly_hours);
    setNotes(employee.notes ?? "");
    setDateOfBirth(employee.date_of_birth ?? "");
    setGender(employee.gender ?? "");
    setNationality(employee.nationality ?? "");
    setPersonalEmail(employee.personal_email ?? "");
    setPersonalPhone(employee.personal_phone ?? "");
    setSaveError(null);
    setEditing(true);
    if (activeTab === "overview" || activeTab === "settings") {
      // Your own Job & Position tab isn't editable, so start on CV & Notes.
      const ownRecord = !!myUserId && employee.user_id === myUserId;
      setActiveTab(ownRecord ? "cv" : "job");
    }
    loadRefData();
  }

  function cancelEdit() {
    guard(() => {
      setEditing(false);
      setSaveError(null);
      setFieldErrors({});
    });
  }

  // Mirrors the API rules so every problem is listed at once (QA CB-18).
  function validateEdit(): FieldErrors {
    const errs: FieldErrors = {};
    if (!firstName.trim()) errs.first_name = "First name is required.";
    if (!lastName.trim()) errs.last_name = "Last name is required.";
    const daily = Number(maxDailyHours);
    if (maxDailyHours === "" || Number.isNaN(daily)) errs.max_daily_hours = "Max daily hours must be a number.";
    else if (daily <= 0) errs.max_daily_hours = "Max daily hours must be greater than zero.";
    else if (daily > 24) errs.max_daily_hours = "Max daily hours must be 24 or less.";
    const weekly = Number(maxWeeklyHours);
    if (maxWeeklyHours === "" || Number.isNaN(weekly)) errs.max_weekly_hours = "Max weekly hours must be a number.";
    else if (weekly <= 0) errs.max_weekly_hours = "Max weekly hours must be greater than zero.";
    else if (weekly > 168) errs.max_weekly_hours = "Max weekly hours must be 168 or less.";
    if (dateOfBirth && dateOfBirth > todayIso) errs.date_of_birth = "Date of birth can't be in the future.";
    return errs;
  }

  async function saveEdit() {
    const errs = validateEdit();
    if (Object.keys(errs).length > 0) {
      setFieldErrors(errs);
      setSaveError("Please fix the highlighted fields.");
      return;
    }
    setSaving(true);
    setSaveError(null);
    setFieldErrors({});
    try {
      const updated = await updateEmployee(id, {
        first_name: firstName.trim(),
        last_name: lastName.trim(),
        job_title: jobTitle.trim() || null,
        employment_type: employmentType as EmploymentType,
        status: status as EmployeeStatus,
        department_id: departmentId || null,
        job_position_id: jobPositionId || null,
        manager_id: managerId || null,
        job_function: jobFunction.trim() || null,
        job_function_manager_id: jobFunctionManagerId || null,
        work_email: workEmail.trim() || null,
        work_phone: workPhone.trim() || null,
        notes: notes.trim() || null,
        date_of_birth: dateOfBirth || null,
        gender: gender.trim() || null,
        nationality: nationality.trim() || null,
        personal_email: personalEmail.trim() || null,
        personal_phone: personalPhone.trim() || null,
        max_daily_hours: maxDailyHours,
        max_weekly_hours: maxWeeklyHours,
      });
      qc.setQueryData(employeeKey, updated);
      qc.invalidateQueries({ queryKey: queryKeys.hr.employees.all() });
      setEditing(false);
      toast("Saved");
      refreshAuditTrail();
    } catch (err) {
      const fields = fieldErrorsFrom(err);
      setFieldErrors(fields);
      setSaveError(
        Object.keys(fields).length > 0
          ? "Please fix the highlighted fields."
          : formErrorFrom(err, "Couldn't save changes. Please try again."),
      );
    } finally {
      setSaving(false);
    }
  }

  async function handleDeactivate() {
    setDeactivating(true);
    try {
      const updated = await deactivateEmployee(id);
      qc.setQueryData(employeeKey, updated);
      qc.invalidateQueries({ queryKey: queryKeys.hr.employees.all() });
      setConfirmDeactivate(false);
      toast("Employee deactivated");
      refreshAuditTrail();
    } catch (err) {
      setSaveError(err instanceof Error ? err.message : "Failed to deactivate employee.");
    } finally {
      setDeactivating(false);
    }
  }

  async function handleActivate() {
    setActivating(true);
    try {
      const updated = await activateEmployee(id);
      qc.setQueryData(employeeKey, updated);
      qc.invalidateQueries({ queryKey: queryKeys.hr.employees.all() });
      setConfirmActivate(false);
      toast("Employee activated");
      refreshAuditTrail();
    } catch (err) {
      setSaveError(err instanceof Error ? err.message : "Failed to activate employee.");
    } finally {
      setActivating(false);
    }
  }

  async function openLinkUser() {
    setShowLinkUser(true);
    if (!usersLoaded) {
      setLinkUsersError(null);
      try {
        const data = await getLinkableUsers();
        setAllUsers(data);
        setUsersLoaded(true);
      } catch (err) {
        setLinkUsersError(err instanceof Error ? err.message : "Failed to load users.");
      }
    }
  }

  async function handleLinkUser(userId: string) {
    setLinkingUser(true);
    try {
      const updated = await linkUser(id, userId);
      qc.setQueryData(employeeKey, updated);
      setShowLinkUser(false);
    } catch {
      // error surfaced via normal error boundary — keep modal open
    } finally {
      setLinkingUser(false);
    }
  }

  async function handleUnlinkUser() {
    setUnlinkingUser(true);
    try {
      const updated = await unlinkUser(id);
      qc.setQueryData(employeeKey, updated);
      setConfirmUnlinkUser(false);
    } catch {
      // ignore
    } finally {
      setUnlinkingUser(false);
    }
  }

  async function openLinkPartner() {
    setShowLinkPartner(true);
    if (!partnersLoaded) {
      const data = await fetchAllPages((p) => getPartners({ page: p, size: 100 })).catch(() => []);
      setAllPartners(data);
      setPartnersLoaded(true);
    }
  }

  async function handleLinkPartner(partnerId: string) {
    setLinkingPartner(true);
    try {
      const updated = await linkPartner(id, partnerId);
      qc.setQueryData(employeeKey, updated);
      setShowLinkPartner(false);
    } catch {
      // ignore
    } finally {
      setLinkingPartner(false);
    }
  }

  async function handleUnlinkPartner() {
    setUnlinkingPartner(true);
    try {
      const updated = await unlinkPartner(id);
      qc.setQueryData(employeeKey, updated);
      setConfirmUnlinkPartner(false);
    } catch {
      // ignore
    } finally {
      setUnlinkingPartner(false);
    }
  }

  async function handleStartOnboarding() {
    setStartingOnboarding(true);
    try {
      const checklist = await startOnboarding(id, selectedTemplateId || undefined);
      qc.setQueryData(onboardingKey, checklist);
      setShowStartOnboarding(false);
    } catch {
      // ignore
    } finally {
      setStartingOnboarding(false);
    }
  }

  async function handleToggleTask(taskId: string, currentValue: boolean) {
    setTogglingTaskId(taskId);
    try {
      const updated = await toggleOnboardingTask(id, taskId, !currentValue);
      qc.setQueryData(onboardingKey, (prev: OnboardingChecklist | null | undefined) =>
        prev
          ? {
              ...prev,
              tasks: prev.tasks.map((t) => (t.id === taskId ? { ...t, ...updated } : t)),
              completed_tasks: prev.tasks.filter((t) =>
                t.id === taskId ? !currentValue : t.is_completed,
              ).length,
            }
          : prev,
      );
    } catch {
      // ignore
    } finally {
      setTogglingTaskId(null);
    }
  }

  async function handleCompleteOnboarding() {
    setCompletingOnboarding(true);
    try {
      const updated = await completeOnboarding(id);
      qc.setQueryData(onboardingKey, updated);
    } catch {
      // ignore
    } finally {
      setCompletingOnboarding(false);
    }
  }

  async function handleCancelOnboarding() {
    setCancellingOnboarding(true);
    try {
      const updated = await cancelOnboarding(id);
      qc.setQueryData(onboardingKey, updated);
    } catch {
      // ignore
    } finally {
      setCancellingOnboarding(false);
    }
  }

  function togglePhase(phase: OnboardingPhase) {
    setExpandedPhases((prev) => {
      const next = new Set(prev);
      if (next.has(phase)) next.delete(phase);
      else next.add(phase);
      return next;
    });
  }

  // ── Loading / error states ────────────────────────────────────────────────

  if (loading) {
    return (
      <div className="flex items-center justify-center h-full">
        <Loader2 className="size-6 text-muted-foreground animate-spin" />
      </div>
    );
  }

  if (isNotFound(queryError)) {
    return <RecordNotFound listHref="/hr/employees" listLabel="Employees" what="employee" />;
  }

  const error = queryError ? (queryError instanceof Error ? queryError.message : "Failed to load employee.") : null;

  if (error || !employee) {
    return (
      <div className="flex flex-col items-center justify-center h-full gap-3">
        <AlertCircle className="size-8 text-destructive/60" />
        <p className="text-sm text-muted-foreground">{error ?? "Employee not found."}</p>
        <Button variant="outline" size="sm" onClick={() => router.push("/hr/employees")}>
          Back to Employees
        </Button>
      </div>
    );
  }

  // ── Derived values ────────────────────────────────────────────────────────

  const isOnline = !!employee.user_id && onlineUserIds.has(employee.user_id);
  const { dot, label: statusLabel, badge: statusBadge } =
    getStatusStyles(employee.status, isOnline);
  const fullName = displayName(employee.first_name, employee.last_name, null);
  const avatarColor = avatarBg(fullName);
  const avatarPicture = employee.linked_user?.picture ?? null;
  // Backend returns personal fields to callers with `seepersonaldata` OR to a
  // user viewing their own record; gate the UI on the same conditions.
  const isOwnRecord = !!myUserId && employee.user_id === myUserId;
  // The Job & Position tab stays read-only on one's own record, even for HR
  // users — someone else updates your job details (the API enforces it too).
  const editingJob = editing && !isOwnRecord;
  // Archived (inactive) employees are read-only — the API refuses edits and
  // new records with a 409 until they're reactivated (QA CB-27).
  const isArchived = employee.status === "inactive";
  const hasPersonalAccess = canSeePersonalData || isOwnRecord;
  // Toggle to bring the Personal Info tab back.
  const personalInfoTabEnabled = false;
  // Training/SOP reads and Curriculum reads are gated on the backend by
  // `require_own_employee_or_training_read` / `require_own_employee_or_curriculum_read`:
  // the user's own record, a read grant, OR the matching approval/signing duty.
  // The tabs themselves stay visible to everyone; only their content is gated,
  // mirroring the Personal Info tab.
  const hasTrainingAccess = canViewTraining || isOwnRecord;
  const hasCurriculumAccess = canViewCurriculum || isOwnRecord;

  // When editing: use local state positions; otherwise use the tab query results
  const effectiveJobPositions = editing ? jobPositions : jobPositionsForTab;
  const filteredPositions = departmentId
    ? effectiveJobPositions.filter((jp) => jp.department_id === departmentId)
    : effectiveJobPositions;
  const currentPosition = effectiveJobPositions.find((jp) => jp.id === employee.job_position_id) ?? null;

  const TABS: { id: Tab; label: string; icon: React.ElementType; locked?: boolean; badge?: number }[] = [
    { id: "overview",   label: "Overview",       icon: LayoutDashboard },
    { id: "job",        label: "Job & Position",  icon: Briefcase },
    { id: "cv",         label: "CV & Notes",      icon: FileText },
    { id: "training",   label: "Training",        icon: GraduationCap, locked: !hasTrainingAccess },
    { id: "curriculum", label: "Curriculum",      icon: Award,         locked: !hasCurriculumAccess },
    { id: "sop",        label: "SOP Reading",     icon: BookOpen,      locked: !hasTrainingAccess },
    // Never locked: an employee should always be able to see their own
    // facility schedule. Only the "Assign to Task" action inside is gated.
    // Hidden entirely (not just locked) when this region doesn't offer the
    // Facility module at all.
    ...(facilityModuleEnabled
      ? [{ id: "facility" as const, label: "Facility Schedule", icon: CalendarClock }]
      : []),
    // Onboarding tab hidden for now — re-enable when onboarding is picked back up.
    // Personal Info tab hidden for now — re-enable by flipping personalInfoTabEnabled.
    ...(personalInfoTabEnabled
      ? [{ id: "personal" as const, label: "Personal Info", icon: User, locked: !hasPersonalAccess }]
      : []),
    { id: "settings",   label: "Settings",        icon: Settings },
  ];

  // ── Render ────────────────────────────────────────────────────────────────

  return (
    <div className="flex flex-col h-full overflow-hidden">

      {/* ── Breadcrumb bar ── */}
      <div className="flex items-center justify-between gap-3 px-6 py-2.5 border-b border-border bg-card/50 shrink-0">
        <div className="flex items-center gap-1.5 text-xs text-muted-foreground min-w-0">
          <Link href="/hr/employees" className="hover:text-foreground transition-colors shrink-0">
            Employees
          </Link>
          <ChevronRight className="size-3 shrink-0" />
          <span className="text-foreground font-medium truncate" title={fullName}>{fullName}</span>
        </div>

        <div className="flex items-center gap-3 shrink-0">
          <RecordPager
            scope={EMPLOYEE_PAGER_SCOPE}
            id={id}
            fetchPage={fetchEmployeePagerPage}
            // Stay on the same tab, as Odoo keeps the notebook page while paging.
            hrefFor={(empId) =>
              activeTab !== "overview" && LINKABLE_TABS.includes(activeTab)
                ? `/hr/employees/${empId}?tab=${activeTab}`
                : `/hr/employees/${empId}`
            }
          />

          {editing && (
            <div className="flex items-center gap-1.5">
              <Button
                variant="outline" size="sm" className="h-7 text-xs"
                onClick={cancelEdit} disabled={saving}
              >
                <X className="size-3 mr-1" /> Cancel
              </Button>
              <Button
                size="sm" className="h-7 text-xs"
                onClick={saveEdit} disabled={saving || !isDirty}
                title={!isDirty ? "No changes to save" : undefined}
              >
                {saving
                  ? <Loader2 className="size-3 mr-1 animate-spin" />
                  : <Check className="size-3 mr-1" />
                }
                Save Changes
              </Button>
            </div>
          )}
        </div>
      </div>

      {/* ── Scrollable body ── */}
      <div className="flex-1 overflow-auto">

        {/* ── Profile Hero ── */}
        <div className="bg-card border-b border-border px-6 py-6">
          <div className="max-w-5xl mx-auto">
            {saveError && (
              <div className="flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 mb-5 text-sm text-destructive">
                <AlertCircle className="size-4 shrink-0" />
                {saveError}
              </div>
            )}

            <div className="flex items-start justify-between gap-4 flex-wrap">
              {/* Avatar + Identity */}
              <div className="flex items-start gap-5">
                {avatarPicture ? (
                  <Image
                    src={avatarPicture.startsWith("http") ? avatarPicture : `${API_BASE}${avatarPicture}`}
                    alt={fullName}
                    width={72}
                    height={72}
                    unoptimized
                    className="size-[72px] rounded-2xl object-cover shrink-0 shadow-sm"
                  />
                ) : (
                  <div className={cn(
                    "flex items-center justify-center size-[72px] rounded-2xl shrink-0",
                    "text-white text-2xl font-bold shadow-sm",
                    avatarColor,
                  )}>
                    {initials(employee.first_name, employee.last_name)}
                  </div>
                )}

                <div>
                  <div className="flex items-center gap-2.5 flex-wrap mb-1">
                    {editing && canUpdate ? (
                      <div className="flex items-center gap-2">
                        <div>
                          <Input
                            value={firstName}
                            onChange={(e) => { setFirstName(e.target.value); clearErr("first_name"); }}
                            disabled={saving}
                            placeholder="First name"
                            maxLength={MAX_LEN.name}
                            aria-invalid={!!fieldErrors.first_name}
                            className="h-8 w-36 text-sm font-semibold"
                          />
                          <FieldErr message={fieldErrors.first_name} />
                        </div>
                        <div>
                          <Input
                            value={lastName}
                            onChange={(e) => { setLastName(e.target.value); clearErr("last_name"); }}
                            disabled={saving}
                            placeholder="Last name"
                            maxLength={MAX_LEN.name}
                            aria-invalid={!!fieldErrors.last_name}
                            className="h-8 w-36 text-sm font-semibold"
                          />
                          <FieldErr message={fieldErrors.last_name} />
                        </div>
                      </div>
                    ) : (
                      <h1 className="text-xl font-bold text-foreground">{fullName}</h1>
                    )}
                    <span className={cn(
                      "inline-flex items-center gap-1.5 rounded-full px-2.5 py-0.5 text-xs font-medium border",
                      statusBadge,
                    )}>
                      <span className={cn("size-1.5 rounded-full", dot)} />
                      {statusLabel}
                    </span>
                    <span className="inline-flex items-center rounded-full px-2.5 py-0.5 text-xs font-medium border border-border text-muted-foreground bg-muted/40">
                      {EMPLOYMENT_TYPE_LABELS[employee.employment_type] ?? employee.employment_type}
                    </span>
                  </div>

                  {(employee.job_title || employee.department) && (
                    <p className="text-sm text-muted-foreground">
                      {employee.job_title}
                      {employee.job_title && employee.department && " · "}
                      {employee.department?.name}
                    </p>
                  )}

                  {employee.employee_number && (
                    <p className="text-[11px] font-mono text-muted-foreground/60 mt-0.5">
                      #{employee.employee_number}
                    </p>
                  )}

                  <div className="flex items-center gap-4 mt-2.5 flex-wrap">
                    {employee.work_email && (
                      <a
                        href={`mailto:${employee.work_email}`}
                        className="flex items-center gap-1.5 text-xs text-muted-foreground hover:text-primary transition-colors"
                      >
                        <Mail className="size-3.5 shrink-0" />
                        {employee.work_email}
                      </a>
                    )}
                    {employee.work_phone && (
                      <a
                        href={`tel:${employee.work_phone}`}
                        className="flex items-center gap-1.5 text-xs text-muted-foreground hover:text-primary transition-colors"
                      >
                        <Phone className="size-3.5 shrink-0" />
                        {employee.work_phone}
                      </a>
                    )}
                  </div>
                </div>
              </div>

              {/* Action buttons */}
              {!editing && (canUpdate || canDelete || isOwnRecord) && (
                <div className="flex items-center gap-2 shrink-0">
                  {canUpdate && employee.status === "inactive" && (
                    <Button
                      variant="outline" size="sm"
                      className="text-green-700 border-green-600/30 hover:bg-green-50 dark:text-green-400 dark:hover:bg-green-950/30"
                      onClick={() => { setActiveTab("settings"); setConfirmActivate(true); }}
                    >
                      <UserCheck className="size-3.5 mr-1.5" />
                      Activate
                    </Button>
                  )}
                  {canDelete && employee.status === "active" && (
                    <Button
                      variant="outline" size="sm"
                      className="text-destructive border-destructive/30 hover:bg-destructive/5"
                      onClick={() => { setActiveTab("settings"); setConfirmDeactivate(true); }}
                    >
                      <UserMinus className="size-3.5 mr-1.5" />
                      Deactivate
                    </Button>
                  )}
                  {/* Everyone edits their own profile: the personal details and the
                      summary. Name and Job & Position stay with HR. */}
                  {(canUpdate || isOwnRecord) && (
                    <Button
                      size="sm"
                      onClick={startEdit}
                      disabled={isArchived}
                      title={isArchived ? ARCHIVED_EMPLOYEE_REASON : undefined}
                    >
                      <Pencil className="size-3.5 mr-1.5" />
                      Edit Profile
                    </Button>
                  )}
                </div>
              )}
            </div>
          </div>
        </div>

        {/* ── Tab Navigation ── */}
        <div className="border-b border-border bg-card/30 sticky top-0 z-10 backdrop-blur-sm">
          <div className="max-w-5xl mx-auto px-6">
            <div className="flex items-center overflow-x-auto [scrollbar-width:thin] [&::-webkit-scrollbar]:h-1.5 [&::-webkit-scrollbar-track]:bg-transparent [&::-webkit-scrollbar-thumb]:rounded-full [&::-webkit-scrollbar-thumb]:bg-border">
              {TABS.map((tab) => (
                <button
                  key={tab.id}
                  onClick={() => setActiveTab(tab.id)}
                  className={cn(
                    "flex items-center gap-1.5 px-4 py-3 text-sm font-medium border-b-2 transition-colors whitespace-nowrap shrink-0",
                    activeTab === tab.id
                      ? "border-primary text-primary"
                      : "border-transparent text-muted-foreground hover:text-foreground hover:border-border",
                  )}
                >
                  <tab.icon className="size-3.5" />
                  {tab.label}
                  {tab.locked && <Lock className="size-3 text-muted-foreground/40 ml-0.5" />}
                  {tab.badge !== undefined && tab.badge > 0 && (
                    <span className="ml-0.5 inline-flex items-center justify-center size-4 rounded-full bg-primary text-primary-foreground text-[10px] font-bold">
                      {tab.badge}
                    </span>
                  )}
                </button>
              ))}
            </div>
          </div>
        </div>

        {/* ── Tab Content ── */}
        <div className="max-w-5xl mx-auto px-6 py-5">

          {/* ── Overview ── */}
          {activeTab === "overview" && (
            <div className="space-y-4">
              <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
                <QuickStat icon={Building2} label="Department" value={employee.department?.name} />
                <QuickStat icon={Briefcase} label="Position" value={employee.job_position?.name} />
                <QuickStat
                  icon={UserCheck}
                  label="Reports To"
                  value={employee.manager ? `${employee.manager.first_name} ${employee.manager.last_name}` : null}
                  href={employee.manager ? `/hr/employees/${employee.manager.id}` : undefined}
                />
                <QuickStat icon={Users} label="Direct Reports" value={String(employee.direct_reports_count)} />
              </div>

              <SectionCard title="Organization Chain" icon={Users}>
                {orgLoading ? (
                  <div className="flex items-center justify-center py-8">
                    <Loader2 className="size-5 text-muted-foreground animate-spin" />
                  </div>
                ) : orgTree ? (
                  <OrgChain tree={orgTree} currentDirectReportsCount={employee.direct_reports_count} />
                ) : (
                  <p className="text-sm text-muted-foreground text-center py-4 italic">
                    Could not load organization chart.
                  </p>
                )}
              </SectionCard>

              <SectionCard title="Key Dates" icon={CalendarDays}>
                <div className="grid grid-cols-2 md:grid-cols-3 gap-4">
                  <div>
                    <FieldLabel>Member Since</FieldLabel>
                    <FieldValue>{formatDate(employee.created_at)}</FieldValue>
                  </div>
                  <div>
                    <FieldLabel>Last Updated</FieldLabel>
                    <FieldValue>{formatDate(employee.updated_at)}</FieldValue>
                  </div>
                  {employee.end_date && (
                    <div>
                      <FieldLabel>End Date</FieldLabel>
                      <FieldValue className="text-destructive font-medium">
                        {formatDate(employee.end_date)}
                      </FieldValue>
                    </div>
                  )}
                </div>
              </SectionCard>

              {/* Chatter — record discussion thread + automatic field tracking */}
              <div className="rounded-xl border bg-card p-4 sm:p-5">
                <Chatter resModel="employees" resId={id} />
              </div>
            </div>
          )}

          {/* ── Job & Position ── */}
          {activeTab === "job" && (
            <div className="space-y-4">
            {editing && isOwnRecord && (
              <p className="rounded-lg border border-border bg-muted/30 px-4 py-2.5 text-xs text-muted-foreground">
                Your job details are managed by HR — ask HR to change your job title,
                position or other details on this tab.
              </p>
            )}
            <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
              {/* Role Details */}
              <SectionCard title="Role Details" icon={Briefcase}>
                <div className="space-y-4">
                  <div>
                    <FieldLabel>Job Title</FieldLabel>
                    {editingJob ? (
                      <StyledSelect value={jobTitle} onChange={setJobTitle} disabled={saving}>
                        <option value="">— None —</option>
                        {/* include current value if it's not in the managed list (legacy data) */}
                        {jobTitle && !jobTitles.some((jt) => jt.name === jobTitle) && (
                          <option value={jobTitle}>{jobTitle}</option>
                        )}
                        {jobTitles.map((jt) => (
                          <option key={jt.id} value={jt.name}>{jt.name}</option>
                        ))}
                      </StyledSelect>
                    ) : (
                      <FieldValue>{employee.job_title}</FieldValue>
                    )}
                  </div>

                  <div>
                    <FieldLabel>Employment Type</FieldLabel>
                    {editingJob
                      ? (
                        <StyledSelect value={employmentType} onChange={setEmploymentType} disabled={saving}>
                          <option value="full_time">Full Time</option>
                          <option value="part_time">Part Time</option>
                          <option value="contractor">Contractor</option>
                          <option value="intern">Intern</option>
                        </StyledSelect>
                      )
                      : <FieldValue>{EMPLOYMENT_TYPE_LABELS[employee.employment_type] ?? employee.employment_type}</FieldValue>
                    }
                  </div>

                  {editingJob && (
                    <div>
                      <FieldLabel>Status</FieldLabel>
                      <StyledSelect value={status} onChange={setStatus} disabled={saving}>
                        <option value="active">Active</option>
                        <option value="inactive">Inactive</option>
                        <option value="on_leave">On Leave</option>
                      </StyledSelect>
                    </div>
                  )}

                  <div>
                    <FieldLabel>Reports To</FieldLabel>
                    {editingJob
                      ? (
                        <StyledSelect value={managerId} onChange={setManagerId} disabled={saving}>
                          <option value="">— None —</option>
                          {managers.map((m) => (
                            <option key={m.id} value={m.id}>
                              {displayName(m.first_name, m.last_name, m.preferred_name)}
                              {m.job_title ? ` — ${m.job_title}` : ""}
                            </option>
                          ))}
                        </StyledSelect>
                      )
                      : employee.manager ? (
                        <Link
                          href={`/hr/employees/${employee.manager.id}`}
                          className="text-sm text-primary hover:underline"
                        >
                          {employee.manager.first_name} {employee.manager.last_name}
                        </Link>
                      ) : <FieldValue>—</FieldValue>
                    }
                  </div>

                  {/* Job function — drawn on the org chart's Job Function view,
                      under the Job Function Manager (a reporting line separate
                      from Reports To). Ported from the Odoo org chart addon. */}
                  <div>
                    <FieldLabel>Job Function</FieldLabel>
                    {editingJob
                      ? (
                        <>
                          <Input
                            value={jobFunction}
                            onChange={(e) => { setJobFunction(e.target.value); clearErr("job_function"); }}
                            disabled={saving}
                            maxLength={MAX_LEN.jobFunction}
                            placeholder="e.g. Study Director – Toxicology"
                            aria-invalid={!!fieldErrors.job_function}
                          />
                          <FieldErr message={fieldErrors.job_function} />
                        </>
                      )
                      : <FieldValue>{employee.job_function}</FieldValue>
                    }
                  </div>

                  <div>
                    <FieldLabel>Job Function Manager</FieldLabel>
                    {editingJob
                      ? (
                        <>
                          <SearchableSelect
                            value={jobFunctionManagerId}
                            onChange={(v) => { setJobFunctionManagerId(v); clearErr("job_function_manager_id"); }}
                            disabled={saving}
                            placeholder="— None —"
                            options={[
                              { value: "", label: "—" },
                              ...managers.map((m) => ({
                                value: m.id,
                                label:
                                  displayName(m.first_name, m.last_name, m.preferred_name) +
                                  (m.job_title ? ` — ${m.job_title}` : ""),
                              })),
                            ]}
                          />
                          <FieldErr message={fieldErrors.job_function_manager_id} />
                        </>
                      )
                      : employee.job_function_manager ? (
                        <Link
                          href={`/hr/employees/${employee.job_function_manager.id}`}
                          className="text-sm text-primary hover:underline"
                        >
                          {employee.job_function_manager.first_name} {employee.job_function_manager.last_name}
                        </Link>
                      ) : <FieldValue>—</FieldValue>
                    }
                  </div>

                  <div className="pt-3 border-t border-border space-y-4">
                    <div>
                      <FieldLabel>Work Email</FieldLabel>
                      {editingJob
                        ? <><Input type="email" value={workEmail} onChange={(e) => { setWorkEmail(e.target.value); clearErr("work_email"); }} disabled={saving} maxLength={MAX_LEN.email} /><FieldErr message={fieldErrors.work_email} /></>
                        : employee.work_email
                          ? <a href={`mailto:${employee.work_email}`} className="text-sm text-primary hover:underline">{employee.work_email}</a>
                          : <FieldValue>—</FieldValue>
                      }
                    </div>
                    <div>
                      <FieldLabel>Work Phone</FieldLabel>
                      {editingJob
                        ? <><Input value={workPhone} onChange={(e) => { setWorkPhone(e.target.value); clearErr("work_phone"); }} disabled={saving} maxLength={MAX_LEN.phone} /><FieldErr message={fieldErrors.work_phone} /></>
                        : <FieldValue>{employee.work_phone}</FieldValue>
                      }
                    </div>
                  </div>
                </div>
              </SectionCard>

              {/* Scheduling Limits */}
              <SectionCard title="Scheduling Limits" icon={Clock}>
                <div className="space-y-4">
                  <p className="text-xs text-muted-foreground">
                    Caps used by Facility&apos;s over-scheduling check when this person is
                    assigned to a reservation task.
                  </p>
                  <div className="grid grid-cols-2 gap-4">
                    <div>
                      <FieldLabel>Max Daily Hours</FieldLabel>
                      {editingJob ? (
                        <>
                          <Input
                            type="number"
                            min="0.01"
                            max="24"
                            step="0.01"
                            value={maxDailyHours}
                            onChange={(e) => { setMaxDailyHours(e.target.value); clearErr("max_daily_hours"); }}
                            disabled={saving}
                            aria-invalid={!!fieldErrors.max_daily_hours}
                          />
                          <FieldErr message={fieldErrors.max_daily_hours} />
                        </>
                      ) : (
                        <FieldValue>{Number(employee.max_daily_hours)} hrs/day</FieldValue>
                      )}
                    </div>
                    <div>
                      <FieldLabel>Max Weekly Hours</FieldLabel>
                      {editingJob ? (
                        <>
                          <Input
                            type="number"
                            min="0.01"
                            max="168"
                            step="0.01"
                            value={maxWeeklyHours}
                            onChange={(e) => { setMaxWeeklyHours(e.target.value); clearErr("max_weekly_hours"); }}
                            disabled={saving}
                            aria-invalid={!!fieldErrors.max_weekly_hours}
                          />
                          <FieldErr message={fieldErrors.max_weekly_hours} />
                        </>
                      ) : (
                        <FieldValue>{Number(employee.max_weekly_hours)} hrs/week</FieldValue>
                      )}
                    </div>
                  </div>
                </div>
              </SectionCard>

              {/* Position & Department */}
              <SectionCard title="Position & Department" icon={Building2}>
                <div className="space-y-4">
                  <div>
                    <FieldLabel>Department</FieldLabel>
                    {editingJob
                      ? (
                        <StyledSelect
                          value={departmentId}
                          onChange={(v) => { setDepartmentId(v); setJobPositionId(""); }}
                          disabled={saving}
                        >
                          <option value="">— None —</option>
                          {departments.map((d) => (
                            <option key={d.id} value={d.id}>{d.name}</option>
                          ))}
                        </StyledSelect>
                      )
                      : <FieldValue>{employee.department?.name}</FieldValue>
                    }
                  </div>

                  <div>
                    <FieldLabel>Job Position</FieldLabel>
                    {editingJob
                      ? (
                        <StyledSelect value={jobPositionId} onChange={setJobPositionId} disabled={saving}>
                          <option value="">— None —</option>
                          {filteredPositions.map((jp) => (
                            <option key={jp.id} value={jp.id}>{jp.name}</option>
                          ))}
                        </StyledSelect>
                      )
                      : <FieldValue>{employee.job_position?.name}</FieldValue>
                    }
                  </div>

                  <div>
                    <FieldLabel>Direct Reports</FieldLabel>
                    <div className="flex items-baseline gap-1.5">
                      <span className="text-sm font-semibold text-foreground">
                        {employee.direct_reports_count}
                      </span>
                      <span className="text-xs text-muted-foreground">people</span>
                    </div>
                  </div>

                  {currentPosition?.description && (
                    <div className="pt-3 border-t border-border">
                      <FieldLabel>Position Description</FieldLabel>
                      <blockquote className="mt-1.5 pl-3 border-l-2 border-primary/30 text-sm text-muted-foreground leading-relaxed italic">
                        {currentPosition.description}
                      </blockquote>
                    </div>
                  )}
                </div>
              </SectionCard>
            </div>

            {/* Job description text + sign-off */}
            <JobDescriptionSection employeeId={id} isOwnRecord={isOwnRecord} archived={isArchived} />
            </div>
          )}

          {/* ── CV & Notes ── */}
          {activeTab === "cv" && (
            <div className="space-y-4">
              <div className="flex justify-end">
                <PrintMenu employeeId={id} documentType="cv" />
              </div>

              <SectionCard title="Professional Summary" icon={FileText}>
                {editing ? (
                  <textarea
                    value={notes}
                    onChange={(e) => setNotes(e.target.value)}
                    disabled={saving}
                    placeholder="Add a professional summary, career highlights, or key notes about this employee…"
                    className="w-full min-h-[180px] rounded-lg border border-input bg-background px-3 py-2.5 text-sm text-foreground resize-y focus:outline-none focus:ring-2 focus:ring-ring disabled:opacity-50 placeholder:text-muted-foreground/50"
                  />
                ) : employee.notes ? (
                  <p className="text-sm text-foreground whitespace-pre-wrap leading-relaxed">
                    {employee.notes}
                  </p>
                ) : (
                  <div className="text-center py-6">
                    <FileText className="size-8 text-muted-foreground/20 mx-auto mb-2" />
                    <p className="text-sm text-muted-foreground italic">
                      No summary added yet.
                    </p>
                    <button
                      onClick={startEdit}
                      disabled={isArchived}
                      title={isArchived ? ARCHIVED_EMPLOYEE_REASON : undefined}
                      className="text-xs text-primary hover:underline mt-1 disabled:opacity-50 disabled:no-underline"
                    >
                      Click &ldquo;Edit Profile&rdquo; to add one
                    </button>
                  </div>
                )}
              </SectionCard>

              {/* Structured CV (experience, education, credentials) + sign-off */}
              <CvTab employeeId={id} isOwnRecord={isOwnRecord} archived={isArchived} />
            </div>
          )}

          {/* ── Training ── */}
          {activeTab === "training" && (
            hasTrainingAccess
              ? <TrainingTab employeeId={id} isOwnRecord={isOwnRecord} archived={isArchived} />
              : <RestrictedNotice message="You don't have permission to view training records for this employee." />
          )}

          {/* ── Curriculum ── */}
          {activeTab === "curriculum" && (
            hasCurriculumAccess
              ? <CurriculumTab employeeId={id} isOwnRecord={isOwnRecord} archived={isArchived} />
              : <RestrictedNotice message="You don't have permission to view curriculum records for this employee." />
          )}

          {/* ── SOP Reading ── */}
          {activeTab === "sop" && (
            hasTrainingAccess
              ? <SopReadingTab employeeId={id} isOwnRecord={isOwnRecord} />
              : <RestrictedNotice message="You don't have permission to view SOP reading records for this employee." />
          )}

          {/* ── Facility Schedule ── */}
          {activeTab === "facility" && (
            employee.user_id
              ? (
                <FacilityScheduleTab
                  employeeUserId={employee.user_id}
                  canAssign={canAssignFacilityWork}
                />
              )
              : (
                <div className="flex flex-col items-center justify-center py-24 gap-3 text-center">
                  <Link2 className="size-12 text-primary/20" />
                  <p className="text-sm font-semibold text-foreground">
                    Not linked to a user account
                  </p>
                  <p className="text-xs text-muted-foreground max-w-xs">
                    Facility tasks are assigned to user accounts, so this employee can&apos;t
                    hold any until one is linked from the Settings tab.
                  </p>
                </div>
              )
          )}

          {/* ── Onboarding ── */}
          {activeTab === "onboarding" && (
            <div className="space-y-4">
              {onboardingLoading ? (
                <div className="flex items-center justify-center py-16">
                  <Loader2 className="size-5 text-muted-foreground animate-spin" />
                </div>
              ) : !onboarding ? (
                /* No checklist — start one */
                <div className="flex flex-col items-center justify-center py-16 gap-4">
                  <div className="size-16 rounded-full bg-muted flex items-center justify-center">
                    <ClipboardList className="size-7 text-muted-foreground/30" />
                  </div>
                  <div className="text-center">
                    <p className="text-sm font-medium text-foreground">No onboarding checklist</p>
                    <p className="text-xs text-muted-foreground mt-1">
                      Start an onboarding checklist to track this employee&apos;s setup tasks.
                    </p>
                  </div>
                  {!showStartOnboarding ? (
                    <Button size="sm" onClick={() => setShowStartOnboarding(true)}>
                      <ClipboardList className="size-3.5 mr-1.5" />
                      Start Onboarding
                    </Button>
                  ) : (
                    <div className="w-full max-w-sm space-y-3">
                      <div>
                        <p className="text-xs font-medium text-muted-foreground mb-1.5">Template</p>
                        <select
                          value={selectedTemplateId}
                          onChange={(e) => setSelectedTemplateId(e.target.value)}
                          className="w-full h-9 rounded-md border border-input bg-background px-3 text-sm text-foreground focus:outline-none focus:ring-2 focus:ring-ring"
                        >
                          {templates.map((t) => (
                            <option key={t.id} value={t.id}>
                              {t.name}{t.is_default ? " (Default)" : ""} — {t.task_count} tasks
                            </option>
                          ))}
                        </select>
                      </div>
                      <div className="flex gap-2">
                        <Button
                          variant="outline" size="sm" className="flex-1"
                          onClick={() => setShowStartOnboarding(false)}
                          disabled={startingOnboarding}
                        >
                          Cancel
                        </Button>
                        <Button
                          size="sm" className="flex-1"
                          onClick={handleStartOnboarding}
                          disabled={startingOnboarding || !selectedTemplateId}
                        >
                          {startingOnboarding && <Loader2 className="size-3 mr-1.5 animate-spin" />}
                          Start
                        </Button>
                      </div>
                    </div>
                  )}
                </div>
              ) : (
                /* Checklist exists */
                <div className="space-y-4">
                  {/* Progress header */}
                  <div className="rounded-xl border border-border bg-card p-5">
                    <div className="flex items-center justify-between mb-3">
                      <div>
                        <p className="text-sm font-semibold text-foreground">Onboarding Progress</p>
                        <p className="text-xs text-muted-foreground mt-0.5">
                          {onboarding.completed_tasks} of {onboarding.total_tasks} tasks completed
                        </p>
                      </div>
                      <div className="flex items-center gap-2">
                        {onboarding.status === "completed" && (
                          <span className="flex items-center gap-1.5 text-xs font-semibold text-emerald-700 bg-emerald-500/10 border border-emerald-500/20 px-2.5 py-1 rounded-full">
                            <CheckCircle2 className="size-3.5" />
                            Complete
                          </span>
                        )}
                        {onboarding.status === "in_progress" && onboarding.completed_tasks === onboarding.total_tasks && onboarding.total_tasks > 0 && (
                          <Button
                            size="sm" className="h-7 text-xs bg-emerald-600 hover:bg-emerald-700 text-white"
                            onClick={handleCompleteOnboarding}
                            disabled={completingOnboarding}
                          >
                            {completingOnboarding && <Loader2 className="size-3 mr-1 animate-spin" />}
                            <CheckCircle2 className="size-3 mr-1" />
                            Mark Complete
                          </Button>
                        )}
                        {onboarding.status === "in_progress" && (
                          <Button
                            size="sm" variant="outline"
                            className="h-7 text-xs text-destructive border-destructive/30 hover:bg-destructive/5"
                            onClick={handleCancelOnboarding}
                            disabled={cancellingOnboarding}
                          >
                            Cancel
                          </Button>
                        )}
                      </div>
                    </div>
                    <div className="h-2 rounded-full bg-muted overflow-hidden">
                      <div
                        className={cn(
                          "h-full rounded-full transition-all duration-500",
                          onboarding.status === "completed" ? "bg-emerald-500" : "bg-primary",
                        )}
                        style={{
                          width: `${onboarding.total_tasks > 0
                            ? Math.round((onboarding.completed_tasks / onboarding.total_tasks) * 100)
                            : 0}%`,
                        }}
                      />
                    </div>
                    <p className={cn(
                      "text-xs font-semibold mt-2 text-right tabular-nums",
                      onboarding.status === "completed" ? "text-emerald-600" : "text-primary",
                    )}>
                      {onboarding.total_tasks > 0
                        ? Math.round((onboarding.completed_tasks / onboarding.total_tasks) * 100)
                        : 0}%
                    </p>
                  </div>

                  {/* Task phases */}
                  {PHASE_ORDER.map((phase) => {
                    const phaseTasks = onboarding.tasks.filter((t) => t.phase === phase);
                    if (phaseTasks.length === 0) return null;
                    const donePhaseTasks = phaseTasks.filter((t) => t.is_completed).length;
                    const isExpanded = expandedPhases.has(phase);
                    const allDone = donePhaseTasks === phaseTasks.length;

                    return (
                      <div key={phase} className="rounded-xl border border-border bg-card overflow-hidden">
                        {/* Phase header */}
                        <button
                          onClick={() => togglePhase(phase)}
                          className="w-full flex items-center justify-between px-5 py-3.5 hover:bg-muted/30 transition-colors"
                        >
                          <div className="flex items-center gap-2.5">
                            <div className={cn(
                              "size-6 rounded-full flex items-center justify-center shrink-0",
                              allDone ? "bg-emerald-500/15" : "bg-primary/10",
                            )}>
                              {allDone
                                ? <CheckCircle2 className="size-3.5 text-emerald-600" />
                                : <Circle className="size-3.5 text-primary" />
                              }
                            </div>
                            <span className="text-sm font-semibold text-foreground">
                              {PHASE_LABELS[phase]}
                            </span>
                            <span className={cn(
                              "text-xs font-medium px-2 py-0.5 rounded-full",
                              allDone
                                ? "bg-emerald-500/10 text-emerald-700"
                                : "bg-muted text-muted-foreground",
                            )}>
                              {donePhaseTasks}/{phaseTasks.length}
                            </span>
                          </div>
                          <ChevronRight className={cn(
                            "size-4 text-muted-foreground transition-transform",
                            isExpanded && "rotate-90",
                          )} />
                        </button>

                        {/* Tasks */}
                        {isExpanded && (
                          <div className="border-t border-border divide-y divide-border">
                            {phaseTasks
                              .slice()
                              .sort((a, b) => a.sort_order - b.sort_order)
                              .map((task) => (
                                <div
                                  key={task.id}
                                  className={cn(
                                    "flex items-start gap-3 px-5 py-3.5 transition-colors",
                                    task.is_completed && "bg-muted/20",
                                  )}
                                >
                                  <button
                                    onClick={() => handleToggleTask(task.id, task.is_completed)}
                                    disabled={
                                      togglingTaskId === task.id ||
                                      onboarding.status === "completed" ||
                                      onboarding.status === "cancelled"
                                    }
                                    className="mt-0.5 shrink-0 disabled:opacity-50"
                                  >
                                    {togglingTaskId === task.id ? (
                                      <Loader2 className="size-4 animate-spin text-muted-foreground" />
                                    ) : task.is_completed ? (
                                      <CheckCircle2 className="size-4 text-emerald-500" />
                                    ) : (
                                      <Circle className="size-4 text-border hover:text-primary transition-colors" />
                                    )}
                                  </button>

                                  <div className="flex-1 min-w-0">
                                    <p className={cn(
                                      "text-sm font-medium",
                                      task.is_completed
                                        ? "line-through text-muted-foreground"
                                        : "text-foreground",
                                    )}>
                                      {task.title}
                                    </p>
                                    {task.description && (
                                      <p className="text-xs text-muted-foreground mt-0.5 leading-relaxed">
                                        {task.description}
                                      </p>
                                    )}
                                    {task.is_completed && task.completed_by_name && (
                                      <p className="text-[11px] text-muted-foreground/60 mt-1">
                                        ✓ {task.completed_by_name}
                                        {task.completed_at
                                          ? ` · ${formatDate(task.completed_at)}`
                                          : ""}
                                      </p>
                                    )}
                                  </div>

                                  <span className={cn(
                                    "text-[10px] font-medium px-2 py-0.5 rounded-full shrink-0 mt-0.5",
                                    task.assigned_to === "hr"
                                      ? "bg-blue-500/10 text-blue-700"
                                      : task.assigned_to === "employee"
                                        ? "bg-violet-500/10 text-violet-700"
                                        : "bg-muted text-muted-foreground",
                                  )}>
                                    {task.assigned_to === "hr" ? "HR" : task.assigned_to === "employee" ? "Employee" : "Anyone"}
                                  </span>
                                </div>
                              ))}
                          </div>
                        )}
                      </div>
                    );
                  })}
                </div>
              )}
            </div>
          )}

          {/* ── Personal Info ── */}
          {activeTab === "personal" && (
            hasPersonalAccess ? (
              <div className="space-y-4">
                <SectionCard title="Identity" icon={User}>
                  <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                    <div>
                      <FieldLabel>Date of Birth</FieldLabel>
                      {editing
                        ? <><Input type="date" value={dateOfBirth} max={todayIso} onChange={(e) => { setDateOfBirth(e.target.value); clearErr("date_of_birth"); }} disabled={saving} /><FieldErr message={fieldErrors.date_of_birth} /></>
                        : <FieldValue>
                            {employee.date_of_birth
                              ? (() => {
                                  const age = Math.floor(
                                    (Date.now() - new Date(employee.date_of_birth).getTime())
                                    / (365.25 * 24 * 60 * 60 * 1000)
                                  );
                                  return `${formatDate(employee.date_of_birth)} (age ${age})`;
                                })()
                              : undefined}
                          </FieldValue>
                      }
                    </div>
                    <div>
                      <FieldLabel>Gender</FieldLabel>
                      {editing
                        ? <><Input value={gender} onChange={(e) => { setGender(e.target.value); clearErr("gender"); }} disabled={saving} maxLength={MAX_LEN.gender} placeholder="e.g. Male, Female, Non-binary" /><FieldErr message={fieldErrors.gender} /></>
                        : <FieldValue>{employee.gender}</FieldValue>
                      }
                    </div>
                    <div>
                      <FieldLabel>Nationality</FieldLabel>
                      {editing
                        ? <><Input value={nationality} onChange={(e) => { setNationality(e.target.value); clearErr("nationality"); }} disabled={saving} maxLength={MAX_LEN.nationality} placeholder="e.g. American" /><FieldErr message={fieldErrors.nationality} /></>
                        : (
                          <div className="flex items-center gap-1.5">
                            {employee.nationality && <Globe className="size-3.5 text-muted-foreground shrink-0" />}
                            <FieldValue>{employee.nationality}</FieldValue>
                          </div>
                        )
                      }
                    </div>
                  </div>
                </SectionCard>

                <SectionCard title="Personal Contact" icon={Phone}>
                  <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                    <div>
                      <FieldLabel>Personal Email</FieldLabel>
                      {editing
                        ? <><Input type="email" value={personalEmail} onChange={(e) => { setPersonalEmail(e.target.value); clearErr("personal_email"); }} disabled={saving} maxLength={MAX_LEN.email} /><FieldErr message={fieldErrors.personal_email} /></>
                        : employee.personal_email
                          ? <a href={`mailto:${employee.personal_email}`} className="text-sm text-primary hover:underline">{employee.personal_email}</a>
                          : <FieldValue>—</FieldValue>
                      }
                    </div>
                    <div>
                      <FieldLabel>Personal Phone</FieldLabel>
                      {editing
                        ? <><Input value={personalPhone} onChange={(e) => { setPersonalPhone(e.target.value); clearErr("personal_phone"); }} disabled={saving} maxLength={MAX_LEN.phone} /><FieldErr message={fieldErrors.personal_phone} /></>
                        : <FieldValue>{employee.personal_phone}</FieldValue>
                      }
                    </div>
                  </div>
                </SectionCard>
              </div>
            ) : (
              <div className="flex flex-col items-center justify-center py-24 gap-3">
                <div className="size-16 rounded-full bg-muted flex items-center justify-center">
                  <Lock className="size-7 text-muted-foreground/30" />
                </div>
                <p className="text-sm font-medium text-foreground">Personal data restricted</p>
                <p className="text-xs text-muted-foreground max-w-xs text-center">
                  You don&apos;t have permission to view personal information for this employee.
                </p>
              </div>
            )
          )}

          {/* ── Settings ── */}
          {activeTab === "settings" && (
            <div className="space-y-4 max-w-2xl">
              <SectionCard title="Employee Record" icon={Settings}>
                <div>
                  <FieldLabel>Employee Number</FieldLabel>
                  <FieldValue className="font-mono">{employee.employee_number}</FieldValue>
                </div>
              </SectionCard>

              {canDelete && (
              <SectionCard title="System Account" icon={Link2}>
                {employee.user_id ? (
                  <div className="flex items-center justify-between gap-3">
                    <div className="flex items-center gap-3 min-w-0">
                      <div className="size-9 rounded-full bg-primary/10 flex items-center justify-center shrink-0">
                        <UserCheck className="size-4 text-primary" />
                      </div>
                      <div className="min-w-0">
                        <p className="text-sm font-medium text-foreground">Linked to system account</p>
                        <p className="text-xs text-muted-foreground truncate">
                          {employee.linked_user?.full_name ?? employee.linked_user?.email ?? employee.user_id}
                        </p>
                      </div>
                    </div>
                    {confirmUnlinkUser ? (
                      <div className="flex items-center gap-1.5 shrink-0">
                        <span className="text-xs text-muted-foreground">Remove link?</span>
                        <Button
                          variant="outline" size="sm" className="h-7 text-xs"
                          onClick={() => setConfirmUnlinkUser(false)} disabled={unlinkingUser}
                        >Cancel</Button>
                        <Button
                          size="sm" className="h-7 text-xs bg-destructive hover:bg-destructive/90 text-destructive-foreground"
                          onClick={handleUnlinkUser} disabled={unlinkingUser}
                        >
                          {unlinkingUser && <Loader2 className="size-3 mr-1 animate-spin" />}
                          Unlink
                        </Button>
                      </div>
                    ) : (
                      <Button
                        variant="outline" size="sm" className="h-7 text-xs shrink-0 text-destructive border-destructive/30 hover:bg-destructive/5"
                        onClick={() => setConfirmUnlinkUser(true)}
                      >
                        Unlink
                      </Button>
                    )}
                  </div>
                ) : (
                  <div className="flex items-center justify-between gap-3">
                    <p className="text-sm text-muted-foreground">No system account linked to this employee.</p>
                    <Button
                      variant="outline" size="sm" className="h-7 text-xs shrink-0"
                      onClick={openLinkUser}
                      disabled={isArchived}
                      title={isArchived ? ARCHIVED_EMPLOYEE_REASON : undefined}
                    >
                      <Link2 className="size-3.5 mr-1.5" />
                      Link Account
                    </Button>
                  </div>
                )}

                {showLinkUser && (
                  <LinkPickerModal
                    title="Link System Account"
                    items={allUsers.map((u) => ({
                      id: u.id,
                      primary: u.full_name ?? u.email ?? u.id,
                      secondary: u.email,
                    }))}
                    loading={!usersLoaded && !linkUsersError}
                    saving={linkingUser}
                    error={linkUsersError}
                    onClose={() => setShowLinkUser(false)}
                    onSelect={handleLinkUser}
                  />
                )}
              </SectionCard>
              )}

              {canDelete && (
              <SectionCard title="Partner Record" icon={Link2}>
                {employee.partner_id ? (
                  <div className="flex items-center justify-between gap-3">
                    <div className="flex items-center gap-3 min-w-0">
                      <div className="size-9 rounded-full bg-primary/10 flex items-center justify-center shrink-0">
                        <UserCheck className="size-4 text-primary" />
                      </div>
                      <div className="min-w-0">
                        <p className="text-sm font-medium text-foreground">Linked to partner record</p>
                        <p className="text-xs text-muted-foreground font-mono truncate">{employee.partner_id}</p>
                      </div>
                    </div>
                    {confirmUnlinkPartner ? (
                      <div className="flex items-center gap-1.5 shrink-0">
                        <span className="text-xs text-muted-foreground">Remove link?</span>
                        <Button
                          variant="outline" size="sm" className="h-7 text-xs"
                          onClick={() => setConfirmUnlinkPartner(false)} disabled={unlinkingPartner}
                        >Cancel</Button>
                        <Button
                          size="sm" className="h-7 text-xs bg-destructive hover:bg-destructive/90 text-destructive-foreground"
                          onClick={handleUnlinkPartner} disabled={unlinkingPartner}
                        >
                          {unlinkingPartner && <Loader2 className="size-3 mr-1 animate-spin" />}
                          Unlink
                        </Button>
                      </div>
                    ) : (
                      <Button
                        variant="outline" size="sm" className="h-7 text-xs shrink-0 text-destructive border-destructive/30 hover:bg-destructive/5"
                        onClick={() => setConfirmUnlinkPartner(true)}
                      >
                        Unlink
                      </Button>
                    )}
                  </div>
                ) : (
                  <div className="flex items-center justify-between gap-3">
                    <p className="text-sm text-muted-foreground">No partner record linked to this employee.</p>
                    <Button
                      variant="outline" size="sm" className="h-7 text-xs shrink-0"
                      onClick={openLinkPartner}
                      disabled={isArchived}
                      title={isArchived ? ARCHIVED_EMPLOYEE_REASON : undefined}
                    >
                      <Link2 className="size-3.5 mr-1.5" />
                      Link Partner
                    </Button>
                  </div>
                )}

                {showLinkPartner && (
                  <LinkPickerModal
                    title="Link Partner Record"
                    items={allPartners.map((p) => ({
                      id: p.id,
                      primary: p.name,
                      secondary: p.ref ?? (p.partner_type === "company" ? "Company" : "Individual"),
                    }))}
                    loading={!partnersLoaded}
                    saving={linkingPartner}
                    onClose={() => setShowLinkPartner(false)}
                    onSelect={handleLinkPartner}
                  />
                )}
              </SectionCard>
              )}

              {canDelete && employee.status === "active" && (
                <div className="rounded-xl border border-destructive/30 bg-destructive/5 p-5">
                  <h3 className="text-sm font-semibold text-destructive mb-1">Danger Zone</h3>
                  <p className="text-xs text-muted-foreground mb-4">
                    These actions affect the employee&apos;s access and records.
                  </p>

                  {confirmDeactivate ? (
                    <div className="rounded-lg border border-destructive/20 bg-card p-4">
                      <p className="text-sm font-semibold text-foreground mb-1">
                        Deactivate {fullName}?
                      </p>
                      <p className="text-xs text-muted-foreground mb-4">
                        Their status will be set to inactive and they will be removed as a manager from all records.
                      </p>
                      <div className="flex gap-2">
                        <Button
                          variant="outline" size="sm" className="h-8 text-xs"
                          onClick={() => setConfirmDeactivate(false)} disabled={deactivating}
                        >
                          Cancel
                        </Button>
                        <Button
                          size="sm"
                          className="h-8 text-xs bg-destructive hover:bg-destructive/90 text-destructive-foreground"
                          onClick={handleDeactivate} disabled={deactivating}
                        >
                          {deactivating && <Loader2 className="size-3 mr-1.5 animate-spin" />}
                          Confirm Deactivation
                        </Button>
                      </div>
                    </div>
                  ) : (
                    <Button
                      variant="outline" size="sm"
                      className="h-8 text-xs text-destructive border-destructive/30 hover:bg-destructive/5"
                      onClick={() => setConfirmDeactivate(true)}
                    >
                      <UserMinus className="size-3.5 mr-1.5" />
                      Deactivate Employee
                    </Button>
                  )}
                </div>
              )}

              {canUpdate && employee.status === "inactive" && (
                <div className="rounded-xl border border-green-600/30 bg-green-50/50 dark:bg-green-950/20 p-5">
                  <h3 className="text-sm font-semibold text-green-700 dark:text-green-400 mb-1">Reactivate Employee</h3>
                  <p className="text-xs text-muted-foreground mb-4">
                    Restore this employee to active status.
                  </p>

                  {confirmActivate ? (
                    <div className="rounded-lg border border-green-600/20 bg-card p-4">
                      <p className="text-sm font-semibold text-foreground mb-1">
                        Activate {fullName}?
                      </p>
                      <p className="text-xs text-muted-foreground mb-4">
                        Their status will be set back to active.
                      </p>
                      <div className="flex gap-2">
                        <Button
                          variant="outline" size="sm" className="h-8 text-xs"
                          onClick={() => setConfirmActivate(false)} disabled={activating}
                        >
                          Cancel
                        </Button>
                        <Button
                          size="sm"
                          className="h-8 text-xs bg-green-600 hover:bg-green-700 text-white"
                          onClick={handleActivate} disabled={activating}
                        >
                          {activating && <Loader2 className="size-3 mr-1.5 animate-spin" />}
                          Confirm Activation
                        </Button>
                      </div>
                    </div>
                  ) : (
                    <Button
                      variant="outline" size="sm"
                      className="h-8 text-xs text-green-700 border-green-600/30 hover:bg-green-50 dark:text-green-400 dark:hover:bg-green-950/30"
                      onClick={() => setConfirmActivate(true)}
                    >
                      <UserCheck className="size-3.5 mr-1.5" />
                      Activate Employee
                    </Button>
                  )}
                </div>
              )}
            </div>
          )}

        </div>
      </div>
      {unsavedDialog}
    </div>
  );
}
