"use client";

import { useEffect, useMemo, useState } from "react";
import { useRouter } from "next/navigation";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertCircle, Loader2, Plus, Printer } from "lucide-react";

import {
  getAudit,
  getAuditSignatures,
  getFindingsForAudit,
  resumeAudit,
  transitionAudit,
  updateAudit,
  getQadmRoom,
  getAuditTypes,
  getInLifeAuditTypes,
  fetchAuditPdf,
  refreshHistory,
  QADM_LIMITS,
  AUDIT_STATE_LABELS,
  AUDIT_PRIORITY_LABELS,
  FINDING_STATE_LABELS,
  type AuditState,
  type AuditPriority,
  type AuditTypeResponse,
  type FindingResponse,
  type InLifeAuditTypeResponse,
  AUDIT_PAGER_SCOPE,
  fetchAuditPagerPage,
  FINDING_PAGER_SCOPE,
} from "@/lib/qadm";
import { fetchStudy } from "@/lib/study-radar";
import { getPartner } from "@/lib/partners";
import {
  clearField,
  fieldErrorsFrom,
  formErrorFrom,
  isNotFound,
  type FieldErrors,
} from "@/lib/api-errors";
import { todayIsoInZone } from "@/lib/format";
import { ariaSort, nextSort, sortRows, type SortState } from "@/lib/list-sort";
import { rememberRecordIds } from "@/lib/record-pager";
import { queryKeys } from "@/lib/query-keys";
import { toast } from "@/lib/toast";
import { useAppPermissions } from "@/lib/use-app-permissions";
import { useUnsavedChanges } from "@/lib/use-unsaved-changes";
import { useSettings } from "@/context/settings-context";

import { PermissionGate } from "@/components/shared/PermissionGate";
import { Chatter } from "@/components/shared/Chatter/Chatter";
import { LinkedDocuments } from "@/components/shared/LinkedDocuments";
import { OverdueBadge } from "@/components/shared/OverdueBadge";
import { RecordNotFound } from "@/components/shared/RecordNotFound";
import { RecordPager } from "@/components/shared/RecordPager";
import { SearchableSelect, type SearchableSelectOption } from "@/components/shared/SearchableSelect";
import { SignatureConfirmDialog } from "@/components/shared/SignatureConfirmDialog";
import { SortHeader } from "@/components/shared/SortHeader";
import { QadmDetailHeader } from "./QadmDetailHeader";
import { useQadmUsers, useTransitionGuards } from "./qadm-hooks";
import { ReasonDialog } from "./ReasonDialog";
import { StatusBadge } from "./StatusBadge";
import { SeverityBadge } from "./SeverityBadge";
import { QadmStudyCombobox, type StudyRef } from "./QadmStudyCombobox";
import { QadmRoomCombobox } from "./QadmRoomCombobox";
import { FileLocationField } from "./FileLocationField";

function SectionCard({
  title,
  children,
  action,
}: {
  title: string;
  children: React.ReactNode;
  action?: React.ReactNode;
}) {
  return (
    <div className="rounded-xl border border-border bg-card">
      <div className="flex items-center justify-between px-4 py-3 border-b border-border bg-muted/20 rounded-t-xl">
        <h2 className="text-xs font-semibold text-muted-foreground uppercase tracking-wide">
          {title}
        </h2>
        {action}
      </div>
      <div className="px-4">{children}</div>
    </div>
  );
}

function FieldError({ message }: { message?: string }) {
  if (!message) return null;
  return <p className="text-xs text-destructive">{message}</p>;
}

const primary =
  "rounded-lg bg-primary px-3 py-1.5 text-xs font-medium text-primary-foreground hover:bg-primary/90 disabled:opacity-40 disabled:cursor-not-allowed transition-colors";
const outline =
  "rounded-lg border border-border px-3 py-1.5 text-xs font-medium text-foreground hover:bg-muted/50 disabled:opacity-40 disabled:cursor-not-allowed transition-colors";

interface ScopePayload {
  audit_type: string;
  in_life_audit_type: string | null;
  study_id: string | null;
  room_id: string | null;
  scope_description: string | null;
  lead_auditor_id: string | null;
  scheduled_date: string | null;
  priority: AuditPriority;
}

const AUDIT_PRIORITIES = Object.entries(AUDIT_PRIORITY_LABELS) as [AuditPriority, string][];

interface AuditScopeEditorProps {
  initialAuditType: string;
  initialInLifeAuditType: string | null;
  initialStudy: StudyRef | null;
  initialRoom: { id: string; name: string } | null;
  initialScope: string;
  initialLeadAuditorId: string;
  initialScheduledDate: string;
  initialPriority: AuditPriority;
  auditTypes: AuditTypeResponse[];
  inLifeAuditTypes: InLifeAuditTypeResponse[];
  userOptions: (currentId?: string | null) => SearchableSelectOption[];
  today: string;
  saving: boolean;
  error: string | null;
  fieldErrors: FieldErrors;
  onClearField: (field: string) => void;
  onDirtyChange: (dirty: boolean) => void;
  onSave: (payload: ScopePayload) => void;
}

// Mounted only while an audit is still in Draft (see the render-time guard
// at the call site), so these `useState` initial values are always current.
function AuditScopeEditor({
  initialAuditType,
  initialInLifeAuditType,
  initialStudy,
  initialRoom,
  initialScope,
  initialLeadAuditorId,
  initialScheduledDate,
  initialPriority,
  auditTypes,
  inLifeAuditTypes,
  userOptions,
  today,
  saving,
  error,
  fieldErrors,
  onClearField,
  onDirtyChange,
  onSave,
}: AuditScopeEditorProps) {
  const [auditType, setAuditType] = useState(initialAuditType);
  const [inLifeAuditType, setInLifeAuditType] = useState(initialInLifeAuditType ?? "");
  const [study, setStudy] = useState<StudyRef | null>(initialStudy);
  const [room, setRoom] = useState(initialRoom);
  const [leadAuditorId, setLeadAuditorId] = useState(initialLeadAuditorId);
  const [scheduledDate, setScheduledDate] = useState(initialScheduledDate);
  const [priority, setPriority] = useState(initialPriority);
  // Scope is required to leave Draft, so it must be editable here
  // (QADM-BUG-03, CB-27).
  const [scope, setScope] = useState(initialScope);

  const selectedType = auditTypes.find((t) => t.code === auditType);
  const isInLife = selectedType?.is_in_life ?? false;

  const dirty =
    auditType !== initialAuditType ||
    inLifeAuditType !== (initialInLifeAuditType ?? "") ||
    (study?.id ?? null) !== (initialStudy?.id ?? null) ||
    (room?.id ?? null) !== (initialRoom?.id ?? null) ||
    leadAuditorId !== initialLeadAuditorId ||
    scheduledDate !== initialScheduledDate ||
    priority !== initialPriority ||
    scope !== initialScope;
  useEffect(() => {
    onDirtyChange(dirty);
  }, [dirty, onDirtyChange]);

  return (
    <SectionCard
      title="Edit Audit Scope"
      action={
        <button
          disabled={saving || !dirty}
          title={!dirty ? "Nothing to save — no changes yet." : undefined}
          onClick={() =>
            onSave({
              audit_type: auditType,
              in_life_audit_type: isInLife ? inLifeAuditType || null : null,
              study_id: isInLife ? null : (study?.id ?? null),
              room_id: isInLife ? (room?.id ?? null) : null,
              scope_description: scope.trim() || null,
              lead_auditor_id: leadAuditorId || null,
              scheduled_date: scheduledDate || null,
              priority,
            })
          }
          className="flex items-center gap-1.5 rounded-md bg-primary px-2.5 py-1 text-xs font-medium text-primary-foreground hover:bg-primary/90 disabled:opacity-60 transition-colors"
        >
          {saving && <Loader2 className="size-3.5 animate-spin" />}
          Save Changes
        </button>
      }
    >
      <div className="py-4 flex flex-col gap-3">
        {error && (
          <div className="flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-3 py-2 text-xs text-destructive">
            <AlertCircle className="size-3.5 shrink-0" />
            {error}
          </div>
        )}
        <div className="grid grid-cols-1 sm:grid-cols-2 gap-4 text-sm">
          <div className="sm:col-span-2 flex flex-col gap-1">
            <label htmlFor="audit-scope" className="text-xs font-medium text-muted-foreground">
              Scope <span className="text-muted-foreground">(required to send to QA)</span>
            </label>
            <textarea
              id="audit-scope"
              value={scope}
              maxLength={QADM_LIMITS.longText}
              rows={3}
              onChange={(e) => {
                setScope(e.target.value);
                onClearField("scope_description");
              }}
              className="w-full rounded-lg border border-border bg-background px-3 py-2 text-sm text-foreground focus:outline-none focus:ring-1 focus:ring-primary"
            />
            <FieldError message={fieldErrors.scope_description} />
          </div>
          <div className="flex flex-col gap-1">
            <label htmlFor="audit-type" className="text-xs font-medium text-muted-foreground">
              Audit Type
            </label>
            <SearchableSelect
              id="audit-type"
              value={auditType}
              onChange={(v) => {
                setAuditType(v);
                setInLifeAuditType("");
                onClearField("audit_type");
              }}
              options={auditTypes.map((t) => ({ value: t.code, label: t.name }))}
            />
            <FieldError message={fieldErrors.audit_type} />
          </div>
          <div className="flex flex-col gap-1">
            <label className="text-xs font-medium text-muted-foreground">
              {isInLife ? "Room" : "Study"}
            </label>
            {isInLife ? (
              <QadmRoomCombobox value={room} onChange={setRoom} />
            ) : (
              <QadmStudyCombobox value={study} onChange={setStudy} />
            )}
          </div>
          {isInLife && (
            <div className="flex flex-col gap-1">
              <label className="text-xs font-medium text-muted-foreground">
                In-Life Audit Type
              </label>
              <SearchableSelect
                value={inLifeAuditType}
                onChange={setInLifeAuditType}
                options={[
                  { value: "", label: "Unspecified" },
                  ...inLifeAuditTypes.map((t) => ({ value: t.code, label: t.name })),
                ]}
                placeholder="Unspecified"
              />
            </div>
          )}
          <div className="flex flex-col gap-1">
            <label htmlFor="audit-lead" className="text-xs font-medium text-muted-foreground">
              Lead Auditor <span className="text-muted-foreground">(required to send to QA)</span>
            </label>
            <SearchableSelect
              id="audit-lead"
              value={leadAuditorId}
              onChange={(v) => {
                setLeadAuditorId(v);
                onClearField("lead_auditor_id");
              }}
              options={userOptions(leadAuditorId)}
              placeholder="Unassigned"
            />
            <FieldError message={fieldErrors.lead_auditor_id} />
          </div>
          <div className="flex flex-col gap-1">
            <label className="text-xs font-medium text-muted-foreground">Scheduled Date</label>
            <input
              type="date"
              aria-label="Scheduled date"
              value={scheduledDate}
              onChange={(e) => {
                setScheduledDate(e.target.value);
                onClearField("scheduled_date");
              }}
              className="rounded-lg border border-border bg-background px-3 py-2 text-sm text-foreground h-9"
            />
            <FieldError message={fieldErrors.scheduled_date} />
            {scheduledDate && scheduledDate !== initialScheduledDate && scheduledDate < today && (
              <p className="text-xs text-amber-600 dark:text-amber-400">
                This date is in the past — the audit will show as overdue.
              </p>
            )}
          </div>
          <div className="flex flex-col gap-1">
            <label className="text-xs font-medium text-muted-foreground">Priority</label>
            <select
              aria-label="Priority"
              value={priority}
              onChange={(e) => setPriority(e.target.value as AuditPriority)}
              className="rounded-lg border border-border bg-background px-3 py-2 text-sm text-foreground h-9"
            >
              {AUDIT_PRIORITIES.map(([value, label]) => (
                <option key={value} value={value}>
                  {label}
                </option>
              ))}
            </select>
          </div>
        </div>
      </div>
    </SectionCard>
  );
}

export function AuditDetailContent({ auditId }: { auditId: string }) {
  const router = useRouter();
  const qc = useQueryClient();
  const perms = useAppPermissions("qadm");
  const { settings, formatDate, formatDateTime } = useSettings();
  const today = todayIsoInZone(settings.timezone);

  const [signingTarget, setSigningTarget] = useState<AuditState | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [pdfLoading, setPdfLoading] = useState(false);
  const [scopeError, setScopeError] = useState<string | null>(null);
  const [scopeFieldErrors, setScopeFieldErrors] = useState<FieldErrors>({});
  const [scopeDirty, setScopeDirty] = useState(false);
  const [findingSort, setFindingSort] = useState<SortState>({ sort: "", dir: "asc" });
  const { guard, dialog: unsavedDialog } = useUnsavedChanges(scopeDirty);

  const { data: audit, isLoading, error } = useQuery({
    queryKey: queryKeys.qadm.audits.detail(auditId),
    queryFn: () => getAudit(auditId),
    staleTime: 0,
    retry: (count, err) => !isNotFound(err) && count < 2,
  });

  const { blocked } = useTransitionGuards(
    "audits",
    auditId,
    queryKeys.qadm.audits.transitions(auditId),
    { enabled: !!audit },
  );

  const { data: findings = [] } = useQuery({
    queryKey: queryKeys.qadm.audits.findings(auditId),
    queryFn: () => getFindingsForAudit(auditId),
    enabled: !!audit,
  });

  const { data: signatures = [] } = useQuery({
    queryKey: queryKeys.qadm.audits.signatures(auditId),
    queryFn: () => getAuditSignatures(auditId),
    enabled: !!audit,
  });

  // Client/Study Director/Study Coordinator/GLP are derived live from the
  // linked Study, not duplicated onto Audit — same reasoning as Report
  // Production. A caller without study_radar read access just won't see
  // this fill in.
  const { data: study } = useQuery({
    queryKey: queryKeys.studyRadar.studies.detail(audit?.study_id ?? ""),
    queryFn: () => fetchStudy(audit!.study_id as string),
    enabled: !!audit?.study_id,
    retry: false,
  });

  const { data: client } = useQuery({
    queryKey: queryKeys.partners.detail(study?.client_id ?? ""),
    queryFn: () => getPartner(study!.client_id as string),
    enabled: !!study?.client_id,
    retry: false,
  });

  const { data: room } = useQuery({
    queryKey: queryKeys.qadm.roomDetail(audit?.room_id ?? ""),
    queryFn: () => getQadmRoom(audit!.room_id as string),
    enabled: !!audit?.room_id,
    retry: false,
  });

  const { data: auditTypes = [] } = useQuery({
    queryKey: queryKeys.qadm.auditTypes.list(false),
    queryFn: () => getAuditTypes(false),
    staleTime: 5 * 60 * 1000,
  });
  const { data: inLifeAuditTypes = [] } = useQuery({
    queryKey: queryKeys.qadm.inLifeAuditTypes.list(false),
    queryFn: () => getInLifeAuditTypes(false),
    staleTime: 5 * 60 * 1000,
  });
  const auditTypeName = useMemo(() => {
    const map = new Map(auditTypes.map((t) => [t.code, t.name]));
    return (code: string) => map.get(code) ?? code;
  }, [auditTypes]);

  const canUpdateAudit = perms.has("update_audit");

  const { userName, options: userOptions } = useQadmUsers();

  function invalidate() {
    qc.invalidateQueries({ queryKey: queryKeys.qadm.audits.detail(auditId) });
    qc.invalidateQueries({ queryKey: queryKeys.qadm.audits.signatures(auditId) });
    qc.invalidateQueries({ queryKey: queryKeys.qadm.audits.transitions(auditId) });
    qc.invalidateQueries({ queryKey: queryKeys.qadm.audits.all() });
    refreshHistory("qadm_audit", auditId);
  }

  const [reasonTarget, setReasonTarget] = useState<AuditState | null>(null);

  const transition = useMutation({
    mutationFn: (vars: {
      target: AuditState;
      reason?: string;
      pin?: string;
      signature_image?: string;
    }) =>
      transitionAudit(auditId, vars),
    onSuccess: (_data, vars) => {
      setSigningTarget(null);
      setReasonTarget(null);
      setActionError(null);
      invalidate();
      toast(`Moved to ${AUDIT_STATE_LABELS[vars.target]}`);
    },
    onError: (err) => {
      if (!signingTarget && !reasonTarget) setActionError(formErrorFrom(err));
    },
  });

  const resume = useMutation({
    mutationFn: () => resumeAudit(auditId),
    onSuccess: () => {
      invalidate();
      toast("Resumed");
    },
    onError: (err) => setActionError(formErrorFrom(err)),
  });

  const saveFileLocation = useMutation({
    mutationFn: (value: string) => updateAudit(auditId, { file_location: value || null }),
    onSuccess: () => {
      invalidate();
      toast("Saved");
    },
  });

  const updateScope = useMutation({
    mutationFn: (payload: ScopePayload) => updateAudit(auditId, payload),
    onSuccess: () => {
      setScopeError(null);
      setScopeFieldErrors({});
      setScopeDirty(false);
      invalidate();
      toast("Saved");
    },
    onError: (err) => {
      setScopeFieldErrors(fieldErrorsFrom(err));
      setScopeError(formErrorFrom(err));
    },
  });

  function moveUnsigned(target: AuditState, requiresReason: boolean) {
    setActionError(null);
    transition.reset();
    if (requiresReason) setReasonTarget(target);
    else transition.mutate({ target });
  }

  async function handleViewPdf() {
    if (pdfLoading) return;
    setPdfLoading(true);
    try {
      const blob = await fetchAuditPdf(auditId);
      window.open(URL.createObjectURL(blob), "_blank", "noopener");
    } catch (err) {
      setActionError(formErrorFrom(err, "Couldn't open the PDF."));
    } finally {
      setPdfLoading(false);
    }
  }

  const sortedFindings = useMemo(
    () =>
      sortRows<FindingResponse>(findings, findingSort, {
        sequence: (f) => f.sequence_in_audit,
        title: (f) => f.title,
        severity: (f) => ["critical", "major", "minor", "observation"].indexOf(f.severity),
        state: (f) => FINDING_STATE_LABELS[f.state],
        due_date: (f) => f.due_date,
      }),
    [findings, findingSort],
  );

  if (isNotFound(error)) {
    return <RecordNotFound listHref="/qadm/audits" listLabel="Audits" what="audit" />;
  }
  if (isLoading || !audit) {
    return <p className="p-6 text-sm text-muted-foreground">Loading audit…</p>;
  }

  const canQaReview = perms.has("qa_review");
  const canSdReview = perms.has("sd_review");
  const canManageFindings = perms.has("manage_findings");
  const isTerminal = audit.state === "completed" || audit.state === "cancelled";
  const unsaved = scopeDirty ? "Save your scope changes first." : null;
  const guardTitle = (target: AuditState) => unsaved ?? blocked(target) ?? undefined;
  const guardDisabled = (target: AuditState) =>
    !!unsaved || !!blocked(target) || transition.isPending;
  const findingTh = (field: string, label: string) => (
    <th
      aria-sort={ariaSort(field, findingSort)}
      className="px-4 py-2 text-left text-xs font-medium text-muted-foreground uppercase tracking-wide"
    >
      <SortHeader
        field={field}
        state={findingSort}
        onSort={(f) => setFindingSort(nextSort(findingSort, f))}
      >
        {label}
      </SortHeader>
    </th>
  );

  return (
    <div className="flex flex-col h-full">
      <QadmDetailHeader
        pager={
          <RecordPager
            scope={AUDIT_PAGER_SCOPE}
            id={auditId}
            fetchPage={fetchAuditPagerPage}
            hrefFor={(aid) => `/qadm/audits/${aid}`}
          />
        }
        crumbs={[
          { label: "QADM", href: "/qadm" },
          { label: "Audits", href: "/qadm/audits" },
          { label: audit.audit_number },
        ]}
        title={`${audit.audit_number} · ${auditTypeName(audit.audit_type)}`}
        badges={
          <>
            <StatusBadge status={audit.state} label={AUDIT_STATE_LABELS[audit.state]} />
            <OverdueBadge due={audit.scheduled_date} open={!isTerminal} />
          </>
        }
        actions={
          <>
            {audit.state === "draft" && canQaReview && (
              <button
                onClick={() => moveUnsigned("qa_action", false)}
                disabled={guardDisabled("qa_action")}
                title={guardTitle("qa_action")}
                className={primary}
              >
                Send to QA
              </button>
            )}
            {audit.state === "qa_action" && canQaReview && (
              <button
                onClick={() => moveUnsigned("sd_action", false)}
                disabled={guardDisabled("sd_action")}
                title={guardTitle("sd_action")}
                className={primary}
              >
                Send to SD
              </button>
            )}
            {audit.state === "sd_action" && canSdReview && (
              <button
                onClick={() => {
                  transition.reset();
                  setSigningTarget("completed");
                }}
                disabled={guardDisabled("completed")}
                title={guardTitle("completed")}
                className={primary}
              >
                Complete Audit
              </button>
            )}
            {audit.state === "on_hold" && canQaReview && (
              <button
                onClick={() => resume.mutate()}
                disabled={resume.isPending}
                className={outline}
              >
                Resume
              </button>
            )}
            {!["completed", "cancelled", "on_hold"].includes(audit.state) && canQaReview && (
              <button
                onClick={() => moveUnsigned("on_hold", true)}
                disabled={!!blocked("on_hold") || transition.isPending}
                title={blocked("on_hold") ?? undefined}
                className={outline}
              >
                Hold
              </button>
            )}
            {!isTerminal && canQaReview && (
              <button
                onClick={() => moveUnsigned("cancelled", true)}
                disabled={!!blocked("cancelled") || transition.isPending}
                title={blocked("cancelled") ?? undefined}
                className="rounded-lg border border-destructive/40 px-3 py-1.5 text-xs font-medium text-destructive hover:bg-destructive/5 disabled:opacity-40 transition-colors"
              >
                Cancel Audit
              </button>
            )}
            <button
              onClick={handleViewPdf}
              disabled={pdfLoading}
              className="inline-flex items-center gap-1.5 rounded-lg border border-border px-3 py-1.5 text-xs font-medium text-foreground hover:bg-muted/50 disabled:opacity-60 transition-colors"
            >
              {pdfLoading ? (
                <Loader2 className="size-3.5 animate-spin" />
              ) : (
                <Printer className="size-3.5" />
              )}
              Print
            </button>
          </>
        }
      />

      <div className="flex-1 overflow-auto px-4 py-5 flex flex-col gap-5 max-w-5xl mx-auto w-full">
        {actionError && (
          <div className="flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
            <AlertCircle className="size-4 shrink-0" />
            {actionError}
          </div>
        )}

        <SectionCard title="Audit Details">
          <div className="py-4 grid grid-cols-1 sm:grid-cols-2 gap-4 text-sm">
            <div>
              <p className="text-xs text-muted-foreground">Scope</p>
              <p className="text-foreground whitespace-pre-wrap break-words">
                {audit.scope_description || "—"}
              </p>
            </div>
            <div>
              <p className="text-xs text-muted-foreground">
                {audit.room_id ? "Room" : "Study"}
              </p>
              <p className="text-foreground">
                {audit.room_id
                  ? (room?.name ?? "—")
                  : (study ? `${study.study_number ?? study.title}` : "—")}
              </p>
            </div>
            <div>
              <p className="text-xs text-muted-foreground">Lead Auditor</p>
              <p className="text-foreground">{userName(audit.lead_auditor_id)}</p>
            </div>
            <div>
              <p className="text-xs text-muted-foreground">Priority</p>
              <p className="text-foreground">{AUDIT_PRIORITY_LABELS[audit.priority]}</p>
            </div>
            <div>
              <p className="text-xs text-muted-foreground">Date Created</p>
              <p className="text-foreground">{formatDate(audit.created_at)}</p>
            </div>
            <div>
              <p className="text-xs text-muted-foreground">Scheduled Date</p>
              <p className="flex items-center gap-2 text-foreground">
                {audit.scheduled_date ? formatDate(audit.scheduled_date) : "—"}
                <OverdueBadge due={audit.scheduled_date} open={!isTerminal} />
              </p>
            </div>
            <div>
              <p className="text-xs text-muted-foreground">Completion Date</p>
              <p className="text-foreground">
                {audit.completed_at ? formatDate(audit.completed_at) : "—"}
              </p>
            </div>
            {study && (
              <>
                <div>
                  <p className="text-xs text-muted-foreground">Client</p>
                  <p className="text-foreground">{client?.name ?? "—"}</p>
                </div>
                <div>
                  <p className="text-xs text-muted-foreground">Study Director</p>
                  <p className="text-foreground">{userName(study.study_director_id)}</p>
                </div>
                <div>
                  <p className="text-xs text-muted-foreground">Study Coordinator</p>
                  <p className="text-foreground">{userName(study.study_coordinator_id)}</p>
                </div>
                <div>
                  <p className="text-xs text-muted-foreground">GLP</p>
                  <p className="text-foreground">{study.is_glp ? "Yes" : "No"}</p>
                </div>
              </>
            )}
            {audit.state === "on_hold" && (
              <div className="sm:col-span-2">
                <p className="text-xs text-muted-foreground">On-hold reason</p>
                <p className="text-foreground">{audit.on_hold_reason || "—"}</p>
              </div>
            )}
            {audit.state === "cancelled" && (
              <div className="sm:col-span-2">
                <p className="text-xs text-muted-foreground">Cancellation reason</p>
                <p className="text-foreground">{audit.cancelled_reason || "—"}</p>
              </div>
            )}
          </div>
        </SectionCard>

        {audit.state === "draft" && canUpdateAudit && (
          <AuditScopeEditor
            key={`${audit.id}-${audit.updated_at}-${study?.id ?? room?.id ?? "none"}`}
            initialAuditType={audit.audit_type}
            initialInLifeAuditType={audit.in_life_audit_type}
            initialStudy={
              study ? { id: study.id, study_number: study.study_number, title: study.title } : null
            }
            initialRoom={room ? { id: room.id, name: room.name } : null}
            initialScope={audit.scope_description ?? ""}
            initialLeadAuditorId={audit.lead_auditor_id ?? ""}
            initialScheduledDate={audit.scheduled_date ?? ""}
            initialPriority={audit.priority}
            auditTypes={auditTypes}
            inLifeAuditTypes={inLifeAuditTypes}
            userOptions={userOptions}
            today={today}
            saving={updateScope.isPending}
            error={scopeError}
            fieldErrors={scopeFieldErrors}
            onClearField={(field) => setScopeFieldErrors((e) => clearField(e, field))}
            onDirtyChange={setScopeDirty}
            onSave={(payload) => updateScope.mutate(payload)}
          />
        )}

        <SectionCard title="Documents">
          <div className="flex flex-col gap-3 py-4">
            <LinkedDocuments resModel="qadm_audit" resId={audit.id} />
            <FileLocationField
              value={audit.file_location}
              editable={canUpdateAudit && !isTerminal}
              onSave={(value) => saveFileLocation.mutateAsync(value)}
            />
          </div>
        </SectionCard>

        <SectionCard
          title="Findings"
          action={
            <PermissionGate appId="qadm" action="manage_findings">
              {canManageFindings && !isTerminal && (
                <button
                  onClick={() => guard(() => router.push(`/qadm/audits/${auditId}/findings/new`))}
                  className="flex items-center gap-1.5 rounded-lg bg-primary px-2.5 py-1 text-xs font-medium text-primary-foreground hover:bg-primary/90 transition-colors"
                >
                  <Plus className="size-3.5" />
                  Raise Finding
                </button>
              )}
            </PermissionGate>
          }
        >
          {findings.length === 0 ? (
            <p className="py-4 text-sm text-muted-foreground">No findings raised yet.</p>
          ) : (
            <div className="overflow-x-auto -mx-4">
              <table className="w-full text-sm">
                <thead>
                  <tr className="border-b border-border bg-muted/30">
                    {findingTh("sequence", "#")}
                    {findingTh("title", "Title")}
                    {findingTh("severity", "Severity")}
                    {findingTh("state", "State")}
                    {findingTh("due_date", "Due")}
                  </tr>
                </thead>
                <tbody>
                  {sortedFindings.map((f) => (
                    <tr
                      key={f.id}
                      onClick={() =>
                        guard(() => {
                          // This audit's findings in the order the table shows them.
                          rememberRecordIds(
                            FINDING_PAGER_SCOPE,
                            sortedFindings.map((x) => x.id),
                            f.id,
                          );
                          router.push(`/qadm/audits/${f.audit_id}/findings/${f.id}`);
                        })
                      }
                      className="border-b border-border last:border-0 hover:bg-muted/20 transition-colors cursor-pointer"
                    >
                      <td className="px-4 py-2.5 text-xs text-muted-foreground">
                        F{f.sequence_in_audit}
                      </td>
                      <td className="px-4 py-2.5 text-foreground">
                        <span className="block max-w-[24rem] truncate" title={f.title}>
                          {f.title}
                        </span>
                      </td>
                      <td className="px-4 py-2.5">
                        <SeverityBadge severity={f.severity} />
                      </td>
                      <td className="px-4 py-2.5">
                        <StatusBadge status={f.state} label={FINDING_STATE_LABELS[f.state]} />
                      </td>
                      <td className="px-4 py-2.5 text-xs text-muted-foreground">
                        <span className="inline-flex items-center gap-2">
                          {f.due_date ? formatDate(f.due_date) : "—"}
                          <OverdueBadge due={f.due_date} open={f.state !== "closed"} />
                        </span>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </SectionCard>

        {signatures.length > 0 && (
          <SectionCard title="Electronic Signatures">
            <div className="py-4 flex flex-col gap-3">
              {signatures.map((s) => (
                <div
                  key={s.id}
                  className="flex items-start gap-2 rounded-md border border-emerald-500/30 bg-emerald-500/5 px-3 py-2 text-sm"
                >
                  <div className="flex-1">
                    <p className="text-foreground">{s.signed_meaning}</p>
                    <p className="text-xs text-muted-foreground">
                      {userName(s.signer_id, "—")} · {formatDateTime(s.signed_at)}
                      {s.reason ? ` — ${s.reason}` : ""}
                    </p>
                  </div>
                  {s.signature_image_base64 && (
                    // eslint-disable-next-line @next/next/no-img-element -- base64 data URI, next/image doesn't apply
                    <img
                      src={s.signature_image_base64}
                      alt={`Signature of ${userName(s.signer_id, "the signer")}`}
                      className="h-10 rounded border border-border bg-background"
                    />
                  )}
                </div>
              ))}
            </div>
          </SectionCard>
        )}

        <SectionCard title="History">
          <div className="py-4">
            <Chatter resModel="qadm_audit" resId={audit.id} />
          </div>
        </SectionCard>
      </div>

      <ReasonDialog
        open={reasonTarget !== null}
        title={
          reasonTarget === "cancelled"
            ? "Cancel this audit?"
            : reasonTarget === "on_hold"
              ? "Put this audit on hold?"
              : "Reason for this change"
        }
        confirmLabel={
          reasonTarget === "cancelled"
            ? "Cancel Audit"
            : reasonTarget === "on_hold"
              ? "Put on Hold"
              : "Confirm change"
        }
        pending={transition.isPending}
        error={transition.error ? formErrorFrom(transition.error) : null}
        onCancel={() => {
          transition.reset();
          setReasonTarget(null);
        }}
        onSubmit={(reason) => {
          if (reasonTarget) transition.mutate({ target: reasonTarget, reason });
        }}
      />

      {signingTarget && (
        <SignatureConfirmDialog
          credential="pin"
          checkRecord={{ module: "qadm", entity: "audits", recordId: audit.id }}
          title="Complete Audit"
          attestationText="I approve this audit as complete and its findings as accurately recorded and dispositioned."
          reasonLabel="Reason"
          reasonRequired
          requireSignatureImage
          pending={transition.isPending}
          error={transition.error}
          onCancel={() => {
            transition.reset();
            setSigningTarget(null);
          }}
          onSubmit={({ pin, reason, signatureImage }) =>
            transition.mutate({
              target: signingTarget,
              pin,
              reason,
              signature_image: signatureImage,
            })
          }
        />
      )}

      {unsavedDialog}
    </div>
  );
}
