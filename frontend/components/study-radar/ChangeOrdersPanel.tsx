"use client";

/**
 * Change Orders: additions to a study's scope, and the value they carry.
 *
 * A change order starts as a draft and moves no money — the legacy model had
 * no status, so a half-written one moved the study's value the moment
 * somebody added a line. Approving it is a separate, audited act; only then
 * does it count toward the study's value (see the Accounting tab, which shows
 * that total) and become billable.
 */

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertCircle, Check, FileText, Plus, Trash2, X } from "lucide-react";
import { DecimalInput } from "@/components/shared/DecimalInput";
import { Modal } from "@/components/shared/Modal";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { ApiError } from "@/lib/api-client";
import { queryKeys } from "@/lib/query-keys";
import {
  createChangeOrder,
  decideChangeOrder,
  deleteChangeOrder,
  fetchChangeOrders,
  formatMoney,
  generateInvoiceSchedule,
  type ChangeOrder,
  type ChangeOrderLineInput,
  type Study,
} from "@/lib/study-radar";
import { useAppPermissions } from "@/lib/use-app-permissions";
import { cn } from "@/lib/utils";

function messageFor(err: unknown): string {
  if (err instanceof ApiError) return err.message;
  if (err instanceof Error) return err.message;
  return "Something went wrong. Please try again.";
}

const CHANGE_ORDER_STYLES: Record<ChangeOrder["status"], string> = {
  draft: "bg-muted text-muted-foreground border-border",
  approved:
    "bg-emerald-500/10 text-emerald-700 dark:text-emerald-400 border-emerald-500/30",
  cancelled: "bg-destructive/10 text-destructive border-destructive/30",
};

function ChangeOrderDialog({
  pending,
  error,
  onCancel,
  onSubmit,
}: {
  pending: boolean;
  error: unknown;
  onCancel: () => void;
  onSubmit: (data: { name: string; lines: ChangeOrderLineInput[] }) => void;
}) {
  const [name, setName] = useState("");
  const [lines, setLines] = useState<ChangeOrderLineInput[]>([
    { description: "", price: "" },
  ]);

  const total = lines.reduce((sum, line) => {
    const value = Number(line.price);
    return Number.isFinite(value) ? sum + value : sum;
  }, 0);

  const ready =
    name.trim().length > 0 &&
    lines.some((l) => l.description.trim() && Number(l.price) > 0);

  function setLine(index: number, patch: Partial<ChangeOrderLineInput>) {
    setLines((current) =>
      current.map((line, i) => (i === index ? { ...line, ...patch } : line)),
    );
  }

  return (
    <Modal open onClose={onCancel} title="New change order" maxWidth="max-w-2xl">
      <form
        className="space-y-4"
        onSubmit={(e) => {
          e.preventDefault();
          if (!ready || pending) return;
          onSubmit({
            name: name.trim(),
            lines: lines
              .filter((l) => l.description.trim() && Number(l.price) > 0)
              .map((l, i) => ({
                description: l.description.trim(),
                price: l.price,
                sequence: (i + 1) * 10,
              })),
          });
        }}
      >
        <p className="text-sm text-muted-foreground">
          It starts as a draft and moves no money. Approving it is a separate,
          audited act that changes the study&apos;s value.
        </p>

        <div className="space-y-1.5">
          <label
            htmlFor="sr-co-name"
            className="text-xs font-medium text-muted-foreground"
          >
            Name <span className="text-destructive">*</span>
          </label>
          <Input
            id="sr-co-name"
            value={name}
            onChange={(e) => setName(e.target.value)}
            autoFocus
            placeholder="Additional recovery group"
            className="h-9"
          />
        </div>

        <div className="space-y-2">
          <p className="text-xs font-medium text-muted-foreground">Lines</p>
          {lines.map((line, index) => (
            <div key={index} className="flex flex-wrap items-center gap-2">
              <Input
                value={line.description}
                onChange={(e) => setLine(index, { description: e.target.value })}
                placeholder="What is being added"
                className="h-9 min-w-0 flex-1"
                aria-label={`Line ${index + 1} description`}
              />
              <DecimalInput
                value={line.price}
                onChange={(value) => setLine(index, { price: value })}
                decimalPlaces={2}
                placeholder="0.00"
                className="h-9 w-32"
                aria-label={`Line ${index + 1} price`}
              />
              <Button
                type="button"
                size="sm"
                variant="ghost"
                disabled={lines.length === 1}
                onClick={() =>
                  setLines((current) => current.filter((_, i) => i !== index))
                }
              >
                <X className="h-3.5 w-3.5" />
                <span className="sr-only">Remove line {index + 1}</span>
              </Button>
            </div>
          ))}
          <Button
            type="button"
            size="sm"
            variant="outline"
            onClick={() =>
              setLines((current) => [...current, { description: "", price: "" }])
            }
          >
            <Plus className="mr-1 h-3.5 w-3.5" />
            Add line
          </Button>
          <p className="text-xs text-muted-foreground">
            Lines cannot be negative — a credit against a study is a credit note
            in accounting, not a line that quietly reduces its value.
          </p>
        </div>

        <div className="flex items-center justify-between rounded-md border border-border bg-muted/40 px-3 py-2">
          <span className="text-sm text-muted-foreground">Total</span>
          <span className="text-sm font-semibold tabular-nums text-foreground">
            {total.toFixed(2)}
          </span>
        </div>

        {error != null && (
          <div className="flex items-start gap-2 rounded-md border border-destructive/40 bg-destructive/10 p-3 text-sm text-destructive">
            <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" />
            <span>{messageFor(error)}</span>
          </div>
        )}

        <div className="flex justify-end gap-2 pt-2">
          <Button type="button" variant="outline" onClick={onCancel} disabled={pending}>
            Cancel
          </Button>
          <Button type="submit" disabled={!ready || pending}>
            {pending ? "Saving…" : "Create draft"}
          </Button>
        </div>
      </form>
    </Modal>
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
            htmlFor="sr-co-reason"
            className="text-xs font-medium text-muted-foreground"
          >
            Reason <span className="text-destructive">*</span>
          </label>
          <textarea
            id="sr-co-reason"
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
          <Button type="button" variant="outline" onClick={onCancel} disabled={pending}>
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

type Dialog =
  | { kind: "new" }
  | { kind: "decide"; order: ChangeOrder; decision: "approve" | "cancel" }
  | null;

export function ChangeOrdersPanel({ study }: { study: Study }) {
  const queryClient = useQueryClient();
  const permissions = useAppPermissions("study_radar");
  const [dialog, setDialog] = useState<Dialog>(null);
  const [banner, setBanner] = useState<string | null>(null);

  const currency = study.financials?.currency ?? "USD";

  const { data: changeOrders = [] } = useQuery({
    queryKey: queryKeys.studyRadar.changeOrders(study.id),
    queryFn: () => fetchChangeOrders({ study_id: study.id }),
    enabled: Boolean(study.financials),
  });

  function invalidate() {
    for (const key of [
      queryKeys.studyRadar.changeOrders(study.id),
      queryKeys.studyRadar.revenue(study.id),
      queryKeys.studyRadar.invoiceSchedule(study.id),
      queryKeys.studyRadar.studies.detail(study.id),
      queryKeys.studyRadar.invoiceQueue(),
    ]) {
      queryClient.invalidateQueries({ queryKey: key });
    }
  }

  const create = useMutation({
    mutationFn: (data: { name: string; lines: ChangeOrderLineInput[] }) =>
      createChangeOrder(study.id, data),
    onSuccess: () => {
      setDialog(null);
      invalidate();
    },
  });

  const decide = useMutation({
    mutationFn: ({
      order,
      decision,
      reason,
    }: {
      order: ChangeOrder;
      decision: "approve" | "cancel";
      reason: string;
    }) => decideChangeOrder(order.id, decision, reason),
    onSuccess: () => {
      setDialog(null);
      invalidate();
    },
  });

  const remove = useMutation({
    mutationFn: ({ order, reason }: { order: ChangeOrder; reason: string }) =>
      deleteChangeOrder(order.id, reason),
    onSuccess: invalidate,
    onError: (err) => setBanner(messageFor(err)),
  });

  const bill = useMutation({
    mutationFn: (changeOrderId: string) =>
      generateInvoiceSchedule(study.id, changeOrderId),
    onSuccess: (rows) => {
      setBanner(`${rows.length} billing container(s) on this study.`);
      invalidate();
    },
    onError: (err) => setBanner(messageFor(err)),
  });

  const canCost = permissions.has("manage_costing");
  const canSchedule = permissions.has("manage_invoice_schedule");
  const busy = bill.isPending || decide.isPending || remove.isPending;

  // `financials` is null when the server withheld it, which it does for callers
  // without `view_financials` — the block is never sent, not merely hidden.
  // Change orders read that same right (they move the study's value).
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
    <div className="p-6">
      {banner && (
        <div className="mb-4 flex items-start justify-between gap-3 rounded-md border border-border bg-muted/40 px-3 py-2 text-sm text-muted-foreground">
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

      <div className="mb-1 flex items-center justify-between gap-3">
        <h3 className="text-sm font-semibold text-foreground">Change Orders</h3>
        <PermissionGate appId="study_radar" action="manage_costing">
          <Button size="sm" variant="outline" onClick={() => setDialog({ kind: "new" })}>
            <Plus className="mr-1.5 h-3.5 w-3.5" />
            New change order
          </Button>
        </PermissionGate>
      </div>
      <div className="mb-4 border-b border-border" />

      {changeOrders.length === 0 ? (
        <p className="text-sm text-muted-foreground">
          None raised. A draft moves no money until it is approved.
        </p>
      ) : (
        <div className="overflow-x-auto rounded-md border border-border">
          <table className="w-full">
            <thead className="bg-muted/40">
              <tr className="border-b border-border">
                {["Name", "Lines", "Value", "Status", ""].map((h, i) => (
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
              {changeOrders.map((order) => (
                <tr key={order.id} className="border-b border-border align-top last:border-0">
                  <td className="px-3 py-2 text-sm text-foreground">{order.name}</td>
                  <td className="px-3 py-2 text-sm text-muted-foreground">
                    {order.lines.length}
                  </td>
                  <td className="px-3 py-2 text-sm tabular-nums text-foreground">
                    {formatMoney(order.total_value, currency)}
                  </td>
                  <td className="px-3 py-2">
                    <span
                      className={cn(
                        "inline-flex rounded-full border px-2 py-0.5 text-xs font-medium",
                        CHANGE_ORDER_STYLES[order.status],
                      )}
                    >
                      {order.status}
                    </span>
                  </td>
                  <td className="px-3 py-2">
                    <div className="flex flex-wrap justify-end gap-1.5">
                      {canCost && order.status === "draft" && (
                        <>
                          <Button
                            size="sm"
                            variant="ghost"
                            disabled={busy}
                            onClick={() =>
                              setDialog({ kind: "decide", order, decision: "approve" })
                            }
                          >
                            <Check className="mr-1 h-3 w-3" />
                            Approve
                          </Button>
                          <Button
                            size="sm"
                            variant="ghost"
                            disabled={busy}
                            onClick={() =>
                              remove.mutate({ order, reason: "No reason provided." })
                            }
                          >
                            <Trash2 className="h-3 w-3 text-destructive" />
                            <span className="sr-only">Delete draft</span>
                          </Button>
                        </>
                      )}
                      {canCost && order.status === "approved" && (
                        <>
                          <Button
                            size="sm"
                            variant="ghost"
                            disabled={busy}
                            onClick={() =>
                              setDialog({ kind: "decide", order, decision: "cancel" })
                            }
                          >
                            Cancel order
                          </Button>
                          {canSchedule && (
                            <Button
                              size="sm"
                              variant="ghost"
                              disabled={busy}
                              onClick={() => bill.mutate(order.id)}
                            >
                              <FileText className="mr-1 h-3 w-3" />
                              Bill it
                            </Button>
                          )}
                        </>
                      )}
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {dialog?.kind === "new" && (
        <ChangeOrderDialog
          pending={create.isPending}
          error={create.error}
          onCancel={() => {
            create.reset();
            setDialog(null);
          }}
          onSubmit={(data) => create.mutate(data)}
        />
      )}

      {dialog?.kind === "decide" && (
        <ReasonDialog
          key={`${dialog.order.id}-${dialog.decision}`}
          title={dialog.decision === "approve" ? "Approve change order" : "Cancel change order"}
          blurb={
            dialog.decision === "approve"
              ? `${dialog.order.name} will be added to this study's value.`
              : `${dialog.order.name} will be taken back out of this study's value. The record is kept.`
          }
          confirmLabel={dialog.decision === "approve" ? "Approve" : "Cancel order"}
          pending={decide.isPending}
          error={decide.error}
          onCancel={() => {
            decide.reset();
            setDialog(null);
          }}
          onSubmit={(reason) =>
            decide.mutate({ order: dialog.order, decision: dialog.decision, reason })
          }
        />
      )}
    </div>
  );
}
