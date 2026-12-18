"use client";

/**
 * One online payment (`/fees/online-payments/[id]`): what it was for, what
 * the gateway says, what it was recorded as (a receipt, an application
 * marked paid), any credit, refund and payout, and its history.
 *
 * Actions, each offered only when the server says it can work
 * (`actions`): Check with the gateway (a pending payment, or a refund
 * being made) and Retry recording (money taken but not recorded), both
 * `create`; Apply credit to the student's bills (`create`); Refund the
 * credit (`refund`, a reason); Delete a failed or abandoned payment
 * (`delete`).
 */

import { useMemo, useState } from "react";
import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertTriangle, RefreshCw } from "lucide-react";

import { AccessDenied } from "@/components/shared/AccessDenied";
import { Chatter } from "@/components/shared/Chatter/Chatter";
import { ConfirmDialog } from "@/components/shared/ConfirmDialog";
import { Modal } from "@/components/shared/Modal";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { RecordNotFound } from "@/components/shared/RecordNotFound";
import { ErpInput, Field, GhostButton, PageHeader, PrimaryButton, StatusPill } from "@/components/erp";
import { useSettings } from "@/context/settings-context";
import { clearField, fieldErrorsFrom, formErrorFrom, isNotFound, type FieldErrors } from "@/lib/api-errors";
import { formatMoney, listBills, toCents } from "@/lib/fees";
import {
  CREDIT_STATE_LABELS,
  PROVIDER_LABELS,
  STARTED_VIA_LABELS,
  TXN_RES_MODEL,
  TXN_STATUS_LABELS,
  TXN_STATUS_TONE,
  amountProblem,
  applyOnlineCredit,
  channelLabel,
  checkOnlinePayment,
  deleteOnlinePayment,
  getOnlinePayment,
  padAmount,
  refundOnlineCredit,
  retryOnlinePayment,
  type Txn,
} from "@/lib/online-payments";
import { queryKeys } from "@/lib/query-keys";
import { refreshChatter } from "@/lib/school";
import { toast } from "@/lib/toast";
import { useAppPermissions } from "@/lib/use-app-permissions";

import { ErrorBanner, FieldError, ReasonDialog } from "../FeesShared";

const LIST_HREF = "/fees/online-payments";

function PaymentInner() {
  const { id } = useParams<{ id: string }>();
  const router = useRouter();
  const queryClient = useQueryClient();
  const { formatDate, formatDateTime } = useSettings();
  const perms = useAppPermissions("fees");
  const [banner, setBanner] = useState<string | null>(null);
  const [refundOpen, setRefundOpen] = useState(false);
  const [applyOpen, setApplyOpen] = useState(false);
  const [deleteOpen, setDeleteOpen] = useState(false);

  const { data: txn, error, isLoading } = useQuery({
    queryKey: queryKeys.fees.online.detail(id),
    queryFn: () => getOnlinePayment(id),
    retry: (count, err) => !isNotFound(err) && count < 2,
  });

  const refresh = (next?: Txn) => {
    if (next) queryClient.setQueryData(queryKeys.fees.online.detail(id), next);
    queryClient.invalidateQueries({
      queryKey: queryKeys.fees.all(),
      predicate: (q) => !(next && q.queryKey[2] === "detail" && q.queryKey[3] === id),
    });
    refreshChatter(TXN_RES_MODEL, id);
  };

  const check = useMutation({
    mutationFn: () => checkOnlinePayment(id),
    onSuccess: (next) => {
      setBanner(null);
      refresh(next);
      toast(next.status === "pending" ? "Still not paid at the gateway" : "Checked with the gateway");
    },
    onError: (err) => setBanner(formErrorFrom(err, "Couldn't check with the gateway.")),
  });
  const retry = useMutation({
    mutationFn: () => retryOnlinePayment(id),
    onSuccess: (next) => {
      setBanner(null);
      refresh(next);
      toast(next.status === "paid" ? "Recorded" : "Still not recorded", next.status === "paid" ? "success" : "error");
    },
    onError: (err) => setBanner(formErrorFrom(err, "Couldn't record the payment.")),
  });
  const remove = useMutation({
    mutationFn: () => deleteOnlinePayment(id),
    onSuccess: () => {
      toast("Payment deleted");
      queryClient.invalidateQueries({ queryKey: queryKeys.fees.online.all() });
      router.push(LIST_HREF);
    },
  });

  if (isNotFound(error)) {
    return <RecordNotFound listHref={LIST_HREF} listLabel="Online payments" what="online payment" />;
  }
  if (error && !txn) {
    return <ErrorBanner className="m-6">{formErrorFrom(error, "Couldn't load the payment.")}</ErrorBanner>;
  }
  if (isLoading || !txn) {
    return (
      <div className="p-6">
        <div className="h-8 w-64 animate-pulse rounded bg-muted/40" />
      </div>
    );
  }

  const a = txn.actions;
  const money = (v: number | null | undefined) => formatMoney(v ?? 0, txn.currency);
  const studentId = txn.purpose === "fee_bills" ? txn.subject_id : null;

  return (
    <div className="flex h-full min-h-0 flex-col">
      <PageHeader
        crumbs={[
          { label: "Fees", href: "/fees" },
          { label: "Online payments", href: LIST_HREF },
        ]}
        title={`${txn.reference} · ${txn.subject_label ?? txn.purpose_label}`}
        status={
          <span className="flex items-center gap-1.5">
            <StatusPill tone={TXN_STATUS_TONE[txn.status]}>{TXN_STATUS_LABELS[txn.status]}</StatusPill>
            {txn.test_mode && <StatusPill tone="info">Test</StatusPill>}
          </span>
        }
        actions={
          <div className="flex flex-wrap items-center gap-2">
            {a.check && perms.canCreate && (
              <GhostButton onClick={() => check.mutate()} disabled={check.isPending} title="Ask the gateway about this payment">
                <RefreshCw className="size-3.5" aria-hidden="true" />
                {check.isPending ? "Checking…" : "Check with gateway"}
              </GhostButton>
            )}
            {a.retry && perms.canCreate && (
              <PrimaryButton onClick={() => retry.mutate()} disabled={retry.isPending}>
                {retry.isPending ? "Recording…" : "Retry recording"}
              </PrimaryButton>
            )}
            {a.apply_credit && perms.canCreate && (
              <GhostButton onClick={() => setApplyOpen(true)}>Apply credit</GhostButton>
            )}
            {a.refund && perms.has("refund") && (
              <GhostButton onClick={() => setRefundOpen(true)}>Refund credit</GhostButton>
            )}
            {a.delete && perms.canDelete && <GhostButton onClick={() => setDeleteOpen(true)}>Delete</GhostButton>}
          </div>
        }
      />

      <div className="min-h-0 flex-1 overflow-y-auto">
        {txn.attention && (
          <div className="mx-6 mt-4 flex items-start gap-2 rounded-lg border border-amber-300/60 bg-amber-50 px-4 py-3 text-sm text-amber-900 dark:border-amber-500/30 dark:bg-amber-500/10 dark:text-amber-200">
            <AlertTriangle className="mt-0.5 size-4 shrink-0" aria-hidden="true" />
            <span>{txn.attention}</span>
          </div>
        )}
        {txn.credit_state === "open" && (
          <div className="mx-6 mt-4 rounded-lg border border-border bg-muted/40 px-4 py-3 text-sm">
            {money(txn.credit_amount)} of this payment could not be applied and is held as credit.{" "}
            {a.apply_credit ? "Apply it to the student's bills, or refund it to the payer." : "Refund it to the payer."}
          </div>
        )}
        <ErrorBanner className="mx-6 mt-4">{banner}</ErrorBanner>

        <div className="grid gap-x-10 gap-y-3 border-b border-border px-6 py-5 text-sm sm:grid-cols-2 xl:grid-cols-4">
          <Info label="For">
            {studentId ? (
              <Link href={`/fees/students/${studentId}`} className="text-primary hover:underline">
                {txn.subject_label}
              </Link>
            ) : txn.result_path ? (
              <Link href={txn.result_path} className="text-primary hover:underline">
                {txn.subject_label}
              </Link>
            ) : (
              txn.subject_label ?? "—"
            )}
            <span className="block text-xs text-muted-foreground">{txn.description}</span>
          </Info>
          <Info label="Kind">{txn.purpose_label}</Info>
          <Info label="Amount">
            <span className="font-semibold">{money(txn.total)}</span>
            {txn.charge > 0 && (
              <span className="block text-xs text-muted-foreground">
                {money(txn.amount)} and a {money(txn.charge)} charge paid by the payer
              </span>
            )}
          </Info>
          <Info label="Recorded as">
            {txn.result_label ? (
              txn.result_path ? (
                <Link href={txn.result_path} className="font-mono text-xs text-primary hover:underline">
                  {txn.result_label}
                </Link>
              ) : (
                <span className="font-mono text-xs">{txn.result_label}</span>
              )
            ) : (
              "—"
            )}
            {txn.credit_state && (
              <span className="mt-1 block">
                <StatusPill tone={txn.credit_state === "open" ? "warn" : "neutral"}>
                  {CREDIT_STATE_LABELS[txn.credit_state]}
                </StatusPill>{" "}
                {txn.credit_state === "open" && money(txn.credit_amount)}
              </span>
            )}
          </Info>
          <Info label="Payer">
            {txn.payer_name ?? "—"}
            <span className="block text-xs text-muted-foreground">{txn.payer_email}</span>
          </Info>
          <Info label="Started">
            {formatDateTime(txn.created_at)}
            <span className="block text-xs text-muted-foreground">
              {STARTED_VIA_LABELS[txn.started_via]}
              {txn.started_by ? ` · ${txn.started_by}` : ""}
            </span>
          </Info>
          <Info label="Paid">
            {txn.paid_at ? formatDateTime(txn.paid_at) : "—"}
            {txn.channel && <span className="block text-xs text-muted-foreground">{channelLabel(txn.channel)}</span>}
          </Info>
          <Info label="Gateway">
            {PROVIDER_LABELS[txn.provider]}
            {txn.provider_txn_id && (
              <span className="block font-mono text-xs text-muted-foreground">{txn.provider_txn_id}</span>
            )}
            {txn.gateway_fee !== null && (
              <span className="block text-xs text-muted-foreground">Gateway kept {money(txn.gateway_fee)}</span>
            )}
          </Info>
          <Info label="Last checked">{txn.checked_at ? formatDateTime(txn.checked_at) : "—"}</Info>
          <Info label="Paid out">
            {txn.settlement ? (
              <>
                Payout {txn.settlement.provider_settlement_id}
                <span className="block text-xs text-muted-foreground">recorded {formatDate(txn.settlement.date)}</span>
              </>
            ) : (
              "Not yet"
            )}
          </Info>
          {txn.refund_amount !== null && (
            <Info label="Refund">
              {money(txn.refund_amount)}
              <span className="block text-xs text-muted-foreground">
                {txn.refund_done_at ? `Done ${formatDateTime(txn.refund_done_at)}` : "Being made by the gateway"}
                {txn.refund_requested_by ? ` · asked by ${txn.refund_requested_by}` : ""}
              </span>
              {txn.refund_reason && <span className="block text-xs text-muted-foreground">{txn.refund_reason}</span>}
            </Info>
          )}
        </div>

        <div className="px-6 py-5">
          <Chatter resModel={TXN_RES_MODEL} resId={txn.id} />
        </div>
      </div>

      {refundOpen && (
        <ReasonDialog
          title={`Refund ${money(txn.credit_amount)}`}
          intro={
            <>
              The gateway sends {money(txn.credit_amount)} back to the payer&apos;s{" "}
              {txn.channel === "card" ? "card" : "Mobile Money wallet or card"}. It may take a few days. The credit is
              taken out of the books.
              {txn.test_mode && " Test mode: no real money moves."}
            </>
          }
          confirmLabel="Refund"
          pendingLabel="Refunding…"
          onSubmit={(reason) => refundOnlineCredit(txn.id, reason)}
          onDone={(next) => {
            setRefundOpen(false);
            toast(next.credit_state === "refunded" ? "Refunded" : "Refund requested");
            refresh(next);
          }}
          onClose={() => setRefundOpen(false)}
        />
      )}
      {applyOpen && studentId && (
        <ApplyCreditDialog
          txn={txn}
          studentId={studentId}
          onDone={(next) => {
            setApplyOpen(false);
            toast("Credit applied");
            refresh(next);
          }}
          onClose={() => setApplyOpen(false)}
        />
      )}
      <ConfirmDialog
        open={deleteOpen}
        title={`Delete payment ${txn.reference}?`}
        message="It took no money. It is removed for good, with its history."
        confirmLabel="Delete permanently"
        destructive
        pending={remove.isPending}
        error={remove.error ?? undefined}
        onConfirm={() => remove.mutate()}
        onCancel={() => {
          remove.reset();
          setDeleteOpen(false);
        }}
      />
    </div>
  );
}

/** Put held credit on some of the student's open bills: a receipt is made
 *  for them, and any rest stays held. */
function ApplyCreditDialog({
  txn,
  studentId,
  onDone,
  onClose,
}: {
  txn: Txn;
  studentId: string;
  onDone: (next: Txn) => void;
  onClose: () => void;
}) {
  const { formatDate } = useSettings();
  const [picked, setPicked] = useState<Set<string>>(new Set());
  const [amount, setAmount] = useState("");
  const [errors, setErrors] = useState<FieldErrors>({});

  const { data: bills } = useQuery({
    queryKey: queryKeys.fees.bills.list({ student_id: studentId, state: "open", size: 100 }),
    queryFn: () => listBills({ student_id: studentId, state: "open", size: 100 }),
  });
  const open = useMemo(() => bills?.items ?? [], [bills]);
  const owed = useMemo(
    () => open.filter((b) => picked.has(b.id)).reduce((sum, b) => sum + toCents(b.balance), 0) / 100,
    [open, picked],
  );
  const suggested = Math.min(owed, txn.credit_amount);

  const mutation = useMutation({
    mutationFn: () => applyOnlineCredit(txn.id, { bill_ids: [...picked], amount }),
    onSuccess: onDone,
    onError: (err) => setErrors(fieldErrorsFrom(err)),
  });

  const toggle = (id: string) => {
    setPicked((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
    setErrors({});
  };

  const submit = () => {
    const next: FieldErrors = {};
    if (picked.size === 0) next.bill_ids = "Pick at least one bill.";
    const value = Number(amount);
    const problem = amountProblem(amount, "Amount");
    if (problem) next.amount = problem;
    else if (!(value > 0)) next.amount = "Amount must be more than 0.";
    else if (value > txn.credit_amount) next.amount = `That is more than the credit held: ${formatMoney(txn.credit_amount, txn.currency)}.`;
    else if (picked.size > 0 && value > owed) next.amount = `That is more than is owed on the chosen bills: ${formatMoney(owed, txn.currency)}.`;
    setErrors(next);
    if (Object.keys(next).length === 0) mutation.mutate();
  };

  const banner = mutation.error && !Object.keys(fieldErrorsFrom(mutation.error)).length
    ? formErrorFrom(mutation.error, "Couldn't apply the credit.")
    : null;

  return (
    <Modal open onClose={onClose} title="Apply credit to bills" maxWidth="max-w-xl">
      <div className="space-y-4">
        <p className="text-sm text-muted-foreground">
          {formatMoney(txn.credit_amount, txn.currency)} is held. A receipt is made for the bills you pick, oldest due
          first; any rest stays held.
        </p>
        <ErrorBanner>{banner}</ErrorBanner>
        <div>
          {bills === undefined ? (
            <p className="text-sm text-muted-foreground">Loading bills…</p>
          ) : open.length === 0 ? (
            <p className="text-sm text-muted-foreground">
              The student has no open bills. Raise an extra bill first, or refund the credit.
            </p>
          ) : (
            <ul className="divide-y divide-border rounded-lg border border-border">
              {open.map((b) => (
                <li key={b.id}>
                  <label className="flex cursor-pointer items-center gap-3 px-3 py-2 text-sm hover:bg-muted/40">
                    <input
                      type="checkbox"
                      checked={picked.has(b.id)}
                      onChange={() => toggle(b.id)}
                      className="size-3.5"
                    />
                    <span className="font-mono text-xs">{b.number}</span>
                    <span className="min-w-0 flex-1 truncate">
                      {b.term?.name ?? "Extra bill"}
                      {b.due_date && <span className="text-muted-foreground"> · due {formatDate(b.due_date)}</span>}
                    </span>
                    <span className="tabular-nums">{formatMoney(b.balance, b.currency)}</span>
                  </label>
                </li>
              ))}
            </ul>
          )}
          <FieldError message={errors.bill_ids} />
        </div>
        <Field label={`Amount (${txn.currency})`} required>
          <div className="flex items-center gap-2">
            <ErpInput
              inputMode="decimal"
              className="w-40"
              value={amount}
              onChange={(e) => {
                setAmount(e.target.value);
                setErrors((prev) => clearField(prev, "amount"));
              }}
              onBlur={() => setAmount(padAmount(amount))}
            />
            {suggested > 0 && (
              <button
                type="button"
                className="text-xs text-primary hover:underline"
                onClick={() => setAmount(suggested.toFixed(2))}
              >
                Use {formatMoney(suggested, txn.currency)}
              </button>
            )}
          </div>
          <FieldError message={errors.amount} />
        </Field>
        <div className="flex justify-end gap-2">
          <GhostButton onClick={onClose} disabled={mutation.isPending}>
            Back
          </GhostButton>
          <PrimaryButton onClick={submit} disabled={mutation.isPending || open.length === 0}>
            {mutation.isPending ? "Applying…" : "Apply credit"}
          </PrimaryButton>
        </div>
      </div>
    </Modal>
  );
}

function Info({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="flex min-w-0 flex-col gap-1">
      <span className="text-[13px] text-muted-foreground">{label}</span>
      <div className="text-sm">{children}</div>
    </div>
  );
}

export function OnlinePaymentPage() {
  return (
    <PermissionGate appId="fees" action="read" fallback={<AccessDenied />}>
      <PaymentInner />
    </PermissionGate>
  );
}
