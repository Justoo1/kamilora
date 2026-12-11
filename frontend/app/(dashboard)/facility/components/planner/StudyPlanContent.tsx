"use client";

import { useState } from "react";
import Link from "next/link";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import {
  AlertCircle,
  BadgeCheck,
  CheckCircle2,
  CircleAlert,
  Download,
  FileUp,
  Loader2,
  ReceiptText,
  RefreshCw,
} from "lucide-react";

import {
  DESIGN_FILE_ACCEPT,
  DESIGN_SOURCE_LABELS,
  PLAN_LIMITS,
  PLAN_STATUS_LABELS,
  acceptPlanDefaults,
  answerPlanQuestion,
  approveStudyModel,
  downloadStudyDesign,
  getSaleOrderDesignSource,
  getStudyPlan,
  getStudyPlanHistory,
  importStudyDesignFromSaleOrder,
  rereadStudyDesign,
  uploadStudyDesign,
  type DesignAnalysis,
  type PlanQuestion,
  type StudyPlan,
} from "@/lib/facility-planner";
import { queryKeys } from "@/lib/query-keys";

import { Chatter } from "@/components/shared/Chatter/Chatter";
import { ConfirmDialog } from "@/components/shared/ConfirmDialog";
import { Modal } from "@/components/shared/Modal";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { RecordNotFound } from "@/components/shared/RecordNotFound";
import { useSettings } from "@/context/settings-context";

import { fieldErrorsFrom, formErrorFrom, isNotFound } from "@/lib/api-errors";
import { toast } from "@/lib/toast";
import { cn } from "@/lib/utils";

import { BUTTON_PRIMARY, BUTTON_SECONDARY, BUTTON_SMALL, Card, DesignText, Pill, Quote, SectionCard, SectionHeader, SeverityPill, Tabs, inputCls, FileChooser } from "./parts";
import { DatesPanel } from "./DatesPanel";
import { ProgressPanel } from "./ProgressPanel";
import { ProtocolPanel } from "./ProtocolPanel";
import { StudyModelEditor } from "./StudyModelEditor";

// The study plan of one reservation (docs/FACILITY_STUDY_PLANNER_DESIGN.md):
// import the study design, review what the engine read, answer its questions,
// adjust the study model and approve it. Ported from Alf Botchway's Study
// Scheduler review screen, then dates and applying the plan (DatesPanel).

type Tab = "questions" | "model" | "dates" | "progress" | "protocol" | "design" | "history";

/** Keep the page, its history and the reservation's Chatter in step with a save. */
function usePlanUpdate(reservationId: string) {
  const qc = useQueryClient();
  return (plan: StudyPlan) => {
    qc.setQueryData(queryKeys.facility.plan.detail(reservationId), plan);
    void qc.invalidateQueries({ queryKey: queryKeys.facility.plan.history(reservationId) });
  };
}

export function StudyPlanContent({ reservationId }: { reservationId: string }) {
  const [tab, setTab] = useState<Tab>("questions");
  const [replacing, setReplacing] = useState(false);
  const { data: plan, error, isLoading } = useQuery({
    queryKey: queryKeys.facility.plan.detail(reservationId),
    queryFn: () => getStudyPlan(reservationId),
    staleTime: 0,
    retry: (count, err) => !isNotFound(err) && count < 2,
  });

  if (isNotFound(error)) {
    return <RecordNotFound listHref="/facility/reservations" listLabel="Reservations" what="reservation" />;
  }

  const a = plan?.analysis ?? null;
  const open = a ? a.view.questions.filter((q) => !q.answer && q.severity !== "note").length : 0;

  return (
    <div className="flex flex-col h-full">
      <div className="flex flex-wrap items-center justify-between gap-2 px-5 py-3.5 border-b border-border bg-card/50 shrink-0">
        <div className="min-w-0">
          <p className="text-[11px] text-muted-foreground truncate">
            <Link href="/facility/reservations" className="hover:underline">
              Facility / Reservations
            </Link>
            {" / "}
            <Link href={`/facility/reservations/${reservationId}`} className="hover:underline">
              {plan?.reservation_no ?? "…"}
            </Link>
          </p>
          <h1 className="text-base font-semibold text-foreground leading-tight truncate" title={a?.view.title || undefined}>
            Study plan{a?.view.title ? `: ${a.view.title}` : ""}
          </h1>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <Link href={`/facility/reservations/${reservationId}`} className={BUTTON_SECONDARY}>
            Back to the reservation
          </Link>
        </div>
      </div>

      <div className="flex-1 overflow-auto px-4 py-5 flex flex-col gap-5 max-w-6xl mx-auto w-full [&>*]:shrink-0">
        {error ? (
          <div className="flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
            <AlertCircle className="size-4 shrink-0" />
            {formErrorFrom(error, "Couldn't load the study plan.")}
          </div>
        ) : null}

        {isLoading || !plan ? (
          <div className="rounded-xl border border-border bg-card p-4 animate-pulse flex flex-col gap-3">
            <div className="h-3 bg-muted rounded w-48" />
            <div className="h-2.5 bg-muted rounded w-full" />
            <div className="h-2.5 bg-muted rounded w-3/4" />
          </div>
        ) : null}

        {plan && plan.editable && plan.dates_from_plan ? (
          <p className="rounded-lg border border-blue-300 bg-blue-50 px-4 py-3 text-sm text-blue-950 dark:bg-blue-950 dark:text-blue-100">
            Reservation {plan.reservation_no} was made for this plan. Its check-in and check-out, housing rooms and
            number of test systems are set from the plan each time you apply it, so there is nothing to fill in by hand.
          </p>
        ) : null}
        {plan && !plan.editable ? (
          <p className="rounded-lg border border-border bg-muted/40 px-4 py-3 text-sm text-muted-foreground">
            This reservation is done or cancelled, so its study plan can be read but not changed.
          </p>
        ) : null}

        {plan && (!plan.design || replacing) ? (
          <DesignImportPanel
            plan={plan}
            onDone={() => {
              setReplacing(false);
              setTab("questions");
            }}
            onCancel={plan.design ? () => setReplacing(false) : undefined}
          />
        ) : null}

        {plan && plan.design && a ? (
          <>
            <PlanSummary plan={plan} analysis={a} onReplace={() => setReplacing(true)} />
            {!a.engine_current ? (
              <p className="rounded-lg border border-blue-300 bg-blue-50 px-4 py-3 text-sm text-blue-950 dark:bg-blue-950 dark:text-blue-100">
                The design reader has improved since this design was read. Read it again to use the improvements;
                answers to questions that are still asked are kept.
              </p>
            ) : null}
            <Tabs<Tab>
              value={tab}
              onChange={setTab}
              tabs={[
                {
                  key: "questions",
                  label: (
                    <>
                      Checks &amp; questions
                      {open ? (
                        <span className="ml-1 rounded-full bg-amber-100 px-1.5 text-xs text-amber-900 dark:bg-amber-500/20 dark:text-amber-300">{open}</span>
                      ) : null}
                    </>
                  ),
                },
                { key: "model", label: "Study model" },
                {
                  key: "dates",
                  label: (
                    <>
                      Dates &amp; apply
                      {plan.applied?.outdated ? (
                        <span className="ml-1 rounded-full bg-amber-100 px-1.5 text-xs text-amber-900 dark:bg-amber-500/20 dark:text-amber-300">!</span>
                      ) : null}
                    </>
                  ),
                },
                ...(plan.applied ? [{ key: "progress" as Tab, label: "Progress" }] : []),
                { key: "protocol", label: "Protocol" },
                { key: "design", label: "Design text" },
                { key: "history", label: "History" },
              ]}
            />
            {tab === "questions" ? <ChecksPanel plan={plan} analysis={a} /> : null}
            {tab === "model" ? (
              <StudyModelEditor reservationId={reservationId} analysis={a} editable={plan.editable} />
            ) : null}
            {tab === "dates" ? <DatesPanel plan={plan} analysis={a} /> : null}
            {tab === "progress" ? <ProgressPanel reservationId={reservationId} editable={plan.editable} /> : null}
            {tab === "protocol" ? <ProtocolPanel plan={plan} /> : null}
            {tab === "design" ? (
              <Card className="overflow-x-auto p-4">
                <DesignText html={a.design_html} />
              </Card>
            ) : null}
            {tab === "history" ? <HistoryPanel reservationId={reservationId} /> : null}
          </>
        ) : null}

        {plan ? (
          <SectionCard title="Activity">
            {/* Keyed on the version so a save shows its Chatter note at once (CB-25). */}
            <Chatter key={a?.version ?? 0} resModel="facility.reservation" resId={reservationId} />
          </SectionCard>
        ) : null}
      </div>
    </div>
  );
}

// ── importing the design ────────────────────────────────────────────────────

function DesignImportPanel({
  plan,
  onDone,
  onCancel,
}: {
  plan: StudyPlan;
  onDone: () => void;
  onCancel?: () => void;
}) {
  const update = usePlanUpdate(plan.reservation_id);
  const [file, setFile] = useState<File | null>(null);
  const [fileError, setFileError] = useState<string | null>(null);
  const [formError, setFormError] = useState<string | null>(null);
  const [orderOpen, setOrderOpen] = useState(false);
  const [inputKey, setInputKey] = useState(0);

  const upload = useMutation({
    mutationFn: (f: File) => uploadStudyDesign(plan.reservation_id, f),
    onSuccess: (p) => {
      update(p);
      setFile(null);
      setInputKey((k) => k + 1);
      toast(`Design read: ${p.analysis?.open_errors ?? 0} problem(s) and ${p.analysis?.open_decisions ?? 0} decision(s) to answer.`);
      onDone();
    },
    onError: (e) => {
      setFileError(fieldErrorsFrom(e).file ?? null);
      setFormError(formErrorFrom(e, "Couldn't read the design."));
    },
  });

  function pick(f: File | null) {
    setFile(f);
    setFormError(null);
    if (!f) {
      setFileError(null);
      return;
    }
    const ext = f.name.slice(f.name.lastIndexOf(".")).toLowerCase();
    if (!DESIGN_FILE_ACCEPT.split(",").includes(ext)) {
      setFileError("Upload the design as a Word (.docx), PDF, HTML or text file.");
    } else if (f.size > PLAN_LIMITS.designBytes) {
      setFileError(`This file is larger than ${PLAN_LIMITS.designBytes / (1024 * 1024)} MB.`);
    } else if (f.size === 0) {
      setFileError("This file is empty.");
    } else {
      setFileError(null);
    }
  }

  const disabledWhy = !plan.editable
    ? "The reservation is done or cancelled."
    : !file
      ? "Choose a file first."
      : fileError ?? undefined;

  return (
    <SectionCard
      title={plan.design ? "Replace the study design" : "Study design"}
      action={
        onCancel ? (
          <button type="button" className={BUTTON_SMALL} onClick={onCancel}>
            Cancel
          </button>
        ) : undefined
      }
    >
      <div className="flex flex-col gap-4">
        <p className="text-sm text-muted-foreground">
          The design is read into a study model: groups, animal sets, dosing and every procedure with its timing.
          Anything the reader had to assume becomes a question for you to answer before the model is approved.
          {plan.design
            ? " Replacing it reads the new design; answers to questions that are still asked are kept, and an approved model needs approving again."
            : ""}
        </p>
        <PermissionGate
          appId="facility"
          action="plan"
          fallback={<p className="text-sm text-muted-foreground">A facility coordinator imports the study design.</p>}
        >
          <div className="grid gap-4 md:grid-cols-2">
            <div className="flex flex-col gap-2 rounded-lg border border-border p-3">
              <p className="text-sm font-medium text-foreground">Upload the design</p>
              <p className="text-xs text-muted-foreground">Word (.docx), PDF, HTML or text, up to 10 MB.</p>
              <FileChooser
                inputKey={inputKey}
                accept={DESIGN_FILE_ACCEPT}
                label="Design file"
                file={file}
                onPick={pick}
                disabled={!plan.editable}
              />
              {fileError ? <p className="text-xs text-destructive">{fileError}</p> : null}
              <div>
                <button
                  type="button"
                  className={BUTTON_PRIMARY}
                  disabled={!!disabledWhy || upload.isPending}
                  title={disabledWhy}
                  onClick={() => file && upload.mutate(file)}
                >
                  {upload.isPending ? <Loader2 className="size-3.5 animate-spin" /> : <FileUp className="size-3.5" />}
                  {upload.isPending ? "Reading the design…" : "Upload and read"}
                </button>
                {disabledWhy && !fileError ? <p className="mt-1 text-xs text-muted-foreground">{disabledWhy}</p> : null}
              </div>
            </div>
            <div className="flex flex-col gap-2 rounded-lg border border-border p-3">
              <p className="text-sm font-medium text-foreground">From the study&apos;s sales order</p>
              <p className="text-xs text-muted-foreground">
                The confirmed sales order of this reservation&apos;s Projects study: its Additional info and the
                order lines you choose. Terms and conditions are never read.
              </p>
              <div>
                <button
                  type="button"
                  className={BUTTON_SECONDARY}
                  disabled={!plan.editable}
                  title={!plan.editable ? "The reservation is done or cancelled." : undefined}
                  onClick={() => setOrderOpen(true)}
                >
                  <ReceiptText className="size-3.5" />
                  Choose from the sales order
                </button>
              </div>
            </div>
          </div>
        </PermissionGate>
        {formError ? (
          <div className="flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-3 py-2 text-sm text-destructive">
            <AlertCircle className="size-4 shrink-0" />
            {formError}
          </div>
        ) : null}
      </div>
      {orderOpen ? (
        <SaleOrderDesignDialog
          reservationId={plan.reservation_id}
          onClose={() => setOrderOpen(false)}
          onDone={(p) => {
            update(p);
            setOrderOpen(false);
            toast(`Design read: ${p.analysis?.open_errors ?? 0} problem(s) and ${p.analysis?.open_decisions ?? 0} decision(s) to answer.`);
            onDone();
          }}
        />
      ) : null}
    </SectionCard>
  );
}

function SaleOrderDesignDialog({
  reservationId,
  onClose,
  onDone,
}: {
  reservationId: string;
  onClose: () => void;
  onDone: (plan: StudyPlan) => void;
}) {
  const source = useQuery({
    queryKey: queryKeys.facility.plan.saleOrder(reservationId),
    queryFn: () => getSaleOrderDesignSource(reservationId),
    retry: false,
    staleTime: 0,
  });
  const [useInfo, setUseInfo] = useState(true);
  // null = every line (also lines added to the order later).
  const [lines, setLines] = useState<string[] | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const take = useMutation({
    mutationFn: () => importStudyDesignFromSaleOrder(reservationId, { additional_info: useInfo, line_ids: lines }),
    onSuccess: onDone,
    onError: (e) => {
      const fields = fieldErrorsFrom(e);
      setErr(fields.line_ids ?? fields.file ?? formErrorFrom(e, "Couldn't read the design from the sales order."));
    },
  });

  const all = source.data?.lines ?? [];
  const chosen = lines ?? all.map((l) => l.id);
  const nothing = !useInfo && chosen.length === 0;
  const toggle = (id: string) => {
    setErr(null);
    const next = chosen.includes(id) ? chosen.filter((x) => x !== id) : [...chosen, id];
    setLines(next.length === all.length ? null : next);
  };

  return (
    <Modal open onClose={onClose} title="Design from the sales order" maxWidth="max-w-2xl">
      {source.isLoading ? <p className="text-sm text-muted-foreground">Loading the sales order…</p> : null}
      {source.error ? (
        <p className="text-sm text-destructive">{formErrorFrom(source.error, "Couldn't load the sales order.")}</p>
      ) : null}
      {source.data ? (
        <div className="flex flex-col gap-3">
          <p className="text-sm">
            Sales order <span className="font-medium">{source.data.order_name ?? "—"}</span>
            {source.data.client_reference ? ` (${source.data.client_reference})` : ""}. Choose the parts that hold
            the study design.
          </p>
          <div className="max-h-[50vh] overflow-auto flex flex-col gap-2">
            <label className="flex gap-2 rounded-lg border border-border p-2 text-sm">
              <input
                type="checkbox"
                checked={useInfo}
                onChange={(e) => {
                  setUseInfo(e.target.checked);
                  setErr(null);
                }}
                disabled={!source.data.additional_info}
              />
              <span className="min-w-0">
                <span className="font-medium">Additional info</span>
                <span className="block truncate text-xs text-muted-foreground" title={source.data.additional_info}>
                  {source.data.additional_info ? source.data.additional_info.replace(/<[^>]+>/g, " ").slice(0, 200) : "Empty"}
                </span>
              </span>
            </label>
            {all.map((l) => (
              <label key={l.id} className="flex gap-2 rounded-lg border border-border p-2 text-sm">
                <input type="checkbox" checked={chosen.includes(l.id)} onChange={() => toggle(l.id)} />
                <span className="min-w-0">
                  <span className="font-medium">Line {l.sequence}</span>
                  <span className="block truncate text-xs text-muted-foreground" title={l.description}>
                    {l.description.replace(/<[^>]+>/g, " ").slice(0, 200)}
                  </span>
                </span>
              </label>
            ))}
          </div>
          {err ? <p className="text-sm text-destructive">{err}</p> : null}
        </div>
      ) : null}
      <div className="mt-5 flex justify-end gap-2">
        <button type="button" className={BUTTON_SECONDARY} onClick={onClose}>
          Cancel
        </button>
        <button
          type="button"
          className={BUTTON_PRIMARY}
          disabled={!source.data || nothing || take.isPending}
          title={nothing ? "Choose at least one part of the order." : undefined}
          onClick={() => take.mutate()}
        >
          {take.isPending ? <Loader2 className="size-3.5 animate-spin" /> : null}
          {take.isPending ? "Reading the design…" : "Read this design"}
        </button>
      </div>
    </Modal>
  );
}

// ── summary ─────────────────────────────────────────────────────────────────

function PlanSummary({
  plan,
  analysis: a,
  onReplace,
}: {
  plan: StudyPlan;
  analysis: DesignAnalysis;
  onReplace: () => void;
}) {
  const { formatDateTime } = useSettings();
  const update = usePlanUpdate(plan.reservation_id);
  const [confirm, setConfirm] = useState(false);
  const [downloadError, setDownloadError] = useState<string | null>(null);
  const design = plan.design!;
  const v = a.view;
  const reread = useMutation({
    mutationFn: () => rereadStudyDesign(plan.reservation_id),
    onSuccess: (p) => {
      update(p);
      setConfirm(false);
      toast(`Read again: version ${p.analysis?.version}.`);
    },
  });

  async function download() {
    setDownloadError(null);
    try {
      const blob = await downloadStudyDesign(plan.reservation_id);
      const url = URL.createObjectURL(blob);
      const link = document.createElement("a");
      link.href = url;
      link.download = design.filename ?? "design";
      link.click();
      URL.revokeObjectURL(url);
    } catch (e) {
      setDownloadError(formErrorFrom(e, "Couldn't download the design."));
    }
  }

  return (
    <Card className="flex flex-col gap-3 p-4 text-sm">
      <div className="flex flex-wrap items-center gap-x-6 gap-y-2">
        <div className="flex items-center gap-2">
          <Pill tone={a.status === "approved" ? "emerald" : "amber"}>{PLAN_STATUS_LABELS[a.status]}</Pill>
          <span className="text-muted-foreground">version {a.version}</span>
        </div>
        <div>
          <span className="text-muted-foreground">Species </span>
          {v.species.label || v.species.name || <Pill tone="red">not read</Pill>}
          {v.species.strain ? ` (${v.species.strain})` : ""}
        </div>
        <div>
          <span className="text-muted-foreground">Animals </span>
          {v.animals.M} M, {v.animals.F} F{v.shared_animals ? " (same animals in every group)" : ""}
        </div>
        <div>
          <span className="text-muted-foreground">Groups </span>
          {v.groups.length}
        </div>
        <div>
          <span className="text-muted-foreground">Procedures </span>
          {v.procedures.length}
        </div>
      </div>
      <div className="flex flex-wrap items-center gap-x-4 gap-y-2 text-xs text-muted-foreground">
        <span className="truncate max-w-full" title={design.filename ?? design.sale_order_name ?? undefined}>
          {DESIGN_SOURCE_LABELS[design.source_kind]}:{" "}
          {design.source_kind === "file" ? design.filename : design.sale_order_name ?? "—"}
        </span>
        <span>
          Imported by {design.imported_by}, {formatDateTime(design.imported_at)}
        </span>
        {a.approved_at ? (
          <span>
            Approved by {a.approved_by ?? "—"}, {formatDateTime(a.approved_at)}
          </span>
        ) : null}
        <div className="ml-auto flex flex-wrap items-center gap-2">
          {design.source_kind === "file" ? (
            <button type="button" className={BUTTON_SMALL} onClick={download} aria-label="Download the design file" title="Download the design file">
              <Download className="inline size-3.5" />
            </button>
          ) : null}
          <PermissionGate appId="facility" action="plan">
            <button
              type="button"
              className={BUTTON_SECONDARY}
              onClick={() => setConfirm(true)}
              disabled={!plan.editable}
              title={!plan.editable ? "The reservation is done or cancelled." : undefined}
            >
              <RefreshCw className="size-3.5" /> Read again
            </button>
            <button
              type="button"
              className={BUTTON_SECONDARY}
              onClick={onReplace}
              disabled={!plan.editable}
              title={!plan.editable ? "The reservation is done or cancelled." : undefined}
            >
              <FileUp className="size-3.5" /> Replace the design
            </button>
          </PermissionGate>
        </div>
      </div>
      {downloadError ? <p className="text-xs text-destructive">{downloadError}</p> : null}
      <ConfirmDialog
        open={confirm}
        title="Read the design again?"
        message={
          <>
            The design is read again into a new version of the study model. Your edits to the model are replaced;
            answers to questions that are still asked are kept.
            {a.status === "approved" ? " The model will need approving again." : ""}
          </>
        }
        confirmLabel="Read again"
        pending={reread.isPending}
        error={reread.error}
        onConfirm={() => reread.mutate()}
        onCancel={() => {
          setConfirm(false);
          reread.reset();
        }}
      />
    </Card>
  );
}

// ── checks & questions ──────────────────────────────────────────────────────

function ChecksPanel({ plan, analysis }: { plan: StudyPlan; analysis: DesignAnalysis }) {
  const { formatDateTime } = useSettings();
  const v = analysis.view;
  const update = usePlanUpdate(plan.reservation_id);
  const [err, setErr] = useState<string | null>(null);
  const asked = v.questions.filter((q) => q.severity !== "note");
  const open = asked.filter((q) => !q.answer);
  const answered = asked.filter((q) => q.answer);
  const notes = v.questions.filter((q) => q.severity === "note");
  const withDefault = open.filter((q) => q.severity !== "error" && q.default);

  const accept = useMutation({
    mutationFn: () => acceptPlanDefaults(plan.reservation_id),
    onSuccess: (p) => {
      update(p);
      setErr(null);
      toast("Suggested answers accepted.");
    },
    onError: (e) => setErr(formErrorFrom(e, "Couldn't accept the suggested answers.")),
  });
  const approve = useMutation({
    mutationFn: () => approveStudyModel(plan.reservation_id, analysis.version),
    onSuccess: (p) => {
      update(p);
      setErr(null);
      toast(`Study model approved (version ${p.analysis?.version}).`);
    },
    onError: (e) => setErr(formErrorFrom(e, "Couldn't approve the study model.")),
  });

  const approveWhy = !plan.editable
    ? "The reservation is done or cancelled."
    : !analysis.can_approve
      ? "Answer every problem and decision first."
      : undefined;

  return (
    <div className="flex flex-col gap-6">
      <Card className="flex flex-col gap-3 p-4">
        {analysis.status === "approved" ? (
          <p className="flex items-center gap-2 text-sm">
            <BadgeCheck className="size-5 text-emerald-600" aria-hidden />
            Approved{analysis.approved_at ? ` ${formatDateTime(analysis.approved_at)}` : ""}
            {analysis.approved_by ? ` by ${analysis.approved_by}` : ""}. Any change to the model or an answer sends
            it back for review.
          </p>
        ) : (
          <>
            <p className="text-sm">
              {analysis.open_errors > 0
                ? `${analysis.open_errors} problem${analysis.open_errors === 1 ? "" : "s"} must be fixed in the study model or answered before it can be approved. `
                : ""}
              {analysis.open_decisions > 0
                ? `${analysis.open_decisions} decision${analysis.open_decisions === 1 ? "" : "s"} to make. `
                : ""}
              {analysis.can_approve ? "Everything is answered: the study model can be approved." : ""}
            </p>
            <div className="flex flex-wrap gap-2">
              {withDefault.length > 0 ? (
                <PermissionGate appId="facility" action="plan">
                  <button
                    type="button"
                    className={BUTTON_SECONDARY}
                    onClick={() => accept.mutate()}
                    disabled={accept.isPending || !plan.editable}
                    title={!plan.editable ? "The reservation is done or cancelled." : undefined}
                  >
                    {accept.isPending
                      ? "Accepting…"
                      : `Accept the ${withDefault.length} suggested answer${withDefault.length === 1 ? "" : "s"}`}
                  </button>
                </PermissionGate>
              ) : null}
              <PermissionGate
                appId="facility"
                action="approve_plan"
                fallback={<span className="text-xs text-muted-foreground">A facility plan approver approves the model.</span>}
              >
                <button
                  type="button"
                  className={BUTTON_PRIMARY}
                  onClick={() => approve.mutate()}
                  disabled={!!approveWhy || approve.isPending}
                  title={approveWhy}
                >
                  {approve.isPending ? "Approving…" : "Approve the study model"}
                </button>
              </PermissionGate>
            </div>
          </>
        )}
        {err ? <p className="text-sm text-destructive">{err}</p> : null}
      </Card>

      <section className="flex flex-col gap-3">
        <SectionHeader
          title="Questions"
          hint={
            asked.length
              ? "Answers are kept with the study model. Where an answer changes timing or animals, change it in the Study model tab too, so the plan follows it."
              : undefined
          }
        />
        {asked.length === 0 ? (
          <p className="text-sm text-muted-foreground">The reader has no questions about this design.</p>
        ) : null}
        {open.map((q) => (
          <QuestionCard key={q.id} plan={plan} analysis={analysis} q={q} />
        ))}
        {answered.length > 0 ? (
          <details className="rounded-xl border border-border bg-card p-3">
            <summary className="cursor-pointer text-sm font-medium">{answered.length} answered</summary>
            <div className="mt-3 flex flex-col gap-3">
              {answered.map((q) => (
                <QuestionCard key={q.id} plan={plan} analysis={analysis} q={q} />
              ))}
            </div>
          </details>
        ) : null}
      </section>

      {notes.length > 0 ? (
        <section className="flex flex-col gap-2">
          <SectionHeader title="For information" hint="Worth knowing; nothing to answer." />
          <Card className="divide-y divide-border">
            {notes.map((q) => (
              <div key={q.id} className="p-3 text-sm">
                {q.text}
                <Quote source={q.source} />
              </div>
            ))}
          </Card>
        </section>
      ) : null}

      <section className="flex flex-col gap-3">
        <SectionHeader title="Count checks" hint="Totals the design states, against what the study model works out." />
        {v.checks.length === 0 ? (
          <p className="text-sm text-muted-foreground">The design states no totals to check against.</p>
        ) : (
          <div className="rounded-xl border border-border bg-card overflow-hidden">
            <div className="overflow-x-auto">
              <table className="w-full min-w-[640px] text-sm">
                <thead>
                  <tr className="border-b border-border bg-muted/30">
                    <th className="px-4 py-2.5 text-left text-xs font-medium text-muted-foreground uppercase tracking-wide">Check</th>
                    <th className="px-4 py-2.5 text-right text-xs font-medium text-muted-foreground uppercase tracking-wide">Design says</th>
                    <th className="px-4 py-2.5 text-right text-xs font-medium text-muted-foreground uppercase tracking-wide">Model gives</th>
                    <th className="px-4 py-2.5 text-left text-xs font-medium text-muted-foreground uppercase tracking-wide">Result</th>
                  </tr>
                </thead>
                <tbody>
                  {v.checks.map((c) => {
                    const q = v.questions.find((x) => x.id === `check_${c.id}`);
                    return (
                      <tr key={c.id} className="border-b border-border align-top last:border-0">
                        <td className="px-4 py-3">
                          {c.what}
                          {c.detail ? <div className="text-xs text-muted-foreground">{c.detail}</div> : null}
                          {c.explain ? <div className="text-xs text-muted-foreground">Model: {c.explain}</div> : null}
                          {!c.ok && c.readings.length > 0 ? (
                            <ul className="mt-1 list-disc pl-5 text-xs text-muted-foreground">
                              {c.readings.map((r) => (
                                <li key={r}>Would match if: {r}</li>
                              ))}
                            </ul>
                          ) : null}
                        </td>
                        <td className="px-4 py-3 text-right font-mono tabular-nums">{c.stated ?? 0}</td>
                        <td className="px-4 py-3 text-right font-mono tabular-nums">{c.computed ?? 0}</td>
                        <td className="px-4 py-3">
                          {c.ok ? (
                            <span className="inline-flex items-center gap-1 text-emerald-700">
                              <CheckCircle2 className="size-4" aria-hidden /> Matches
                            </span>
                          ) : q?.answer ? (
                            <span className="inline-flex flex-col gap-0.5 text-emerald-800">
                              <span className="inline-flex items-center gap-1">
                                <CheckCircle2 className="size-4" aria-hidden /> Decided
                              </span>
                              <span className="text-xs text-muted-foreground">{q.answer.answer}</span>
                            </span>
                          ) : (
                            <span className="inline-flex items-center gap-1 text-amber-800">
                              <CircleAlert className="size-4" aria-hidden />
                              {c.likely === "typo" ? "Likely a typo in the design" : "Differs: decide above"}
                            </span>
                          )}
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          </div>
        )}
      </section>

      {v.unread.length > 0 ? (
        <details className="rounded-xl border border-border bg-card p-3">
          <summary className="cursor-pointer text-sm font-medium">
            Text the reader didn&apos;t use ({v.unread.length}): check nothing here needs planning
          </summary>
          <ul className="mt-2 flex flex-col gap-2">
            {v.unread.map((u, i) => (
              <li key={i}>
                <Quote source={u} />
              </li>
            ))}
          </ul>
        </details>
      ) : null}
      {v.notes.length > 0 ? (
        <details className="rounded-xl border border-border bg-card p-3">
          <summary className="cursor-pointer text-sm font-medium">Notes kept from the design ({v.notes.length})</summary>
          <ul className="mt-2 flex flex-col gap-2">
            {v.notes.map((n, i) => (
              <li key={i}>
                <Quote source={{ section: n.heading, text: n.text }} />
              </li>
            ))}
          </ul>
        </details>
      ) : null}
    </div>
  );
}

function QuestionCard({ plan, analysis, q }: { plan: StudyPlan; analysis: DesignAnalysis; q: PlanQuestion }) {
  const { formatDateTime } = useSettings();
  const update = usePlanUpdate(plan.reservation_id);
  const [editing, setEditing] = useState(!q.answer);
  const [other, setOther] = useState("");
  const [err, setErr] = useState<string | null>(null);
  const send = useMutation({
    mutationFn: (answer: string) => answerPlanQuestion(plan.reservation_id, q.id, answer, analysis.version),
    onSuccess: (p) => {
      update(p);
      setErr(null);
      setOther("");
      setEditing(false);
      toast("Saved");
    },
    onError: (e) => setErr(fieldErrorsFrom(e).answer ?? formErrorFrom(e, "Couldn't save the answer.")),
  });
  const locked = !plan.editable;

  return (
    <Card className="flex flex-col gap-2 p-4">
      <div className="flex flex-wrap items-start gap-2">
        <SeverityPill severity={q.severity} />
        <p className="flex-1 text-sm">{q.text}</p>
      </div>
      <Quote source={q.source} />
      {q.severity === "error" && !q.answer ? (
        <p className="text-xs text-muted-foreground">
          Fix this in the Study model tab (the check runs again when you save), or record what was agreed below.
        </p>
      ) : null}
      {q.answer && !editing ? (
        <div className="flex flex-wrap items-center gap-2 text-sm">
          <span className="text-muted-foreground">Answer:</span>
          <span className="font-medium break-words">{q.answer.answer}</span>
          {q.answer.default ? <Pill tone="slate">suggested answer</Pill> : null}
          <span className="text-xs text-muted-foreground">
            {q.answer.by}
            {q.answer.at ? `, ${formatDateTime(q.answer.at)}` : ""}
          </span>
          <PermissionGate appId="facility" action="plan">
            <button
              type="button"
              className={BUTTON_SMALL}
              onClick={() => setEditing(true)}
              disabled={locked}
              title={locked ? "The reservation is done or cancelled." : undefined}
            >
              Change
            </button>
          </PermissionGate>
        </div>
      ) : (
        <PermissionGate
          appId="facility"
          action="plan"
          fallback={<p className="text-xs text-muted-foreground">Not answered yet.</p>}
        >
          <div className="flex flex-wrap items-center gap-2">
            {q.options.map((o) => (
              <button
                key={o}
                type="button"
                disabled={send.isPending || locked}
                onClick={() => send.mutate(o)}
                className={cn(
                  "rounded-lg border px-3 py-1.5 text-sm hover:bg-muted disabled:opacity-60",
                  o === q.default ? "border-primary" : "border-border",
                )}
                title={o === q.default ? "Suggested answer" : undefined}
              >
                {o}
                {o === q.default ? <span className="ml-1 text-xs text-muted-foreground">(suggested)</span> : null}
              </button>
            ))}
            <div className="flex items-center gap-2">
              <input
                aria-label="Other answer"
                className={cn(inputCls, "w-64 max-w-full")}
                placeholder={q.options.length ? "Or write the answer" : "Write the answer"}
                maxLength={PLAN_LIMITS.answer}
                value={other}
                disabled={locked}
                onChange={(e) => {
                  setOther(e.target.value);
                  setErr(null);
                }}
                onKeyDown={(e) => {
                  if (e.key === "Enter" && other.trim() && !send.isPending) {
                    e.preventDefault();
                    send.mutate(other.trim());
                  }
                }}
              />
              <button
                type="button"
                className={BUTTON_SECONDARY}
                onClick={() => send.mutate(other.trim())}
                disabled={!other.trim() || send.isPending || locked}
                title={!other.trim() ? "Write an answer first." : undefined}
              >
                {send.isPending ? "Saving…" : "Save"}
              </button>
            </div>
            {q.answer ? (
              <button
                type="button"
                className={BUTTON_SMALL}
                onClick={() => {
                  setEditing(false);
                  setOther("");
                  setErr(null);
                }}
              >
                Cancel
              </button>
            ) : null}
          </div>
        </PermissionGate>
      )}
      {err ? <p className="text-sm text-destructive">{err}</p> : null}
    </Card>
  );
}

// ── history ─────────────────────────────────────────────────────────────────

function HistoryPanel({ reservationId }: { reservationId: string }) {
  const { formatDateTime } = useSettings();
  const { data = [], isLoading, error } = useQuery({
    queryKey: queryKeys.facility.plan.history(reservationId),
    queryFn: () => getStudyPlanHistory(reservationId),
  });
  return (
    <div className="rounded-xl border border-border bg-card overflow-hidden">
      <div className="overflow-x-auto">
        <table className="w-full text-sm">
          <thead>
            <tr className="border-b border-border bg-muted/30">
              {["Version", "Change", "By", "When", "Note", "Answers"].map((h) => (
                <th
                  key={h}
                  className="px-4 py-2.5 text-left text-xs font-medium text-muted-foreground uppercase tracking-wide whitespace-nowrap"
                >
                  {h}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {isLoading
              ? Array.from({ length: 3 }).map((_, i) => (
                  <tr key={i} className="border-b border-border animate-pulse">
                    <td className="px-4 py-3" colSpan={6}>
                      <div className="h-3 bg-muted rounded w-64" />
                    </td>
                  </tr>
                ))
              : data.map((r) => (
                  <tr key={r.version} className="border-b border-border last:border-0">
                    <td className="px-4 py-3 font-mono tabular-nums">{r.version}</td>
                    <td className="px-4 py-3">{r.reason_label}</td>
                    <td className="px-4 py-3">{r.changed_by}</td>
                    <td className="px-4 py-3 whitespace-nowrap">{formatDateTime(r.changed_at)}</td>
                    <td className="px-4 py-3 max-w-xs truncate" title={r.note ?? undefined}>
                      {r.note ?? ""}
                    </td>
                    <td className="px-4 py-3 font-mono tabular-nums">
                      {r.answers} / {r.questions}
                    </td>
                  </tr>
                ))}
            {!isLoading && data.length === 0 ? (
              <tr>
                <td className="px-4 py-6 text-center text-sm text-muted-foreground" colSpan={6}>
                  No versions yet.
                </td>
              </tr>
            ) : null}
          </tbody>
        </table>
      </div>
      {error ? <p className="px-4 py-3 text-sm text-destructive">{formErrorFrom(error, "Couldn't load the history.")}</p> : null}
    </div>
  );
}
