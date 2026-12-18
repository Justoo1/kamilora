"use client";

/**
 * One receipt (`/fees/receipts/[id]`): who paid, how much, into which
 * journal, and which bills it went to (an accounting payment on each). What
 * the student still owes after every receipt is shown beside it.
 *
 * Email sends the receipt PDF to the guardians once (`update`). Void, with
 * a reason (`void`), cancels its payments in accounting so the bills are
 * owed again; a void receipt keeps its number and stays listed.
 */

import { useState } from "react";
import Link from "next/link";
import { useParams } from "next/navigation";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { FileText, Mail } from "lucide-react";

import { AccessDenied } from "@/components/shared/AccessDenied";
import { Chatter } from "@/components/shared/Chatter/Chatter";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { RecordNotFound } from "@/components/shared/RecordNotFound";
import { GhostButton, ListTable, PageHeader, StatusPill, Td, Th, Tr } from "@/components/erp";
import { useSettings } from "@/context/settings-context";
import { formErrorFrom, isNotFound } from "@/lib/api-errors";
import {
  RECEIPT_RES_MODEL,
  RECEIPT_STATUS_LABELS,
  emailReceipt,
  formatMoney,
  getReceipt,
  receiptPdfUrl,
  voidReceipt,
  type Receipt,
} from "@/lib/fees";
import { queryKeys } from "@/lib/query-keys";
import { refreshChatter } from "@/lib/school";
import { toast } from "@/lib/toast";
import { useAppPermissions } from "@/lib/use-app-permissions";

import { ErrorBanner, ReasonDialog, openApiPdf } from "./FeesShared";

const LIST_HREF = "/fees/receipts";

function ReceiptInner() {
  const { id } = useParams<{ id: string }>();
  const queryClient = useQueryClient();
  const { formatDate, formatDateTime } = useSettings();
  const perms = useAppPermissions("fees");
  const [voidOpen, setVoidOpen] = useState(false);
  const [banner, setBanner] = useState<string | null>(null);
  const [pdfBusy, setPdfBusy] = useState(false);

  const { data: receipt, error, isLoading } = useQuery({
    queryKey: queryKeys.fees.receipts.detail(id),
    queryFn: () => getReceipt(id),
    retry: (count, err) => !isNotFound(err) && count < 2,
  });

  const refresh = (next?: Receipt) => {
    if (next) queryClient.setQueryData(queryKeys.fees.receipts.detail(id), next);
    queryClient.invalidateQueries({
      queryKey: queryKeys.fees.all(),
      predicate: (q) => !(next && q.queryKey[1] === "receipts" && q.queryKey[2] === "detail" && q.queryKey[3] === id),
    });
    refreshChatter(RECEIPT_RES_MODEL, id);
  };

  const email = useMutation({
    mutationFn: () => emailReceipt(id),
    onSuccess: (res) => {
      setBanner(null);
      refresh();
      toast(
        res.queued > 0
          ? "The receipt is being emailed to the guardians"
          : "No guardian of this student has an email address",
        res.queued > 0 ? "success" : "error",
      );
    },
    onError: (err) => setBanner(formErrorFrom(err, "Couldn't email the receipt.")),
  });

  if (isNotFound(error)) {
    return <RecordNotFound listHref={LIST_HREF} listLabel="Receipts" what="receipt" />;
  }
  if (error && !receipt) {
    return <ErrorBanner className="m-6">{formErrorFrom(error, "Couldn't load the receipt.")}</ErrorBanner>;
  }
  if (isLoading || !receipt) {
    return (
      <div className="p-6">
        <div className="h-8 w-64 animate-pulse rounded bg-muted/40" />
      </div>
    );
  }

  const isVoid = receipt.status === "void";

  const openPdf = async () => {
    setPdfBusy(true);
    setBanner(null);
    try {
      await openApiPdf(receiptPdfUrl(receipt.id));
    } catch (err) {
      setBanner(formErrorFrom(err, "Couldn't create the PDF."));
    } finally {
      setPdfBusy(false);
    }
  };

  return (
    <div className="flex h-full min-h-0 flex-col">
      <PageHeader
        crumbs={[
          { label: "Fees", href: "/fees" },
          { label: "Receipts", href: LIST_HREF },
        ]}
        title={`${receipt.number} · ${receipt.student.full_name}`}
        status={
          <StatusPill tone={isVoid ? "neutral" : "good"}>{RECEIPT_STATUS_LABELS[receipt.status]}</StatusPill>
        }
        actions={
          <div className="flex flex-wrap items-center gap-2">
            <GhostButton onClick={() => void openPdf()} disabled={pdfBusy}>
              <FileText className="size-3.5" aria-hidden="true" />
              {pdfBusy ? "Preparing…" : "PDF"}
            </GhostButton>
            {!isVoid && perms.canUpdate && (
              <GhostButton
                onClick={() => email.mutate()}
                disabled={email.isPending || Boolean(receipt.emailed_at)}
                title={
                  receipt.emailed_at
                    ? `Emailed ${formatDateTime(receipt.emailed_at)}`
                    : "Email the receipt to the guardians"
                }
              >
                <Mail className="size-3.5" aria-hidden="true" />
                {email.isPending ? "Sending…" : receipt.emailed_at ? "Emailed" : "Email"}
              </GhostButton>
            )}
            {!isVoid && perms.has("void") && (
              <GhostButton onClick={() => setVoidOpen(true)}>Void</GhostButton>
            )}
          </div>
        }
      />

      <div className="min-h-0 flex-1 overflow-y-auto">
        <div className="grid gap-x-10 gap-y-3 border-b border-border px-6 py-5 text-sm sm:grid-cols-2 xl:grid-cols-4">
          <Info label="Student">
            <Link href={`/fees/students/${receipt.student.id}`} className="text-primary hover:underline">
              {receipt.student.full_name}
            </Link>{" "}
            <span className="text-muted-foreground">· {receipt.student.student_number}</span>
          </Info>
          <Info label="Date">{formatDate(receipt.date)}</Info>
          <Info label="Amount">
            <span className={isVoid ? "font-semibold line-through" : "font-semibold"}>
              {formatMoney(receipt.amount, receipt.currency)}
            </span>
          </Info>
          <Info label="Paid into">{receipt.journal.name}</Info>
          <Info label="Paid by">{receipt.payer_name ?? "—"}</Info>
          <Info label="Reference">
            {receipt.online_transaction_id ? (
              <Link href={`/fees/online-payments/${receipt.online_transaction_id}`} className="text-primary hover:underline">
                {receipt.reference ?? "Online payment"}
              </Link>
            ) : (
              receipt.reference ?? "—"
            )}
            {receipt.online_transaction_id && <span className="block text-xs text-muted-foreground">Paid online</span>}
          </Info>
          <Info label="Student still owes">{formatMoney(receipt.student_balance, receipt.currency)}</Info>
          <Info label="Emailed">{receipt.emailed_at ? formatDateTime(receipt.emailed_at) : "Not yet"}</Info>
        </div>

        {isVoid && (
          <div className="mx-6 mt-4 rounded-lg border border-border bg-muted/40 px-4 py-3 text-sm text-muted-foreground">
            Voided{receipt.voided_by ? ` by ${receipt.voided_by}` : ""}
            {receipt.voided_at ? ` on ${formatDateTime(receipt.voided_at)}` : ""}
            {receipt.void_reason ? `: ${receipt.void_reason}` : "."} Its payments are cancelled and the bills are
            owed again.
          </div>
        )}
        <ErrorBanner className="mx-6 mt-4">{banner}</ErrorBanner>

        <section className="px-6 py-5">
          <h2 className="mb-3 text-sm font-semibold text-foreground">Paid on</h2>
          <div className="overflow-x-auto rounded-xl border border-border bg-card">
            <ListTable
              minWidth="min-w-[640px]"
              head={
                <>
                  <Th>Bill</Th>
                  <Th>For</Th>
                  <Th>Payment</Th>
                  <Th>State</Th>
                  <Th align="right">Amount</Th>
                </>
              }
            >
              {receipt.allocations.map((a) => (
                <Tr key={a.id}>
                  <Td className="font-mono text-xs">
                    <Link href={`/fees/bills/${a.bill_id}`} className="text-primary hover:underline">
                      {a.bill_number}
                    </Link>
                  </Td>
                  <Td>{a.term?.name ?? "Extra bill"}</Td>
                  <Td className="font-mono text-xs text-muted-foreground">{a.payment_number ?? "—"}</Td>
                  <Td className={a.payment_state === "cancelled" ? "text-muted-foreground" : undefined}>
                    {a.payment_state === "cancelled" ? "Cancelled" : "Posted"}
                  </Td>
                  <Td align="right" className="tabular-nums">{formatMoney(a.amount, receipt.currency)}</Td>
                </Tr>
              ))}
              {receipt.allocations.length === 0 && (
                <Tr>
                  <Td colSpan={5} align="center">
                    <span className="text-muted-foreground">No bills.</span>
                  </Td>
                </Tr>
              )}
            </ListTable>
          </div>
        </section>

        <div className="border-t border-border px-6 py-5">
          {receipt.created_by && (
            <p className="mb-3 text-xs text-muted-foreground">
              Recorded by {receipt.created_by}
              {receipt.created_at ? ` on ${formatDateTime(receipt.created_at)}` : ""}.
            </p>
          )}
          <Chatter resModel={RECEIPT_RES_MODEL} resId={receipt.id} />
        </div>
      </div>

      {voidOpen && (
        <ReasonDialog
          title={`Void receipt ${receipt.number}`}
          intro={
            <>
              The {formatMoney(receipt.amount, receipt.currency)}{" "}payment is cancelled in accounting and the
              bills it paid are owed again. The receipt keeps its number and is marked void. This can&apos;t be
              undone: record a new payment if it was right after all.
            </>
          }
          confirmLabel="Void receipt"
          pendingLabel="Voiding…"
          onSubmit={(reason) => voidReceipt(receipt.id, reason)}
          onDone={(next) => {
            setVoidOpen(false);
            toast("Receipt voided");
            refresh(next);
          }}
          onClose={() => setVoidOpen(false)}
        />
      )}
    </div>
  );
}

function Info({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="flex flex-col gap-1">
      <span className="text-[13px] text-muted-foreground">{label}</span>
      <div className="text-sm">{children}</div>
    </div>
  );
}

export function ReceiptPage() {
  return (
    <PermissionGate appId="fees" action="read" fallback={<AccessDenied />}>
      <ReceiptInner />
    </PermissionGate>
  );
}
