"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertCircle, Loader2, Printer } from "lucide-react";

import {
  getDeviation,
  getDeviationSignatures,
  updateDeviation,
  transitionDeviation,
  convertDeviationToCapa,
  fetchDeviationPdf,
  refreshHistory,
  QADM_LIMITS,
  DEVIATION_STATE_LABELS,
  DEVIATION_RECORD_TYPE_LABELS,
  DEVIATION_DISPOSITION_LABELS,
  type DeviationResponse,
  type DeviationState,
  type DeviationDispositionOutcome,
  type DeviationUpdateInput,
  DEVIATION_PAGER_SCOPE,
  fetchDeviationPagerPage,
} from "@/lib/qadm";
import {
  clearField,
  fieldErrorsFrom,
  formErrorFrom,
  isNotFound,
  type FieldErrors,
} from "@/lib/api-errors";
import { queryKeys } from "@/lib/query-keys";
import { toast } from "@/lib/toast";
import { useAppPermissions } from "@/lib/use-app-permissions";
import { useUnsavedChanges } from "@/lib/use-unsaved-changes";
import { useSettings } from "@/context/settings-context";

import { Chatter } from "@/components/shared/Chatter/Chatter";
import { LinkedDocuments } from "@/components/shared/LinkedDocuments";
import { RecordNotFound } from "@/components/shared/RecordNotFound";
import { RecordPager } from "@/components/shared/RecordPager";
import { SignatureConfirmDialog } from "@/components/shared/SignatureConfirmDialog";
import { QadmDetailHeader } from "./QadmDetailHeader";
import { useQadmUsers, useTransitionGuards } from "./qadm-hooks";
import { ReasonDialog } from "./ReasonDialog";
import { StatusBadge } from "./StatusBadge";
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

const primary =
  "rounded-lg bg-primary px-3 py-1.5 text-xs font-medium text-primary-foreground hover:bg-primary/90 disabled:opacity-40 disabled:cursor-not-allowed transition-colors";
const sectionSave =
  "rounded-md border border-border px-2 py-1 text-xs font-medium text-foreground hover:bg-muted/50 disabled:opacity-50 transition-colors";

const DISPOSITION_OPTIONS: [DeviationDispositionOutcome, string][] = Object.entries(
  DEVIATION_DISPOSITION_LABELS,
) as [DeviationDispositionOutcome, string][];

export function DeviationDetailContent({ deviationId }: { deviationId: string }) {
  const router = useRouter();
  const qc = useQueryClient();
  const perms = useAppPermissions("qadm");
  const { formatDateTime } = useSettings();
  const { userName } = useQadmUsers();
  const [fieldErrors, setFieldErrors] = useState<FieldErrors>({});

  const [signingTarget, setSigningTarget] = useState<DeviationState | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [pdfLoading, setPdfLoading] = useState(false);

  const [description, setDescription] = useState("");
  const [containmentAction, setContainmentAction] = useState("");
  const [investigationSummary, setInvestigationSummary] = useState("");
  const [rootCauseSummary, setRootCauseSummary] = useState("");
  const [dispositionOutcome, setDispositionOutcome] = useState<DeviationDispositionOutcome | "">(
    "",
  );
  const [dispositionReason, setDispositionReason] = useState("");
  const [hydratedId, setHydratedId] = useState<string | null>(null);

  const { data: deviation, isLoading, error } = useQuery({
    queryKey: queryKeys.qadm.deviations.detail(deviationId),
    queryFn: () => getDeviation(deviationId),
    staleTime: 0,
    retry: (count, err) => !isNotFound(err) && count < 2,
  });

  const { blocked } = useTransitionGuards(
    "deviations",
    deviationId,
    queryKeys.qadm.deviations.transitions(deviationId),
    { enabled: !!deviation },
  );

  const { data: signatures = [] } = useQuery({
    queryKey: queryKeys.qadm.deviations.signatures(deviationId),
    queryFn: () => getDeviationSignatures(deviationId),
    enabled: !!deviation,
  });

  // Same "edit then explicit Save" pattern as CapaDetailContent — re-seed
  // local state whenever the server record changes.
  function seed(d: DeviationResponse, keys?: (keyof DeviationUpdateInput)[]) {
    const has = (k: keyof DeviationUpdateInput) => !keys || keys.includes(k);
    if (has("description")) setDescription(d.description);
    if (has("immediate_containment_action"))
      setContainmentAction(d.immediate_containment_action ?? "");
    if (has("investigation_summary")) setInvestigationSummary(d.investigation_summary ?? "");
    if (has("root_cause_summary")) setRootCauseSummary(d.root_cause_summary ?? "");
    if (has("disposition_outcome")) setDispositionOutcome(d.disposition_outcome ?? "");
    if (has("disposition_reason")) setDispositionReason(d.disposition_reason ?? "");
  }
  if (deviation && hydratedId !== deviation.id) {
    setHydratedId(deviation.id);
    seed(deviation);
  }

  const descriptionDirty =
    !!deviation &&
    (description !== deviation.description ||
      containmentAction !== (deviation.immediate_containment_action ?? ""));
  const investigationDirty =
    !!deviation &&
    (investigationSummary !== (deviation.investigation_summary ?? "") ||
      rootCauseSummary !== (deviation.root_cause_summary ?? ""));
  const dispositionDirty =
    !!deviation &&
    (dispositionOutcome !== (deviation.disposition_outcome ?? "") ||
      dispositionReason !== (deviation.disposition_reason ?? ""));
  const anyDirty = descriptionDirty || investigationDirty || dispositionDirty;
  const { guard, dialog: unsavedDialog } = useUnsavedChanges(anyDirty);

  function invalidate() {
    qc.invalidateQueries({ queryKey: queryKeys.qadm.deviations.detail(deviationId) });
    qc.invalidateQueries({ queryKey: queryKeys.qadm.deviations.signatures(deviationId) });
    qc.invalidateQueries({ queryKey: queryKeys.qadm.deviations.transitions(deviationId) });
    qc.invalidateQueries({ queryKey: queryKeys.qadm.deviations.all() });
    refreshHistory("qadm_deviation", deviationId);
  }

  const save = useMutation({
    mutationFn: (fields: DeviationUpdateInput) => updateDeviation(deviationId, fields),
    onSuccess: (data, fields) => {
      seed(data, Object.keys(fields) as (keyof DeviationUpdateInput)[]);
      qc.setQueryData(queryKeys.qadm.deviations.detail(deviationId), data);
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

  const [reasonTarget, setReasonTarget] = useState<DeviationState | null>(null);

  const transition = useMutation({
    mutationFn: (vars: { target: DeviationState; reason?: string; pin?: string }) =>
      transitionDeviation(deviationId, vars),
    onSuccess: (_data, vars) => {
      setSigningTarget(null);
      setReasonTarget(null);
      setActionError(null);
      invalidate();
      toast(`Moved to ${DEVIATION_STATE_LABELS[vars.target]}`);
    },
    onError: (err) => {
      if (!signingTarget && !reasonTarget) setActionError(formErrorFrom(err));
    },
  });

  const convertToCapa = useMutation({
    mutationFn: () => convertDeviationToCapa(deviationId),
    onSuccess: (capa) => {
      toast(`CAPA ${capa.capa_number} created`);
      router.push(`/qadm/capas/${capa.id}`);
    },
    onError: (err) => setActionError(formErrorFrom(err)),
  });

  function moveUnsigned(target: DeviationState, requiresReason: boolean) {
    setActionError(null);
    transition.reset();
    if (requiresReason) setReasonTarget(target);
    else transition.mutate({ target });
  }

  function onField(setter: (v: string) => void, field: string) {
    return (e: React.ChangeEvent<HTMLTextAreaElement>) => {
      setter(e.target.value);
      setFieldErrors((er) => clearField(er, field));
    };
  }

  async function handleViewPdf() {
    if (pdfLoading) return;
    setPdfLoading(true);
    try {
      const blob = await fetchDeviationPdf(deviationId);
      window.open(URL.createObjectURL(blob), "_blank", "noopener");
    } catch (err) {
      setActionError(formErrorFrom(err, "Couldn't open the PDF."));
    } finally {
      setPdfLoading(false);
    }
  }

  if (isNotFound(error)) {
    return <RecordNotFound listHref="/qadm/deviations" listLabel="Deviations" what="deviation" />;
  }
  if (isLoading || !deviation) {
    return <p className="p-6 text-sm text-muted-foreground">Loading deviation…</p>;
  }

  const canInvestigate = perms.has("deviation_investigate");
  const canDisposition = perms.has("deviation_disposition");
  const canManageCapa = perms.has("capa_manage");
  const isTerminal = deviation.state === "closed" || deviation.state === "cancelled";

  const canEditEarly =
    canInvestigate && !isTerminal && deviation.state !== "disposition_pending";
  const canEditDisposition = canDisposition && deviation.state === "disposition_pending";
  const unsaved = anyDirty ? "Save your changes first." : null;
  const guardTitle = (target: DeviationState) => unsaved ?? blocked(target) ?? undefined;
  const guardDisabled = (target: DeviationState) =>
    !!unsaved || !!blocked(target) || transition.isPending;

  return (
    <div className="flex flex-col h-full">
      <QadmDetailHeader
        pager={
          <RecordPager
            scope={DEVIATION_PAGER_SCOPE}
            id={deviationId}
            fetchPage={fetchDeviationPagerPage}
            hrefFor={(did) => `/qadm/deviations/${did}`}
          />
        }
        crumbs={[
          { label: "QADM", href: "/qadm" },
          { label: "Deviations", href: "/qadm/deviations" },
        ]}
        title={deviation.deviation_number}
        badges={
          <StatusBadge status={deviation.state} label={DEVIATION_STATE_LABELS[deviation.state]} />
        }
        actions={
          <>
            {deviation.state === "draft" && canInvestigate && (
              <button
                onClick={() => moveUnsigned("investigation", false)}
                disabled={guardDisabled("investigation")}
                title={guardTitle("investigation")}
                className={primary}
              >
                Start Investigation
              </button>
            )}
            {deviation.state === "investigation" && canInvestigate && (
              <button
                onClick={() => moveUnsigned("disposition_pending", false)}
                disabled={guardDisabled("disposition_pending")}
                title={guardTitle("disposition_pending")}
                className={primary}
              >
                Ready for Disposition
              </button>
            )}
            {deviation.state === "disposition_pending" && canDisposition && (
              <button
                onClick={() => {
                  transition.reset();
                  setSigningTarget("closed");
                }}
                disabled={guardDisabled("closed")}
                title={guardTitle("closed")}
                className={primary}
              >
                Close
              </button>
            )}
            {!isTerminal && canInvestigate && (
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

        <SectionCard title="Record">
          <div className="py-4 grid grid-cols-1 sm:grid-cols-3 gap-4 text-sm">
            <div>
              <p className="text-xs text-muted-foreground">Type</p>
              <p className="text-foreground">
                {DEVIATION_RECORD_TYPE_LABELS[deviation.record_type]}
              </p>
            </div>
            {deviation.recurrence_flag && (
              <div>
                <p className="text-xs text-muted-foreground">Recurrence</p>
                <p className="text-foreground">Repeat occurrence</p>
              </div>
            )}
            {deviation.state === "cancelled" && (
              <div className="sm:col-span-3">
                <p className="text-xs text-muted-foreground">Cancellation reason</p>
                <p className="text-foreground">{deviation.cancelled_reason || "—"}</p>
              </div>
            )}
          </div>
        </SectionCard>

        <SectionCard
          title="Description"
          action={
            canEditEarly && (
              <button
                disabled={save.isPending || !descriptionDirty || !description.trim()}
                title={
                  !description.trim()
                    ? "Description is required."
                    : !descriptionDirty
                      ? "Nothing to save — no changes yet."
                      : undefined
                }
                onClick={() =>
                  save.mutate({
                    description: description.trim(),
                    immediate_containment_action: containmentAction.trim() || null,
                  })
                }
                className={sectionSave}
              >
                Save
              </button>
            )
          }
        >
          <div className="py-4 flex flex-col gap-3">
            <div className="flex flex-col gap-1">
              <label className="text-xs font-medium text-muted-foreground">Description</label>
              {canEditEarly ? (
                <>
                  <textarea
                    aria-label="Description"
                    value={description}
                    maxLength={QADM_LIMITS.longText}
                    onChange={onField(setDescription, "description")}
                    rows={3}
                    className="w-full rounded-lg border border-border bg-background px-3 py-2 text-sm text-foreground focus:outline-none focus:ring-1 focus:ring-primary"
                  />
                  <FieldError
                    message={
                      fieldErrors.description ??
                      (!description.trim() ? "Description is required." : undefined)
                    }
                  />
                </>
              ) : (
                <p className="text-sm text-foreground whitespace-pre-wrap">
                  {deviation.description}
                </p>
              )}
            </div>
            <div className="flex flex-col gap-1">
              <div className="flex items-center gap-1.5">
                <label className="text-xs font-medium text-muted-foreground">
                  Immediate Containment Action
                </label>
                {canEditEarly && (
                  <AiDraftButton
                    fieldLabel="Immediate Containment Action"
                    currentText={containmentAction}
                    record={{ module: "qadm", entity: "deviations", recordId: deviation.id }}
                    onInsert={(t) => setContainmentAction(t.slice(0, QADM_LIMITS.longText))}
                  />
                )}
              </div>
              {canEditEarly ? (
                <>
                  <textarea
                    aria-label="Immediate containment action"
                    value={containmentAction}
                    maxLength={QADM_LIMITS.longText}
                    onChange={onField(setContainmentAction, "immediate_containment_action")}
                    rows={2}
                    className="w-full rounded-lg border border-border bg-background px-3 py-2 text-sm text-foreground focus:outline-none focus:ring-1 focus:ring-primary"
                  />
                  <FieldError message={fieldErrors.immediate_containment_action} />
                </>
              ) : (
                <p className="text-sm text-foreground whitespace-pre-wrap">
                  {deviation.immediate_containment_action || "—"}
                </p>
              )}
            </div>
          </div>
        </SectionCard>

        <SectionCard
          title="Investigation"
          action={
            canEditEarly && (
              <button
                disabled={save.isPending || !investigationDirty}
                title={!investigationDirty ? "Nothing to save — no changes yet." : undefined}
                onClick={() =>
                  save.mutate({
                    investigation_summary: investigationSummary.trim() || null,
                    root_cause_summary: rootCauseSummary.trim() || null,
                  })
                }
                className={sectionSave}
              >
                Save
              </button>
            )
          }
        >
          <div className="py-4 flex flex-col gap-3">
            <div className="flex flex-col gap-1">
              <div className="flex items-center gap-1.5">
                <label className="text-xs font-medium text-muted-foreground">
                  Investigation Summary
                </label>
                {canEditEarly && (
                  <AiDraftButton
                    fieldLabel="Investigation Summary"
                    currentText={investigationSummary}
                    record={{ module: "qadm", entity: "deviations", recordId: deviation.id }}
                    onInsert={(t) => setInvestigationSummary(t.slice(0, QADM_LIMITS.longText))}
                  />
                )}
              </div>
              {canEditEarly ? (
                <>
                  <textarea
                    aria-label="Investigation summary"
                    value={investigationSummary}
                    maxLength={QADM_LIMITS.longText}
                    onChange={onField(setInvestigationSummary, "investigation_summary")}
                    rows={3}
                    className="w-full rounded-lg border border-border bg-background px-3 py-2 text-sm text-foreground focus:outline-none focus:ring-1 focus:ring-primary"
                  />
                  <FieldError message={fieldErrors.investigation_summary} />
                </>
              ) : (
                <p className="text-sm text-foreground whitespace-pre-wrap">
                  {deviation.investigation_summary || "—"}
                </p>
              )}
            </div>
            <div className="flex flex-col gap-1">
              <div className="flex items-center gap-1.5">
                <label className="text-xs font-medium text-muted-foreground">Root Cause Summary</label>
                {canEditEarly && (
                  <AiDraftButton
                    fieldLabel="Root Cause Summary"
                    currentText={rootCauseSummary}
                    record={{ module: "qadm", entity: "deviations", recordId: deviation.id }}
                    onInsert={(t) => setRootCauseSummary(t.slice(0, QADM_LIMITS.longText))}
                  />
                )}
              </div>
              {canEditEarly ? (
                <>
                  <textarea
                    aria-label="Root cause summary"
                    value={rootCauseSummary}
                    maxLength={QADM_LIMITS.longText}
                    onChange={onField(setRootCauseSummary, "root_cause_summary")}
                    rows={2}
                    className="w-full rounded-lg border border-border bg-background px-3 py-2 text-sm text-foreground focus:outline-none focus:ring-1 focus:ring-primary"
                  />
                  <FieldError message={fieldErrors.root_cause_summary} />
                </>
              ) : (
                <p className="text-sm text-foreground whitespace-pre-wrap">
                  {deviation.root_cause_summary || "—"}
                </p>
              )}
            </div>
          </div>
        </SectionCard>

        {(deviation.state === "disposition_pending" || deviation.disposition_outcome) && (
          <SectionCard
            title="Disposition"
            action={
              canEditDisposition && (
                <button
                  disabled={save.isPending || !dispositionDirty}
                  title={!dispositionDirty ? "Nothing to save — no changes yet." : undefined}
                  onClick={() =>
                    save.mutate({
                      disposition_outcome: dispositionOutcome || null,
                      disposition_reason: dispositionReason.trim() || null,
                    })
                  }
                  className={sectionSave}
                >
                  Save
                </button>
              )
            }
          >
            <div className="py-4 flex flex-col gap-3">
              <div className="flex flex-col gap-1 max-w-sm">
                <label className="text-xs font-medium text-muted-foreground">Outcome</label>
                {canEditDisposition ? (
                  <select
                    aria-label="Disposition outcome"
                    value={dispositionOutcome}
                    onChange={(e) =>
                      setDispositionOutcome(e.target.value as DeviationDispositionOutcome)
                    }
                    className="rounded-lg border border-border bg-background px-3 py-2 text-sm text-foreground h-9"
                  >
                    <option value="">Select an outcome…</option>
                    {DISPOSITION_OPTIONS.map(([value, label]) => (
                      <option key={value} value={value}>
                        {label}
                      </option>
                    ))}
                  </select>
                ) : (
                  <p className="text-sm text-foreground">
                    {deviation.disposition_outcome
                      ? DEVIATION_DISPOSITION_LABELS[deviation.disposition_outcome]
                      : "—"}
                  </p>
                )}
                {dispositionOutcome === "capa_required" && !deviation.capa_id && (
                  <div className="flex items-center gap-2 mt-1">
                    <p className="text-xs text-amber-600 dark:text-amber-400">
                      This disposition cannot close until a CAPA is linked.
                    </p>
                    {canManageCapa && (
                      <button
                        type="button"
                        onClick={() => convertToCapa.mutate()}
                        disabled={convertToCapa.isPending}
                        className="rounded-md border border-border px-2 py-1 text-xs font-medium text-foreground hover:bg-muted/50 disabled:opacity-50 transition-colors shrink-0"
                      >
                        {convertToCapa.isPending ? "Converting…" : "Convert to CAPA"}
                      </button>
                    )}
                  </div>
                )}
                {deviation.capa_id && (
                  <button
                    type="button"
                    onClick={() => guard(() => router.push(`/qadm/capas/${deviation.capa_id}`))}
                    className="text-primary hover:underline text-left text-xs mt-1"
                  >
                    View linked CAPA →
                  </button>
                )}
              </div>
              <div className="flex flex-col gap-1">
                <label className="text-xs font-medium text-muted-foreground">Reason</label>
                {canEditDisposition ? (
                  <>
                    <textarea
                      aria-label="Disposition reason"
                      value={dispositionReason}
                      maxLength={QADM_LIMITS.reason}
                      onChange={onField(setDispositionReason, "disposition_reason")}
                      rows={2}
                      className="w-full rounded-lg border border-border bg-background px-3 py-2 text-sm text-foreground focus:outline-none focus:ring-1 focus:ring-primary"
                    />
                    <FieldError message={fieldErrors.disposition_reason} />
                  </>
                ) : (
                  <p className="text-sm text-foreground whitespace-pre-wrap">
                    {deviation.disposition_reason || "—"}
                  </p>
                )}
              </div>
            </div>
          </SectionCard>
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
            <LinkedDocuments resModel="qadm_deviation" resId={deviation.id} />
          </div>
        </SectionCard>

        <SectionCard title="History">
          <div className="py-4">
            <Chatter resModel="qadm_deviation" resId={deviation.id} />
          </div>
        </SectionCard>
      </div>

      <ReasonDialog
        open={reasonTarget !== null}
        title={reasonTarget === "cancelled" ? "Cancel this record?" : "Reason for this change"}
        confirmLabel={reasonTarget === "cancelled" ? "Cancel Record" : "Confirm change"}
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
          checkRecord={{ module: "qadm", entity: "deviations", recordId: deviation.id }}
          title="Close Deviation"
          attestationText="I confirm the disposition recorded above is correct and this record is ready to close."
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
