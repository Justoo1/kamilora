"use client";

import { useState } from "react";
import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  AlertCircle,
  ArrowLeft,
  Check,
  FileText,
  FlaskConical,
  Loader2,
  Pencil,
  RotateCw,
  ThumbsDown,
  Trophy,
} from "lucide-react";

import { Chatter } from "@/components/shared/Chatter/Chatter";
import { ConfirmDialog } from "@/components/shared/ConfirmDialog";
import { Modal } from "@/components/shared/Modal";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { MarkLostDialog } from "@/app/(dashboard)/sales/components/MarkLostDialog";
import { useAppPermissions } from "@/lib/use-app-permissions";
import { useSettings } from "@/context/settings-context";
import { queryKeys } from "@/lib/query-keys";
import { SALE_STATE_COLORS, SALE_STATE_LABELS, type SaleOrderState } from "@/lib/sales";
import {
  CRM_STATE_COLORS,
  CRM_STATE_LABELS,
  PRIORITY_LABELS,
  createQuotationFromOpportunity,
  fetchStages,
  formatDate,
  getOpportunity,
  handOverOpportunity,
  markOpportunityLost,
  markOpportunityWon,
  money,
  moveOpportunity,
  percent,
  restoreOpportunity,
  userLabel,
  type CrmMarkLostPayload,
  type CrmOpportunity,
  type CrmStage,
} from "@/lib/crm";
import { cn } from "@/lib/utils";
import { OpportunityForm } from "./OpportunityForm";
import { Stars } from "./Stars";

function messageFor(err: unknown): string {
  return err instanceof Error ? err.message : "Something went wrong.";
}

const field = "text-[11px] uppercase tracking-wide text-muted-foreground";
const input =
  "w-full rounded-lg border border-border bg-background px-3 py-2 text-sm text-foreground placeholder:text-muted-foreground focus:outline-none focus:ring-1 focus:ring-primary";

/** The stage bar: Odoo's statusbar, each open stage a step, Won at the end.
 *  Clicking a step moves the card the way a drag would. */
function StageBar({
  stages,
  current,
  state,
  canUpdate,
  onPick,
}: {
  stages: CrmStage[];
  current: string;
  state: CrmOpportunity["state"];
  canUpdate: boolean;
  onPick: (stage: CrmStage) => void;
}) {
  const steps = stages.filter((s) => s.kind !== "lost");
  const currentIndex = steps.findIndex((s) => s.id === current);
  return (
    <ol className="flex flex-wrap items-center gap-1" aria-label="Stage">
      {steps.map((s, i) => {
        const active = s.id === current;
        const done = currentIndex >= 0 && i < currentIndex;
        return (
          <li key={s.id}>
            <button
              type="button"
              aria-current={active ? "step" : undefined}
              disabled={!canUpdate || active || state !== "open"}
              onClick={() => onPick(s)}
              title={s.requirements ?? undefined}
              className={cn(
                "rounded-full border px-3 py-1 text-xs font-medium transition-colors disabled:cursor-default",
                active
                  ? s.kind === "won"
                    ? "border-emerald-500 bg-emerald-500 text-white"
                    : "border-primary bg-primary text-primary-foreground"
                  : done
                    ? "border-primary/40 bg-primary/10 text-primary"
                    : "border-border bg-card text-muted-foreground enabled:hover:border-primary/40 enabled:hover:text-foreground",
              )}
            >
              {s.name}
            </button>
          </li>
        );
      })}
    </ol>
  );
}

function QuotationModal({
  open,
  pending,
  error,
  onConfirm,
  onCancel,
}: {
  open: boolean;
  pending: boolean;
  error: unknown;
  onConfirm: (data: { date_order: string; validity_date: string | null; note: string | null }) => void;
  onCancel: () => void;
}) {
  if (!open) return null;
  return (
    <Modal open onClose={onCancel} title="Create quotation">
      <QuotationForm pending={pending} error={error} onConfirm={onConfirm} onCancel={onCancel} />
    </Modal>
  );
}

function QuotationForm({
  pending,
  error,
  onConfirm,
  onCancel,
}: {
  pending: boolean;
  error: unknown;
  onConfirm: (data: { date_order: string; validity_date: string | null; note: string | null }) => void;
  onCancel: () => void;
}) {
  const [dateOrder, setDateOrder] = useState(new Date().toISOString().slice(0, 10));
  const [validity, setValidity] = useState("");
  const [note, setNote] = useState("");
  return (
    <div className="flex flex-col gap-4">
      <p className="text-sm text-muted-foreground">
        The quotation is raised for this opportunity&apos;s customer, owned by its salesperson, and opens in Sales for its lines.
      </p>
      <div className="grid grid-cols-2 gap-3">
        <div className="flex flex-col gap-1">
          <label htmlFor="q-date" className="text-xs font-medium text-muted-foreground">Quotation date</label>
          <input id="q-date" type="date" value={dateOrder} onChange={(e) => setDateOrder(e.target.value)} className={input} />
        </div>
        <div className="flex flex-col gap-1">
          <label htmlFor="q-valid" className="text-xs font-medium text-muted-foreground">Valid until</label>
          <input id="q-valid" type="date" value={validity} onChange={(e) => setValidity(e.target.value)} className={input} />
        </div>
      </div>
      <div className="flex flex-col gap-1">
        <label htmlFor="q-note" className="text-xs font-medium text-muted-foreground">Note on the quotation (optional)</label>
        <textarea id="q-note" rows={2} value={note} onChange={(e) => setNote(e.target.value)} className={cn(input, "resize-none")} />
      </div>
      {error ? (
        <div className="flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-3 py-2 text-xs text-destructive">
          <AlertCircle className="size-3.5 shrink-0" />
          {messageFor(error)}
        </div>
      ) : null}
      <div className="flex justify-end gap-2">
        <button type="button" onClick={onCancel} disabled={pending} className="rounded-lg border border-border px-4 py-2 text-xs font-medium text-foreground hover:bg-muted/50">
          Cancel
        </button>
        <button
          type="button"
          disabled={pending || !dateOrder}
          onClick={() => onConfirm({ date_order: dateOrder, validity_date: validity || null, note: note.trim() || null })}
          className="flex items-center gap-1.5 rounded-lg bg-primary px-4 py-2 text-xs font-medium text-primary-foreground hover:bg-primary/90 disabled:opacity-50"
        >
          {pending && <Loader2 className="size-3.5 animate-spin" />}
          {pending ? "Creating…" : "Create quotation"}
        </button>
      </div>
    </div>
  );
}

function HandOverModal({
  open,
  defaultTitle,
  pending,
  error,
  onConfirm,
  onCancel,
}: {
  open: boolean;
  defaultTitle: string;
  pending: boolean;
  error: unknown;
  onConfirm: (data: { title: string; enquiry_number: string | null }) => void;
  onCancel: () => void;
}) {
  if (!open) return null;
  return (
    <Modal open onClose={onCancel} title="Create enquiry study">
      <HandOverForm key={defaultTitle} defaultTitle={defaultTitle} pending={pending} error={error} onConfirm={onConfirm} onCancel={onCancel} />
    </Modal>
  );
}

function HandOverForm({
  defaultTitle,
  pending,
  error,
  onConfirm,
  onCancel,
}: {
  defaultTitle: string;
  pending: boolean;
  error: unknown;
  onConfirm: (data: { title: string; enquiry_number: string | null }) => void;
  onCancel: () => void;
}) {
  const [title, setTitle] = useState(defaultTitle);
  const [enquiry, setEnquiry] = useState("");
  return (
    <div className="flex flex-col gap-4">
      <p className="text-sm text-muted-foreground">
        Hands the deal to Projects as a new enquiry study for this customer, with this salesperson. Projects takes it from there; the opportunity keeps a link.
      </p>
      <div className="flex flex-col gap-1">
        <label htmlFor="ho-title" className="text-xs font-medium text-muted-foreground">Study title</label>
        <input id="ho-title" value={title} onChange={(e) => setTitle(e.target.value)} maxLength={500} className={input} />
      </div>
      <div className="flex flex-col gap-1">
        <label htmlFor="ho-enq" className="text-xs font-medium text-muted-foreground">Enquiry number (optional)</label>
        <input id="ho-enq" value={enquiry} onChange={(e) => setEnquiry(e.target.value)} maxLength={64} className={input} />
      </div>
      {error ? (
        <div className="flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-3 py-2 text-xs text-destructive">
          <AlertCircle className="size-3.5 shrink-0" />
          {messageFor(error)}
        </div>
      ) : null}
      <div className="flex justify-end gap-2">
        <button type="button" onClick={onCancel} disabled={pending} className="rounded-lg border border-border px-4 py-2 text-xs font-medium text-foreground hover:bg-muted/50">
          Cancel
        </button>
        <button
          type="button"
          disabled={pending || !title.trim()}
          onClick={() => onConfirm({ title: title.trim(), enquiry_number: enquiry.trim() || null })}
          className="flex items-center gap-1.5 rounded-lg bg-primary px-4 py-2 text-xs font-medium text-primary-foreground hover:bg-primary/90 disabled:opacity-50"
        >
          {pending && <Loader2 className="size-3.5 animate-spin" />}
          {pending ? "Creating…" : "Create enquiry study"}
        </button>
      </div>
    </div>
  );
}

export function OpportunityDetailContent() {
  const { id } = useParams<{ id: string }>();
  const router = useRouter();
  const qc = useQueryClient();
  const { has } = useAppPermissions("crm");
  const sales = useAppPermissions("sales");
  const studyRadar = useAppPermissions("study_radar");
  const canUpdate = has("update");
  const { decimalAccuracy, defaultCurrency } = useSettings();
  const currency = defaultCurrency || "USD";

  const [editing, setEditing] = useState(false);
  const [markingLost, setMarkingLost] = useState(false);
  const [confirmWon, setConfirmWon] = useState<CrmStage | null | "button">(null);
  const [quoting, setQuoting] = useState(false);
  const [handingOver, setHandingOver] = useState(false);
  const [actionError, setActionError] = useState<string | null>(null);

  const { data: opp, isLoading, error } = useQuery({
    queryKey: queryKeys.crm.opportunity(id),
    queryFn: () => getOpportunity(id),
  });
  const { data: stages = [] } = useQuery({ queryKey: queryKeys.crm.stages(), queryFn: () => fetchStages() });

  const refresh = (saved?: CrmOpportunity) => {
    if (saved) qc.setQueryData(queryKeys.crm.opportunity(id), saved);
    qc.invalidateQueries({ queryKey: queryKeys.crm.all() });
  };
  const onActionError = (err: unknown) => setActionError(messageFor(err));

  const move = useMutation({
    mutationFn: (stageId: string) => moveOpportunity(id, stageId),
    onSuccess: (saved) => {
      refresh(saved);
      setActionError(null);
    },
    onError: onActionError,
  });
  const won = useMutation({
    mutationFn: () => markOpportunityWon(id),
    onSuccess: (saved) => {
      refresh(saved);
      setConfirmWon(null);
    },
  });
  const lost = useMutation({
    mutationFn: (payload: CrmMarkLostPayload) => markOpportunityLost(id, payload),
    onSuccess: (saved) => {
      refresh(saved);
      setMarkingLost(false);
    },
  });
  const restore = useMutation({
    mutationFn: () => restoreOpportunity(id),
    onSuccess: (saved) => {
      refresh(saved);
      setActionError(null);
    },
    onError: onActionError,
  });
  const quote = useMutation({
    mutationFn: (data: { date_order: string; validity_date: string | null; note: string | null }) =>
      createQuotationFromOpportunity(id, data),
    onSuccess: (order) => {
      refresh();
      qc.invalidateQueries({ queryKey: queryKeys.sales.all() });
      setQuoting(false);
      router.push(`/sales/${order.id}`);
    },
  });
  const handOver = useMutation({
    mutationFn: (data: { title: string; enquiry_number: string | null }) => handOverOpportunity(id, data),
    onSuccess: (saved) => {
      refresh(saved);
      setHandingOver(false);
    },
  });

  if (isLoading) {
    return (
      <div className="flex h-full items-center justify-center text-sm text-muted-foreground">
        <Loader2 className="mr-2 size-4 animate-spin" /> Loading…
      </div>
    );
  }
  if (error || !opp) {
    return (
      <div className="m-6 flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
        <AlertCircle className="size-4 shrink-0" />
        {error ? messageFor(error) : "Opportunity not found."}
      </div>
    );
  }

  const isOpen = opp.state === "open";
  const hasPartner = opp.partner !== null;
  const canQuote = isOpen && canUpdate && sales.has("create");
  const canHandOver = opp.state !== "lost" && canUpdate && studyRadar.has("create") && !opp.study;

  const pickStage = (stage: CrmStage) => {
    if (stage.kind === "won") setConfirmWon(stage);
    else move.mutate(stage.id);
  };

  return (
    <div className="flex h-full flex-col">
      <div className="flex shrink-0 flex-wrap items-center gap-x-4 gap-y-2 border-b border-border bg-card/50 px-5 py-3.5">
        <button type="button" onClick={() => router.push("/crm/opportunities")} className="rounded-md p-1 text-muted-foreground hover:bg-muted hover:text-foreground" aria-label="Back to pipeline">
          <ArrowLeft className="size-4" />
        </button>
        <div className="min-w-0 flex-1">
          <p className="text-[11px] text-muted-foreground">CRM · Opportunity</p>
          <div className="flex flex-wrap items-center gap-2">
            <h1 className="truncate text-base font-semibold leading-tight text-foreground">{opp.name}</h1>
            <span className={cn("rounded-full px-2 py-0.5 text-[11px] font-medium", CRM_STATE_COLORS[opp.state])}>
              {CRM_STATE_LABELS[opp.state]}
            </span>
            {opp.state === "won" && opp.won_at && (
              <span data-testid="won-summary" className="text-xs text-muted-foreground">Won on {formatDate(opp.won_at)}</span>
            )}
            {opp.state === "lost" && (
              <span data-testid="lost-summary" className="text-xs text-muted-foreground">
                Lost on {formatDate(opp.lost_at)}{opp.lost_reason_name ? ` — ${opp.lost_reason_name}` : ""}
              </span>
            )}
          </div>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {isOpen && canUpdate && !editing && (
            <>
              <button
                type="button"
                onClick={() => setConfirmWon("button")}
                className="flex h-8 items-center gap-1.5 rounded-lg bg-emerald-600 px-3 text-xs font-medium text-white hover:bg-emerald-700"
              >
                <Trophy className="size-3.5" />
                Mark Won
              </button>
              <button
                type="button"
                onClick={() => setMarkingLost(true)}
                className="flex h-8 items-center gap-1.5 rounded-lg border border-border bg-card px-3 text-xs font-medium text-foreground hover:bg-muted/50"
              >
                <ThumbsDown className="size-3.5" />
                Mark Lost
              </button>
            </>
          )}
          {!isOpen && (
            <PermissionGate appId="crm" action="restore">
              <button
                type="button"
                disabled={restore.isPending}
                onClick={() => restore.mutate()}
                className="flex h-8 items-center gap-1.5 rounded-lg border border-border bg-card px-3 text-xs font-medium text-foreground hover:bg-muted/50 disabled:opacity-50"
              >
                <RotateCw className={cn("size-3.5", restore.isPending && "animate-spin")} />
                Restore to {opp.lost_from_stage?.name ?? "the pipeline"}
              </button>
            </PermissionGate>
          )}
          {canQuote && (
            <button
              type="button"
              disabled={!hasPartner}
              title={hasPartner ? undefined : "Set the customer first"}
              onClick={() => setQuoting(true)}
              className="flex h-8 items-center gap-1.5 rounded-lg border border-border bg-card px-3 text-xs font-medium text-foreground hover:bg-muted/50 disabled:cursor-not-allowed disabled:opacity-50"
            >
              <FileText className="size-3.5" />
              Create quotation
            </button>
          )}
          {canHandOver && (
            <button
              type="button"
              disabled={!hasPartner}
              title={hasPartner ? undefined : "Set the customer first"}
              onClick={() => setHandingOver(true)}
              className="flex h-8 items-center gap-1.5 rounded-lg border border-border bg-card px-3 text-xs font-medium text-foreground hover:bg-muted/50 disabled:cursor-not-allowed disabled:opacity-50"
            >
              <FlaskConical className="size-3.5" />
              Create enquiry study
            </button>
          )}
          {canUpdate && !editing && (
            <button
              type="button"
              onClick={() => setEditing(true)}
              className="flex h-8 items-center gap-1.5 rounded-lg border border-border bg-card px-3 text-xs font-medium text-foreground hover:bg-muted/50"
            >
              <Pencil className="size-3.5" />
              Edit
            </button>
          )}
        </div>
      </div>

      {stages.length > 0 && (
        <div className="shrink-0 border-b border-border bg-card/30 px-5 py-2.5">
          <StageBar stages={stages} current={opp.stage.id} state={opp.state} canUpdate={canUpdate && !editing} onPick={pickStage} />
        </div>
      )}

      {actionError && (
        <div className="mx-5 mt-3 flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-2.5 text-sm text-destructive">
          <AlertCircle className="size-4 shrink-0" />
          <span className="flex-1">{actionError}</span>
          <button type="button" onClick={() => setActionError(null)} className="text-xs underline">Dismiss</button>
        </div>
      )}

      {editing ? (
        <div className="flex-1 overflow-hidden">
          <OpportunityForm
            mode="edit"
            opportunity={opp}
            onSaved={(saved) => {
              refresh(saved);
              setEditing(false);
            }}
            onCancel={() => setEditing(false)}
          />
        </div>
      ) : (
        <div className="flex-1 overflow-auto px-5 py-4">
          <div className="mx-auto flex max-w-5xl flex-col gap-5">
            <section className="grid grid-cols-2 gap-x-6 gap-y-4 rounded-xl border border-border bg-card p-5 sm:grid-cols-3 lg:grid-cols-4">
              <div>
                <p className={field}>Customer</p>
                {opp.partner ? (
                  <Link href={`/partners/${opp.partner.id}`} className="text-sm font-medium text-primary hover:underline">{opp.partner.name}</Link>
                ) : (
                  <p className="text-sm text-muted-foreground">Not set yet</p>
                )}
              </div>
              <div>
                <p className={field}>Contact</p>
                <p className="text-sm text-foreground">{opp.contact_name || "—"}{opp.job_title ? <span className="text-muted-foreground"> · {opp.job_title}</span> : null}</p>
                {(opp.email || opp.phone) && (
                  <p className="text-xs text-muted-foreground">{[opp.email, opp.phone].filter(Boolean).join(" · ")}</p>
                )}
              </div>
              <div>
                <p className={field}>Expected revenue</p>
                <p className="font-mono text-sm tabular-nums text-foreground">{money(opp.expected_revenue, currency, decimalAccuracy)}</p>
                <p className="text-xs text-muted-foreground">{percent(opp.probability)} · weighted {money(opp.weighted_revenue, currency, decimalAccuracy)}</p>
              </div>
              <div>
                <p className={field}>Priority</p>
                <p className="flex items-center gap-1.5 text-sm text-foreground"><Stars value={opp.priority} />{PRIORITY_LABELS[opp.priority] ?? "—"}</p>
              </div>
              <div>
                <p className={field}>Salesperson</p>
                <p className="text-sm text-foreground">{userLabel(opp.salesperson)}</p>
                {opp.team && <p className="text-xs text-muted-foreground">{opp.team.name}</p>}
              </div>
              <div>
                <p className={field}>Expected closing</p>
                <p className="text-sm text-foreground">{formatDate(opp.expected_close_on)}</p>
              </div>
              <div>
                <p className={field}>In stage</p>
                <p className="text-sm text-foreground">{opp.days_in_stage} day{opp.days_in_stage === 1 ? "" : "s"}</p>
                <p className="text-xs text-muted-foreground">since {formatDate(opp.stage_entered_at ?? opp.created_at)}</p>
              </div>
              <div>
                <p className={field}>Tags</p>
                {opp.tags.length === 0 ? (
                  <p className="text-sm text-muted-foreground">—</p>
                ) : (
                  <div className="mt-1 flex flex-wrap gap-1">
                    {opp.tags.map((t) => (
                      <span key={t.id} className="rounded-full border px-2 py-px text-[11px] font-medium" style={t.color ? { borderColor: t.color + "66", color: t.color } : undefined}>{t.name}</span>
                    ))}
                  </div>
                )}
              </div>
              {(opp.source || opp.referred_by) && (
                <div className="col-span-2">
                  <p className={field}>Origin</p>
                  <p className="text-sm text-foreground">{[opp.source, opp.referred_by && `referred by ${opp.referred_by}`].filter(Boolean).join(" · ")}</p>
                </div>
              )}
            </section>

            <section className="rounded-xl border border-border bg-card">
              <div className="flex items-center justify-between border-b border-border px-5 py-3">
                <h2 className="text-sm font-semibold text-foreground">Quotations</h2>
                {canQuote && hasPartner && (
                  <button type="button" onClick={() => setQuoting(true)} className="text-xs font-medium text-primary hover:underline">+ Create quotation</button>
                )}
              </div>
              {opp.quotations.length === 0 ? (
                <p className="px-5 py-4 text-sm text-muted-foreground">
                  {hasPartner ? "No quotation yet." : "Set the customer, then raise the quotation from here."}
                </p>
              ) : (
                <table className="w-full text-sm">
                  <tbody>
                    {opp.quotations.map((q) => (
                      <tr key={q.id} className="border-b border-border last:border-0">
                        <td className="px-5 py-2.5">
                          <Link href={`/sales/${q.id}`} className="font-medium text-primary hover:underline">{q.name ?? "Quotation"}</Link>
                        </td>
                        <td className="px-3 py-2.5">
                          <span className={cn("rounded-full px-2 py-0.5 text-[11px] font-medium", SALE_STATE_COLORS[q.state as SaleOrderState] ?? "")}>
                            {SALE_STATE_LABELS[q.state as SaleOrderState] ?? q.state}
                          </span>
                        </td>
                        <td className="px-3 py-2.5 text-muted-foreground">{formatDate(q.date_order)}</td>
                        <td className="px-5 py-2.5 text-right font-mono tabular-nums">{money(q.amount_total, q.currency, decimalAccuracy)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
            </section>

            {(opp.study || canHandOver) && (
              <section className="rounded-xl border border-border bg-card px-5 py-4">
                <h2 className="text-sm font-semibold text-foreground">Projects</h2>
                {opp.study ? (
                  <p className="mt-1 text-sm text-foreground">
                    <Check className="mr-1 inline size-3.5 text-emerald-600" />
                    Enquiry study{" "}
                    <Link href={`/study-radar/studies/${opp.study.id}`} className="font-medium text-primary hover:underline">
                      {opp.study.study_number ?? opp.study.title}
                    </Link>
                    <span className="text-muted-foreground"> · {opp.study.state}</span>
                  </p>
                ) : (
                  <p className="mt-1 text-sm text-muted-foreground">
                    {hasPartner ? "Hand the deal over when it is real enough to plan as a study." : "Set the customer before handing over."}
                  </p>
                )}
              </section>
            )}

            {opp.description && (
              <section className="rounded-xl border border-border bg-card px-5 py-4">
                <h2 className="text-sm font-semibold text-foreground">Internal notes</h2>
                <p className="mt-1 whitespace-pre-wrap text-sm text-foreground">{opp.description}</p>
              </section>
            )}

            <Chatter resModel="crm_opportunities" resId={id} activities startFolded />
          </div>
        </div>
      )}

      <MarkLostDialog
        open={markingLost}
        title="Mark opportunity lost"
        message="The reason is recorded and the opportunity moves to Lost. A manager can restore it later."
        pending={lost.isPending}
        error={lost.error}
        onConfirm={(payload) => lost.mutate(payload)}
        onCancel={() => {
          setMarkingLost(false);
          lost.reset();
        }}
      />
      <ConfirmDialog
        open={confirmWon !== null}
        title="Mark won"
        message={
          hasPartner
            ? `Mark "${opp.name}" won? It moves to ${confirmWon && confirmWon !== "button" ? confirmWon.name : "the Won stage"} at 100 %.`
            : "Set the customer first — a won deal needs one for the quotation and the study."
        }
        confirmLabel="Mark won"
        destructive={false}
        pending={won.isPending}
        error={won.error}
        onCancel={() => {
          setConfirmWon(null);
          won.reset();
        }}
        onConfirm={() => {
          if (!hasPartner) {
            setConfirmWon(null);
            return;
          }
          if (confirmWon && confirmWon !== "button") move.mutate(confirmWon.id, { onSuccess: () => setConfirmWon(null) });
          else won.mutate();
        }}
      />
      <QuotationModal open={quoting} pending={quote.isPending} error={quote.error} onConfirm={(d) => quote.mutate(d)} onCancel={() => { setQuoting(false); quote.reset(); }} />
      <HandOverModal
        open={handingOver}
        defaultTitle={opp.name}
        pending={handOver.isPending}
        error={handOver.error}
        onConfirm={(d) => handOver.mutate(d)}
        onCancel={() => { setHandingOver(false); handOver.reset(); }}
      />
    </div>
  );
}
