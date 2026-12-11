"use client";

import { useMemo, useState } from "react";
import { useRouter } from "next/navigation";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertCircle, Loader2, Plus, Printer } from "lucide-react";

import {
  getCapa,
  getCapaSignatures,
  updateCapa,
  transitionCapa,
  listCapaActions,
  createCapaAction,
  updateCapaAction,
  fetchCapaPdf,
  getDeviation,
  CAPA_STATE_LABELS,
  CAPA_TYPE_LABELS,
  CAPA_PRIORITY_LABELS,
  ROOT_CAUSE_METHOD_LABELS,
  CAPA_ACTION_STATE_LABELS,
  CAPA_ACTIONS_LOCKED_STATES,
  CAPA_TERMINAL_STATES,
  DEVIATION_SEVERITY_LABELS,
  DVT_TEXT_MAX,
  refreshDvtHistory,
  type CapaState,
  type CapaType,
  type CapaPriority,
  type RootCauseMethod,
  type CapaActionState,
  CAPA_PAGER_SCOPE,
  fetchCapaPagerPage,
} from "@/lib/deviation-tracker";
import { listUserDirectory } from "@/lib/user-directory";
import { useAuth } from "@/context/auth-context";
import { useSettings } from "@/context/settings-context";
import { fieldErrorsFrom, formErrorFrom, isNotFound } from "@/lib/api-errors";
import { todayIsoInZone } from "@/lib/format";
import { queryKeys } from "@/lib/query-keys";
import { toast } from "@/lib/toast";
import { useAppPermissions } from "@/lib/use-app-permissions";
import { useUnsavedChanges } from "@/lib/use-unsaved-changes";

import { ReasonDialog } from "./ReasonDialog";
import { Attachments } from "@/components/shared/Attachments/Attachments";
import { Chatter } from "@/components/shared/Chatter/Chatter";
import { ConfirmDialog } from "@/components/shared/ConfirmDialog";
import { OverdueBadge } from "@/components/shared/OverdueBadge";
import { RecordNotFound } from "@/components/shared/RecordNotFound";
import { RecordPager } from "@/components/shared/RecordPager";
import { SearchableSelect } from "@/components/shared/SearchableSelect";
import { SignatureConfirmDialog } from "@/components/shared/SignatureConfirmDialog";
import { cn } from "@/lib/utils";

const ENTITY_TYPE = "dvt_capa";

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

/** One readable line for an API error: the per-field messages if the server
 *  named fields (CB-18), otherwise its plain message. */
function errorMessage(err: unknown): string {
  const fields = Object.values(fieldErrorsFrom(err));
  if (fields.length > 0) return fields.join(" ");
  return formErrorFrom(err, "Something went wrong. Please try again.") ?? "";
}

const STATUS_CLASSES: Record<string, string> = {
  draft: "bg-amber-50 text-amber-700 dark:bg-amber-950 dark:text-amber-300",
  approved: "bg-blue-50 text-blue-700 dark:bg-blue-950 dark:text-blue-300",
  in_progress: "bg-blue-50 text-blue-700 dark:bg-blue-950 dark:text-blue-300",
  completed: "bg-blue-50 text-blue-700 dark:bg-blue-950 dark:text-blue-300",
  verified: "bg-emerald-50 text-emerald-700 dark:bg-emerald-950 dark:text-emerald-300",
  closed: "bg-emerald-50 text-emerald-700 dark:bg-emerald-950 dark:text-emerald-300",
  cancelled: "bg-rose-50 text-rose-700 dark:bg-rose-950 dark:text-rose-300",
  pending: "bg-amber-50 text-amber-700 dark:bg-amber-950 dark:text-amber-300",
};

function StatusBadge({ status, label }: { status: string; label: string }) {
  return (
    <span
      className={cn(
        "inline-flex items-center rounded-full px-2.5 py-0.5 text-xs font-medium",
        STATUS_CLASSES[status] ?? "bg-muted text-muted-foreground",
      )}
    >
      {label}
    </span>
  );
}

// Mounted only while the editor is shown (gated by permission/state at the
// call site), so these `useState` initial values — read once from props at
// mount — are always the record's current values.
function CapaEditor({
  initialCapaType,
  initialRootCauseMethod,
  initialRootCauseSummary,
  initialImpactAssessment,
  initialCorrectiveAction,
  initialPreventiveAction,
  initialOwnerId,
  initialPriority,
  initialTargetCompletionDate,
  users,
  today,
  saving,
  error,
  onSave,
}: {
  today: string;
  initialCapaType: CapaType;
  initialRootCauseMethod: RootCauseMethod | "";
  initialRootCauseSummary: string;
  initialImpactAssessment: string;
  initialCorrectiveAction: string;
  initialPreventiveAction: string;
  initialOwnerId: string;
  initialPriority: CapaPriority;
  initialTargetCompletionDate: string;
  users: { id: string; full_name: string | null; email: string }[];
  saving: boolean;
  error: string | null;
  onSave: (payload: {
    capa_type: CapaType;
    root_cause_method: RootCauseMethod | null;
    root_cause_summary: string | null;
    impact_assessment: string | null;
    corrective_action: string | null;
    preventive_action: string | null;
    owner_id: string | null;
    priority: CapaPriority;
    target_completion_date: string | null;
  }) => void;
}) {
  const [capaType, setCapaType] = useState(initialCapaType);
  const [rootCauseMethod, setRootCauseMethod] = useState(initialRootCauseMethod);
  const [rootCauseSummary, setRootCauseSummary] = useState(initialRootCauseSummary);
  const [impactAssessment, setImpactAssessment] = useState(initialImpactAssessment);
  const [correctiveAction, setCorrectiveAction] = useState(initialCorrectiveAction);
  const [preventiveAction, setPreventiveAction] = useState(initialPreventiveAction);
  const [ownerId, setOwnerId] = useState(initialOwnerId);
  const [priority, setPriority] = useState(initialPriority);
  const [targetCompletionDate, setTargetCompletionDate] = useState(initialTargetCompletionDate);
  const [confirmPastTarget, setConfirmPastTarget] = useState(false);

  // Compared with the saved values, so Save switches off after a save (CB-21).
  const dirty =
    capaType !== initialCapaType ||
    rootCauseMethod !== initialRootCauseMethod ||
    rootCauseSummary.trim() !== initialRootCauseSummary.trim() ||
    impactAssessment.trim() !== initialImpactAssessment.trim() ||
    correctiveAction.trim() !== initialCorrectiveAction.trim() ||
    preventiveAction.trim() !== initialPreventiveAction.trim() ||
    ownerId !== initialOwnerId ||
    priority !== initialPriority ||
    targetCompletionDate !== initialTargetCompletionDate;
  const { dialog } = useUnsavedChanges(dirty && !saving);

  function submit() {
    onSave({
      capa_type: capaType,
      root_cause_method: rootCauseMethod || null,
      root_cause_summary: rootCauseSummary.trim() || null,
      impact_assessment: impactAssessment.trim() || null,
      corrective_action: correctiveAction.trim() || null,
      preventive_action: preventiveAction.trim() || null,
      owner_id: ownerId || null,
      priority,
      target_completion_date: targetCompletionDate || null,
    });
  }

  function handleSave() {
    // A target already in the past is allowed, but asked about first — the
    // CAPA will be Overdue the moment it is saved (CB-03, DEV-BUG-05).
    if (
      targetCompletionDate &&
      targetCompletionDate !== initialTargetCompletionDate &&
      targetCompletionDate < today
    ) {
      setConfirmPastTarget(true);
      return;
    }
    submit();
  }

  return (
    <SectionCard
      title="Edit CAPA"
      action={
        <button
          disabled={saving || !dirty}
          title={!dirty ? "Nothing has changed" : undefined}
          onClick={handleSave}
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
            <label className="text-xs font-medium text-muted-foreground">CAPA Type</label>
            <select
              value={capaType}
              onChange={(e) => setCapaType(e.target.value as CapaType)}
              className="rounded-lg border border-border bg-background px-3 py-2 text-sm text-foreground h-9"
            >
              {Object.entries(CAPA_TYPE_LABELS).map(([value, label]) => (
                <option key={value} value={value}>
                  {label}
                </option>
              ))}
            </select>
          </div>
          <div className="flex flex-col gap-1">
            <label className="text-xs font-medium text-muted-foreground">Priority</label>
            <select
              value={priority}
              onChange={(e) => setPriority(e.target.value as CapaPriority)}
              className="rounded-lg border border-border bg-background px-3 py-2 text-sm text-foreground h-9"
            >
              {Object.entries(CAPA_PRIORITY_LABELS).map(([value, label]) => (
                <option key={value} value={value}>
                  {label}
                </option>
              ))}
            </select>
          </div>
          <div className="flex flex-col gap-1">
            <label className="text-xs font-medium text-muted-foreground">Root Cause Method</label>
            <select
              value={rootCauseMethod}
              onChange={(e) => setRootCauseMethod(e.target.value as RootCauseMethod | "")}
              className="rounded-lg border border-border bg-background px-3 py-2 text-sm text-foreground h-9"
            >
              <option value="">Unspecified</option>
              {Object.entries(ROOT_CAUSE_METHOD_LABELS).map(([value, label]) => (
                <option key={value} value={value}>
                  {label}
                </option>
              ))}
            </select>
          </div>
          <div className="flex flex-col gap-1">
            <label className="text-xs font-medium text-muted-foreground">Owner</label>
            <SearchableSelect
              value={ownerId}
              onChange={setOwnerId}
              options={[
                { value: "", label: "Unassigned" },
                ...users.map((u) => ({ value: u.id, label: u.full_name ?? u.email })),
              ]}
              placeholder="Unassigned"
            />
          </div>
          <div className="flex flex-col gap-1">
            <label className="text-xs font-medium text-muted-foreground">Target Completion Date</label>
            <input
              type="date"
              value={targetCompletionDate}
              onChange={(e) => setTargetCompletionDate(e.target.value)}
              className="rounded-lg border border-border bg-background px-3 py-2 text-sm text-foreground h-9"
            />
            {targetCompletionDate && targetCompletionDate < today && (
              <p className="text-xs text-amber-700 dark:text-amber-400">
                This date is in the past — the CAPA will show as Overdue.
              </p>
            )}
          </div>
        </div>
        <div className="flex flex-col gap-1">
          <label className="text-xs font-medium text-muted-foreground">Root Cause Summary</label>
          <textarea
            value={rootCauseSummary}
            maxLength={DVT_TEXT_MAX}
            onChange={(e) => setRootCauseSummary(e.target.value)}
            rows={2}
            className="w-full rounded-lg border border-border bg-background px-3 py-2 text-sm text-foreground focus:outline-none focus:ring-1 focus:ring-primary"
          />
        </div>
        <div className="flex flex-col gap-1">
          <label className="text-xs font-medium text-muted-foreground">Impact Assessment</label>
          <textarea
            value={impactAssessment}
            maxLength={DVT_TEXT_MAX}
            onChange={(e) => setImpactAssessment(e.target.value)}
            rows={2}
            className="w-full rounded-lg border border-border bg-background px-3 py-2 text-sm text-foreground focus:outline-none focus:ring-1 focus:ring-primary"
          />
        </div>
        <div className="flex flex-col gap-1">
          <label className="text-xs font-medium text-muted-foreground">
            Corrective Action
            <span className="ml-1 normal-case font-normal">
              — required before moving to Completed
            </span>
          </label>
          <textarea
            value={correctiveAction}
            maxLength={DVT_TEXT_MAX}
            onChange={(e) => setCorrectiveAction(e.target.value)}
            rows={3}
            className="w-full rounded-lg border border-border bg-background px-3 py-2 text-sm text-foreground focus:outline-none focus:ring-1 focus:ring-primary"
          />
        </div>
        <div className="flex flex-col gap-1">
          <label className="text-xs font-medium text-muted-foreground">Preventive Action</label>
          <textarea
            value={preventiveAction}
            maxLength={DVT_TEXT_MAX}
            onChange={(e) => setPreventiveAction(e.target.value)}
            rows={3}
            className="w-full rounded-lg border border-border bg-background px-3 py-2 text-sm text-foreground focus:outline-none focus:ring-1 focus:ring-primary"
          />
        </div>
      </div>
      <ConfirmDialog
        open={confirmPastTarget}
        title="Target date in the past"
        message="The target completion date is already in the past, so this CAPA will be Overdue as soon as it is saved. Save anyway?"
        confirmLabel="Save anyway"
        destructive={false}
        onConfirm={() => {
          setConfirmPastTarget(false);
          submit();
        }}
        onCancel={() => setConfirmPastTarget(false)}
      />
      {dialog}
    </SectionCard>
  );
}

function EffectivenessEditor({
  initial,
  saving,
  error,
  onSave,
}: {
  initial: string;
  saving: boolean;
  error: string | null;
  onSave: (comments: string) => void;
}) {
  const [comments, setComments] = useState(initial);
  const dirty = comments.trim() !== initial.trim();
  const { dialog } = useUnsavedChanges(dirty && !saving);
  return (
    <SectionCard
      title="Effectiveness Check"
      action={
        <button
          disabled={saving || !dirty}
          title={!dirty ? "Nothing has changed" : undefined}
          onClick={() => onSave(comments.trim())}
          className="flex items-center gap-1.5 rounded-md bg-primary px-2.5 py-1 text-xs font-medium text-primary-foreground hover:bg-primary/90 disabled:opacity-60 transition-colors"
        >
          {saving && <Loader2 className="size-3.5 animate-spin" />}
          Save Changes
        </button>
      }
    >
      <div className="py-4 flex flex-col gap-2">
        {error && (
          <div className="flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-3 py-2 text-xs text-destructive">
            <AlertCircle className="size-3.5 shrink-0" />
            {error}
          </div>
        )}
        <label className="text-xs font-medium text-muted-foreground">
          Effectiveness Comments
          <span className="ml-1 normal-case font-normal">— required before verifying</span>
        </label>
        <textarea
          value={comments}
          maxLength={DVT_TEXT_MAX}
          onChange={(e) => setComments(e.target.value)}
          rows={3}
          className="w-full rounded-lg border border-border bg-background px-3 py-2 text-sm text-foreground focus:outline-none focus:ring-1 focus:ring-primary"
        />
      </div>
      {dialog}
    </SectionCard>
  );
}

const SIGN_CONFIG: Record<
  string,
  { title: string; attestationText: string; reasonRequired: boolean; image: boolean }
> = {
  // Approval re-enters the approver's signature PIN (no drawn signature yet — see
  // services/capa.py), and is never by the person who raised the CAPA.
  approved: {
    title: "Approve CAPA",
    attestationText: "I approve this CAPA's plan to proceed to implementation.",
    reasonRequired: false,
    image: false,
  },
  verified: {
    title: "Verify Effectiveness",
    attestationText: "I attest that this CAPA's effectiveness has been reviewed and verified.",
    reasonRequired: false,
    image: true,
  },
  closed: {
    title: "Close CAPA",
    attestationText: "I approve closing this CAPA as complete and effective.",
    reasonRequired: true,
    image: true,
  },
};

export function CapaDetailContent({ capaId }: { capaId: string }) {
  const router = useRouter();
  const qc = useQueryClient();
  const perms = useAppPermissions("deviation_tracker");
  const { state: authState } = useAuth();
  const currentUserId = authState.status === "authenticated" ? authState.user.id : null;
  const { settings, formatDate, formatDateTime } = useSettings();
  const today = todayIsoInZone(settings.timezone);

  const [signingTarget, setSigningTarget] = useState<CapaState | null>(null);
  const [cancelOpen, setCancelOpen] = useState(false);
  const [actionError, setActionError] = useState<string | null>(null);
  const [pdfLoading, setPdfLoading] = useState(false);
  const [editError, setEditError] = useState<string | null>(null);
  const [effectivenessError, setEffectivenessError] = useState<string | null>(null);
  const [actionsError, setActionsError] = useState<string | null>(null);
  const [busyActionId, setBusyActionId] = useState<string | null>(null);
  const [showNewAction, setShowNewAction] = useState(false);
  const [newActionDescription, setNewActionDescription] = useState("");
  const [newActionOwnerId, setNewActionOwnerId] = useState("");
  const [newActionDueDate, setNewActionDueDate] = useState("");

  const {
    data: capa,
    isLoading,
    error: loadError,
  } = useQuery({
    queryKey: queryKeys.deviationTracker.capas.detail(capaId),
    queryFn: () => getCapa(capaId),
    staleTime: 0,
    retry: (count, err) => !isNotFound(err) && count < 2,
  });

  const { data: deviation } = useQuery({
    queryKey: queryKeys.deviationTracker.deviations.detail(capa?.deviation_id ?? ""),
    queryFn: () => getDeviation(capa!.deviation_id),
    enabled: !!capa?.deviation_id,
  });

  const { data: signatures = [] } = useQuery({
    queryKey: queryKeys.deviationTracker.capas.signatures(capaId),
    queryFn: () => getCapaSignatures(capaId),
    enabled: !!capa,
  });

  const { data: actions = [] } = useQuery({
    queryKey: queryKeys.deviationTracker.capas.actions(capaId),
    queryFn: () => listCapaActions(capaId),
    enabled: !!capa,
  });

  const { data: users = [] } = useQuery({
    queryKey: queryKeys.users.directory(false),
    queryFn: () => listUserDirectory(),
    staleTime: 5 * 60 * 1000,
    enabled: !!capa,
  });

  const userName = useMemo(() => {
    const map = new Map(users.map((u) => [u.id, u.full_name ?? u.email]));
    return (id: string | null) => (id ? (map.get(id) ?? "—") : "Unassigned");
  }, [users]);

  function invalidate() {
    qc.invalidateQueries({ queryKey: queryKeys.deviationTracker.capas.detail(capaId) });
    qc.invalidateQueries({ queryKey: queryKeys.deviationTracker.capas.signatures(capaId) });
    qc.invalidateQueries({ queryKey: queryKeys.deviationTracker.capas.all() });
    refreshDvtHistory("dvt_capa", capaId);
  }

  function invalidateActions() {
    qc.invalidateQueries({ queryKey: queryKeys.deviationTracker.capas.actions(capaId) });
    refreshDvtHistory("dvt_capa", capaId);
  }

  const transition = useMutation({
    mutationFn: (vars: {
      target: CapaState;
      reason?: string;
      pin?: string;
      signature_image?: string;
    }) => transitionCapa(capaId, vars),
    onSuccess: (_data, vars) => {
      setSigningTarget(null);
      setCancelOpen(false);
      setActionError(null);
      toast(`Moved to ${CAPA_STATE_LABELS[vars.target]}`);
      invalidate();
    },
    // Signing/cancel errors render inside their dialog; anything else here.
    onError: (err) => {
      if (!signingTarget && !cancelOpen) setActionError(errorMessage(err));
    },
  });

  const updateMain = useMutation({
    mutationFn: (payload: Parameters<typeof updateCapa>[1]) => updateCapa(capaId, payload),
    onSuccess: () => {
      setEditError(null);
      toast("Saved");
      invalidate();
    },
    onError: (err) => setEditError(errorMessage(err)),
  });

  const updateEffectiveness = useMutation({
    mutationFn: (comments: string) =>
      updateCapa(capaId, { effectiveness_comments: comments || null }),
    onSuccess: () => {
      setEffectivenessError(null);
      toast("Saved");
      invalidate();
    },
    onError: (err) => setEffectivenessError(errorMessage(err)),
  });

  const createAction = useMutation({
    mutationFn: () =>
      createCapaAction(capaId, {
        description: newActionDescription.trim(),
        owner_id: newActionOwnerId || null,
        due_date: newActionDueDate || null,
      }),
    onSuccess: () => {
      setNewActionDescription("");
      setNewActionOwnerId("");
      setNewActionDueDate("");
      setShowNewAction(false);
      setActionsError(null);
      toast("Action added");
      invalidateActions();
    },
    onError: (err) => setActionsError(errorMessage(err)),
  });

  const updateAction = useMutation({
    mutationFn: (vars: { actionId: string; state: CapaActionState }) =>
      updateCapaAction(capaId, vars.actionId, { state: vars.state }),
    onMutate: (vars) => setBusyActionId(vars.actionId),
    onSuccess: () => {
      setBusyActionId(null);
      setActionsError(null);
      toast("Saved");
      invalidateActions();
    },
    onError: (err) => {
      setActionsError(errorMessage(err));
      setBusyActionId(null);
    },
  });

  function moveUnsigned(target: CapaState) {
    setActionError(null);
    transition.mutate({ target });
  }

  async function handleViewPdf() {
    if (pdfLoading) return;
    setPdfLoading(true);
    try {
      const blob = await fetchCapaPdf(capaId);
      window.open(URL.createObjectURL(blob), "_blank", "noopener");
    } finally {
      setPdfLoading(false);
    }
  }

  if (isNotFound(loadError)) {
    return <RecordNotFound listHref="/deviation_tracker/capas" listLabel="CAPAs" what="CAPA" />;
  }
  if (loadError) {
    return <p className="p-6 text-sm text-destructive">{errorMessage(loadError)}</p>;
  }
  if (isLoading || !capa) {
    return <p className="p-6 text-sm text-muted-foreground">Loading CAPA…</p>;
  }

  const canManage = perms.has("capa_manage");
  const canClose = perms.has("capa_close");
  const isTerminal = CAPA_TERMINAL_STATES.includes(capa.state);
  // Legacy's "Days to Completion": days left to the target date (negative
  // once past it) while the work is still open.
  const daysToCompletion =
    capa.target_completion_date && !["completed", "verified", "closed", "cancelled"].includes(capa.state)
      ? Math.round((Date.parse(capa.target_completion_date) - Date.parse(today)) / 86_400_000)
      : null;
  const actionsLocked = CAPA_ACTIONS_LOCKED_STATES.includes(capa.state);
  const canUpdateAction = (canManage || perms.has("capa_action_update")) && !actionsLocked;
  // The same guards the API runs (domain/state_machine.py), checked before
  // any dialog opens so a button that can't succeed says why (CB-29).
  const approveBlocker =
    currentUserId && capa.raised_by_id === currentUserId
      ? "You raised this CAPA, so another user must approve it."
      : null;
  const openActions = actions.filter((a) => a.state !== "completed").length;
  const completeBlocker = !capa.corrective_action?.trim()
    ? "Record the corrective action first."
    : openActions > 0
      ? `${openActions} CAPA action${openActions === 1 ? " is" : "s are"} not completed yet.`
      : null;
  const verifyBlocker = !capa.effectiveness_comments?.trim()
    ? "Record the effectiveness check comments first."
    : null;

  return (
    <div className="flex flex-col h-full">
      <div className="flex flex-wrap items-center justify-between gap-2 px-5 py-3.5 border-b border-border bg-card/50 shrink-0">
        <div className="min-w-0">
          <p className="text-[11px] text-muted-foreground">
            <button
              onClick={() => router.push("/deviation_tracker/capas")}
              className="hover:text-foreground hover:underline"
            >
              Deviation Tracker
            </button>
            {" / "}
            <button
              onClick={() => router.push("/deviation_tracker/capas")}
              className="hover:text-foreground hover:underline"
            >
              CAPAs
            </button>
            {" / "}
            {capa.capa_number}
          </p>
          <div className="flex items-center gap-2">
            <h1 className="text-base font-semibold text-foreground leading-tight">
              {capa.capa_number}
            </h1>
            <StatusBadge status={capa.state} label={CAPA_STATE_LABELS[capa.state]} />
          </div>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {capa.state === "draft" && canManage && (
            <button
              onClick={() => {
                transition.reset();
                setSigningTarget("approved");
              }}
              disabled={!!approveBlocker}
              title={approveBlocker ?? undefined}
              className="rounded-lg bg-primary px-3 py-1.5 text-xs font-medium text-primary-foreground hover:bg-primary/90 disabled:opacity-50 disabled:cursor-not-allowed transition-colors"
            >
              Approve
            </button>
          )}
          {capa.state === "approved" && canManage && (
            <button
              onClick={() => moveUnsigned("in_progress")}
              disabled={transition.isPending}
              className="rounded-lg bg-primary px-3 py-1.5 text-xs font-medium text-primary-foreground hover:bg-primary/90 transition-colors"
            >
              Start Implementation
            </button>
          )}
          {capa.state === "in_progress" && canManage && (
            <button
              onClick={() => moveUnsigned("completed")}
              disabled={!!completeBlocker || transition.isPending}
              title={completeBlocker ?? undefined}
              className="rounded-lg bg-primary px-3 py-1.5 text-xs font-medium text-primary-foreground hover:bg-primary/90 disabled:opacity-50 disabled:cursor-not-allowed transition-colors"
            >
              Mark Completed
            </button>
          )}
          {capa.state === "completed" && canManage && (
            <button
              onClick={() => setSigningTarget("verified")}
              disabled={!!verifyBlocker}
              title={verifyBlocker ?? undefined}
              className="rounded-lg bg-primary px-3 py-1.5 text-xs font-medium text-primary-foreground hover:bg-primary/90 disabled:opacity-50 disabled:cursor-not-allowed transition-colors"
            >
              Verify Effectiveness
            </button>
          )}
          {capa.state === "verified" && canClose && (
            <button
              onClick={() => setSigningTarget("closed")}
              className="rounded-lg bg-primary px-3 py-1.5 text-xs font-medium text-primary-foreground hover:bg-primary/90 transition-colors"
            >
              Close CAPA
            </button>
          )}
          {!isTerminal && canManage && (
            <button
              onClick={() => {
                transition.reset();
                setCancelOpen(true);
              }}
              className="rounded-lg border border-destructive/40 px-3 py-1.5 text-xs font-medium text-destructive hover:bg-destructive/5 transition-colors"
            >
              Cancel
            </button>
          )}
          <button
            onClick={handleViewPdf}
            disabled={pdfLoading}
            className="inline-flex items-center gap-1.5 rounded-lg border border-border px-3 py-1.5 text-xs font-medium text-foreground hover:bg-muted/50 disabled:opacity-60 transition-colors"
          >
            {pdfLoading ? <Loader2 className="size-3.5 animate-spin" /> : <Printer className="size-3.5" />}
            Print
          </button>
          <RecordPager
            scope={CAPA_PAGER_SCOPE}
            id={capaId}
            fetchPage={fetchCapaPagerPage}
            hrefFor={(rid) => `/deviation_tracker/capas/${rid}`}
          />
        </div>
      </div>

      <div className="flex-1 overflow-auto px-4 py-5 flex flex-col gap-5 max-w-5xl mx-auto w-full">
        {actionError && (
          <div className="flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
            <AlertCircle className="size-4 shrink-0" />
            {actionError}
          </div>
        )}

        <SectionCard title="CAPA Details">
          <div className="py-4 grid grid-cols-1 sm:grid-cols-2 gap-4 text-sm">
            <div className="sm:col-span-2">
              <p className="text-xs text-muted-foreground">Problem Description</p>
              <p className="text-foreground whitespace-pre-wrap break-words">{capa.problem_description}</p>
            </div>
            <div>
              <p className="text-xs text-muted-foreground">Source Deviation</p>
              <button
                onClick={() => router.push(`/deviation_tracker/deviations/${capa.deviation_id}`)}
                className="text-primary hover:underline"
              >
                {deviation?.deviation_number ?? capa.deviation_id}
              </button>
            </div>
            <div>
              <p className="text-xs text-muted-foreground">Study</p>
              <p className="text-foreground">{capa.study_label ?? "—"}</p>
            </div>
            <div>
              <p className="text-xs text-muted-foreground">Deviation Severity</p>
              <p className="text-foreground">
                {capa.deviation_severity ? DEVIATION_SEVERITY_LABELS[capa.deviation_severity] : "—"}
              </p>
            </div>
            <div>
              <p className="text-xs text-muted-foreground">CAPA Type</p>
              <p className="text-foreground">{CAPA_TYPE_LABELS[capa.capa_type]}</p>
            </div>
            <div>
              <p className="text-xs text-muted-foreground">Priority</p>
              <p className="text-foreground">{CAPA_PRIORITY_LABELS[capa.priority]}</p>
            </div>
            <div>
              <p className="text-xs text-muted-foreground">Owner</p>
              <p className="text-foreground">{userName(capa.owner_id)}</p>
            </div>
            <div>
              <p className="text-xs text-muted-foreground">Root Cause Method</p>
              <p className="text-foreground">
                {capa.root_cause_method ? ROOT_CAUSE_METHOD_LABELS[capa.root_cause_method] : "—"}
              </p>
            </div>
            <div>
              <p className="text-xs text-muted-foreground">Target Completion</p>
              <p className="flex items-center gap-1.5 text-foreground">
                {capa.target_completion_date ? formatDate(capa.target_completion_date) : "—"}
                <OverdueBadge due={capa.target_completion_date} open={!isTerminal} />
              </p>
            </div>
            {daysToCompletion !== null && (
              <div>
                <p className="text-xs text-muted-foreground">Days to Completion</p>
                <p
                  className={
                    daysToCompletion < 0
                      ? "text-destructive font-medium tabular-nums"
                      : "text-foreground tabular-nums"
                  }
                >
                  {daysToCompletion}
                </p>
              </div>
            )}
            <div>
              <p className="text-xs text-muted-foreground">Actual Completion</p>
              <p className="text-foreground">
                {capa.actual_completion_date ? formatDate(capa.actual_completion_date) : "—"}
              </p>
            </div>
            <div>
              <p className="text-xs text-muted-foreground">Effectiveness Check Date</p>
              <p className="text-foreground">
                {capa.effectiveness_check_date ? formatDate(capa.effectiveness_check_date) : "—"}
              </p>
            </div>
            <div>
              <p className="text-xs text-muted-foreground">Effectiveness Verified</p>
              <p className="text-foreground">{capa.effectiveness_verified ? "Yes" : "No"}</p>
            </div>
            {capa.root_cause_summary && (
              <div className="sm:col-span-2">
                <p className="text-xs text-muted-foreground">Root Cause Summary</p>
                <p className="text-foreground whitespace-pre-wrap break-words">{capa.root_cause_summary}</p>
              </div>
            )}
            {capa.impact_assessment && (
              <div className="sm:col-span-2">
                <p className="text-xs text-muted-foreground">Impact Assessment</p>
                <p className="text-foreground whitespace-pre-wrap break-words">{capa.impact_assessment}</p>
              </div>
            )}
            {capa.corrective_action && (
              <div className="sm:col-span-2">
                <p className="text-xs text-muted-foreground">Corrective Action</p>
                <p className="text-foreground whitespace-pre-wrap break-words">{capa.corrective_action}</p>
              </div>
            )}
            {capa.preventive_action && (
              <div className="sm:col-span-2">
                <p className="text-xs text-muted-foreground">Preventive Action</p>
                <p className="text-foreground whitespace-pre-wrap break-words">{capa.preventive_action}</p>
              </div>
            )}
            {capa.effectiveness_comments && (
              <div className="sm:col-span-2">
                <p className="text-xs text-muted-foreground">Effectiveness Comments</p>
                <p className="text-foreground whitespace-pre-wrap break-words">{capa.effectiveness_comments}</p>
              </div>
            )}
            {capa.state === "cancelled" && (
              <div className="sm:col-span-2">
                <p className="text-xs text-muted-foreground">Cancellation Reason</p>
                <p className="text-foreground">{capa.cancelled_reason || "—"}</p>
              </div>
            )}
          </div>
        </SectionCard>

        {!isTerminal && canManage && (
          <CapaEditor
            key={`capa-editor-${capa.id}`}
            initialCapaType={capa.capa_type}
            initialRootCauseMethod={capa.root_cause_method ?? ""}
            initialRootCauseSummary={capa.root_cause_summary ?? ""}
            initialImpactAssessment={capa.impact_assessment ?? ""}
            initialCorrectiveAction={capa.corrective_action ?? ""}
            initialPreventiveAction={capa.preventive_action ?? ""}
            initialOwnerId={capa.owner_id ?? ""}
            initialPriority={capa.priority}
            initialTargetCompletionDate={capa.target_completion_date ?? ""}
            users={users}
            today={today}
            saving={updateMain.isPending}
            error={editError}
            onSave={(payload) => updateMain.mutate(payload)}
          />
        )}

        {capa.state === "completed" && canManage && (
          <EffectivenessEditor
            key={`effectiveness-${capa.id}`}
            initial={capa.effectiveness_comments ?? ""}
            saving={updateEffectiveness.isPending}
            error={effectivenessError}
            onSave={(comments) => updateEffectiveness.mutate(comments)}
          />
        )}

        <SectionCard
          title="CAPA Actions"
          action={
            canManage &&
            !actionsLocked &&
            !showNewAction && (
              <button
                onClick={() => setShowNewAction(true)}
                className="flex items-center gap-1 rounded-md border border-border px-2 py-1 text-xs font-medium text-foreground hover:bg-muted/50 transition-colors"
              >
                <Plus className="size-3.5" />
                New Action
              </button>
            )
          }
        >
          <div className="py-3 flex flex-col gap-3">
            {actionsError && (
              <div className="flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-3 py-2 text-xs text-destructive">
                <AlertCircle className="size-3.5 shrink-0" />
                {actionsError}
              </div>
            )}

            {showNewAction && (
              <div className="rounded-lg border border-border p-3 flex flex-col gap-2">
                <input
                  type="text"
                  aria-label="Action description"
                  value={newActionDescription}
                  maxLength={DVT_TEXT_MAX}
                  onChange={(e) => setNewActionDescription(e.target.value)}
                  placeholder="Describe this action…"
                  className="rounded-lg border border-border bg-background px-3 py-2 text-sm text-foreground placeholder:text-muted-foreground focus:outline-none focus:ring-1 focus:ring-primary"
                />
                <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
                  <SearchableSelect
                    value={newActionOwnerId}
                    onChange={setNewActionOwnerId}
                    options={[
                      { value: "", label: "Unassigned" },
                      ...users.map((u) => ({ value: u.id, label: u.full_name ?? u.email })),
                    ]}
                    placeholder="Owner"
                  />
                  <input
                    type="date"
                    aria-label="Due date"
                    value={newActionDueDate}
                    onChange={(e) => setNewActionDueDate(e.target.value)}
                    className="rounded-lg border border-border bg-background px-3 py-2 text-sm text-foreground h-9"
                  />
                </div>
                <div className="flex justify-end gap-2">
                  <button
                    type="button"
                    onClick={() => {
                      setShowNewAction(false);
                      setNewActionDescription("");
                      setNewActionOwnerId("");
                      setNewActionDueDate("");
                      setActionsError(null);
                    }}
                    className="rounded-lg border border-border px-3 py-1.5 text-xs font-medium text-foreground hover:bg-muted/50 transition-colors"
                  >
                    Cancel
                  </button>
                  <button
                    type="button"
                    disabled={!newActionDescription.trim() || createAction.isPending}
                    title={!newActionDescription.trim() ? "Describe the action first" : undefined}
                    onClick={() => createAction.mutate()}
                    className="flex items-center gap-1.5 rounded-lg bg-primary px-3 py-1.5 text-xs font-medium text-primary-foreground hover:bg-primary/90 disabled:opacity-60 transition-colors"
                  >
                    {createAction.isPending && <Loader2 className="size-3.5 animate-spin" />}
                    Add
                  </button>
                </div>
              </div>
            )}

            {actions.length === 0 ? (
              <p className="py-2 text-sm text-muted-foreground">No CAPA actions yet.</p>
            ) : (
              <div className="flex flex-col divide-y divide-border">
                {actions.map((a) => {
                  const busy = busyActionId === a.id && updateAction.isPending;
                  return (
                    <div key={a.id} className="flex items-center gap-3 py-2.5">
                      <div className="flex-1 min-w-0">
                        <p className="text-sm text-foreground truncate" title={a.description}>
                          {a.description}
                        </p>
                        <p className="flex items-center gap-1.5 text-xs text-muted-foreground">
                          {userName(a.owner_id)}
                          {a.due_date ? ` · Due ${formatDate(a.due_date)}` : ""}
                          <OverdueBadge due={a.due_date} open={a.state !== "completed"} />
                        </p>
                      </div>
                      {canUpdateAction ? (
                        <select
                          aria-label="Action state"
                          value={a.state}
                          disabled={busy}
                          onChange={(e) =>
                            updateAction.mutate({
                              actionId: a.id,
                              state: e.target.value as CapaActionState,
                            })
                          }
                          className="rounded-md border border-border bg-background px-2 py-1 text-xs text-foreground h-7 disabled:opacity-50"
                        >
                          {Object.entries(CAPA_ACTION_STATE_LABELS).map(([value, label]) => (
                            <option key={value} value={value}>
                              {label}
                            </option>
                          ))}
                        </select>
                      ) : (
                        <StatusBadge status={a.state} label={CAPA_ACTION_STATE_LABELS[a.state]} />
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
                      {formatDateTime(s.signed_at)}
                      {s.reason ? ` — ${s.reason}` : ""}
                    </p>
                  </div>
                  {s.signature_image_base64 && (
                    // eslint-disable-next-line @next/next/no-img-element -- base64 data URI, next/image doesn't apply
                    <img
                      src={s.signature_image_base64}
                      alt="Signature"
                      className="h-10 rounded border border-border bg-background"
                    />
                  )}
                </div>
              ))}
            </div>
          </SectionCard>
        )}

        <div className="rounded-xl border border-border bg-card px-4 py-3">
          <Attachments resModel={ENTITY_TYPE} resId={capa.id} />
        </div>

        <SectionCard title="History">
          <div className="py-4">
            <Chatter resModel={ENTITY_TYPE} resId={capa.id} />
          </div>
        </SectionCard>
      </div>

      {cancelOpen && (
        <ReasonDialog
          title={`Cancel ${capa.capa_number}`}
          message="A cancelled CAPA is final and can no longer be edited. The reason is kept in the audit trail."
          confirmLabel="Cancel CAPA"
          pending={transition.isPending}
          error={transition.error}
          onCancel={() => {
            transition.reset();
            setCancelOpen(false);
          }}
          onConfirm={(reason) => transition.mutate({ target: "cancelled", reason })}
        />
      )}

      {signingTarget && SIGN_CONFIG[signingTarget] && (
        <SignatureConfirmDialog
          credential="pin"
          checkRecord={{ module: "deviation_tracker", entity: "capas", recordId: capa.id }}
          title={SIGN_CONFIG[signingTarget].title}
          attestationText={SIGN_CONFIG[signingTarget].attestationText}
          reasonLabel="Reason"
          reasonRequired={SIGN_CONFIG[signingTarget].reasonRequired}
          requireSignatureImage={SIGN_CONFIG[signingTarget].image}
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
    </div>
  );
}
