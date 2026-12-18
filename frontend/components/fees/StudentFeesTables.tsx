"use client";

/**
 * Pieces of a student's fees shared by the student fees page and the Fees
 * tab on the School student page: the money figures, the bills table and
 * the receipts table.
 */

import Link from "next/link";

import { ListTable, StatusPill, Td, Th, Tr } from "@/components/erp";
import { useSettings } from "@/context/settings-context";
import {
  BILL_KIND_LABELS,
  RECEIPT_STATUS_LABELS,
  formatMoney,
  type BillListItem,
  type ReceiptListItem,
} from "@/lib/fees";

import { BillStatePill } from "./FeesShared";

export function FeeFigures({
  currency,
  billed,
  paid,
  balance,
  overdue,
  creditHeld = 0,
  creditHref,
}: {
  currency: string;
  billed: number;
  paid: number;
  balance: number;
  overdue: number;
  /** Paid online, not on a bill yet. */
  creditHeld?: number;
  creditHref?: string;
}) {
  const boxes: [string, number, string?][] = [
    ["Billed", billed],
    ["Paid", paid],
    ["Balance", balance, "text-foreground"],
    ["Overdue", overdue, overdue > 0 ? "text-destructive" : undefined],
  ];
  return (
    <dl className="grid grid-cols-2 gap-3 sm:grid-cols-4">
      {boxes.map(([label, value, tone]) => (
        <div key={label} className="rounded-lg border border-border bg-card px-4 py-3">
          <dt className="text-xs uppercase tracking-wide text-muted-foreground">{label}</dt>
          <dd className={`mt-1 text-lg font-semibold tabular-nums ${tone ?? "text-foreground"}`}>
            {formatMoney(value, currency)}
          </dd>
        </div>
      ))}
      {creditHeld > 0 && (
        <div className="col-span-2 rounded-lg border border-amber-300/60 bg-amber-50 px-4 py-3 text-sm text-amber-900 sm:col-span-4 dark:border-amber-500/30 dark:bg-amber-500/10 dark:text-amber-200">
          {formatMoney(creditHeld, currency)} paid online is held as credit, not on a bill yet.{" "}
          {creditHref && (
            <Link href={creditHref} className="font-medium underline">
              Apply or refund it
            </Link>
          )}
        </div>
      )}
    </dl>
  );
}

export function StudentBillsTable({ bills, compact = false }: { bills: BillListItem[]; compact?: boolean }) {
  const { formatDate } = useSettings();
  return (
    <div className="overflow-x-auto rounded-lg border border-border">
      <ListTable
        minWidth={compact ? "min-w-[640px]" : "min-w-[860px]"}
        head={
          <>
            <Th>Bill</Th>
            <Th>For</Th>
            {!compact && <Th>Bill to</Th>}
            <Th>Due</Th>
            <Th>State</Th>
            <Th align="right">Total</Th>
            <Th align="right">Balance</Th>
          </>
        }
      >
        {bills.map((b) => (
          <Tr key={b.id}>
            <Td className="whitespace-nowrap">
              <Link href={`/fees/bills/${b.id}`} className="text-primary hover:underline">
                {b.number}
              </Link>
            </Td>
            <Td className="max-w-[14rem] truncate" title={b.term ? `${b.term.name} · ${b.academic_year?.name ?? ""}` : undefined}>
              {b.kind === "extra" ? BILL_KIND_LABELS.extra : b.term?.name ?? "—"}
              {b.kind === "extra" && b.term ? ` · ${b.term.name}` : ""}
            </Td>
            {!compact && (
              <Td className="max-w-[12rem] truncate" title={b.guardian.name}>{b.guardian.name}</Td>
            )}
            <Td className="whitespace-nowrap">{b.due_date ? formatDate(b.due_date) : "—"}</Td>
            <Td>
              <BillStatePill state={b.state} overdue={b.overdue} />
            </Td>
            <Td align="right" className="whitespace-nowrap tabular-nums">{formatMoney(b.total, b.currency)}</Td>
            <Td align="right" className="whitespace-nowrap font-medium tabular-nums">
              {b.state === "cancelled" || b.state === "draft" ? "—" : formatMoney(b.balance, b.currency)}
            </Td>
          </Tr>
        ))}
        {bills.length === 0 && (
          <Tr>
            <Td colSpan={compact ? 6 : 7} align="center">
              <span className="text-muted-foreground">No bills yet.</span>
            </Td>
          </Tr>
        )}
      </ListTable>
    </div>
  );
}

export function StudentReceiptsTable({ receipts }: { receipts: ReceiptListItem[] }) {
  const { formatDate } = useSettings();
  return (
    <div className="overflow-x-auto rounded-lg border border-border">
      <ListTable
        minWidth="min-w-[640px]"
        head={
          <>
            <Th>Receipt</Th>
            <Th>Date</Th>
            <Th>Paid into</Th>
            <Th>Paid by</Th>
            <Th>Status</Th>
            <Th align="right">Amount</Th>
          </>
        }
      >
        {receipts.map((r) => (
          <Tr key={r.id}>
            <Td className="whitespace-nowrap">
              <Link href={`/fees/receipts/${r.id}`} className="text-primary hover:underline">
                {r.number}
              </Link>
            </Td>
            <Td className="whitespace-nowrap">{formatDate(r.date)}</Td>
            <Td className="max-w-[10rem] truncate" title={r.journal.name}>{r.journal.name}</Td>
            <Td className="max-w-[12rem] truncate" title={r.payer_name ?? undefined}>
              {r.payer_name || <span className="text-muted-foreground">—</span>}
            </Td>
            <Td>
              <StatusPill tone={r.status === "posted" ? "good" : "neutral"}>
                {RECEIPT_STATUS_LABELS[r.status]}
              </StatusPill>
            </Td>
            <Td
              align="right"
              className={
                r.status === "void"
                  ? "whitespace-nowrap tabular-nums text-muted-foreground line-through"
                  : "whitespace-nowrap tabular-nums"
              }
            >
              {formatMoney(r.amount, r.currency)}
            </Td>
          </Tr>
        ))}
        {receipts.length === 0 && (
          <Tr>
            <Td colSpan={6} align="center">
              <span className="text-muted-foreground">No payments yet.</span>
            </Td>
          </Tr>
        )}
      </ListTable>
    </div>
  );
}
