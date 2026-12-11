"use client";

/**
 * One study's expenses: the four figures, the split by product category, and
 * every request behind them with its order and what has been billed.
 */

import Link from "next/link";
import { useQuery } from "@tanstack/react-query";
import { ExternalLink } from "lucide-react";
import { ListTable, PageHeader, StatusPill, Td, Th, Tr } from "@/components/erp";
import { formatCurrency } from "@/lib/accounting";
import { queryKeys } from "@/lib/query-keys";
import { useSettings } from "@/context/settings-context";
import {
  fetchStudyExpenseDetail,
  ITEM_REQUEST_STATE_TONES,
  formatQuantity,
} from "@/lib/supply-ordering";

const CRUMBS = [
  { label: "Supply Ordering", href: "/supply/requests?view=board" },
  { label: "Study Expenses", href: "/supply/studies" },
];

function Figure({ label, value, help, strong }: { label: string; value: string; help: string; strong?: boolean }) {
  return (
    <div className="rounded-md border border-border bg-card px-4 py-3" title={help}>
      <p className="text-[11px] uppercase tracking-wide text-muted-foreground">{label}</p>
      <p className={strong ? "text-lg font-semibold text-foreground" : "text-lg text-foreground"}>{value}</p>
    </div>
  );
}

export function StudyExpenseDetailContent({ studyId }: { studyId: string }) {
  const { decimalAccuracy, defaultCurrency, formatDate } = useSettings();
  const { data, isLoading, isError } = useQuery({
    queryKey: queryKeys.supplyOrdering.studyExpense(studyId),
    queryFn: () => fetchStudyExpenseDetail(studyId),
  });
  const money = (value: string) => formatCurrency(value, defaultCurrency, decimalAccuracy);

  if (isLoading) return <div className="p-6 text-sm text-muted-foreground">Loading…</div>;
  if (isError || !data) {
    return (
      <div className="m-6 rounded-md border border-destructive/40 bg-destructive/10 p-4 text-sm text-destructive">
        Could not load this study&apos;s expenses.
      </div>
    );
  }

  // Shown only once the study has taken something off the shelf.
  const fromStock = Number(data.from_stock ?? 0) > 0;

  return (
    <div className="flex h-full min-h-0 flex-col">
      <PageHeader
        crumbs={CRUMBS}
        title={data.study_number ?? data.study_title}
        status={
          <Link
            href={`/study-radar/studies/${data.study_id}`}
            className="flex items-center gap-1 text-xs text-primary hover:underline"
            title="Open the study in Projects"
          >
            {data.study_title}
            <ExternalLink className="h-3 w-3" />
          </Link>
        }
      />
      <div className="min-h-0 flex-1 overflow-auto bg-card">
        <div
          className={`grid grid-cols-2 gap-3 px-6 py-5 ${fromStock ? "lg:grid-cols-6" : "lg:grid-cols-5"}`}
        >
          <Figure label="Requested" value={money(data.requested)} help="Not yet on any order" />
          <Figure label="Committed" value={money(data.committed)} help="On an RFQ, not yet confirmed" />
          <Figure label="Ordered" value={money(data.ordered)} help="On a confirmed purchase order" strong />
          <Figure label="Invoiced" value={money(data.invoiced)} help="Posted vendor bills" />
          <Figure label="Variance" value={money(data.variance)} help="Ordered minus invoiced" />
          {fromStock && (
            <Figure
              label="From stock"
              value={money(data.from_stock)}
              help="Taken off the shelf instead of bought"
            />
          )}
        </div>

        <section className="border-t border-border">
          <h2 className="px-6 pt-5 pb-2 text-sm font-semibold text-foreground">By product category</h2>
          {data.by_category.length === 0 ? (
            <p className="px-6 pb-5 text-sm text-muted-foreground">No requests yet.</p>
          ) : (
            <ListTable
              head={
                <>
                  <Th>Category</Th>
                  <Th align="right">Requests</Th>
                  <Th align="right">Requested</Th>
                  <Th align="right">Committed</Th>
                  <Th align="right">Ordered</Th>
                  <Th align="right">Invoiced</Th>
                  <Th align="right">Variance</Th>
                  {fromStock && <Th align="right">From stock</Th>}
                </>
              }
            >
              {data.by_category.map((c) => (
                <Tr key={c.category}>
                  <Td>{c.category}</Td>
                  <Td align="right">{c.request_count}</Td>
                  <Td align="right">{money(c.requested)}</Td>
                  <Td align="right">{money(c.committed)}</Td>
                  <Td align="right"><span className="font-medium">{money(c.ordered)}</span></Td>
                  <Td align="right">{money(c.invoiced)}</Td>
                  <Td align="right">{money(c.variance)}</Td>
                  {fromStock && <Td align="right">{money(c.from_stock)}</Td>}
                </Tr>
              ))}
            </ListTable>
          )}
        </section>

        <section className="border-t border-border">
          <h2 className="px-6 pt-5 pb-2 text-sm font-semibold text-foreground">Requests</h2>
          <ListTable
            head={
              <>
                <Th>Request</Th>
                <Th>Product</Th>
                <Th>Category</Th>
                <Th align="right">Qty</Th>
                <Th align="right">Amount</Th>
                {fromStock && <Th align="right">From stock</Th>}
                <Th>Status</Th>
                <Th>PO</Th>
                <Th align="right">Invoiced</Th>
                <Th>Needed</Th>
                <Th>Requester</Th>
              </>
            }
          >
            {data.lines.map((line) => (
              <Tr key={line.request_id}>
                <Td>
                  <Link href={`/supply/requests/${line.request_id}`} className="font-mono text-xs text-primary hover:underline">
                    {line.name}
                  </Link>
                </Td>
                <Td><span className="block max-w-[20rem] truncate" title={line.product_name}>{line.product_name}</span></Td>
                <Td><span className="text-xs text-muted-foreground">{line.category}</span></Td>
                <Td align="right">{formatQuantity(line.quantity)}</Td>
                <Td align="right">{money(line.amount)}</Td>
                {fromStock && <Td align="right">{money(line.from_stock)}</Td>}
                <Td><StatusPill tone={ITEM_REQUEST_STATE_TONES[line.state]}>{line.state_label}</StatusPill></Td>
                <Td>
                  {line.purchase_order_id ? (
                    <Link href={`/purchase/orders/${line.purchase_order_id}`} className="font-mono text-xs text-primary hover:underline">
                      {line.purchase_order_name ?? "PO"}
                    </Link>
                  ) : (
                    <span className="text-xs text-muted-foreground">—</span>
                  )}
                </Td>
                <Td align="right">{money(line.invoiced)}</Td>
                <Td><span className="text-xs text-muted-foreground">{formatDate(line.date_needed)}</span></Td>
                <Td><span className="text-xs text-muted-foreground">{line.requester_name ?? "—"}</span></Td>
              </Tr>
            ))}
          </ListTable>
        </section>
      </div>
    </div>
  );
}
