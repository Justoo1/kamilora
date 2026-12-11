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
  refreshHistory,
  QADM_LIMITS,
  CAPA_STATE_LABELS,
  CAPA_SOURCE_TYPE_LABELS,
  ROOT_CAUSE_METHOD_LABELS,
  CAPA_EFFECTIVENESS_OUTCOME_LABELS,
  CAPA_ACTION_STATE_LABELS,
  type CapaResponse,
  type CapaState,
  type CapaUpdateInput,
  type RootCauseMethod,
  type CapaEffectivenessOutcome,
  type CapaActionState,
  CAPA_PAGER_SCOPE,
  fetchCapaPagerPage,
} from "@/lib/qadm";
import {
  clearField,
  fieldErrorsFrom,
  formErrorFrom,
  isNotFound,
  type FieldErrors,
} from "@/lib/api-errors";
import { todayIsoInZone } from "@/lib/format";
import { queryKeys } from "@/lib/query-keys";
import { toast } from "@/lib/toast";
import { useAppPermissions } from "@/lib/use-app-permissions";
import { useUnsavedChanges } from "@/lib/use-unsaved-changes";
import { useAuth } from "@/context/auth-context";
import { useSettings } from "@/context/settings-context";

import { Chatter } from "@/components/shared/Chatter/Chatter";
import { LinkedDocuments } from "@/components/shared/LinkedDocuments";
import { OverdueBadge } from "@/components/shared/OverdueBadge";
import { RecordNotFound } from "@/components/shared/RecordNotFound";
import { RecordPager } from "@/components/shared/RecordPager";
import { SearchableSelect } from "@/components/shared/SearchableSelect";
import { SignatureConfirmDialog } from "@/components/shared/SignatureConfirmDialog";
import { QadmDetailHeader } from "./QadmDetailHeader";
import { ReasonDialog } from "./ReasonDialog";
import { StatusBadge } from "./StatusBadge";
import { useQadmUsers, useTransitionGuards } from "./qadm-hooks";
import { AiDraftButton } from "@/components/shared/AiDraftButton";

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

const inputClass =
  "w-full rounded-lg border border-border bg-background px-3 py-2 text-sm text-foreground focus:outline-none focus:ring-1 focus:ring-primary";
const primary =
  "rounded-lg bg-primary px-3 py-1.5 text-xs font-medium text-primary-foreground hover:bg-primary/90 disabled:opacity-40 disabled:cursor-not-allowed transition-colors";
const outline =
  "rounded-lg border border-border px-3 py-1.5 text-xs font-medium text-foreground hover:bg-muted/50 disabled:opacity-40 disabled:cursor-not-allowed transition-colors";

// Forward lifecycle order (excludes "cancelled", which is reachable from any
// non-terminal state) — used only to gate which sections are still editable.
// The API enforces the same map (services/capa.py::_CAPA_EDITABLE_UNTIL).
const FORWARD_ORDER: CapaState[] = [
  "draft",
  "investigation",
  "action_planning",
  "implementation",
  "pending_effectiveness_check",
  "closed",
];

/** `datetime-local` value in the company time zone for an ISO timestamp. */
function toLocalInput(iso: string, timezone: string): string {
  const parts = new Intl.DateTimeFormat("en-CA", {
    timeZone: timezone,
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    hourCycle: "h23",
  }).formatToParts(new Date(iso));
  const p: Record<string, string> = {};
  for (const part of parts) p[part.type] = part.value;
  return `${p.year}-${p.month}-${p.day}T${p.hour}:${p.minute}`;
}

interface Draft {
  problemDescription: string;
  rootCauseMethod: RootCauseMethod | "";
  rootCauseSummary: string;
  correctiveActionPlan: string;
  preventiveActionPlan: string;
  ownerId: string;
  dueDate: string;
  implementationNotes: string;
  implementedAt: string;
  effectivenessCheckDueDate: string;
  effectivenessOutcome: CapaEffectivenessOutcome | "";
  effectivenessNotes: string;
}

function draftFrom(capa: CapaResponse, timezone: string): Draft {
  return {
    problemDescription: capa.problem_description,
    rootCauseMethod: capa.root_cause_method ?? "",
    rootCauseSummary: capa.root_cause_summary ?? "",
    correctiveActionPlan: capa.corrective_action_plan ?? "",
    preventiveActionPlan: capa.preventive_action_plan ?? "",
    ownerId: capa.owner_id ?? "",
    dueDate: capa.due_date ?? "",
    implementationNotes: capa.implementation_notes ?? "",
    implementedAt: capa.implemented_at ? toLocalInput(capa.implemented_at, timezone) : "",
    effectivenessCheckDueDate: capa.effectiveness_check_due_date ?? "",
    effectivenessOutcome: capa.effectiveness_check_outcome ?? "",
    effectivenessNotes: capa.effectiveness_check_notes ?? "",
  };
}

type Section = "problem" | "rootCause" | "actionPlan" | "implementation" | "effectiveness";

const SECTION_FIELDS: Record<Section, (keyof Draft)[]> = {
  problem: ["problemDescription"],
  rootCause: ["rootCauseMethod", "rootCauseSummary"],
  actionPlan: ["correctiveActionPlan", "preventiveActionPlan", "ownerId", "dueDate"],
  implementation: ["implementationNotes", "implementedAt", "effectivenessCheckDueDate"],
  effectiveness: ["effectivenessOutcome", "effectivenessNotes"],
};

export function CapaDetailContent({ capaId }: { capaId: string }) {
  const router = useRouter();
  const qc = useQueryClient();
  const perms = useAppPermissions("qadm");
  const { state: authState } = useAuth();
  const { settings, formatDate, formatDateTime } = useSettings();
  const currentUserId = authState.status === "authenticated" ? authState.user.id : null;
  const { userName, options: userOptions } = useQadmUsers();
  const today = todayIsoInZone(settings.timezone);

  const [signingTarget, setSigningTarget] = useState<CapaState | null>(null);
  const [reasonTarget, setReasonTarget] = useState<CapaState | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [fieldErrors, setFieldErrors] = useState<FieldErrors>({});
  const [pdfLoading, setPdfLoading] = useState(false);

  const [draft, setDraft] = useState<Draft | null>(null);
  const [baseline, setBaseline] = useState<Draft | null>(null);
  const [hydratedFrom, setHydratedFrom] = useState<string | null>(null);
  const [savedSection, setSavedSection] = useState<Section | null>(null);

  const [newActionDescription, setNewActionDescription] = useState("");
  const [newActionOwnerId, setNewActionOwnerId] = useState("");
  const [newActionDueDate, setNewActionDueDate] = useState("");
  const [showNewAction, setShowNewAction] = useState(false);
  const [newActionErrors, setNewActionErrors] = useState<FieldErrors>({});

  const { data: capa, isLoading, error } = useQuery({
    queryKey: queryKeys.qadm.capas.detail(capaId),
    queryFn: () => getCapa(capaId),
    staleTime: 0,
    retry: (count, err) => !isNotFound(err) && count < 2,
  });

  const { data: actions = [] } = useQuery({
    queryKey: queryKeys.qadm.capas.actions(capaId),
    queryFn: () => listCapaActions(capaId),
    enabled: !!capa,
  });

  const { data: signatures = [] } = useQuery({
    queryKey: queryKeys.qadm.capas.signatures(capaId),
    queryFn: () => getCapaSignatures(capaId),
    enabled: !!capa,
  });

  const { blocked } = useTransitionGuards(
    "capas",
    capaId,
    queryKeys.qadm.capas.transitions(capaId),
    { enabled: !!capa },
  );

  // Re-seed the edit state whenever the server record changes (including
  // right after a save's refetch) — per-section "edit then Save". A section
  // the user is still editing keeps its edits; the others take the server's
  // values.
  const serverDraft = useMemo(
    () => (capa ? draftFrom(capa, settings.timezone) : null),
    [capa, settings.timezone],
  );
  const stamp = capa ? `${capa.id}:${capa.updated_at}` : null;
  const dirtyAgainst = (d: Draft | null, base: Draft | null, section: Section) =>
    !!d && !!base && SECTION_FIELDS[section].some((k) => d[k] !== base[k]);
  if (capa && serverDraft && hydratedFrom !== stamp) {
    setHydratedFrom(stamp);
    const next: Draft = { ...serverDraft };
    if (draft && baseline && draft !== baseline) {
      for (const section of Object.keys(SECTION_FIELDS) as Section[]) {
        if (dirtyAgainst(draft, baseline, section) && section !== savedSection) {
          for (const key of SECTION_FIELDS[section]) {
            (next as unknown as Record<string, unknown>)[key] = draft[key];
          }
        }
      }
    }
    setDraft(next);
    setBaseline(serverDraft);
  }

  const sectionDirty = (section: Section) => dirtyAgainst(draft, baseline, section);
  const anyDirty =
    (Object.keys(SECTION_FIELDS) as Section[]).some(sectionDirty) ||
    (showNewAction && newActionDescription.trim() !== "");
  const { guard, dialog: unsavedDialog } = useUnsavedChanges(anyDirty);

  function set<K extends keyof Draft>(key: K, value: Draft[K], apiField: string) {
    setDraft((d) => (d ? { ...d, [key]: value } : d));
    setFieldErrors((e) => clearField(e, apiField));
  }

  function invalidate() {
    qc.invalidateQueries({ queryKey: queryKeys.qadm.capas.detail(capaId) });
    qc.invalidateQueries({ queryKey: queryKeys.qadm.capas.signatures(capaId) });
    qc.invalidateQueries({ queryKey: queryKeys.qadm.capas.actions(capaId) });
    qc.invalidateQueries({ queryKey: queryKeys.qadm.capas.transitions(capaId) });
    qc.invalidateQueries({ queryKey: queryKeys.qadm.capas.all() });
    refreshHistory("qadm_capa", capaId);
  }

  const save = useMutation({
    mutationFn: (vars: CapaUpdateInput & { __section: Section }) => {
      const fields: CapaUpdateInput & { __section?: Section } = { ...vars };
      delete fields.__section;
      return updateCapa(capaId, fields);
    },
    onSuccess: (_data, vars) => {
      setSavedSection(vars.__section);
      setActionError(null);
      setFieldErrors({});
      invalidate();
      toast("Saved");
    },
    onError: (err) => {
      setFieldErrors(fieldErrorsFrom(err));
      setActionError(formErrorFrom(err));
    },
  });

  const transition = useMutation({
    mutationFn: (vars: { target: CapaState; reason?: string; pin?: string }) =>
      transitionCapa(capaId, vars),
    onSuccess: (_data, vars) => {
      setSigningTarget(null);
      setReasonTarget(null);
      setActionError(null);
      invalidate();
      toast(`Moved to ${CAPA_STATE_LABELS[vars.target]}`);
    },
    onError: (err) => {
      if (!signingTarget && !reasonTarget) setActionError(formErrorFrom(err));
    },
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
      setNewActionErrors({});
      setShowNewAction(false);
      invalidate();
      toast("Action added");
    },
    onError: (err) => setNewActionErrors({ ...fieldErrorsFrom(err), _form: formErrorFrom(err) ?? "" }),
  });

  const [busyActionId, setBusyActionId] = useState<string | null>(null);
  const updateAction = useMutation({
    mutationFn: (vars: { actionId: string; state: CapaActionState }) =>
      updateCapaAction(capaId, vars.actionId, { state: vars.state }),
    onMutate: (vars) => setBusyActionId(vars.actionId),
    onSuccess: () => {
      setBusyActionId(null);
      invalidate();
      toast("Saved");
    },
    onError: (err) => {
      setBusyActionId(null);
      setActionError(formErrorFrom(err));
    },
  });

  function moveUnsigned(target: CapaState, requiresReason: boolean) {
    setActionError(null);
    transition.reset();
    if (requiresReason) setReasonTarget(target);
    else transition.mutate({ target });
  }

  async function handleViewPdf() {
    if (pdfLoading) return;
    setPdfLoading(true);
    try {
      const blob = await fetchCapaPdf(capaId);
      window.open(URL.createObjectURL(blob), "_blank", "noopener");
    } catch (err) {
      setActionError(formErrorFrom(err, "Couldn't open the PDF."));
    } finally {
      setPdfLoading(false);
    }
  }

  if (isNotFound(error)) {
    return <RecordNotFound listHref="/qadm/capas" listLabel="CAPA" what="CAPA" />;
  }
  if (isLoading || !capa || !draft) {
    return <p className="p-6 text-sm text-muted-foreground">Loading CAPA…</p>;
  }

  const canManage = perms.has("capa_manage");
  const canClose = perms.has("capa_close");
  const isTerminal = capa.state === "closed" || capa.state === "cancelled";
  const stageIndex = FORWARD_ORDER.indexOf(capa.state);
  const until = (state: CapaState) =>
    canManage && !isTerminal && stageIndex <= FORWARD_ORDER.indexOf(state);

  const canEditProblem = until("investigation");
  const canEditRootCause = until("action_planning");
  const canEditActionPlan = until("implementation");
  const canEditImplementation = until("pending_effectiveness_check");
  const canEditEffectiveness = canManage && capa.state === "pending_effectiveness_check";

  // Client-side mirrors of the API's date rules (CB-01/02), so the error
  // shows under the field before a round-trip.
  const implementedDate = draft.implementedAt ? draft.implementedAt.slice(0, 10) : "";
  const implementationError =
    implementedDate && implementedDate > today
      ? "Implemented at can't be in the future."
      : implementedDate &&
          draft.effectivenessCheckDueDate &&
          draft.effectivenessCheckDueDate < implementedDate
        ? "Effectiveness check due date must be on or after Implemented at."
        : null;
  const dueInPast =
    !!draft.dueDate && draft.dueDate !== serverDraft?.dueDate && draft.dueDate < today;

  // A pending section edit would be lost, or not be part of what the guard
  // checks — save first.
  const unsavedNote = anyDirty ? "Save your changes first." : null;
  const guardTitle = (target: CapaState) => unsavedNote ?? blocked(target) ?? undefined;
  const guardDisabled = (target: CapaState) =>
    !!unsavedNote || !!blocked(target) || transition.isPending;

  const saveButton = (section: Section, payload: () => CapaUpdateInput, extraBlock?: string | null) => (
    <button
      type="button"
      disabled={save.isPending || !sectionDirty(section) || !!extraBlock}
      title={
        extraBlock ?? (!sectionDirty(section) ? "Nothing to save — no changes yet." : undefined)
      }
      onClick={() => save.mutate({ ...payload(), __section: section })}
      className="rounded-md border border-border px-2 py-1 text-xs font-medium text-foreground hover:bg-muted/50 disabled:opacity-50 transition-colors"
    >
      {save.isPending && save.variables?.__section === section ? "Saving…" : "Save"}
    </button>
  );

  const sourceHref =
    capa.source_type === "audit_finding"
      ? `/qadm/findings/${capa.source_id}`
      : `/qadm/deviations/${capa.source_id}`;

  return (
    <div className="flex flex-col h-full">
      <QadmDetailHeader
        pager={
          <RecordPager
            scope={CAPA_PAGER_SCOPE}
            id={capaId}
            fetchPage={fetchCapaPagerPage}
            hrefFor={(cid) => `/qadm/capas/${cid}`}
          />
        }
        crumbs={[
          { label: "QADM", href: "/qadm" },
          { label: "CAPA", href: "/qadm/capas" },
        ]}
        title={capa.capa_number}
        badges={
          <>
            <StatusBadge status={capa.state} label={CAPA_STATE_LABELS[capa.state]} />
            <OverdueBadge due={capa.due_date} open={!isTerminal} />
          </>
        }
        actions={
          <>
            {capa.state === "draft" && canManage && (
              <button
                onClick={() => moveUnsigned("investigation", false)}
                disabled={guardDisabled("investigation")}
                title={guardTitle("investigation")}
                className={primary}
              >
                Start Investigation
              </button>
            )}
            {capa.state === "investigation" && canManage && (
              <button
                onClick={() => moveUnsigned("action_planning", false)}
                disabled={guardDisabled("action_planning")}
                title={guardTitle("action_planning")}
                className={primary}
              >
                Move to Action Planning
              </button>
            )}
            {capa.state === "action_planning" && canManage && (
              <button
                onClick={() => moveUnsigned("implementation", false)}
                disabled={guardDisabled("implementation")}
                title={guardTitle("implementation")}
                className={primary}
              >
                Start Implementation
              </button>
            )}
            {capa.state === "implementation" && canManage && (
              <button
                onClick={() => moveUnsigned("pending_effectiveness_check", false)}
                disabled={guardDisabled("pending_effectiveness_check")}
                title={guardTitle("pending_effectiveness_check")}
                className={primary}
              >
                Submit for Effectiveness Check
              </button>
            )}
            {capa.state === "pending_effectiveness_check" && canManage && (
              <button
                onClick={() => moveUnsigned("action_planning", true)}
                disabled={guardDisabled("action_planning")}
                title={guardTitle("action_planning")}
                className={outline}
              >
                Reopen
              </button>
            )}
            {capa.state === "pending_effectiveness_check" && canClose && (
              <button
                onClick={() => {
                  transition.reset();
                  setSigningTarget("closed");
                }}
                disabled={guardDisabled("closed")}
                title={guardTitle("closed")}
                className={primary}
              >
                Close CAPA
              </button>
            )}
            {!isTerminal && canManage && (
              <button
                onClick={() => moveUnsigned("cancelled", true)}
                disabled={!!blocked("cancelled") || transition.isPending}
                title={blocked("cancelled") ?? undefined}
                className="rounded-lg border border-destructive/40 px-3 py-1.5 text-xs font-medium text-destructive hover:bg-destructive/5 disabled:opacity-40 transition-colors"
              >
                Cancel CAPA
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

        <SectionCard title="Source">
          <div className="py-4 grid grid-cols-1 sm:grid-cols-3 gap-4 text-sm">
            <div>
              <p className="text-xs text-muted-foreground">Source Type</p>
              <p className="text-foreground">{CAPA_SOURCE_TYPE_LABELS[capa.source_type]}</p>
            </div>
            {capa.source_id &&
              (capa.source_type === "audit_finding" || capa.source_type === "deviation") && (
                <div>
                  <p className="text-xs text-muted-foreground">Source Record</p>
                  <button
                    type="button"
                    onClick={() => guard(() => router.push(sourceHref))}
                    className="text-primary hover:underline text-left"
                  >
                    View {capa.source_type === "audit_finding" ? "Finding" : "Deviation"} →
                  </button>
                </div>
              )}
            {capa.state === "cancelled" && (
              <div className="sm:col-span-3">
                <p className="text-xs text-muted-foreground">Cancellation reason</p>
                <p className="text-foreground">{capa.cancelled_reason || "—"}</p>
              </div>
            )}
          </div>
        </SectionCard>

        <SectionCard
          title="Problem Description"
          action={
            canEditProblem &&
            saveButton("problem", () => ({ problem_description: draft.problemDescription.trim() }),
              !draft.problemDescription.trim() ? "Problem description is required." : null)
          }
        >
          <div className="py-4 flex flex-col gap-1">
            {canEditProblem ? (
              <>
                <textarea
                  aria-label="Problem description"
                  value={draft.problemDescription}
                  maxLength={QADM_LIMITS.longText}
                  onChange={(e) => set("problemDescription", e.target.value, "problem_description")}
                  rows={3}
                  className={inputClass}
                />
                <FieldError
                  message={
                    fieldErrors.problem_description ??
                    (!draft.problemDescription.trim() ? "Problem description is required." : undefined)
                  }
                />
              </>
            ) : (
              <p className="text-sm text-foreground whitespace-pre-wrap break-words">
                {capa.problem_description}
              </p>
            )}
          </div>
        </SectionCard>

        <SectionCard
          title="Root Cause"
          action={
            canEditRootCause &&
            saveButton("rootCause", () => ({
              root_cause_method: draft.rootCauseMethod || null,
              root_cause_summary: draft.rootCauseSummary.trim() || null,
            }))
          }
        >
          <div className="py-4 flex flex-col gap-3">
            <div className="flex flex-col gap-1 max-w-sm">
              <label htmlFor="capa-rc-method" className="text-xs font-medium text-muted-foreground">
                Method
              </label>
              {canEditRootCause ? (
                <>
                  <select
                    id="capa-rc-method"
                    value={draft.rootCauseMethod}
                    onChange={(e) =>
                      set("rootCauseMethod", e.target.value as RootCauseMethod | "", "root_cause_method")
                    }
                    className="rounded-lg border border-border bg-background px-3 py-2 text-sm text-foreground h-9"
                  >
                    <option value="">Select a method…</option>
                    {Object.entries(ROOT_CAUSE_METHOD_LABELS).map(([value, label]) => (
                      <option key={value} value={value}>
                        {label}
                      </option>
                    ))}
                  </select>
                  <FieldError message={fieldErrors.root_cause_method} />
                </>
              ) : (
                <p className="text-sm text-foreground">
                  {capa.root_cause_method ? ROOT_CAUSE_METHOD_LABELS[capa.root_cause_method] : "—"}
                </p>
              )}
            </div>
            <div className="flex flex-col gap-1">
              <div className="flex items-center gap-1.5">
                <label htmlFor="capa-rc-summary" className="text-xs font-medium text-muted-foreground">
                  Summary
                </label>
                {canEditRootCause && (
                  <AiDraftButton
                    fieldLabel="Root Cause Summary"
                    currentText={draft.rootCauseSummary}
                    record={{ module: "qadm", entity: "capas", recordId: capa.id }}
                    onInsert={(t) => set("rootCauseSummary", t.slice(0, QADM_LIMITS.longText), "root_cause_summary")}
                  />
                )}
              </div>
              {canEditRootCause ? (
                <>
                  <textarea
                    id="capa-rc-summary"
                    value={draft.rootCauseSummary}
                    maxLength={QADM_LIMITS.longText}
                    onChange={(e) => set("rootCauseSummary", e.target.value, "root_cause_summary")}
                    rows={3}
                    className={inputClass}
                  />
                  <FieldError message={fieldErrors.root_cause_summary} />
                </>
              ) : (
                <p className="text-sm text-foreground whitespace-pre-wrap break-words">
                  {capa.root_cause_summary || "—"}
                </p>
              )}
            </div>
          </div>
        </SectionCard>

        <SectionCard
          title="Action Plan"
          action={
            canEditActionPlan &&
            saveButton("actionPlan", () => ({
              corrective_action_plan: draft.correctiveActionPlan.trim() || null,
              preventive_action_plan: draft.preventiveActionPlan.trim() || null,
              owner_id: draft.ownerId || null,
              due_date: draft.dueDate || null,
            }))
          }
        >
          <div className="py-4 flex flex-col gap-3">
            <div className="flex flex-col gap-1">
              <div className="flex items-center gap-1.5">
                <label htmlFor="capa-cap" className="text-xs font-medium text-muted-foreground">
                  Corrective Action Plan
                </label>
                {canEditActionPlan && (
                  <AiDraftButton
                    fieldLabel="Corrective Action Plan"
                    currentText={draft.correctiveActionPlan}
                    record={{ module: "qadm", entity: "capas", recordId: capa.id }}
                    onInsert={(t) => set("correctiveActionPlan", t.slice(0, QADM_LIMITS.longText), "corrective_action_plan")}
                  />
                )}
              </div>
              {canEditActionPlan ? (
                <>
                  <textarea
                    id="capa-cap"
                    value={draft.correctiveActionPlan}
                    maxLength={QADM_LIMITS.longText}
                    onChange={(e) =>
                      set("correctiveActionPlan", e.target.value, "corrective_action_plan")
                    }
                    rows={3}
                    className={inputClass}
                  />
                  <FieldError message={fieldErrors.corrective_action_plan} />
                </>
              ) : (
                <p className="text-sm text-foreground whitespace-pre-wrap break-words">
                  {capa.corrective_action_plan || "—"}
                </p>
              )}
            </div>
            <div className="flex flex-col gap-1">
              <div className="flex items-center gap-1.5">
                <label htmlFor="capa-pap" className="text-xs font-medium text-muted-foreground">
                  Preventive Action Plan
                </label>
                {canEditActionPlan && (
                  <AiDraftButton
                    fieldLabel="Preventive Action Plan"
                    currentText={draft.preventiveActionPlan}
                    record={{ module: "qadm", entity: "capas", recordId: capa.id }}
                    onInsert={(t) => set("preventiveActionPlan", t.slice(0, QADM_LIMITS.longText), "preventive_action_plan")}
                  />
                )}
              </div>
              {canEditActionPlan ? (
                <>
                  <textarea
                    id="capa-pap"
                    value={draft.preventiveActionPlan}
                    maxLength={QADM_LIMITS.longText}
                    onChange={(e) =>
                      set("preventiveActionPlan", e.target.value, "preventive_action_plan")
                    }
                    rows={2}
                    className={inputClass}
                  />
                  <FieldError message={fieldErrors.preventive_action_plan} />
                </>
              ) : (
                <p className="text-sm text-foreground whitespace-pre-wrap break-words">
                  {capa.preventive_action_plan || "—"}
                </p>
              )}
            </div>
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
              <div className="flex flex-col gap-1">
                <label htmlFor="capa-owner" className="text-xs font-medium text-muted-foreground">
                  Owner
                </label>
                {canEditActionPlan ? (
                  <>
                    <SearchableSelect
                      id="capa-owner"
                      value={draft.ownerId}
                      onChange={(v) => set("ownerId", v, "owner_id")}
                      options={userOptions(draft.ownerId)}
                      placeholder="Unassigned"
                    />
                    <FieldError message={fieldErrors.owner_id} />
                  </>
                ) : (
                  <p className="text-sm text-foreground">{userName(capa.owner_id)}</p>
                )}
              </div>
              <div className="flex flex-col gap-1">
                <label htmlFor="capa-due" className="text-xs font-medium text-muted-foreground">
                  Due Date
                </label>
                {canEditActionPlan ? (
                  <>
                    <input
                      id="capa-due"
                      type="date"
                      value={draft.dueDate}
                      onChange={(e) => set("dueDate", e.target.value, "due_date")}
                      className="rounded-lg border border-border bg-background px-3 py-2 text-sm text-foreground h-9"
                    />
                    <FieldError message={fieldErrors.due_date} />
                    {dueInPast && (
                      <p className="text-xs text-amber-600 dark:text-amber-400">
                        This due date is in the past — the CAPA will show as overdue.
                      </p>
                    )}
                  </>
                ) : (
                  <p className="flex items-center gap-2 text-sm text-foreground">
                    {capa.due_date ? formatDate(capa.due_date) : "—"}
                    <OverdueBadge due={capa.due_date} open={!isTerminal} />
                  </p>
                )}
              </div>
            </div>
          </div>
        </SectionCard>

        <SectionCard
          title="Implementation"
          action={
            canEditImplementation &&
            saveButton(
              "implementation",
              () => ({
                implementation_notes: draft.implementationNotes.trim() || null,
                implemented_at: draft.implementedAt ? new Date(draft.implementedAt).toISOString() : null,
                effectiveness_check_due_date: draft.effectivenessCheckDueDate || null,
              }),
              implementationError,
            )
          }
        >
          <div className="py-4 flex flex-col gap-3">
            <div className="flex flex-col gap-1">
              <div className="flex items-center gap-1.5">
                <label htmlFor="capa-impl-notes" className="text-xs font-medium text-muted-foreground">
                  Implementation Notes
                </label>
                {canEditImplementation && (
                  <AiDraftButton
                    fieldLabel="Implementation Notes"
                    currentText={draft.implementationNotes}
                    record={{ module: "qadm", entity: "capas", recordId: capa.id }}
                    onInsert={(t) => set("implementationNotes", t.slice(0, QADM_LIMITS.longText), "implementation_notes")}
                  />
                )}
              </div>
              {canEditImplementation ? (
                <>
                  <textarea
                    id="capa-impl-notes"
                    value={draft.implementationNotes}
                    maxLength={QADM_LIMITS.longText}
                    onChange={(e) =>
                      set("implementationNotes", e.target.value, "implementation_notes")
                    }
                    rows={3}
                    className={inputClass}
                  />
                  <FieldError message={fieldErrors.implementation_notes} />
                </>
              ) : (
                <p className="text-sm text-foreground whitespace-pre-wrap break-words">
                  {capa.implementation_notes || "—"}
                </p>
              )}
            </div>
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
              <div className="flex flex-col gap-1">
                <label htmlFor="capa-impl-at" className="text-xs font-medium text-muted-foreground">
                  Implemented At
                </label>
                {canEditImplementation ? (
                  <>
                    <input
                      id="capa-impl-at"
                      type="datetime-local"
                      value={draft.implementedAt}
                      max={`${today}T23:59`}
                      onChange={(e) => set("implementedAt", e.target.value, "implemented_at")}
                      className="rounded-lg border border-border bg-background px-3 py-2 text-sm text-foreground h-9"
                    />
                    <FieldError
                      message={
                        fieldErrors.implemented_at ??
                        (implementedDate > today ? "Implemented at can't be in the future." : undefined)
                      }
                    />
                  </>
                ) : (
                  <p className="text-sm text-foreground">
                    {capa.implemented_at ? formatDateTime(capa.implemented_at) : "—"}
                  </p>
                )}
              </div>
              <div className="flex flex-col gap-1">
                <label htmlFor="capa-eff-due" className="text-xs font-medium text-muted-foreground">
                  Effectiveness Check Due Date
                </label>
                {canEditImplementation ? (
                  <>
                    <input
                      id="capa-eff-due"
                      type="date"
                      value={draft.effectivenessCheckDueDate}
                      min={implementedDate || undefined}
                      onChange={(e) =>
                        set("effectivenessCheckDueDate", e.target.value, "effectiveness_check_due_date")
                      }
                      className="rounded-lg border border-border bg-background px-3 py-2 text-sm text-foreground h-9"
                    />
                    <FieldError
                      message={
                        fieldErrors.effectiveness_check_due_date ??
                        (implementedDate &&
                        draft.effectivenessCheckDueDate &&
                        draft.effectivenessCheckDueDate < implementedDate
                          ? "Effectiveness check due date must be on or after Implemented at."
                          : undefined)
                      }
                    />
                  </>
                ) : (
                  <p className="flex items-center gap-2 text-sm text-foreground">
                    {capa.effectiveness_check_due_date
                      ? formatDate(capa.effectiveness_check_due_date)
                      : "—"}
                    <OverdueBadge
                      due={capa.effectiveness_check_due_date}
                      open={capa.state === "pending_effectiveness_check"}
                    />
                  </p>
                )}
              </div>
            </div>
          </div>
        </SectionCard>

        {(capa.state === "pending_effectiveness_check" || capa.effectiveness_check_outcome) && (
          <SectionCard
            title="Effectiveness Check"
            action={
              canEditEffectiveness &&
              saveButton("effectiveness", () => ({
                effectiveness_check_outcome: draft.effectivenessOutcome || null,
                effectiveness_check_notes: draft.effectivenessNotes.trim() || null,
              }))
            }
          >
            <div className="py-4 flex flex-col gap-3">
              <div className="flex flex-col gap-1 max-w-sm">
                <label htmlFor="capa-eff-outcome" className="text-xs font-medium text-muted-foreground">
                  Outcome
                </label>
                {canEditEffectiveness ? (
                  <>
                    <select
                      id="capa-eff-outcome"
                      value={draft.effectivenessOutcome}
                      onChange={(e) =>
                        set(
                          "effectivenessOutcome",
                          e.target.value as CapaEffectivenessOutcome | "",
                          "effectiveness_check_outcome",
                        )
                      }
                      className="rounded-lg border border-border bg-background px-3 py-2 text-sm text-foreground h-9"
                    >
                      <option value="">Select an outcome…</option>
                      {Object.entries(CAPA_EFFECTIVENESS_OUTCOME_LABELS).map(([value, label]) => (
                        <option key={value} value={value}>
                          {label}
                        </option>
                      ))}
                    </select>
                    <FieldError message={fieldErrors.effectiveness_check_outcome} />
                  </>
                ) : (
                  <p className="text-sm text-foreground">
                    {capa.effectiveness_check_outcome
                      ? CAPA_EFFECTIVENESS_OUTCOME_LABELS[capa.effectiveness_check_outcome]
                      : "—"}
                  </p>
                )}
              </div>
              <div className="flex flex-col gap-1">
                <div className="flex items-center gap-1.5">
                  <label htmlFor="capa-eff-notes" className="text-xs font-medium text-muted-foreground">
                    Notes
                  </label>
                  {canEditEffectiveness && (
                    <AiDraftButton
                      fieldLabel="Effectiveness Check Notes"
                      currentText={draft.effectivenessNotes}
                      record={{ module: "qadm", entity: "capas", recordId: capa.id }}
                      onInsert={(t) => set("effectivenessNotes", t.slice(0, QADM_LIMITS.longText), "effectiveness_check_notes")}
                    />
                  )}
                </div>
                {canEditEffectiveness ? (
                  <>
                    <textarea
                      id="capa-eff-notes"
                      value={draft.effectivenessNotes}
                      maxLength={QADM_LIMITS.longText}
                      onChange={(e) =>
                        set("effectivenessNotes", e.target.value, "effectiveness_check_notes")
                      }
                      rows={2}
                      className={inputClass}
                    />
                    <FieldError message={fieldErrors.effectiveness_check_notes} />
                  </>
                ) : (
                  <p className="text-sm text-foreground whitespace-pre-wrap break-words">
                    {capa.effectiveness_check_notes || "—"}
                  </p>
                )}
              </div>
            </div>
          </SectionCard>
        )}

        <SectionCard
          title="CAPA Actions"
          action={
            canManage &&
            !isTerminal &&
            !showNewAction && (
              <button
                onClick={() => {
                  setNewActionErrors({});
                  setShowNewAction(true);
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
            {showNewAction && (
              <div className="rounded-lg border border-border p-3 flex flex-col gap-2">
                <input
                  type="text"
                  aria-label="Action description"
                  value={newActionDescription}
                  maxLength={QADM_LIMITS.longText}
                  onChange={(e) => {
                    setNewActionDescription(e.target.value);
                    setNewActionErrors((er) => clearField(er, "description"));
                  }}
                  placeholder="Describe this action…"
                  className="rounded-lg border border-border bg-background px-3 py-2 text-sm text-foreground placeholder:text-muted-foreground focus:outline-none focus:ring-1 focus:ring-primary"
                />
                <FieldError message={newActionErrors.description} />
                <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
                  <div className="flex flex-col gap-1">
                    <SearchableSelect
                      value={newActionOwnerId}
                      onChange={setNewActionOwnerId}
                      options={userOptions(newActionOwnerId)}
                      placeholder="Owner"
                    />
                    <FieldError message={newActionErrors.owner_id} />
                  </div>
                  <div className="flex flex-col gap-1">
                    <input
                      type="date"
                      aria-label="Action due date"
                      value={newActionDueDate}
                      onChange={(e) => setNewActionDueDate(e.target.value)}
                      className="rounded-lg border border-border bg-background px-3 py-2 text-sm text-foreground h-9"
                    />
                    {newActionDueDate && newActionDueDate < today && (
                      <p className="text-xs text-amber-600 dark:text-amber-400">
                        This due date is in the past.
                      </p>
                    )}
                    <FieldError message={newActionErrors.due_date} />
                  </div>
                </div>
                {newActionErrors._form && (
                  <p className="text-xs text-destructive">{newActionErrors._form}</p>
                )}
                <div className="flex justify-end gap-2">
                  <button
                    type="button"
                    onClick={() =>
                      guard(() => {
                        setShowNewAction(false);
                        setNewActionDescription("");
                        setNewActionOwnerId("");
                        setNewActionDueDate("");
                        setNewActionErrors({});
                      })
                    }
                    className={outline}
                  >
                    Cancel
                  </button>
                  <button
                    type="button"
                    disabled={!newActionDescription.trim() || createAction.isPending}
                    title={!newActionDescription.trim() ? "Describe the action first." : undefined}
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
                  const canUpdateRow =
                    !isTerminal && (canManage || a.owner_id === currentUserId);
                  const busy = busyActionId === a.id && updateAction.isPending;
                  return (
                    <div key={a.id} className="flex flex-wrap items-center gap-3 py-2.5">
                      <div className="flex-1 min-w-0">
                        <p className="text-sm text-foreground truncate" title={a.description}>
                          {a.description}
                        </p>
                        <p className="flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
                          {userName(a.owner_id)}
                          {a.due_date ? ` · Due ${formatDate(a.due_date)}` : ""}
                          <OverdueBadge due={a.due_date} open={a.state !== "completed"} />
                        </p>
                      </div>
                      {canUpdateRow ? (
                        <select
                          aria-label={`State of action: ${a.description}`}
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
                      {userName(s.signer_id, "—")} · {formatDateTime(s.signed_at)}
                      {s.reason ? ` — ${s.reason}` : ""}
                    </p>
                  </div>
                </div>
              ))}
            </div>
          </SectionCard>
        )}

        <SectionCard title="Documents">
          <div className="py-4">
            <LinkedDocuments resModel="qadm_capa" resId={capa.id} />
          </div>
        </SectionCard>

        <SectionCard title="History">
          <div className="py-4">
            <Chatter resModel="qadm_capa" resId={capa.id} />
          </div>
        </SectionCard>
      </div>

      <ReasonDialog
        open={reasonTarget !== null}
        title={
          reasonTarget === "cancelled"
            ? "Cancel this CAPA?"
            : `Move to ${reasonTarget ? CAPA_STATE_LABELS[reasonTarget] : ""}`
        }
        confirmLabel={reasonTarget === "cancelled" ? "Cancel CAPA" : "Confirm change"}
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
          checkRecord={{ module: "qadm", entity: "capas", recordId: capa.id }}
          title="Close CAPA"
          attestationText="I confirm this CAPA's corrective/preventive actions have been implemented, verified effective, and I approve its closure."
          reasonLabel="Reason"
          reasonRequired
          pending={transition.isPending}
          error={transition.error}
          onCancel={() => {
            transition.reset();
            setSigningTarget(null);
          }}
          onSubmit={({ pin, reason }) =>
            transition.mutate({ target: signingTarget, pin, reason })
          }
        />
      )}

      {unsavedDialog}
    </div>
  );
}
