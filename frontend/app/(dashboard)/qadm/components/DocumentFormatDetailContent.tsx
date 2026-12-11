"use client";

import { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertCircle, CheckCircle2, CircleDashed, Loader2, Plus, Printer } from "lucide-react";

import {
  getDocumentFormat,
  getDocumentFormatSignatures,
  getDocumentFormatTasks,
  getDocumentFormatType,
  getDocumentFormatTypes,
  resumeDocumentFormat,
  transitionDocumentFormat,
  transitionDocumentFormatTask,
  updateDocumentFormat,
  updateDocumentFormatTask,
  searchDocumentOwners,
  listDocumentFormatActions,
  createDocumentFormatAction,
  updateDocumentFormatAction,
  fetchDocumentFormatPdf,
  refreshHistory,
  QADM_LIMITS,
  FORMAT_TASK_STATE_LABELS,
  DOCUMENT_FORMAT_STATE_LABELS,
  DOCUMENT_FORMAT_ACTION_STATE_LABELS,
  type FormatTaskState,
  type DocumentFormatState,
  type DocumentFormatActionState,
  DOCUMENT_FORMAT_PAGER_SCOPE,
  fetchDocumentFormatPagerPage,
} from "@/lib/qadm";
import { fetchStudy } from "@/lib/study-radar";
import { getPartner } from "@/lib/partners";
import { useAuth } from "@/context/auth-context";
import { useSettings } from "@/context/settings-context";
import { clearField, fieldErrorsFrom, formErrorFrom, isNotFound } from "@/lib/api-errors";
import { todayIsoInZone } from "@/lib/format";
import { queryKeys } from "@/lib/query-keys";
import { toast } from "@/lib/toast";
import { useAppPermissions } from "@/lib/use-app-permissions";
import { useUnsavedChanges } from "@/lib/use-unsaved-changes";

import { Chatter } from "@/components/shared/Chatter/Chatter";
import { LinkedDocuments } from "@/components/shared/LinkedDocuments";
import { OverdueBadge } from "@/components/shared/OverdueBadge";
import { RecordNotFound } from "@/components/shared/RecordNotFound";
import { RecordPager } from "@/components/shared/RecordPager";
import { SearchableSelect, type SearchableSelectOption } from "@/components/shared/SearchableSelect";
import { SignatureConfirmDialog } from "@/components/shared/SignatureConfirmDialog";
import { QadmDetailHeader } from "./QadmDetailHeader";
import { useQadmUsers, useTransitionGuards } from "./qadm-hooks";
import { ReasonDialog } from "./ReasonDialog";
import { StatusBadge } from "./StatusBadge";
import { QadmStudyCombobox, type StudyRef } from "./QadmStudyCombobox";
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

const primary =
  "rounded-lg bg-primary px-3 py-1.5 text-xs font-medium text-primary-foreground hover:bg-primary/90 disabled:opacity-40 disabled:cursor-not-allowed transition-colors";
const outline =
  "rounded-lg border border-border px-3 py-1.5 text-xs font-medium text-foreground hover:bg-muted/50 disabled:opacity-40 disabled:cursor-not-allowed transition-colors";

type OwnerOption = { id: string; full_name: string | null; email: string };

function ownerOptions(list: OwnerOption[], current: string): SearchableSelectOption[] {
  const opts = list.map((u) => ({ value: u.id, label: u.full_name || u.email }));
  if (current && !opts.some((o) => o.value === current)) {
    opts.push({ value: current, label: "Current owner (no longer holds this role)" });
  }
  return [{ value: "", label: "Unassigned" }, ...opts];
}

interface DocumentScopeEditorProps {
  initialStudy: StudyRef | null;
  initialFormatTypeId: string;
  initialDmOwnerId: string;
  initialQaOwnerId: string;
  initialSdOwnerId: string;
  formatTypes: { id: string; name: string }[];
  dmOwnerOptions: OwnerOption[];
  qaOwnerOptions: OwnerOption[];
  sdOwnerOptions: OwnerOption[];
  saving: boolean;
  error: string | null;
  fieldErrors: Record<string, string>;
  onDirtyChange: (dirty: boolean) => void;
  onSave: (payload: {
    study_id: string | null;
    format_type_id: string;
    dm_owner_id: string | null;
    qa_owner_id: string | null;
    sd_owner_id: string | null;
  }) => void;
}

// Mounted only while a production is still in Draft (see the render-time
// guard at the call site), so these `useState` initial values — read once
// from props at mount — are always the record's real current values.
function DocumentScopeEditor({
  initialStudy,
  initialFormatTypeId,
  initialDmOwnerId,
  initialQaOwnerId,
  initialSdOwnerId,
  formatTypes,
  dmOwnerOptions,
  qaOwnerOptions,
  sdOwnerOptions,
  saving,
  error,
  fieldErrors,
  onDirtyChange,
  onSave,
}: DocumentScopeEditorProps) {
  const [study, setStudy] = useState<StudyRef | null>(initialStudy);
  const [formatTypeId, setFormatTypeId] = useState(initialFormatTypeId);
  const [dmOwnerId, setDmOwnerId] = useState(initialDmOwnerId);
  const [qaOwnerId, setQaOwnerId] = useState(initialQaOwnerId);
  const [sdOwnerId, setSdOwnerId] = useState(initialSdOwnerId);

  const formatTypeChanged = formatTypeId !== initialFormatTypeId;
  const dirty =
    formatTypeChanged ||
    (study?.id ?? null) !== (initialStudy?.id ?? null) ||
    dmOwnerId !== initialDmOwnerId ||
    qaOwnerId !== initialQaOwnerId ||
    sdOwnerId !== initialSdOwnerId;
  useEffect(() => {
    onDirtyChange(dirty);
  }, [dirty, onDirtyChange]);
  const roleHint = (role: string) => (
    <p className="text-[11px] text-muted-foreground">
      Only people who hold the {role} review permission are listed.
    </p>
  );

  return (
    <SectionCard
      title="Edit Document Scope"
      action={
        <button
          disabled={saving || !dirty}
          title={!dirty ? "Nothing to save — no changes yet." : undefined}
          onClick={() =>
            onSave({
              study_id: study?.id ?? null,
              format_type_id: formatTypeId,
              dm_owner_id: dmOwnerId || null,
              qa_owner_id: qaOwnerId || null,
              sd_owner_id: sdOwnerId || null,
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
          <div className="flex flex-col gap-1">
            <label className="text-xs font-medium text-muted-foreground">Study</label>
            <QadmStudyCombobox value={study} onChange={setStudy} />
          </div>
          <div className="flex flex-col gap-1">
            <label className="text-xs font-medium text-muted-foreground">Format Type</label>
            <SearchableSelect
              value={formatTypeId}
              onChange={setFormatTypeId}
              options={formatTypes.map((ft) => ({ value: ft.id, label: ft.name }))}
            />
            {fieldErrors.format_type_id && (
              <p className="text-xs text-destructive">{fieldErrors.format_type_id}</p>
            )}
            {formatTypeChanged && (
              <p className="text-xs text-amber-600">
                Changing format type recomputes the due date and regenerates the checklist
                from the new type&apos;s tasks.
              </p>
            )}
          </div>
          <div className="flex flex-col gap-1">
            <label className="text-xs font-medium text-muted-foreground">DM Owner</label>
            <SearchableSelect
              value={dmOwnerId}
              onChange={setDmOwnerId}
              options={ownerOptions(dmOwnerOptions, dmOwnerId)}
              placeholder="Unassigned"
            />
            {roleHint("DM")}
          </div>
          <div className="flex flex-col gap-1">
            <label className="text-xs font-medium text-muted-foreground">QA Owner</label>
            <SearchableSelect
              value={qaOwnerId}
              onChange={setQaOwnerId}
              options={ownerOptions(qaOwnerOptions, qaOwnerId)}
              placeholder="Unassigned"
            />
            {roleHint("QA")}
          </div>
          <div className="flex flex-col gap-1">
            <label className="text-xs font-medium text-muted-foreground">SD Owner</label>
            <SearchableSelect
              value={sdOwnerId}
              onChange={setSdOwnerId}
              options={ownerOptions(sdOwnerOptions, sdOwnerId)}
              placeholder="Unassigned"
            />
            {roleHint("SD")}
          </div>
        </div>
      </div>
    </SectionCard>
  );
}

const NON_TERMINAL: DocumentFormatState[] = [
  "draft",
  "dm_action",
  "qa_action",
  "sd_action",
  "on_hold",
];

export function DocumentFormatDetailContent({ formatId }: { formatId: string }) {
  const qc = useQueryClient();
  const perms = useAppPermissions("qadm");
  const { settings, formatDate, formatDateTime } = useSettings();
  const today = todayIsoInZone(settings.timezone);
  const { state: authState } = useAuth();
  const currentUserId = authState.status === "authenticated" ? authState.user.id : null;

  const [signingTarget, setSigningTarget] = useState<DocumentFormatState | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [pdfLoading, setPdfLoading] = useState(false);
  const [taskActionError, setTaskActionError] = useState<string | null>(null);
  const [busyTaskId, setBusyTaskId] = useState<string | null>(null);
  const [followUpError, setFollowUpError] = useState<string | null>(null);
  const [busyFollowUpId, setBusyFollowUpId] = useState<string | null>(null);
  const [showNewFollowUp, setShowNewFollowUp] = useState(false);
  const [newFollowUpTitle, setNewFollowUpTitle] = useState("");
  const [newFollowUpOwnerId, setNewFollowUpOwnerId] = useState("");
  const [newFollowUpDueDate, setNewFollowUpDueDate] = useState("");
  const [scopeError, setScopeError] = useState<string | null>(null);
  const [scopeFieldErrors, setScopeFieldErrors] = useState<Record<string, string>>({});
  const [followUpFieldErrors, setFollowUpFieldErrors] = useState<Record<string, string>>({});
  const [scopeDirty, setScopeDirty] = useState(false);
  const [waivingTaskId, setWaivingTaskId] = useState<string | null>(null);
  const followUpDirty = showNewFollowUp && newFollowUpTitle.trim() !== "";
  const { guard, dialog: unsavedDialog } = useUnsavedChanges(scopeDirty || followUpDirty);

  const { data: production, isLoading, error } = useQuery({
    queryKey: queryKeys.qadm.documentFormats.detail(formatId),
    queryFn: () => getDocumentFormat(formatId),
    staleTime: 0,
    retry: (count, err) => !isNotFound(err) && count < 2,
  });

  const { blocked } = useTransitionGuards(
    "document-formats",
    formatId,
    queryKeys.qadm.documentFormats.transitions(formatId),
    { enabled: !!production },
  );

  const { data: formatType } = useQuery({
    queryKey: queryKeys.qadm.documentFormatTypes.detail(production?.format_type_id ?? ""),
    queryFn: () => getDocumentFormatType(production!.format_type_id),
    enabled: !!production,
  });

  // Study/client metadata (Study Director, Study Coordinator, GLP, Client)
  // is not duplicated onto DocumentFormat — it's pulled live from the
  // linked Study. A caller without study_radar read access simply won't see
  // this card fill in; that's not an error state worth surfacing.
  const { data: study } = useQuery({
    queryKey: queryKeys.studyRadar.studies.detail(production?.study_id ?? ""),
    queryFn: () => fetchStudy(production!.study_id as string),
    enabled: !!production?.study_id,
    retry: false,
  });

  const { data: client } = useQuery({
    queryKey: queryKeys.partners.detail(study?.client_id ?? ""),
    queryFn: () => getPartner(study!.client_id as string),
    enabled: !!study?.client_id,
    retry: false,
  });

  // Only needed for the Draft-only "Edit Document Scope" card below.
  const { data: formatTypes = [] } = useQuery({
    queryKey: queryKeys.qadm.documentFormatTypes.list(false),
    queryFn: () => getDocumentFormatTypes(false),
    enabled: production?.state === "draft",
    staleTime: 5 * 60 * 1000,
  });

  const scopeEditable = production?.state === "draft";
  const { data: dmOwnerOptions = [] } = useQuery({
    queryKey: queryKeys.qadm.documentOwners("dm"),
    queryFn: () => searchDocumentOwners("dm"),
    enabled: scopeEditable,
    staleTime: 5 * 60 * 1000,
  });
  const { data: qaOwnerOptions = [] } = useQuery({
    queryKey: queryKeys.qadm.documentOwners("qa"),
    queryFn: () => searchDocumentOwners("qa"),
    enabled: scopeEditable,
    staleTime: 5 * 60 * 1000,
  });
  const { data: sdOwnerOptions = [] } = useQuery({
    queryKey: queryKeys.qadm.documentOwners("sd"),
    queryFn: () => searchDocumentOwners("sd"),
    enabled: scopeEditable,
    staleTime: 5 * 60 * 1000,
  });

  const { data: tasks = [] } = useQuery({
    queryKey: queryKeys.qadm.documentFormats.tasks(formatId),
    queryFn: () => getDocumentFormatTasks(formatId),
    enabled: !!production,
  });

  const { data: signatures = [] } = useQuery({
    queryKey: queryKeys.qadm.documentFormats.signatures(formatId),
    queryFn: () => getDocumentFormatSignatures(formatId),
    enabled: !!production,
  });

  const { data: followUps = [] } = useQuery({
    queryKey: queryKeys.qadm.documentFormats.actions(formatId),
    queryFn: () => listDocumentFormatActions(formatId),
    enabled: !!production,
  });

  const { userName, options: userOptions } = useQadmUsers();

  function invalidate() {
    qc.invalidateQueries({ queryKey: queryKeys.qadm.documentFormats.detail(formatId) });
    qc.invalidateQueries({ queryKey: queryKeys.qadm.documentFormats.signatures(formatId) });
    qc.invalidateQueries({ queryKey: queryKeys.qadm.documentFormats.tasks(formatId) });
    qc.invalidateQueries({ queryKey: queryKeys.qadm.documentFormats.transitions(formatId) });
    qc.invalidateQueries({ queryKey: queryKeys.qadm.documentFormats.all() });
    refreshHistory("qadm_report_production", formatId);
  }

  function invalidateFollowUps() {
    qc.invalidateQueries({ queryKey: queryKeys.qadm.documentFormats.actions(formatId) });
    refreshHistory("qadm_report_production", formatId);
  }

  const [reasonTarget, setReasonTarget] = useState<DocumentFormatState | null>(null);

  const transition = useMutation({
    mutationFn: (vars: {
      target: DocumentFormatState;
      reason?: string;
      pin?: string;
      signature_image?: string;
    }) => transitionDocumentFormat(formatId, vars),
    onSuccess: (_data, vars) => {
      setSigningTarget(null);
      setReasonTarget(null);
      setActionError(null);
      invalidate();
      toast(`Moved to ${DOCUMENT_FORMAT_STATE_LABELS[vars.target]}`);
    },
    onError: (err) => {
      if (!signingTarget && !reasonTarget) setActionError(formErrorFrom(err));
    },
  });

  const resume = useMutation({
    mutationFn: () => resumeDocumentFormat(formatId),
    onSuccess: () => {
      invalidate();
      toast("Resumed");
    },
    onError: (err) => setActionError(formErrorFrom(err)),
  });

  const taskTransition = useMutation({
    mutationFn: (vars: { taskId: string; target: FormatTaskState; reason?: string }) =>
      transitionDocumentFormatTask(formatId, vars.taskId, {
        target: vars.target,
        reason: vars.reason,
      }),
    onMutate: (vars) => setBusyTaskId(vars.taskId),
    onSuccess: (_data, vars) => {
      setTaskActionError(null);
      setBusyTaskId(null);
      setWaivingTaskId(null);
      invalidate();
      toast(`Task ${FORMAT_TASK_STATE_LABELS[vars.target].toLowerCase()}`);
    },
    onError: (err) => {
      setTaskActionError(formErrorFrom(err));
      setBusyTaskId(null);
    },
  });

  const taskAssign = useMutation({
    mutationFn: (vars: { taskId: string; assigneeId: string | null }) =>
      updateDocumentFormatTask(formatId, vars.taskId, { assignee_id: vars.assigneeId }),
    onMutate: (vars) => setBusyTaskId(vars.taskId),
    onSuccess: () => {
      setTaskActionError(null);
      setBusyTaskId(null);
      invalidate();
      toast("Saved");
    },
    onError: (err) => {
      setTaskActionError(formErrorFrom(err));
      setBusyTaskId(null);
    },
  });

  const saveFileLocation = useMutation({
    mutationFn: (value: string) =>
      updateDocumentFormat(formatId, { file_location: value || null }),
    onSuccess: () => {
      invalidate();
      toast("Saved");
    },
  });

  const updateScope = useMutation({
    mutationFn: (payload: {
      study_id: string | null;
      format_type_id: string;
      dm_owner_id: string | null;
      qa_owner_id: string | null;
      sd_owner_id: string | null;
    }) => updateDocumentFormat(formatId, payload),
    onSuccess: () => {
      setScopeError(null);
      setScopeFieldErrors({});
      setScopeDirty(false);
      invalidate();
      qc.invalidateQueries({ queryKey: queryKeys.qadm.documentFormats.tasks(formatId) });
      toast("Saved");
    },
    onError: (err) => {
      setScopeFieldErrors(fieldErrorsFrom(err));
      setScopeError(formErrorFrom(err));
    },
  });

  function moveUnsigned(target: DocumentFormatState, requiresReason: boolean) {
    setActionError(null);
    transition.reset();
    if (requiresReason) setReasonTarget(target);
    else transition.mutate({ target });
  }

  async function handleViewPdf() {
    if (pdfLoading) return;
    setPdfLoading(true);
    try {
      const blob = await fetchDocumentFormatPdf(formatId);
      window.open(URL.createObjectURL(blob), "_blank", "noopener");
    } catch (err) {
      setActionError(formErrorFrom(err, "Couldn't open the PDF."));
    } finally {
      setPdfLoading(false);
    }
  }


  function waiveTask(taskId: string) {
    setTaskActionError(null);
    taskTransition.reset();
    setWaivingTaskId(taskId);
  }

  const createFollowUp = useMutation({
    mutationFn: () =>
      createDocumentFormatAction(formatId, {
        title: newFollowUpTitle.trim(),
        assignee_id: newFollowUpOwnerId || null,
        due_date: newFollowUpDueDate || null,
      }),
    onSuccess: () => {
      setNewFollowUpTitle("");
      setNewFollowUpOwnerId("");
      setNewFollowUpDueDate("");
      setShowNewFollowUp(false);
      setFollowUpError(null);
      setFollowUpFieldErrors({});
      invalidateFollowUps();
      toast("Follow-up action added");
    },
    onError: (err) => {
      setFollowUpFieldErrors(fieldErrorsFrom(err));
      setFollowUpError(formErrorFrom(err));
    },
  });

  const updateFollowUp = useMutation({
    mutationFn: (vars: { actionId: string; state: DocumentFormatActionState }) =>
      updateDocumentFormatAction(formatId, vars.actionId, { state: vars.state }),
    onMutate: (vars) => setBusyFollowUpId(vars.actionId),
    onSuccess: () => {
      setBusyFollowUpId(null);
      setFollowUpError(null);
      invalidateFollowUps();
      toast("Saved");
    },
    onError: (err) => {
      setFollowUpError(formErrorFrom(err));
      setBusyFollowUpId(null);
    },
  });

  if (isNotFound(error)) {
    return (
      <RecordNotFound
        listHref="/qadm/document-formats"
        listLabel="Document Formats"
        what="document format"
      />
    );
  }
  if (isLoading || !production) {
    return <p className="p-6 text-sm text-muted-foreground">Loading document format…</p>;
  }

  const canDm = perms.has("report_dm_action");
  const canQa = perms.has("report_qa_action");
  const canSd = perms.has("report_sd_action");

  const isTerminal = production.state === "completed" || production.state === "cancelled";
  const canEditRecord = (canDm || canQa || canSd) && !isTerminal;
  const unsaved = scopeDirty ? "Save your scope changes first." : null;
  const guardTitle = (target: DocumentFormatState) => unsaved ?? blocked(target) ?? undefined;
  const guardDisabled = (target: DocumentFormatState) =>
    !!unsaved || !!blocked(target) || transition.isPending;

  return (
    <div className="flex flex-col h-full">
      <QadmDetailHeader
        pager={
          <RecordPager
            scope={DOCUMENT_FORMAT_PAGER_SCOPE}
            id={formatId}
            fetchPage={fetchDocumentFormatPagerPage}
            hrefFor={(fid) => `/qadm/document-formats/${fid}`}
          />
        }
        crumbs={[
          { label: "QADM", href: "/qadm" },
          { label: "Document Formats", href: "/qadm/document-formats" },
          { label: production.production_number },
        ]}
        title={`${production.production_number}${formatType ? ` · ${formatType.name}` : ""}`}
        badges={
          <>
            <StatusBadge
              status={production.state}
              label={DOCUMENT_FORMAT_STATE_LABELS[production.state]}
            />
            <OverdueBadge due={production.due_date} open={!isTerminal} />
          </>
        }
        actions={
          <>
            {production.state === "draft" && canDm && (
              <button
                onClick={() => moveUnsigned("dm_action", false)}
                disabled={guardDisabled("dm_action")}
                title={guardTitle("dm_action")}
                className={primary}
              >
                Start DM Review
              </button>
            )}
            {production.state === "dm_action" && canDm && (
              <button
                onClick={() => moveUnsigned("qa_action", false)}
                disabled={guardDisabled("qa_action")}
                title={guardTitle("qa_action")}
                className={primary}
              >
                Send to QA
              </button>
            )}
            {production.state === "qa_action" && canQa && (
              <button
                onClick={() => moveUnsigned("sd_action", false)}
                disabled={guardDisabled("sd_action")}
                title={guardTitle("sd_action")}
                className={primary}
              >
                Send to SD
              </button>
            )}
            {production.state === "sd_action" && canSd && (
              <button
                onClick={() => {
                  transition.reset();
                  setSigningTarget("completed");
                }}
                disabled={guardDisabled("completed")}
                title={guardTitle("completed")}
                className={primary}
              >
                Complete &amp; Sign
              </button>
            )}
            {production.state === "on_hold" && canQa && (
              <button onClick={() => resume.mutate()} disabled={resume.isPending} className={outline}>
                Resume
              </button>
            )}
            {NON_TERMINAL.includes(production.state) &&
              production.state !== "on_hold" &&
              canQa && (
                <button
                  onClick={() => moveUnsigned("on_hold", true)}
                  disabled={!!blocked("on_hold") || transition.isPending}
                  title={blocked("on_hold") ?? undefined}
                  className={outline}
                >
                  Hold
                </button>
              )}
            {!isTerminal && canQa && (
              <button
                onClick={() => moveUnsigned("cancelled", true)}
                disabled={!!blocked("cancelled") || transition.isPending}
                title={blocked("cancelled") ?? undefined}
                className="rounded-lg border border-destructive/40 px-3 py-1.5 text-xs font-medium text-destructive hover:bg-destructive/5 disabled:opacity-40 transition-colors"
              >
                Cancel Record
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

        <SectionCard title="Document Format Details">
          <div className="py-4 grid grid-cols-1 sm:grid-cols-3 gap-4 text-sm">
            <div>
              <p className="text-xs text-muted-foreground">Format Type</p>
              <p className="text-foreground">{formatType?.name ?? "—"}</p>
            </div>
            <div>
              <p className="text-xs text-muted-foreground">Date Created</p>
              <p className="text-foreground">{formatDate(production.created_at)}</p>
            </div>
            <div>
              <p className="text-xs text-muted-foreground">Due Date</p>
              <p className="flex items-center gap-2 text-foreground">
                {production.due_date ? formatDate(production.due_date) : "—"}
                <OverdueBadge due={production.due_date} open={!isTerminal} />
              </p>
            </div>
            <div>
              <p className="text-xs text-muted-foreground">Completion Date</p>
              <p className="text-foreground">
                {production.completed_at ? formatDate(production.completed_at) : "—"}
              </p>
            </div>
            <div>
              <p className="text-xs text-muted-foreground">Created By</p>
              <p className="text-foreground">{userName(production.created_by_id)}</p>
            </div>
            <div>
              <p className="text-xs text-muted-foreground">DM Owner</p>
              <p className="text-foreground">{userName(production.dm_owner_id)}</p>
            </div>
            <div>
              <p className="text-xs text-muted-foreground">QA Owner</p>
              <p className="text-foreground">{userName(production.qa_owner_id)}</p>
            </div>
            <div>
              <p className="text-xs text-muted-foreground">SD Owner</p>
              <p className="text-foreground">{userName(production.sd_owner_id)}</p>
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
            {production.state === "on_hold" && (
              <div className="sm:col-span-3">
                <p className="text-xs text-muted-foreground">On-hold reason</p>
                <p className="text-foreground">{production.on_hold_reason || "—"}</p>
              </div>
            )}
            {production.state === "cancelled" && (
              <div className="sm:col-span-3">
                <p className="text-xs text-muted-foreground">Cancellation reason</p>
                <p className="text-foreground">{production.cancelled_reason || "—"}</p>
              </div>
            )}
          </div>
        </SectionCard>

        {production.state === "draft" && (canDm || canQa || canSd) && (
          <DocumentScopeEditor
            key={`${production.id}-${production.updated_at}-${study?.id ?? "none"}`}
            initialStudy={study ? { id: study.id, study_number: study.study_number, title: study.title } : null}
            initialFormatTypeId={production.format_type_id}
            initialDmOwnerId={production.dm_owner_id ?? ""}
            initialQaOwnerId={production.qa_owner_id ?? ""}
            initialSdOwnerId={production.sd_owner_id ?? ""}
            formatTypes={formatTypes}
            dmOwnerOptions={dmOwnerOptions}
            qaOwnerOptions={qaOwnerOptions}
            sdOwnerOptions={sdOwnerOptions}
            saving={updateScope.isPending}
            error={scopeError}
            fieldErrors={scopeFieldErrors}
            onDirtyChange={setScopeDirty}
            onSave={(payload) => updateScope.mutate(payload)}
          />
        )}

        <SectionCard title="Documents">
          <div className="flex flex-col gap-3 py-4">
            <LinkedDocuments resModel="qadm_report_production" resId={production.id} />
            <FileLocationField
              value={production.file_location}
              editable={canEditRecord}
              onSave={(value) => saveFileLocation.mutateAsync(value)}
            />
          </div>
        </SectionCard>

        <SectionCard title="Checklist">
          {taskActionError && (
            <div className="mt-3 flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-3 py-2 text-xs text-destructive">
              <AlertCircle className="size-3.5 shrink-0" />
              {taskActionError}
            </div>
          )}
          {tasks.length === 0 ? (
            <p className="py-4 text-sm text-muted-foreground">
              This record has no checklist tasks, so it can&apos;t start review. Add active tasks to
              its format type and they appear here.
            </p>
          ) : (
            <div className="py-2 flex flex-col divide-y divide-border">
              {tasks.map((task) => {
                const busy = busyTaskId === task.id && taskTransition.isPending;
                const canWork = production.state === "dm_action" && canDm;
                return (
                  <div key={task.id} className="flex items-center gap-3 py-2.5">
                    {task.state === "completed" || task.state === "waived" ? (
                      <CheckCircle2 className="size-4 text-emerald-600 shrink-0" />
                    ) : (
                      <CircleDashed className="size-4 text-muted-foreground shrink-0" />
                    )}
                    <div className="flex-1 min-w-0">
                      <p className="text-sm text-foreground truncate" title={task.name}>
                        {task.name}
                        {task.is_required && (
                          <span className="text-destructive ml-1" title="Required">
                            *
                          </span>
                        )}
                      </p>
                      {task.state === "waived" && task.waived_reason && (
                        <p className="text-xs text-muted-foreground">
                          Waived: {task.waived_reason}
                        </p>
                      )}
                      {!task.on_format_type && (
                        <p className="text-xs text-muted-foreground">
                          No longer on this format type — kept as a record of the work done.
                        </p>
                      )}
                    </div>
                    {canEditRecord ? (
                      <div className="w-44 shrink-0">
                        <SearchableSelect
                          value={task.assignee_id ?? ""}
                          disabled={busyTaskId === task.id && taskAssign.isPending}
                          onChange={(v) =>
                            taskAssign.mutate({ taskId: task.id, assigneeId: v || null })
                          }
                          options={userOptions(task.assignee_id)}
                          placeholder="Unassigned"
                        />
                      </div>
                    ) : (
                      <span className="text-xs text-muted-foreground shrink-0">
                        {userName(task.assignee_id)}
                      </span>
                    )}
                    <StatusBadge status={task.state} label={FORMAT_TASK_STATE_LABELS[task.state]} />
                    {canWork && task.state === "pending" && (
                      <div className="flex items-center gap-1.5">
                        <button
                          disabled={busy}
                          onClick={() =>
                            taskTransition.mutate({ taskId: task.id, target: "in_progress" })
                          }
                          className="rounded-md border border-border px-2 py-1 text-xs font-medium text-foreground hover:bg-muted/50 disabled:opacity-50 transition-colors"
                        >
                          Start
                        </button>
                        <button
                          disabled={busy}
                          onClick={() => waiveTask(task.id)}
                          className="rounded-md border border-border px-2 py-1 text-xs font-medium text-muted-foreground hover:bg-muted/50 disabled:opacity-50 transition-colors"
                        >
                          Waive
                        </button>
                      </div>
                    )}
                    {canWork && task.state === "in_progress" && (
                      <div className="flex items-center gap-1.5">
                        <button
                          disabled={busy}
                          onClick={() =>
                            taskTransition.mutate({ taskId: task.id, target: "completed" })
                          }
                          className="rounded-md bg-primary px-2 py-1 text-xs font-medium text-primary-foreground hover:bg-primary/90 disabled:opacity-50 transition-colors"
                        >
                          Complete
                        </button>
                        <button
                          disabled={busy}
                          onClick={() => waiveTask(task.id)}
                          className="rounded-md border border-border px-2 py-1 text-xs font-medium text-muted-foreground hover:bg-muted/50 disabled:opacity-50 transition-colors"
                        >
                          Waive
                        </button>
                      </div>
                    )}
                    {busy && <Loader2 className="size-3.5 animate-spin text-muted-foreground" />}
                  </div>
                );
              })}
            </div>
          )}
        </SectionCard>

        <SectionCard
          title="Follow-up Actions"
          action={
            canEditRecord &&
            !showNewFollowUp && (
              <button
                onClick={() => {
                  setFollowUpError(null);
                  setFollowUpFieldErrors({});
                  setShowNewFollowUp(true);
                }}
                className="flex items-center gap-1 rounded-md border border-border px-2 py-1 text-xs font-medium text-foreground hover:bg-muted/50 transition-colors"
              >
                <Plus className="size-3.5" />
                New Action
              </button>
            )
          }
        >
          <div className="py-3 flex flex-col gap-3">
            {followUpError && (
              <div className="flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-3 py-2 text-xs text-destructive">
                <AlertCircle className="size-3.5 shrink-0" />
                {followUpError}
              </div>
            )}

            {showNewFollowUp && (
              <div className="rounded-lg border border-border p-3 flex flex-col gap-2">
                <input
                  type="text"
                  aria-label="Follow-up title"
                  value={newFollowUpTitle}
                  maxLength={QADM_LIMITS.title}
                  onChange={(e) => {
                    setNewFollowUpTitle(e.target.value);
                    setFollowUpFieldErrors((er) => clearField(er, "title"));
                  }}
                  placeholder="Describe this follow-up…"
                  className="rounded-lg border border-border bg-background px-3 py-2 text-sm text-foreground placeholder:text-muted-foreground focus:outline-none focus:ring-1 focus:ring-primary"
                />
                {followUpFieldErrors.title && (
                  <p className="text-xs text-destructive">{followUpFieldErrors.title}</p>
                )}
                <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
                  <SearchableSelect
                    value={newFollowUpOwnerId}
                    onChange={setNewFollowUpOwnerId}
                    options={userOptions(newFollowUpOwnerId)}
                    placeholder="Assignee"
                  />
                  <div className="flex flex-col gap-1">
                    <input
                      type="date"
                      aria-label="Follow-up due date"
                      value={newFollowUpDueDate}
                      onChange={(e) => setNewFollowUpDueDate(e.target.value)}
                      className="rounded-lg border border-border bg-background px-3 py-2 text-sm text-foreground h-9"
                    />
                    {newFollowUpDueDate && newFollowUpDueDate < today && (
                      <p className="text-xs text-amber-600 dark:text-amber-400">
                        This due date is in the past.
                      </p>
                    )}
                  </div>
                </div>
                <div className="flex justify-end gap-2">
                  <button
                    type="button"
                    onClick={() =>
                      guard(() => {
                        setShowNewFollowUp(false);
                        setNewFollowUpTitle("");
                        setNewFollowUpOwnerId("");
                        setNewFollowUpDueDate("");
                        setFollowUpFieldErrors({});
                      })
                    }
                    className="rounded-lg border border-border px-3 py-1.5 text-xs font-medium text-foreground hover:bg-muted/50 transition-colors"
                  >
                    Cancel
                  </button>
                  <button
                    type="button"
                    disabled={!newFollowUpTitle.trim() || createFollowUp.isPending}
                    onClick={() => createFollowUp.mutate()}
                    className="flex items-center gap-1.5 rounded-lg bg-primary px-3 py-1.5 text-xs font-medium text-primary-foreground hover:bg-primary/90 disabled:opacity-60 transition-colors"
                  >
                    {createFollowUp.isPending && <Loader2 className="size-3.5 animate-spin" />}
                    Add
                  </button>
                </div>
              </div>
            )}

            {followUps.length === 0 ? (
              <p className="py-2 text-sm text-muted-foreground">No follow-up actions yet.</p>
            ) : (
              <div className="flex flex-col divide-y divide-border">
                {followUps.map((a) => {
                  const canUpdateRow =
                    !isTerminal && (canDm || canQa || canSd || a.assignee_id === currentUserId);
                  const busy = busyFollowUpId === a.id && updateFollowUp.isPending;
                  return (
                    <div key={a.id} className="flex items-center gap-3 py-2.5">
                      <div className="flex-1 min-w-0">
                        <p className="text-sm text-foreground truncate" title={a.title}>
                          {a.title}
                        </p>
                        <p className="flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
                          {userName(a.assignee_id)}
                          {a.due_date ? ` · Due ${formatDate(a.due_date)}` : ""}
                          <OverdueBadge
                            due={a.due_date}
                            open={a.state === "draft" || a.state === "in_progress"}
                          />
                        </p>
                      </div>
                      {canUpdateRow ? (
                        <select
                          aria-label={`State of follow-up: ${a.title}`}
                          value={a.state}
                          disabled={busy}
                          onChange={(e) =>
                            updateFollowUp.mutate({
                              actionId: a.id,
                              state: e.target.value as DocumentFormatActionState,
                            })
                          }
                          className="rounded-md border border-border bg-background px-2 py-1 text-xs text-foreground h-7 disabled:opacity-50"
                        >
                          {Object.entries(DOCUMENT_FORMAT_ACTION_STATE_LABELS).map(([value, label]) => (
                            <option key={value} value={value}>
                              {label}
                            </option>
                          ))}
                        </select>
                      ) : (
                        <StatusBadge
                          status={a.state}
                          label={DOCUMENT_FORMAT_ACTION_STATE_LABELS[a.state]}
                        />
                      )}
                      {busy && <Loader2 className="size-3.5 animate-spin text-muted-foreground" />}
                    </div>
                  );
                })}
              </div>
            )}
          </div>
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
            <Chatter resModel="qadm_report_production" resId={production.id} />
          </div>
        </SectionCard>
      </div>

      <ReasonDialog
        open={reasonTarget !== null}
        title={
          reasonTarget === "cancelled"
            ? "Cancel this record?"
            : reasonTarget === "on_hold"
              ? "Put this record on hold?"
              : "Reason for this change"
        }
        confirmLabel={
          reasonTarget === "cancelled"
            ? "Cancel Record"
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

      <ReasonDialog
        open={waivingTaskId !== null}
        title="Waive checklist item"
        label="Reason for waiving this checklist item"
        confirmLabel="Waive item"
        pending={taskTransition.isPending}
        error={taskActionError}
        onCancel={() => {
          setWaivingTaskId(null);
          setTaskActionError(null);
        }}
        onSubmit={(reason) => {
          if (waivingTaskId) taskTransition.mutate({ taskId: waivingTaskId, target: "waived", reason });
        }}
      />

      {signingTarget && (
        <SignatureConfirmDialog
          credential="pin"
          checkRecord={{ module: "qadm", entity: "document_formats", recordId: production.id }}
          title="Complete Document Format"
          attestationText="As Study Director, I approve this report for final production completion."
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
