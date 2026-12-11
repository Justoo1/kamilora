"use client";

import { useMemo, useState } from "react";
import { useRouter } from "next/navigation";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertCircle, AlertTriangle, ArrowRight, Archive, ArchiveRestore, Loader2, Printer } from "lucide-react";

import {
  getDeviation,
  getDeviationSignatures,
  getDeviationResponsible,
  setDeviationResponsible,
  updateDeviation,
  transitionDeviation,
  convertDeviationToCapa,
  fetchDeviationPdf,
  getCategories,
  getGlpSubsections,
  getCapas,
  CAPA_STATE_LABELS,
  CAPA_TYPE_LABELS,
  DEVIATION_STATE_LABELS,
  DEVIATION_SEVERITY_LABELS,
  DEVIATION_RECORD_TYPE_LABELS,
  DEVIATION_CLASSIFICATION_LABELS,
  DEVIATION_SECONDARY_CLASSIFICATION_LABELS,
  DEVIATION_FUNCTIONAL_AREA_LABELS,
  DEVIATION_DEPARTMENT_LABELS,
  DEVIATION_DISPOSITION_LABELS,
  DEVIATION_TERMINAL_STATES,
  DVT_MAX,
  DVT_TEXT_MAX,
  refreshDvtHistory,
  type DeviationState,
  type DeviationSeverity,
  type DeviationDispositionOutcome,
  type DeviationResponse,
  type DeviationUpdateInput,
  DEVIATION_PAGER_SCOPE,
  fetchDeviationPagerPage,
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

import { DvtUserMultiSelect } from "./DeviationForm";
import { ReasonDialog } from "./ReasonDialog";
import { AiDraftButton } from "@/components/shared/AiDraftButton";
import { ConfirmDialog } from "@/components/shared/ConfirmDialog";
import { OverdueBadge } from "@/components/shared/OverdueBadge";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { RecordNotFound } from "@/components/shared/RecordNotFound";
import { RecordPager } from "@/components/shared/RecordPager";
import { SearchableSelect } from "@/components/shared/SearchableSelect";
import { Attachments } from "@/components/shared/Attachments/Attachments";
import { Chatter } from "@/components/shared/Chatter/Chatter";
import { SignatureConfirmDialog } from "@/components/shared/SignatureConfirmDialog";
import { RichTextEditor } from "@/components/shared/RichTextEditor";
import { RichTextView } from "@/components/shared/RichTextView";
import { isRichTextEmpty, plainTextToRichText, richTextToPlain } from "@/lib/rich-text";
import { cn } from "@/lib/utils";
import { DeviationRecordExports } from "@/app/(dashboard)/documents/components/RecordExports";
import { PRODUCT_NAME } from "@/lib/product";

const ENTITY_TYPE = "dvt_deviation";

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
  in_progress: "bg-blue-50 text-blue-700 dark:bg-blue-950 dark:text-blue-300",
  reviewed: "bg-blue-50 text-blue-700 dark:bg-blue-950 dark:text-blue-300",
  author_signed: "bg-blue-50 text-blue-700 dark:bg-blue-950 dark:text-blue-300",
  completed: "bg-emerald-50 text-emerald-700 dark:bg-emerald-950 dark:text-emerald-300",
  cancelled: "bg-rose-50 text-rose-700 dark:bg-rose-950 dark:text-rose-300",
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

const SIGN_CONFIG: Record<
  string,
  { title: string; attestationText: string; reasonRequired: boolean }
> = {
  reviewed: {
    title: "Submit for Review",
    attestationText:
      "I attest that the investigation summary and findings recorded here are accurate and complete.",
    reasonRequired: false,
  },
  author_signed: {
    title: "Sign as Author",
    attestationText:
      "I, as the reporting author, attest that this deviation record is accurate as investigated and reviewed.",
    reasonRequired: false,
  },
  completed: {
    title: "Final Sign & Complete",
    attestationText:
      "I approve the final disposition of this deviation and attest this record is complete.",
    reasonRequired: true,
  },
};

// Mounted only while the editor is shown (gated by permission/state at the
// call site), so these `useState` initial values — read once from props at
// mount — are always the record's current values.
type InvestigationPayload = {
  immediate_containment_action: string | null;
  investigation_summary: string | null;
  root_cause_summary: string | null;
};

/** Short text columns edited in place, with their column widths (CB-10). */
type TextKey = keyof typeof DVT_MAX & keyof DeviationResponse;
/** The deviation's single-person fields. */
type UserKey = "study_director_id" | "responsible_party_id" | "assigned_to_id" | "study_contributor_id";

/** Days past the due date of an open record (legacy's "Days Overdue"). */
function daysOverdue(due: string | null, today: string, open: boolean): number {
  if (!due || !open || due >= today) return 0;
  return Math.round((Date.parse(today) - Date.parse(due)) / 86_400_000);
}

/** One long field — rich text or plain — edited where it is shown, with its
 *  own Save, as legacy's form edited each in place. */
function BlockFieldEditor({
  label,
  initial,
  rich = false,
  required = false,
  saving,
  placeholder,
  draftFrom,
  onSave,
}: {
  label: string;
  initial: string;
  rich?: boolean;
  required?: boolean;
  saving: boolean;
  placeholder?: string;
  /** Offer "Draft with AI" for this field, drafted from this record. */
  draftFrom?: { module: string; entity: string; recordId: string };
  onSave: (value: string | null) => void;
}) {
  const [value, setValue] = useState(initial);
  const [error, setError] = useState<string | null>(null);
  const dirty = value.trim() !== initial.trim();
  const { dialog } = useUnsavedChanges(dirty && !saving);
  const empty = rich ? isRichTextEmpty(value) : !value.trim();

  return (
    <div className="flex flex-col gap-1">
      <div className="flex items-center justify-between gap-2">
        <div className="flex items-center gap-1.5">
          <label className="text-xs font-medium text-muted-foreground">
            {label}
            {required && <span className="text-destructive ml-0.5">*</span>}
          </label>
          {draftFrom && (
            <AiDraftButton
              fieldLabel={label}
              currentText={rich ? richTextToPlain(value) : value}
              record={draftFrom}
              onInsert={(text) => {
                // Into the editor only — the person still reviews and saves.
                setValue(rich ? plainTextToRichText(text) : text.slice(0, DVT_TEXT_MAX));
                setError(null);
              }}
            />
          )}
        </div>
        {dirty && (
          <button
            type="button"
            disabled={saving}
            onClick={() => {
              if (required && empty) return setError(`${label} is required.`);
              onSave(empty ? null : rich ? value : value.trim());
            }}
            className="flex items-center gap-1 rounded-md bg-primary px-2 py-1 text-xs font-medium text-primary-foreground hover:bg-primary/90 disabled:opacity-60 transition-colors"
          >
            {saving && <Loader2 className="size-3 animate-spin" />}
            Save
          </button>
        )}
      </div>
      {rich ? (
        <RichTextEditor
          value={value}
          onChange={(v) => {
            setValue(v);
            setError(null);
          }}
        />
      ) : (
        <textarea
          value={value}
          maxLength={DVT_TEXT_MAX}
          placeholder={placeholder}
          onChange={(e) => {
            setValue(e.target.value);
            setError(null);
          }}
          rows={4}
          className="w-full rounded-lg border border-border bg-background px-3 py-2 text-sm text-foreground placeholder:text-muted-foreground focus:outline-none focus:ring-1 focus:ring-primary"
        />
      )}
      {error && <p className="text-xs text-destructive">{error}</p>}
      {dialog}
    </div>
  );
}

/** Kamilora's own investigation record (legacy had none): containment, summary
 *  and root cause, saved together. */
function InvestigationEditor({
  deviationId,
  initialImmediateContainment,
  initialInvestigationSummary,
  initialRootCauseSummary,
  saving,
  error,
  onSave,
}: {
  /** The deviation these fields belong to — "Draft with AI" reads it. */
  deviationId: string;
  initialImmediateContainment: string;
  initialInvestigationSummary: string;
  initialRootCauseSummary: string;
  saving: boolean;
  error: string | null;
  onSave: (payload: InvestigationPayload) => void;
}) {
  const [containment, setContainment] = useState(initialImmediateContainment);
  const [summary, setSummary] = useState(initialInvestigationSummary);
  const [rootCause, setRootCause] = useState(initialRootCauseSummary);
  // Compared with the record's current (saved) values, so Save turns off
  // again once a save lands (CB-21).
  const dirty =
    containment.trim() !== initialImmediateContainment.trim() ||
    summary.trim() !== initialInvestigationSummary.trim() ||
    rootCause.trim() !== initialRootCauseSummary.trim();
  const { dialog } = useUnsavedChanges(dirty && !saving);

  return (
    <SectionCard
      title="Investigation"
      action={
        <button
          disabled={saving || !dirty}
          title={!dirty ? "Nothing has changed" : undefined}
          onClick={() =>
            onSave({
              immediate_containment_action: containment.trim() || null,
              investigation_summary: summary.trim() || null,
              root_cause_summary: rootCause.trim() || null,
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
        <div className="flex flex-col gap-1">
          <div className="flex items-center gap-1.5">
            <label className="text-xs font-medium text-muted-foreground">
              Immediate Containment Action
            </label>
            <AiDraftButton
              fieldLabel="Immediate Containment Action"
              currentText={containment}
              record={{ module: "deviation_tracker", entity: "deviations", recordId: deviationId }}
              onInsert={(t) => setContainment(t.slice(0, DVT_TEXT_MAX))}
            />
          </div>
          <textarea
            value={containment}
            maxLength={DVT_TEXT_MAX}
            onChange={(e) => setContainment(e.target.value)}
            rows={2}
            className="w-full rounded-lg border border-border bg-background px-3 py-2 text-sm text-foreground focus:outline-none focus:ring-1 focus:ring-primary"
          />
        </div>
        <div className="flex flex-col gap-1">
          <label className="text-xs font-medium text-muted-foreground">
            Investigation Summary
            <span className="text-destructive ml-0.5">*</span>
            <span className="ml-1 normal-case font-normal">
              — required before moving to Reviewed
            </span>
            <AiDraftButton
              fieldLabel="Investigation Summary"
              currentText={summary}
              record={{ module: "deviation_tracker", entity: "deviations", recordId: deviationId }}
              onInsert={(t) => setSummary(t.slice(0, DVT_TEXT_MAX))}
            />
          </label>
          <textarea
            value={summary}
            maxLength={DVT_TEXT_MAX}
            onChange={(e) => setSummary(e.target.value)}
            rows={3}
            className="w-full rounded-lg border border-border bg-background px-3 py-2 text-sm text-foreground focus:outline-none focus:ring-1 focus:ring-primary"
          />
        </div>
        <div className="flex flex-col gap-1">
          <div className="flex items-center gap-1.5">
            <label className="text-xs font-medium text-muted-foreground">Root Cause Summary</label>
            <AiDraftButton
              fieldLabel="Root Cause Summary"
              currentText={rootCause}
              record={{ module: "deviation_tracker", entity: "deviations", recordId: deviationId }}
              onInsert={(t) => setRootCause(t.slice(0, DVT_TEXT_MAX))}
            />
          </div>
          <textarea
            value={rootCause}
            maxLength={DVT_TEXT_MAX}
            onChange={(e) => setRootCause(e.target.value)}
            rows={3}
            className="w-full rounded-lg border border-border bg-background px-3 py-2 text-sm text-foreground focus:outline-none focus:ring-1 focus:ring-primary"
          />
        </div>
      </div>
      {dialog}
    </SectionCard>
  );
}

function DispositionEditor({
  initialOutcome,
  initialReason,
  saving,
  error,
  onSave,
}: {
  initialOutcome: DeviationDispositionOutcome | "";
  initialReason: string;
  saving: boolean;
  error: string | null;
  onSave: (payload: {
    disposition_outcome: DeviationDispositionOutcome | null;
    disposition_reason: string | null;
  }) => void;
}) {
  const [outcome, setOutcome] = useState<DeviationDispositionOutcome | "">(initialOutcome);
  const [reason, setReason] = useState(initialReason);
  const dirty = outcome !== initialOutcome || reason.trim() !== initialReason.trim();
  const { dialog } = useUnsavedChanges(dirty && !saving);

  return (
    <SectionCard
      title="Disposition"
      action={
        <button
          disabled={saving || !dirty}
          title={!dirty ? "Nothing has changed" : undefined}
          onClick={() =>
            onSave({
              disposition_outcome: outcome || null,
              disposition_reason: reason.trim() || null,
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
        <div className="flex flex-col gap-1">
          <label className="text-xs font-medium text-muted-foreground">
            Disposition Outcome
            <span className="ml-1 normal-case font-normal">
              — required before final sign
            </span>
          </label>
          <select
            value={outcome}
            onChange={(e) => setOutcome(e.target.value as DeviationDispositionOutcome | "")}
            className="rounded-lg border border-border bg-background px-3 py-2 text-sm text-foreground h-9 max-w-sm"
          >
            <option value="">Unspecified</option>
            {Object.entries(DEVIATION_DISPOSITION_LABELS).map(([value, label]) => (
              <option key={value} value={value}>
                {label}
              </option>
            ))}
          </select>
        </div>
        <div className="flex flex-col gap-1">
          <label className="text-xs font-medium text-muted-foreground">Disposition Reason</label>
          <textarea
            value={reason}
            maxLength={DVT_TEXT_MAX}
            onChange={(e) => setReason(e.target.value)}
            rows={2}
            className="w-full rounded-lg border border-border bg-background px-3 py-2 text-sm text-foreground focus:outline-none focus:ring-1 focus:ring-primary"
          />
        </div>
      </div>
      {dialog}
    </SectionCard>
  );
}

function SeverityEditor({
  initial,
  saving,
  onSave,
}: {
  initial: DeviationSeverity;
  saving: boolean;
  onSave: (severity: DeviationSeverity) => void;
}) {
  const [severity, setSeverity] = useState<DeviationSeverity>(initial);
  const changed = severity !== initial;
  return (
    <div className="flex items-center gap-2">
      <select
        value={severity}
        onChange={(e) => setSeverity(e.target.value as DeviationSeverity)}
        className="rounded-md border border-border bg-background px-2 py-1 text-xs text-foreground h-7"
      >
        {Object.entries(DEVIATION_SEVERITY_LABELS).map(([value, label]) => (
          <option key={value} value={value}>
            {label}
          </option>
        ))}
      </select>
      {changed && (
        <button
          disabled={saving}
          onClick={() => onSave(severity)}
          className="flex items-center gap-1 rounded-md bg-primary px-2 py-1 text-xs font-medium text-primary-foreground hover:bg-primary/90 disabled:opacity-60 transition-colors"
        >
          {saving && <Loader2 className="size-3 animate-spin" />}
          Save
        </button>
      )}
    </div>
  );
}

// Small inline field-level editor — same shape as SeverityEditor above
// (local value + a Save button that only appears once the value changes) —
// used for the single-value fields that don't warrant a whole block editor.
function InlineFieldEditor({
  initial,
  saving,
  onSave,
  type = "text",
  placeholder,
  min,
  max,
  maxLength,
  label,
}: {
  initial: string;
  saving: boolean;
  onSave: (value: string) => void;
  type?: "text" | "date";
  placeholder?: string;
  min?: string;
  max?: string;
  maxLength?: number;
  label: string;
}) {
  const [value, setValue] = useState(initial);
  const changed = value.trim() !== initial;
  return (
    <div className="flex items-center gap-2">
      <input
        type={type}
        value={value}
        aria-label={label}
        placeholder={placeholder}
        min={min}
        max={max}
        maxLength={maxLength}
        onChange={(e) => setValue(e.target.value)}
        className="rounded-md border border-border bg-background px-2 py-1 text-xs text-foreground h-7 min-w-0 flex-1 placeholder:text-muted-foreground"
      />
      {changed && (
        <button
          disabled={saving}
          onClick={() => onSave(value.trim())}
          className="flex items-center gap-1 rounded-md bg-primary px-2 py-1 text-xs font-medium text-primary-foreground hover:bg-primary/90 disabled:opacity-60 transition-colors shrink-0"
        >
          {saving && <Loader2 className="size-3 animate-spin" />}
          Save
        </button>
      )}
    </div>
  );
}

function InlineUserSelectEditor({
  initial,
  users,
  saving,
  onSave,
}: {
  initial: string;
  users: { id: string; full_name: string | null; email: string }[];
  saving: boolean;
  onSave: (value: string) => void;
}) {
  const [value, setValue] = useState(initial);
  const changed = value !== initial;
  return (
    <div className="flex items-center gap-2">
      <SearchableSelect
        value={value}
        onChange={setValue}
        options={[
          { value: "", label: "Unassigned" },
          ...users.map((u) => ({ value: u.id, label: u.full_name ?? u.email })),
        ]}
        placeholder="Unassigned"
        className="min-w-0 flex-1"
      />
      {changed && (
        <button
          disabled={saving}
          onClick={() => onSave(value)}
          className="flex items-center gap-1 rounded-md bg-primary px-2 py-1 text-xs font-medium text-primary-foreground hover:bg-primary/90 disabled:opacity-60 transition-colors shrink-0"
        >
          {saving && <Loader2 className="size-3 animate-spin" />}
          Save
        </button>
      )}
    </div>
  );
}

export function DeviationDetailContent({ deviationId }: { deviationId: string }) {
  const router = useRouter();
  const qc = useQueryClient();
  const perms = useAppPermissions("deviation_tracker");
  const { state: authState } = useAuth();
  const currentUserId = authState.status === "authenticated" ? authState.user.id : null;
  const { settings, formatDate, formatDateTime } = useSettings();
  const today = todayIsoInZone(settings.timezone);

  const [signingTarget, setSigningTarget] = useState<DeviationState | null>(null);
  const [cancelOpen, setCancelOpen] = useState(false);
  const [archiveOpen, setArchiveOpen] = useState(false);
  const [actionError, setActionError] = useState<string | null>(null);
  const [pdfLoading, setPdfLoading] = useState(false);
  const [investigationError, setInvestigationError] = useState<string | null>(null);
  const [dispositionError, setDispositionError] = useState<string | null>(null);

  const {
    data: deviation,
    isLoading,
    error: loadError,
  } = useQuery({
    queryKey: queryKeys.deviationTracker.deviations.detail(deviationId),
    queryFn: () => getDeviation(deviationId),
    staleTime: 0,
    retry: (count, err) => !isNotFound(err) && count < 2,
  });

  const { data: signatures = [] } = useQuery({
    queryKey: queryKeys.deviationTracker.deviations.signatures(deviationId),
    queryFn: () => getDeviationSignatures(deviationId),
    enabled: !!deviation,
  });

  const { data: categories = [] } = useQuery({
    queryKey: queryKeys.deviationTracker.categories.list(true),
    queryFn: () => getCategories(true),
    staleTime: 5 * 60 * 1000,
  });

  const { data: glpSubsections = [] } = useQuery({
    queryKey: queryKeys.deviationTracker.glpSubsections.list(true),
    queryFn: () => getGlpSubsections(true),
    staleTime: 5 * 60 * 1000,
  });

  const { data: users = [] } = useQuery({
    queryKey: queryKeys.users.directory(false),
    queryFn: () => listUserDirectory(),
    staleTime: 5 * 60 * 1000,
    enabled: !!deviation,
  });


  const { data: responsibleIds = [] } = useQuery({
    queryKey: queryKeys.deviationTracker.deviations.responsible(deviationId),
    queryFn: () => getDeviationResponsible(deviationId),
    enabled: !!deviation,
  });

  // Every CAPA on this deviation (legacy's CAPAs tab): an imported Odoo
  // deviation can have several.
  const { data: capaPage } = useQuery({
    queryKey: queryKeys.deviationTracker.capas.list({ deviation_id: deviationId }),
    queryFn: () => getCapas({ deviation_id: deviationId, size: 100 }),
  });
  const deviationCapas = capaPage?.items ?? [];
  const [notebookTab, setNotebookTab] = useState<"impact" | "additional" | "capas">("impact");

  const userName = useMemo(() => {
    const map = new Map(users.map((u) => [u.id, u.full_name ?? u.email]));
    return (id: string | null | undefined) => (id ? (map.get(id) ?? "—") : "Unassigned");
  }, [users]);

  const categoryName = useMemo(() => {
    const map = new Map(categories.map((c) => [c.id, c.name]));
    return (id: string | null) => (id ? (map.get(id) ?? "—") : "—");
  }, [categories]);

  const glpSubsectionName = useMemo(() => {
    const map = new Map(glpSubsections.map((g) => [g.id, g.name]));
    return (id: string | null) => (id ? (map.get(id) ?? "—") : "—");
  }, [glpSubsections]);


  function invalidate() {
    qc.invalidateQueries({ queryKey: queryKeys.deviationTracker.deviations.detail(deviationId) });
    qc.invalidateQueries({ queryKey: queryKeys.deviationTracker.deviations.signatures(deviationId) });
    qc.invalidateQueries({ queryKey: queryKeys.deviationTracker.deviations.all() });
    qc.invalidateQueries({ queryKey: queryKeys.deviationTracker.capas.all() });
    // The History panel is the audit trail — refresh it with the record (CB-25).
    refreshDvtHistory("dvt_deviation", deviationId);
  }

  const transition = useMutation({
    mutationFn: (vars: {
      target: DeviationState;
      reason?: string;
      pin?: string;
      signature_image?: string;
    }) => transitionDeviation(deviationId, vars),
    onSuccess: (_data, vars) => {
      setSigningTarget(null);
      setCancelOpen(false);
      setActionError(null);
      toast(`Moved to ${DEVIATION_STATE_LABELS[vars.target]}`);
      invalidate();
    },
    // Signing/cancel errors render inside their dialog; anything else here.
    onError: (err) => {
      if (!signingTarget && !cancelOpen) setActionError(errorMessage(err));
    },
  });

  const updateInvestigation = useMutation({
    mutationFn: (payload: InvestigationPayload) => updateDeviation(deviationId, payload),
    onSuccess: () => {
      setInvestigationError(null);
      toast("Saved");
      invalidate();
    },
    onError: (err) => setInvestigationError(errorMessage(err)),
  });

  // Shared by every small inline field editor below (dates, study day, the
  // secondary-classification title fields) — same mechanism as
  // `updateInvestigation`/`updateSeverity`: a partial `updateDeviation` call
  // gated the same way, just reused across several single-field editors
  // instead of one dedicated mutation per field.
  const updateQuickField = useMutation({
    mutationFn: (payload: Parameters<typeof updateDeviation>[1]) =>
      updateDeviation(deviationId, payload),
    onSuccess: () => {
      setActionError(null);
      toast("Saved");
      invalidate();
    },
    onError: (err) => setActionError(errorMessage(err)),
  });

  const updateNotifyOnOverdue = useMutation({
    mutationFn: (notify_on_overdue: boolean) => updateDeviation(deviationId, { notify_on_overdue }),
    onSuccess: () => {
      toast("Saved");
      invalidate();
    },
    onError: (err) => setActionError(errorMessage(err)),
  });

  const updateResponsible = useMutation({
    mutationFn: (userIds: string[]) => setDeviationResponsible(deviationId, userIds),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: queryKeys.deviationTracker.deviations.responsible(deviationId) });
      toast("Saved");
      refreshDvtHistory("dvt_deviation", deviationId);
    },
    onError: (err) => setActionError(errorMessage(err)),
  });

  const toggleArchived = useMutation({
    mutationFn: () => updateDeviation(deviationId, { is_active: !deviation?.is_active }),
    onSuccess: () => {
      setArchiveOpen(false);
      toast(deviation?.is_active ? "Archived" : "Unarchived");
      invalidate();
    },
  });

  const updateDisposition = useMutation({
    mutationFn: (payload: {
      disposition_outcome: DeviationDispositionOutcome | null;
      disposition_reason: string | null;
    }) => updateDeviation(deviationId, payload),
    onSuccess: () => {
      setDispositionError(null);
      toast("Saved");
      invalidate();
    },
    onError: (err) => setDispositionError(errorMessage(err)),
  });

  const updateSeverity = useMutation({
    mutationFn: (severity: DeviationSeverity) => updateDeviation(deviationId, { severity }),
    onSuccess: () => {
      toast("Saved");
      invalidate();
    },
    onError: (err) => setActionError(errorMessage(err)),
  });

  const convertToCapa = useMutation({
    mutationFn: () => convertDeviationToCapa(deviationId),
    onSuccess: (capa) => {
      qc.invalidateQueries({ queryKey: queryKeys.deviationTracker.deviations.all() });
      qc.invalidateQueries({ queryKey: queryKeys.deviationTracker.capas.all() });
      toast(`CAPA ${capa.capa_number} created`);
      router.push(`/deviation_tracker/capas/${capa.id}`);
    },
    onError: (err) => setActionError(errorMessage(err)),
  });

  function moveUnsigned(target: DeviationState) {
    setActionError(null);
    transition.mutate({ target });
  }

  async function handleViewPdf() {
    if (pdfLoading) return;
    setPdfLoading(true);
    try {
      const blob = await fetchDeviationPdf(deviationId);
      window.open(URL.createObjectURL(blob), "_blank", "noopener");
    } finally {
      setPdfLoading(false);
    }
  }

  if (isNotFound(loadError)) {
    return (
      <RecordNotFound
        listHref="/deviation_tracker/deviations"
        listLabel="Deviations"
        what="deviation"
      />
    );
  }
  if (loadError) {
    return <p className="p-6 text-sm text-destructive">{errorMessage(loadError)}</p>;
  }
  if (isLoading || !deviation) {
    return <p className="p-6 text-sm text-muted-foreground">Loading deviation…</p>;
  }

  const canInvestigate = perms.has("deviation_investigate");
  const canReview = perms.has("deviation_review");
  const canFinalSign = perms.has("deviation_final_sign");
  const canEditSeverity = perms.has("deviation_edit_severity");
  const canArchive = perms.has("archive");
  const isAuthor = !!currentUserId && currentUserId === deviation.reported_by_id;
  const isTerminal = DEVIATION_TERMINAL_STATES.includes(deviation.state);
  // Completed, cancelled and archived records are read-only — the API
  // refuses edits too (CB-27, DEV-BUG-06); here the editors just go away.
  const locked = isTerminal || !deviation.is_active;
  const reviewBlocker = !deviation.investigation_summary?.trim()
    ? "Add an investigation summary first."
    : null;
  const finalSignBlocker = !deviation.disposition_outcome
    ? "Set a disposition outcome first."
    : deviation.capa_required && !deviation.capa_id
      ? "Initiate and link a CAPA first."
      : null;
  const showStudyDay =
    deviation.classification === "study" && deviation.secondary_classification !== "method";
  // Legacy's visibility: the SD on study deviations other than method ones,
  // the Responsible Party on facility ones.
  const showStudyDirector =
    deviation.classification !== "facility" && deviation.secondary_classification !== "method";
  const isFacility = deviation.classification === "facility";
  const canEdit = canInvestigate && !locked;
  const isMethod = deviation.secondary_classification === "method";
  const carriesSop =
    deviation.secondary_classification === "sop" || deviation.secondary_classification === "protocol";
  const saveField = (payload: DeviationUpdateInput) => updateQuickField.mutate(payload);
  const cell = (label: string, body: React.ReactNode) => (
    <div className="min-w-0">
      <p className="text-xs text-muted-foreground">{label}</p>
      {body}
    </div>
  );
  const textCell = (label: string, field: TextKey) =>
    cell(
      label,
      canEdit ? (
        <InlineFieldEditor
          key={`${deviation.id}-${field}-${deviation[field] ?? ""}`}
          label={label}
          maxLength={DVT_MAX[field]}
          initial={deviation[field] ?? ""}
          saving={updateQuickField.isPending}
          onSave={(v) => saveField({ [field]: v || null })}
        />
      ) : (
        <p className="text-foreground break-words">{deviation[field] ?? "—"}</p>
      ),
    );
  const userCell = (label: string, field: UserKey) =>
    cell(
      label,
      canEdit ? (
        <InlineUserSelectEditor
          key={`${deviation.id}-${field}-${deviation[field] ?? ""}`}
          initial={deviation[field] ?? ""}
          users={users}
          saving={updateQuickField.isPending}
          onSave={(v) => saveField({ [field]: v || null })}
        />
      ) : (
        <p className="text-foreground">{userName(deviation[field])}</p>
      ),
    );
  const readCell = (label: string, value: React.ReactNode) =>
    cell(label, <p className="text-foreground break-words">{value ?? "—"}</p>);
  const overdueDays = daysOverdue(deviation.due_date, today, !isTerminal);
  const signedOn = (meaning: string) => {
    const row = [...signatures].reverse().find((s) => s.meaning === meaning);
    return row ? formatDate(row.signed_at) : "—";
  };

  return (
    <div className="flex flex-col h-full">
      <div className="flex flex-wrap items-center justify-between gap-2 px-5 py-3.5 border-b border-border bg-card/50 shrink-0">
        <div className="min-w-0">
          <p className="text-[11px] text-muted-foreground">
            <button
              onClick={() => router.push("/deviation_tracker/deviations")}
              className="hover:text-foreground hover:underline"
            >
              Deviation Tracker
            </button>
            {" / "}
            <button
              onClick={() => router.push("/deviation_tracker/deviations")}
              className="hover:text-foreground hover:underline"
            >
              Deviations
            </button>
            {" / "}
            {deviation.deviation_number}
          </p>
          <div className="flex items-center gap-2">
            <h1 className="text-base font-semibold text-foreground leading-tight">
              {DEVIATION_RECORD_TYPE_LABELS[deviation.record_type]} {deviation.deviation_number}
            </h1>
            <StatusBadge status={deviation.state} label={DEVIATION_STATE_LABELS[deviation.state]} />
            {!deviation.is_active && (
              <span className="inline-flex items-center rounded-full bg-muted px-2.5 py-0.5 text-xs font-medium text-muted-foreground">
                Archived
              </span>
            )}
          </div>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {canArchive && (
            <button
              onClick={() => setArchiveOpen(true)}
              disabled={toggleArchived.isPending}
              className="inline-flex items-center gap-1.5 rounded-lg border border-border px-3 py-1.5 text-xs font-medium text-foreground hover:bg-muted/50 disabled:opacity-60 transition-colors"
            >
              {toggleArchived.isPending ? (
                <Loader2 className="size-3.5 animate-spin" />
              ) : deviation.is_active ? (
                <Archive className="size-3.5" />
              ) : (
                <ArchiveRestore className="size-3.5" />
              )}
              {deviation.is_active ? "Archive" : "Unarchive"}
            </button>
          )}
          {deviation.state === "draft" && canInvestigate && !locked && (
            <button
              onClick={() => moveUnsigned("in_progress")}
              disabled={transition.isPending}
              className="rounded-lg bg-primary px-3 py-1.5 text-xs font-medium text-primary-foreground hover:bg-primary/90 transition-colors"
            >
              Start Investigation
            </button>
          )}
          {deviation.state === "in_progress" && canReview && !locked && (
            <button
              onClick={() => setSigningTarget("reviewed")}
              disabled={!!reviewBlocker}
              title={reviewBlocker ?? undefined}
              className="rounded-lg bg-primary px-3 py-1.5 text-xs font-medium text-primary-foreground hover:bg-primary/90 disabled:opacity-50 disabled:cursor-not-allowed transition-colors"
            >
              Submit for Review
            </button>
          )}
          {deviation.state === "reviewed" && canInvestigate && isAuthor && !locked && (
            <button
              onClick={() => setSigningTarget("author_signed")}
              className="rounded-lg bg-primary px-3 py-1.5 text-xs font-medium text-primary-foreground hover:bg-primary/90 transition-colors"
            >
              Sign as Author
            </button>
          )}
          {deviation.state === "author_signed" && canFinalSign && !locked && (
            <button
              onClick={() => setSigningTarget("completed")}
              disabled={!!finalSignBlocker}
              title={finalSignBlocker ?? undefined}
              className="rounded-lg bg-primary px-3 py-1.5 text-xs font-medium text-primary-foreground hover:bg-primary/90 disabled:opacity-50 disabled:cursor-not-allowed transition-colors"
            >
              Final Sign &amp; Complete
            </button>
          )}
          {!locked && canInvestigate && (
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
          {/* Documents' deviation report, where Odoo drew it; shows only with
              its template ready and the Documents right to export it. */}
          <DeviationRecordExports deviationId={deviation.id} />
          <button
            onClick={handleViewPdf}
            disabled={pdfLoading}
            className="inline-flex items-center gap-1.5 rounded-lg border border-border px-3 py-1.5 text-xs font-medium text-foreground hover:bg-muted/50 disabled:opacity-60 transition-colors"
          >
            {pdfLoading ? <Loader2 className="size-3.5 animate-spin" /> : <Printer className="size-3.5" />}
            Print
          </button>
          <RecordPager
            scope={DEVIATION_PAGER_SCOPE}
            id={deviationId}
            fetchPage={fetchDeviationPagerPage}
            hrefFor={(rid) => `/deviation_tracker/deviations/${rid}`}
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

        {!deviation.is_active && (
          <div className="rounded-lg border border-border bg-muted/30 px-4 py-3 text-sm text-muted-foreground">
            This deviation is archived and read-only. Unarchive it to make changes or move it
            through the workflow.
          </div>
        )}

        {deviation.capa_required && !deviation.capa_id && !locked && (
          <div className="flex items-center justify-between gap-3 rounded-lg border border-amber-500/40 bg-amber-500/5 px-4 py-3">
            <div className="flex items-start gap-2">
              <AlertTriangle className="size-4 text-amber-600 shrink-0 mt-0.5" />
              <p className="text-sm text-foreground">
                This deviation requires a CAPA before it can be closed.
              </p>
            </div>
            <PermissionGate appId="deviation_tracker" action="capa_manage">
              <button
                onClick={() => convertToCapa.mutate()}
                disabled={convertToCapa.isPending}
                className="flex items-center gap-1.5 rounded-lg bg-primary px-3 py-1.5 text-xs font-medium text-primary-foreground hover:bg-primary/90 disabled:opacity-60 transition-colors shrink-0"
              >
                {convertToCapa.isPending ? (
                  <Loader2 className="size-3.5 animate-spin" />
                ) : (
                  <ArrowRight className="size-3.5" />
                )}
                Convert to CAPA
              </button>
            </PermissionGate>
          </div>
        )}
        {deviation.capa_id && (
          <div className="flex items-center justify-between gap-3 rounded-lg border border-emerald-500/30 bg-emerald-500/5 px-4 py-3">
            <p className="text-sm text-foreground">A CAPA has been initiated for this deviation.</p>
            <button
              onClick={() => router.push(`/deviation_tracker/capas/${deviation.capa_id}`)}
              className="flex items-center gap-1.5 rounded-lg border border-border px-3 py-1.5 text-xs font-medium text-foreground hover:bg-muted/50 transition-colors shrink-0"
            >
              View CAPA
              <ArrowRight className="size-3.5" />
            </button>
          </div>
        )}

        {/* Laid out as legacy Odoo's form (deviation_tracker_views.xml):
            identity and people left, area and severity right; the dates;
            Deviation Details; the Impact & Dates / Additional Information /
            CAPAs tabs. Kamilora's own workflow (investigation, disposition,
            signatures) follows. */}
        <SectionCard title="Deviation">
          <div className="py-4 grid grid-cols-1 md:grid-cols-2 gap-x-8 gap-y-4 text-sm">
            <div className="flex flex-col gap-4">
              {readCell(`${PRODUCT_NAME} Deviation Number`, (
                <span className="font-mono">{deviation.deviation_number}</span>
              ))}
              {readCell("Record Type", DEVIATION_RECORD_TYPE_LABELS[deviation.record_type])}
              {readCell(
                "Classification",
                deviation.classification ? DEVIATION_CLASSIFICATION_LABELS[deviation.classification] : "—",
              )}
              {readCell(
                "Secondary Classification",
                deviation.secondary_classification
                  ? DEVIATION_SECONDARY_CLASSIFICATION_LABELS[deviation.secondary_classification]
                  : "—",
              )}
              {!isFacility &&
                (deviation.study_id
                  ? // Named by the deviation itself: asking Projects failed
                    // (403) for someone without its rights (2026-10-17).
                    readCell("Study Number", deviation.study_label ?? "—")
                  : cell(
                      "Study Number",
                      <>
                        {canEdit ? (
                          <InlineFieldEditor
                            key={`${deviation.id}-study_number-${deviation.study_number ?? ""}`}
                            label="Study Number"
                            maxLength={DVT_MAX.study_number}
                            placeholder="Not in Projects yet? Type its study number"
                            initial={deviation.study_number ?? ""}
                            saving={updateQuickField.isPending}
                            onSave={(v) => saveField({ study_number: v || null })}
                          />
                        ) : (
                          <p className="text-foreground">{deviation.study_number ?? "—"}</p>
                        )}
                        {deviation.study_number && (
                          <p className="mt-0.5 text-[11px] text-amber-700 dark:text-amber-400">
                            Not in Projects yet: links once it is.
                          </p>
                        )}
                      </>,
                    ))}
              {!isFacility && textCell("Study Deviation Number", "protocol_deviation_number")}
              {isFacility && textCell("Facility Deviation Number", "facility_deviation_number")}
              {isFacility && readCell("Room", deviation.room_id ? (deviation.room_name ?? "—") : "—")}
              {showStudyDay && textCell("Study Day(s)", "study_day")}
              {isFacility && userCell("Responsible Party", "responsible_party_id")}
              {!isFacility && readCell("Sponsor", deviation.sponsor_name ?? "—")}
              {showStudyDirector && userCell("Study Director (SD)", "study_director_id")}
              {isMethod && textCell("External Study Director", "external_study_director")}
              {isMethod && userCell("Study Contributor (CS/PI)", "study_contributor_id")}
              {readCell("Author", userName(deviation.reported_by_id))}
              {cell(
                "Individual(s) Responsible for Deviation",
                canEdit ? (
                  <DvtUserMultiSelect
                    key={`${deviation.id}-${responsibleIds.join(",")}`}
                    users={users}
                    value={responsibleIds}
                    onChange={(ids) => updateResponsible.mutate(ids)}
                  />
                ) : responsibleIds.length === 0 ? (
                  <p className="text-muted-foreground">No one assigned</p>
                ) : (
                  <div className="flex flex-wrap gap-1.5">
                    {responsibleIds.map((id) => (
                      <span
                        key={id}
                        className="inline-flex items-center rounded-full bg-muted px-2.5 py-0.5 text-xs text-foreground"
                      >
                        {userName(id)}
                      </span>
                    ))}
                  </div>
                ),
              )}
              {userCell("Assigned To", "assigned_to_id")}
            </div>

            <div className="flex flex-col gap-4">
              {readCell(
                "Functional Area",
                deviation.functional_area ? DEVIATION_FUNCTIONAL_AREA_LABELS[deviation.functional_area] : "—",
              )}
              {readCell(
                "Department Impacted",
                deviation.department_impacted ? DEVIATION_DEPARTMENT_LABELS[deviation.department_impacted] : "—",
              )}
              {readCell("Category", categoryName(deviation.category_id))}
              {cell(
                "Severity",
                canEditSeverity && !locked ? (
                  <SeverityEditor
                    key={`${deviation.id}-${deviation.severity}`}
                    initial={deviation.severity}
                    saving={updateSeverity.isPending}
                    onSave={(sev) => updateSeverity.mutate(sev)}
                  />
                ) : (
                  <p className="text-foreground">{DEVIATION_SEVERITY_LABELS[deviation.severity]}</p>
                ),
              )}
              {readCell("CAPA Required", deviation.capa_required ? "Yes" : "No")}
            </div>
          </div>
        </SectionCard>

        <SectionCard title="Dates">
          <div className="py-4 grid grid-cols-1 md:grid-cols-2 gap-x-8 gap-y-4 text-sm">
            <div className="flex flex-col gap-4">
              {cell(
                "Date of Occurrence",
                canEdit ? (
                  <InlineFieldEditor
                    key={`${deviation.id}-${deviation.date_of_occurrence}-occ`}
                    type="date"
                    label="Date of Occurrence"
                    max={
                      deviation.date_initiated && deviation.date_initiated < today
                        ? deviation.date_initiated
                        : today
                    }
                    initial={deviation.date_of_occurrence ?? ""}
                    saving={updateQuickField.isPending}
                    onSave={(v) => {
                      if (!v) return setActionError("Date of Occurrence is required.");
                      if (v > today) return setActionError("Date of Occurrence can't be in the future.");
                      if (deviation.date_initiated && v > deviation.date_initiated)
                        return setActionError("Date of Occurrence must be on or before Date Initiated.");
                      saveField({ date_of_occurrence: v });
                    }}
                  />
                ) : (
                  <p className="text-foreground">
                    {deviation.date_of_occurrence ? formatDate(deviation.date_of_occurrence) : "—"}
                  </p>
                ),
              )}
              {cell(
                "Date Initiated",
                canEdit ? (
                  <InlineFieldEditor
                    key={`${deviation.id}-${deviation.date_initiated}-init`}
                    type="date"
                    label="Date Initiated"
                    min={deviation.date_of_occurrence ?? undefined}
                    max={today}
                    initial={deviation.date_initiated ?? ""}
                    saving={updateQuickField.isPending}
                    onSave={(v) => {
                      if (v && v > today) return setActionError("Date Initiated can't be in the future.");
                      if (v && deviation.date_of_occurrence && v < deviation.date_of_occurrence)
                        return setActionError("Date Initiated must be on or after Date of Occurrence.");
                      saveField({ date_initiated: v || null });
                    }}
                  />
                ) : (
                  <p className="text-foreground">
                    {deviation.date_initiated ? formatDate(deviation.date_initiated) : "—"}
                  </p>
                ),
              )}
              {cell(
                "Due Date",
                <p className="flex items-center gap-1.5 text-foreground">
                  {deviation.due_date ? formatDate(deviation.due_date) : "—"}
                  <OverdueBadge due={deviation.due_date} open={!isTerminal} />
                </p>,
              )}
              {deviation.date_completed && readCell("Date Completed", formatDate(deviation.date_completed))}
            </div>
            <div className="flex flex-col gap-4">
              {overdueDays > 0 &&
                cell(
                  "Days Overdue",
                  <p className="text-destructive font-medium tabular-nums">{overdueDays}</p>,
                )}
              {cell(
                "Notify on Overdue",
                <label className="flex items-center gap-2 text-foreground">
                  <input
                    type="checkbox"
                    checked={deviation.notify_on_overdue}
                    disabled={locked || updateNotifyOnOverdue.isPending}
                    onChange={(e) => updateNotifyOnOverdue.mutate(e.target.checked)}
                    className="size-3.5 rounded border-input accent-primary disabled:opacity-50"
                  />
                  {deviation.notify_on_overdue ? "Enabled" : "Disabled"}
                </label>,
              )}
              {readCell("Active", deviation.is_active ? "Yes" : "No (archived)")}
              {readCell("Date Created", formatDate(deviation.created_at))}
              {deviation.state === "cancelled" &&
                readCell("Cancellation reason", deviation.cancelled_reason || "—")}
            </div>
          </div>
        </SectionCard>

        <SectionCard title="Deviation Details">
          <div className="py-4 flex flex-col gap-4 text-sm">
            {deviation.secondary_classification && (
              <div className="flex flex-col gap-4 md:w-1/2 md:pr-4">
                {deviation.secondary_classification === "glp" &&
                  readCell("GLP Subsection", glpSubsectionName(deviation.glp_subsection_id))}
                {carriesSop && textCell("SOP Number", "sop_number")}
                {carriesSop && textCell("SOP Section Number", "sop_section")}
                {carriesSop && textCell("SOP Section Title", "sop_section_title")}
                {isMethod && textCell("Method Number", "method_number")}
                {isMethod && textCell("Method Section Number", "method_section")}
                {isMethod && textCell("Method Section Title", "method_section_title")}
                {isMethod && textCell("Sequence", "method_sequence")}
                {deviation.secondary_classification === "protocol" &&
                  textCell("Protocol Section Number", "protocol_section")}
                {deviation.secondary_classification === "protocol" &&
                  textCell("Protocol Section Title", "protocol_section_title")}
              </div>
            )}
            {canEdit ? (
              <>
                <BlockFieldEditor
                  key={`${deviation.id}-directive-${deviation.directive ?? ""}`}
                  label="Directive Deviated From"
                  rich
                  initial={deviation.directive ?? ""}
                  saving={updateQuickField.isPending}
                  onSave={(v) => saveField({ directive: v })}
                />
                <BlockFieldEditor
                  key={`${deviation.id}-description-${deviation.description}`}
                  label="Description of Deviation Event"
                  rich
                  required
                  initial={plainTextToRichText(deviation.description)}
                  saving={updateQuickField.isPending}
                  onSave={(v) => v && saveField({ description: v })}
                />
              </>
            ) : (
              <>
                {cell(
                  "Directive Deviated From",
                  <RichTextView
                    html={deviation.directive}
                    className="text-foreground break-words"
                    emptyFallback={<p className="text-foreground">—</p>}
                  />,
                )}
                {cell(
                  "Description of Deviation Event",
                  <RichTextView
                    html={plainTextToRichText(deviation.description)}
                    className="text-foreground break-words"
                  />,
                )}
              </>
            )}
            {textCell("Affected Sample(s)/Affected Animal(s)", "affected_animal")}
          </div>
        </SectionCard>

        <div className="rounded-xl border border-border bg-card">
          <div role="tablist" className="flex flex-wrap gap-1 px-3 pt-2 border-b border-border bg-muted/20 rounded-t-xl">
            {(
              [
                ["impact", "Impact & Dates"],
                ["additional", "Additional Information"],
                ["capas", `CAPAs (${deviationCapas.length})`],
              ] as const
            ).map(([key, label]) => (
              <button
                key={key}
                type="button"
                role="tab"
                aria-selected={notebookTab === key}
                onClick={() => setNotebookTab(key)}
                className={cn(
                  "px-3 py-2 text-xs font-medium border-b-2 -mb-px transition-colors",
                  notebookTab === key
                    ? "border-primary text-foreground"
                    : "border-transparent text-muted-foreground hover:text-foreground",
                )}
              >
                {label}
              </button>
            ))}
          </div>
          <div className="px-4 py-4 text-sm">
            {notebookTab === "impact" && (
              <div className="flex flex-col gap-4">
                {canEdit ? (
                  <BlockFieldEditor
                    key={`${deviation.id}-impact-${deviation.impact_note ?? ""}`}
                    label="Impact Assessment"
                    rich
                    draftFrom={{
                      module: "deviation_tracker",
                      entity: "deviations",
                      recordId: deviation.id,
                    }}
                    initial={deviation.impact_note ?? ""}
                    saving={updateQuickField.isPending}
                    onSave={(v) => saveField({ impact_note: v })}
                  />
                ) : (
                  cell(
                    "Impact Assessment",
                    <RichTextView
                      html={deviation.impact_note}
                      className="text-foreground break-words"
                      emptyFallback={<p className="text-foreground">—</p>}
                    />,
                  )
                )}
                <div>
                  <p className="text-xs font-semibold text-muted-foreground uppercase tracking-wide mb-2">
                    Signature Dates
                  </p>
                  <div className="grid grid-cols-1 sm:grid-cols-3 gap-4">
                    {readCell("SD Acknowledgement Date", signedOn("deviation_review"))}
                    {readCell("Author Signed Date", signedOn("deviation_author_sign"))}
                    {readCell("Study Director Signed Date", signedOn("deviation_final_sign"))}
                  </div>
                </div>
              </div>
            )}
            {notebookTab === "additional" &&
              (canEdit ? (
                <BlockFieldEditor
                  key={`${deviation.id}-additional-${deviation.additional_information ?? ""}`}
                  label="Additional Information"
                  draftFrom={{
                    module: "deviation_tracker",
                    entity: "deviations",
                    recordId: deviation.id,
                  }}
                  initial={deviation.additional_information ?? ""}
                  placeholder="Enter any additional information about this deviation…"
                  saving={updateQuickField.isPending}
                  onSave={(v) => saveField({ additional_information: v })}
                />
              ) : (
                <p className="text-foreground whitespace-pre-wrap break-words">
                  {deviation.additional_information || "—"}
                </p>
              ))}
            {notebookTab === "capas" &&
              (deviationCapas.length === 0 ? (
                <p className="text-muted-foreground">No CAPA has been raised for this deviation.</p>
              ) : (
                <div className="overflow-x-auto">
                  <table className="w-full text-sm">
                    <thead>
                      <tr className="border-b border-border">
                        {["CAPA Number", "CAPA Type", "Assigned To", "Target Completion Date", "Status"].map(
                          (h) => (
                            <th
                              key={h}
                              className="px-3 py-2 text-left text-xs font-medium text-muted-foreground uppercase tracking-wide whitespace-nowrap"
                            >
                              {h}
                            </th>
                          ),
                        )}
                      </tr>
                    </thead>
                    <tbody>
                      {deviationCapas.map((c) => (
                        <tr
                          key={c.id}
                          onClick={() => router.push(`/deviation_tracker/capas/${c.id}`)}
                          className="border-b border-border last:border-0 hover:bg-muted/20 cursor-pointer"
                        >
                          <td className="px-3 py-2 font-mono">{c.capa_number}</td>
                          <td className="px-3 py-2">{CAPA_TYPE_LABELS[c.capa_type]}</td>
                          <td className="px-3 py-2">{userName(c.owner_id)}</td>
                          <td className="px-3 py-2">
                            {c.target_completion_date ? formatDate(c.target_completion_date) : "—"}
                          </td>
                          <td className="px-3 py-2">{CAPA_STATE_LABELS[c.state]}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              ))}
          </div>
        </div>

        {!locked && canInvestigate ? (
          <InvestigationEditor
            key={`investigation-${deviation.id}`}
            deviationId={deviation.id}
            initialImmediateContainment={deviation.immediate_containment_action ?? ""}
            initialInvestigationSummary={deviation.investigation_summary ?? ""}
            initialRootCauseSummary={deviation.root_cause_summary ?? ""}
            saving={updateInvestigation.isPending}
            error={investigationError}
            onSave={(payload) => updateInvestigation.mutate(payload)}
          />
        ) : (
          (deviation.immediate_containment_action ||
            deviation.investigation_summary ||
            deviation.root_cause_summary) && (
            <SectionCard title="Investigation">
              <div className="py-4 flex flex-col gap-3 text-sm">
                {cell(
                  "Immediate Containment Action",
                  <p className="text-foreground whitespace-pre-wrap break-words">
                    {deviation.immediate_containment_action || "—"}
                  </p>,
                )}
                {cell(
                  "Investigation Summary",
                  <p className="text-foreground whitespace-pre-wrap break-words">
                    {deviation.investigation_summary || "—"}
                  </p>,
                )}
                {cell(
                  "Root Cause Summary",
                  <p className="text-foreground whitespace-pre-wrap break-words">
                    {deviation.root_cause_summary || "—"}
                  </p>,
                )}
              </div>
            </SectionCard>
          )
        )}

        {!locked && canFinalSign ? (
          <DispositionEditor
            key={`disposition-${deviation.id}`}
            initialOutcome={deviation.disposition_outcome ?? ""}
            initialReason={deviation.disposition_reason ?? ""}
            saving={updateDisposition.isPending}
            error={dispositionError}
            onSave={(payload) => updateDisposition.mutate(payload)}
          />
        ) : (
          deviation.disposition_outcome && (
            <SectionCard title="Disposition">
              <div className="py-4 flex flex-col gap-3 text-sm">
                <div>
                  <p className="text-xs text-muted-foreground">Disposition Outcome</p>
                  <p className="text-foreground">
                    {DEVIATION_DISPOSITION_LABELS[deviation.disposition_outcome]}
                  </p>
                </div>
                <div>
                  <p className="text-xs text-muted-foreground">Disposition Reason</p>
                  <p className="text-foreground">{deviation.disposition_reason || "—"}</p>
                </div>
              </div>
            </SectionCard>
          )
        )}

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
          <Attachments resModel={ENTITY_TYPE} resId={deviation.id} />
        </div>

        <SectionCard title="History">
          <div className="py-4">
            <Chatter resModel={ENTITY_TYPE} resId={deviation.id} />
          </div>
        </SectionCard>
      </div>

      {cancelOpen && (
        <ReasonDialog
          title={`Cancel ${deviation.deviation_number}`}
          message="A cancelled deviation is final and can no longer be edited. The reason is kept in the audit trail."
          confirmLabel="Cancel deviation"
          pending={transition.isPending}
          error={transition.error}
          onCancel={() => {
            transition.reset();
            setCancelOpen(false);
          }}
          onConfirm={(reason) => transition.mutate({ target: "cancelled", reason })}
        />
      )}

      <ConfirmDialog
        open={archiveOpen}
        title={deviation.is_active ? "Archive deviation" : "Unarchive deviation"}
        message={
          deviation.is_active
            ? `${deviation.deviation_number} will be hidden from the list and become read-only until it is unarchived.`
            : `${deviation.deviation_number} will be listed again and can be edited if it is still open.`
        }
        confirmLabel={deviation.is_active ? "Archive" : "Unarchive"}
        destructive={deviation.is_active}
        pending={toggleArchived.isPending}
        error={toggleArchived.error}
        onConfirm={() => toggleArchived.mutate()}
        onCancel={() => {
          toggleArchived.reset();
          setArchiveOpen(false);
        }}
      />

      {signingTarget && SIGN_CONFIG[signingTarget] && (
        <SignatureConfirmDialog
          credential="pin"
          checkRecord={{ module: "deviation_tracker", entity: "deviations", recordId: deviation.id }}
          title={SIGN_CONFIG[signingTarget].title}
          attestationText={SIGN_CONFIG[signingTarget].attestationText}
          reasonLabel="Reason"
          reasonRequired={SIGN_CONFIG[signingTarget].reasonRequired}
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
    </div>
  );
}
