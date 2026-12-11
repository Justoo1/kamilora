"use client";

/**
 * The Accounting tab: what a study is worth, what it has earned, and what has
 * been billed.
 *
 * Two things are visible here that the legacy screen could not show:
 *
 *  - **Recognised revenue next to invoiced**, with the variance named as WIP or
 *    deferred rather than left as a signed number to interpret. Both are
 *    recomputed on every read; there is no cached column behind either.
 *  - **Why a container is billable.** The flag is derived from the study's
 *    status; the legacy version worked it out by matching invoice subtotals and
 *    parsing label text, so nobody could explain any particular row.
 *
 * Change orders live on their own tab now, not here — see
 * `ChangeOrdersPanel`. This tab still shows their approved total as part of
 * what the study is worth (`study.financials.change_order_value`), since that
 * figure belongs with the rest of the study's value regardless of where the
 * orders themselves are managed.
 */

import { useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertCircle, Check, ChevronDown, ChevronUp, Pencil, RefreshCw, Trash2 } from "lucide-react";
import Link from "next/link";
import { Modal } from "@/components/shared/Modal";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { AdvancesSection } from "@/components/study-radar/AdvancesSection";
import { WipPostingSection } from "@/components/study-radar/WipPostingSection";
import { Button } from "@/components/ui/button";
import { ApiError } from "@/lib/api-client";
import { queryKeys } from "@/lib/query-keys";
import {
  deleteInvoiceScheduleContainer,
  fetchInvoiceSchedule,
  fetchStatuses,
  fetchStudyInvoices,
  fetchStudyRevenue,
  formatMoney,
  generateInvoiceSchedule,
  resyncBaseValue,
  type InvoiceScheduleContainer,
  type Study,
} from "@/lib/study-radar";
import { useAppPermissions } from "@/lib/use-app-permissions";
import { cn } from "@/lib/utils";

function messageFor(err: unknown): string {
  if (err instanceof ApiError) return err.message;
  if (err instanceof Error) return err.message;
  return "Something went wrong. Please try again.";
}

function Figure({
  label,
  value,
  hint,
  tone = "neutral",
}: {
  label: string;
  value: string;
  hint?: string;
  tone?: "neutral" | "good" | "warn";
}) {
  return (
    <div className="rounded-md border border-border bg-card p-3">
      <p className="text-xs font-medium text-muted-foreground">{label}</p>
      <p
        className={cn(
          "mt-1 text-lg font-semibold tabular-nums",
          tone === "good" && "text-emerald-600 dark:text-emerald-400",
          tone === "warn" && "text-amber-600 dark:text-amber-400",
          tone === "neutral" && "text-foreground",
        )}
      >
        {value}
      </p>
      {hint && <p className="mt-0.5 text-xs text-muted-foreground">{hint}</p>}
    </div>
  );
}

function ReasonDialog({
  title,
  blurb,
  confirmLabel,
  pending,
  error,
  onCancel,
  onSubmit,
}: {
  title: string;
  blurb: string;
  confirmLabel: string;
  pending: boolean;
  error: unknown;
  onCancel: () => void;
  onSubmit: (reason: string) => void;
}) {
  const [reason, setReason] = useState("");
  return (
    <Modal open onClose={onCancel} title={title} maxWidth="max-w-md">
      <form
        className="space-y-4"
        onSubmit={(e) => {
          e.preventDefault();
          if (!reason.trim() || pending) return;
          onSubmit(reason.trim());
        }}
      >
        <p className="text-sm text-muted-foreground">{blurb}</p>
        <div className="space-y-1.5">
          <label
            htmlFor="sr-money-reason"
            className="text-xs font-medium text-muted-foreground"
          >
            Reason <span className="text-destructive">*</span>
          </label>
          <textarea
            id="sr-money-reason"
            value={reason}
            onChange={(e) => setReason(e.target.value)}
            rows={3}
            autoFocus
            className="w-full rounded-md border border-border bg-background px-3 py-2 text-sm"
          />
          <p className="text-xs text-muted-foreground">
            This moves a number finance has signed off, so it is recorded
            permanently with your name and the time.
          </p>
        </div>

        {error != null && (
          <div className="flex items-start gap-2 rounded-md border border-destructive/40 bg-destructive/10 p-3 text-sm text-destructive">
            <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" />
            <span>{messageFor(error)}</span>
          </div>
        )}

        <div className="flex justify-end gap-2 pt-2">
          <Button
            type="button"
            variant="outline"
            onClick={onCancel}
            disabled={pending}
          >
            Cancel
          </Button>
          <Button type="submit" disabled={!reason.trim() || pending}>
            {pending ? "Working…" : confirmLabel}
          </Button>
        </div>
      </form>
    </Modal>
  );
}

// ── The panel ────────────────────────────────────────────────────────────────

type Dialog =
  | { kind: "resync" }
  | { kind: "remove-stage"; container: InvoiceScheduleContainer }
  | null;

export function AccountingPanel({ study }: { study: Study }) {
  const queryClient = useQueryClient();
  const permissions = useAppPermissions("study_radar");
  const [dialog, setDialog] = useState<Dialog>(null);
  const [banner, setBanner] = useState<string | null>(null);
  const [editingSchedule, setEditingSchedule] = useState(false);
  const [showInvoices, setShowInvoices] = useState(false);

  const currency = study.financials?.currency ?? "USD";

  const { data: revenue } = useQuery({
    queryKey: queryKeys.studyRadar.revenue(study.id),
    queryFn: () => fetchStudyRevenue(study.id),
  });
  const { data: containers = [] } = useQuery({
    queryKey: queryKeys.studyRadar.invoiceSchedule(study.id),
    queryFn: () => fetchInvoiceSchedule(study.id),
  });
  const { data: statuses = [] } = useQuery({
    queryKey: queryKeys.studyRadar.config.statuses(),
    queryFn: () => fetchStatuses(),
  });
  const { data: invoices = [] } = useQuery({
    queryKey: queryKeys.studyRadar.invoices(study.id),
    queryFn: () => fetchStudyInvoices(study.id),
    enabled: showInvoices,
  });

  const statusName = useMemo(() => {
    const byId = new Map(statuses.map((s) => [s.id, s.name]));
    return (id: string | null) => (id ? (byId.get(id) ?? "—") : "On demand");
  }, [statuses]);

  function invalidate() {
    for (const key of [
      queryKeys.studyRadar.revenue(study.id),
      queryKeys.studyRadar.invoiceSchedule(study.id),
      queryKeys.studyRadar.studies.detail(study.id),
      queryKeys.studyRadar.invoiceQueue(),
    ]) {
      queryClient.invalidateQueries({ queryKey: key });
    }
  }

  const generate = useMutation({
    mutationFn: () => generateInvoiceSchedule(study.id),
    onSuccess: (rows) => {
      setBanner(`${rows.length} billing container(s) on this study.`);
      invalidate();
    },
    onError: (err) => setBanner(messageFor(err)),
  });

  const resync = useMutation({
    mutationFn: (reason: string) => resyncBaseValue(study.id, reason),
    onSuccess: () => {
      setDialog(null);
      setBanner("Base value re-read from the quotation.");
      invalidate();
    },
  });

  const removeStage = useMutation({
    mutationFn: ({ id, reason }: { id: string; reason: string }) =>
      deleteInvoiceScheduleContainer(id, reason),
    onSuccess: () => {
      setDialog(null);
      setBanner("Billing stage removed.");
      invalidate();
    },
  });

  const canCost = permissions.has("manage_costing");
  const busy = generate.isPending;

  // `financials` is null when the server withheld it, which it does for callers
  // without `view_financials` — the block is never sent, not merely hidden.
  if (!study.financials) {
    return (
      <div className="flex flex-col items-center justify-center gap-1 py-16 text-center">
        <p className="text-sm text-foreground">Financial details are restricted.</p>
        <p className="text-xs text-muted-foreground">
          Study Costing, Study Director and Accounting Reviewer can see this tab.
        </p>
      </div>
    );
  }

  return (
    <div className="space-y-8 p-6">
      {banner && (
        <div className="flex items-start justify-between gap-3 rounded-md border border-border bg-muted/40 px-3 py-2 text-sm text-muted-foreground">
          <span>{banner}</span>
          <button
            type="button"
            onClick={() => setBanner(null)}
            className="text-xs underline"
          >
            Dismiss
          </button>
        </div>
      )}

      {/* ── Value ─────────────────────────────────────────────────────────── */}
      <div>
        <div className="mb-1 flex items-center justify-between gap-3">
          <h3 className="text-sm font-semibold text-foreground">Study value</h3>
          {canCost && study.sale_order_id && (
            <Button
              size="sm"
              variant="ghost"
              onClick={() => setDialog({ kind: "resync" })}
            >
              <RefreshCw className="mr-1.5 h-3.5 w-3.5" />
              Resync from quotation
            </Button>
          )}
        </div>
        <div className="mb-4 border-b border-border" />
        <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
          <Figure
            label="Base value"
            value={formatMoney(study.financials.base_study_value, currency)}
            hint="Snapshotted when the study was won"
          />
          <Figure
            label="Change orders"
            value={formatMoney(study.financials.change_order_value, currency)}
            hint="Approved only"
          />
          <Figure
            label="Study value"
            value={formatMoney(study.financials.study_value, currency)}
          />
          <Figure
            label="Unapplied advances"
            value={formatMoney(
              study.financials.unapplied_advance_balance,
              currency,
            )}
            hint="Money held, not yet applied"
          />
        </div>
      </div>

      {/* ── Revenue ───────────────────────────────────────────────────────── */}
      <div>
        <h3 className="mb-1 text-sm font-semibold text-foreground">
          Revenue{" "}
          {revenue && (
            <span className="font-normal text-muted-foreground">
              as of {revenue.as_of}
            </span>
          )}
        </h3>
        <div className="mb-4 border-b border-border" />
        {!revenue ? (
          <p className="text-sm text-muted-foreground">Computing…</p>
        ) : (
          <>
            <div className="grid grid-cols-2 gap-3 lg:grid-cols-5">
              <Figure
                label="Percent complete"
                value={`${revenue.percent_complete}%`}
                hint="From the status ladder and in-life dates"
              />
              <Figure
                label="Recognised"
                value={formatMoney(revenue.revenue_recognized, currency)}
              />
              <Figure
                label="Invoiced"
                value={formatMoney(revenue.revenue_invoiced, currency)}
                hint="Posted customer invoices, less credit notes"
              />
              <Figure
                label="WIP"
                value={formatMoney(revenue.wip, currency)}
                hint="Earned, not yet billed"
                tone={Number(revenue.wip) > 0 ? "good" : "neutral"}
              />
              <Figure
                label="Deferred"
                value={formatMoney(revenue.deferred, currency)}
                hint="Billed, not yet earned"
                tone={Number(revenue.deferred) > 0 ? "warn" : "neutral"}
              />
            </div>
            <p className="mt-2 text-xs text-muted-foreground">
              Recomputed on every read from current milestone dates and current
              posted invoices. Nothing here is cached.
            </p>
          </>
        )}
      </div>

      {/* ── Invoices ──────────────────────────────────────────────────────── */}
      <div>
        <div className="mb-1 flex items-center justify-between gap-3">
          <h3 className="text-sm font-semibold text-foreground">Invoices</h3>
          <Button
            size="sm"
            variant="outline"
            onClick={() => setShowInvoices((v) => !v)}
          >
            {showInvoices ? (
              <ChevronUp className="mr-1.5 h-3.5 w-3.5" />
            ) : (
              <ChevronDown className="mr-1.5 h-3.5 w-3.5" />
            )}
            {showInvoices ? "Hide invoices" : "Show invoices"}
          </Button>
        </div>
        <div className="mb-4 border-b border-border" />
        {showInvoices &&
          (invoices.length === 0 ? (
            <p className="text-sm text-muted-foreground">
              Nothing has been invoiced for this study yet.
            </p>
          ) : (
            <div className="overflow-x-auto rounded-md border border-border">
              <table className="w-full">
                <thead className="bg-muted/40">
                  <tr className="border-b border-border">
                    {["Number", "Date", "Status", "Amount", ""].map((h) => (
                      <th
                        key={h}
                        scope="col"
                        className="px-3 py-2 text-left text-xs font-semibold text-muted-foreground"
                      >
                        {h}
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {invoices.map((invoice) => (
                    <tr
                      key={invoice.id}
                      className="border-b border-border last:border-0"
                    >
                      <td className="px-3 py-2 font-mono text-sm text-foreground">
                        {invoice.number}
                      </td>
                      <td className="px-3 py-2 text-sm text-muted-foreground">
                        {invoice.date}
                      </td>
                      <td className="px-3 py-2">
                        <span className="inline-flex rounded-full border border-border bg-muted px-2 py-0.5 text-xs font-medium capitalize text-muted-foreground">
                          {invoice.status}
                        </span>
                      </td>
                      <td className="px-3 py-2 text-sm tabular-nums text-foreground">
                        {invoice.invoice_type === "out_refund" ? "−" : ""}
                        {formatMoney(invoice.amount_total, invoice.currency)}
                      </td>
                      <td className="px-3 py-2 text-right">
                        <Link
                          href={
                            invoice.invoice_type === "out_refund"
                              ? `/accounting/credit-notes/${invoice.id}`
                              : `/accounting/invoices/${invoice.id}`
                          }
                          className="text-xs text-primary hover:underline"
                        >
                          Open →
                        </Link>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ))}
      </div>

      {/* ── WIP & deferred-revenue posting ───────────────────────────────── */}
      <WipPostingSection study={study} currency={currency} />

      {/* ── Advances ──────────────────────────────────────────────────────── */}
      <AdvancesSection study={study} currency={currency} />

      {/* ── Billing schedule ──────────────────────────────────────────────── */}
      <div>
        <div className="mb-1 flex items-center justify-between gap-3">
          <h3 className="text-sm font-semibold text-foreground">
            Billing schedule
          </h3>
          <PermissionGate appId="study_radar" action="manage_invoice_schedule">
            <div className="flex items-center gap-2">
              <Button
                size="sm"
                variant="outline"
                disabled={busy}
                onClick={() => generate.mutate()}
              >
                {containers.length === 0 ? "Generate stages" : "Top up stages"}
              </Button>
              {containers.length > 0 && (
                <Button
                  size="sm"
                  variant={editingSchedule ? "default" : "ghost"}
                  onClick={() => setEditingSchedule((v) => !v)}
                >
                  <Pencil className="mr-1.5 h-3.5 w-3.5" />
                  {editingSchedule ? "Done" : "Edit"}
                </Button>
              )}
            </div>
          </PermissionGate>
        </div>
        <div className="mb-4 border-b border-border" />
        {containers.length === 0 ? (
          <p className="text-sm text-muted-foreground">
            No billing stages yet. Generating instantiates the configured ladder
            against this study&apos;s value.
          </p>
        ) : (
          <div className="overflow-x-auto rounded-md border border-border">
            <table className="w-full">
              <thead className="bg-muted/40">
                <tr className="border-b border-border">
                  {[
                    "Stage",
                    "Bills at",
                    "%",
                    "Amount",
                    "State",
                    ...(editingSchedule ? [""] : []),
                  ].map((h, i) => (
                    <th
                      key={h || `spacer-${i}`}
                      scope="col"
                      className="px-3 py-2 text-left text-xs font-semibold text-muted-foreground"
                    >
                      {h}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {containers.map((container) => (
                  <tr
                    key={container.id}
                    className="border-b border-border last:border-0"
                  >
                    <td className="px-3 py-2 text-sm text-foreground">
                      {container.name}
                    </td>
                    <td className="px-3 py-2 text-sm text-muted-foreground">
                      {statusName(container.status_to_invoice_at_id)}
                    </td>
                    <td className="px-3 py-2 text-sm tabular-nums text-muted-foreground">
                      {container.percentage}%
                    </td>
                    <td className="px-3 py-2 text-sm tabular-nums text-foreground">
                      {formatMoney(container.amount_to_invoice, currency)}
                    </td>
                    <td className="px-3 py-2">
                      {container.invoice_id ? (
                        <span className="inline-flex items-center gap-1 rounded-full border border-emerald-500/30 bg-emerald-500/10 px-2 py-0.5 text-xs font-medium text-emerald-700 dark:text-emerald-400">
                          <Check className="h-3 w-3" />
                          Invoiced
                        </span>
                      ) : container.needs_invoicing ? (
                        <span className="inline-flex rounded-full border border-amber-500/30 bg-amber-500/10 px-2 py-0.5 text-xs font-medium text-amber-700 dark:text-amber-400">
                          Ready to invoice
                        </span>
                      ) : (
                        <span className="inline-flex rounded-full border border-border bg-muted px-2 py-0.5 text-xs font-medium text-muted-foreground">
                          Waiting
                        </span>
                      )}
                    </td>
                    {editingSchedule && (
                      <td className="px-3 py-2 text-right">
                        <button
                          type="button"
                          disabled={container.invoice_id != null}
                          title={
                            container.invoice_id != null
                              ? "Already invoiced — credit the invoice instead of removing this stage."
                              : "Remove this stage"
                          }
                          onClick={() =>
                            setDialog({ kind: "remove-stage", container })
                          }
                          className="rounded p-1 text-muted-foreground hover:text-destructive disabled:pointer-events-none disabled:opacity-30"
                        >
                          <Trash2 className="h-3.5 w-3.5" />
                          <span className="sr-only">
                            Remove {container.name}
                          </span>
                        </button>
                      </td>
                    )}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        {containers.length > 0 && (
          <p className="mt-2 text-xs text-muted-foreground">
            A stage becomes ready when the study reaches the status it bills at.
            Raising the invoice itself happens on the Invoice Queue, where
            finance chooses the journal.
          </p>
        )}
      </div>

      {dialog?.kind === "resync" && (
        <ReasonDialog
          title="Resync base value"
          blurb="The study's base value will be re-read from its quotation. This restates recognised revenue, including for periods that may already have been reported."
          confirmLabel="Resync"
          pending={resync.isPending}
          error={resync.error}
          onCancel={() => {
            resync.reset();
            setDialog(null);
          }}
          onSubmit={(reason) => resync.mutate(reason)}
        />
      )}

      {dialog?.kind === "remove-stage" && (
        <ReasonDialog
          title={`Remove “${dialog.container.name}”`}
          blurb={`This billing stage (${dialog.container.percentage}%, ${formatMoney(dialog.container.amount_to_invoice, currency)}) will be removed from the schedule. It has not been invoiced, so nothing already billed is affected.`}
          confirmLabel="Remove"
          pending={removeStage.isPending}
          error={removeStage.error}
          onCancel={() => {
            removeStage.reset();
            setDialog(null);
          }}
          onSubmit={(reason) =>
            removeStage.mutate({ id: dialog.container.id, reason })
          }
        />
      )}
    </div>
  );
}
