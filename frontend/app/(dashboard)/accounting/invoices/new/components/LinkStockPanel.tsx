"use client";

import { useEffect, useState } from "react";
import { Loader2, Package, Link2 } from "lucide-react";
import {
  fetchSettleableMoves,
  type ReconciliationLine,
} from "@/lib/inventory";
import { formatQuantity } from "@/lib/accounting";
import type { LineItem } from "./InvoiceLineEditor";

/**
 * Pick the transfers a document settles (NAP-141).
 *
 * A vendor bill clears Stock Input for goods it covers; a customer invoice
 * clears Stock Output. Matching is a human choosing the transfer — there is no
 * purchase order module and a receipt's origin is free text, so there is
 * nothing to match against automatically.
 *
 * Selecting a transfer builds a document line from it: the product, the
 * outstanding quantity, and the cost it was booked in at. The price is a
 * starting point — the whole reason the price-difference account exists is
 * that the vendor often charges something else, so it stays editable.
 */
export function LinkStockPanel({
  partnerId,
  kind,
  accounts,
  onAdd,
  returns = false,
}: {
  partnerId: string | null;
  /** "input" on a bill (receipts), "output" on an invoice (deliveries). */
  kind: "input" | "output";
  /** Account the generated line posts to when it isn't fully settled. */
  /** Every account the operator may pick from, so the panel can choose a
   *  default the server will actually accept. */
  accounts: { id: string; code: string; type: string }[];
  onAdd: (line: LineItem) => void;
  /** On a credit note: offer returns — goods sent back after they were billed
   *  or invoiced — instead of receipts or deliveries. */
  returns?: boolean;
}) {
  const [rows, setRows] = useState<ReconciliationLine[]>([]);
  const [loading, setLoading] = useState(false);
  const [added, setAdded] = useState<Set<string>>(new Set());

  useEffect(() => {
    if (!partnerId) {
      setRows([]);
      return;
    }
    let cancelled = false;
    (async () => {
      setLoading(true);
      try {
        const found = await fetchSettleableMoves(partnerId, kind, returns);
        if (!cancelled) setRows(found);
      } catch {
        if (!cancelled) setRows([]);
      } finally {
        if (!cancelled) setLoading(false);
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [partnerId, kind, returns]);

  const heading = returns
    ? kind === "input"
      ? "Goods sent back to this vendor"
      : "Goods returned by this customer"
    : kind === "input"
      ? "Unbilled receipts"
      : "Uninvoiced deliveries";

  if (!partnerId) return null;
  if (!loading && rows.length === 0) return null;

  /* The account a linked line starts on.
   *
   *  This used to be `accounts[0]` — whichever sorted first, which on the
   *  seeded chart is 1000 Cash. The server refuses a balance-sheet account on
   *  any document line (it would post a self-cancelling entry that drops out of
   *  the P&L), so every linked line arrived unpostable and the operator had to
   *  notice and fix it before the 422 explained itself.
   *
   *  Picking the first account of a type the server allows gets it right
   *  without the UI having to know any account codes: a bill lands on 5000 Cost
   *  of Goods Sold, an invoice on 4000 Sales Revenue. A chart that has none of
   *  the right type still yields an empty pick, which the required field then
   *  asks for.
   *
   *  Allowed types mirror `services._validate_line_accounts`: a customer
   *  document books revenue, so income only; a vendor document books cost and
   *  may net against revenue, so either. */
  /* Order matters: this is a preference, not a set. A vendor bill *may* use an
     income account — netting a refund against revenue — but what it books is
     cost, so expense is tried first and income is only the fallback for a chart
     that has no expense accounts at all. Sorting across both types instead
     picks 4000 Sales Revenue over 5000 Cost of Goods Sold, which is allowed and
     wrong. */
  const allowed = kind === "output" ? ["income"] : ["expense", "income"];
  const byCode = (a: { code: string }, b: { code: string }) =>
    a.code.localeCompare(b.code);
  const defaultAccountId =
    allowed
      .map((t) => accounts.filter((a) => a.type === t).sort(byCode)[0])
      .find(Boolean)?.id ?? "";

  function add(row: ReconciliationLine) {
    // A return's outstanding quantity is negative — it is owed back to us — but
    // a document line counts goods, so the line takes it as a positive number.
    const quantity = String(Math.abs(Number(row.quantity_outstanding)));
    onAdd({
      // The move id is already unique per row, and a settled move can only be
      // added once — no need to invent a key.
      _key: `stock-${row.stock_move_id}`,
      description: row.product_name,
      quantity,
      price_unit: String(Number(row.unit_cost)),
      discount: "0",
      account_id: defaultAccountId,
      tax_ids: [],
      product_id: row.product_id,
      settlements: [
        {
          stock_move_id: row.stock_move_id,
          quantity,
        },
      ],
    });
    setAdded((current) => new Set(current).add(row.stock_move_id));
  }

  return (
    <div className="rounded-lg border border-border bg-muted/20 p-4">
      <div className="mb-1 flex items-center gap-2">
        <Link2 className="size-4 text-muted-foreground" />
        <h3 className="text-sm font-semibold text-foreground">{heading}</h3>
      </div>
      <p className="mb-3 text-xs text-muted-foreground">
        {returns
          ? kind === "input"
            ? "Goods returned to this vendor after they were billed. Adding one credits Stock Input for them when you post."
            : "Goods this customer returned after they were invoiced. Adding one takes their cost back off cost of goods sold."
          : kind === "input"
            ? "Goods received from this vendor that no bill has covered yet. Adding one clears its Stock Input balance when you post."
            : "Goods delivered to this customer that no invoice has covered yet. Adding one moves its cost from Stock Output to cost of goods sold."}
      </p>

      {loading ? (
        <div className="flex items-center justify-center py-6 text-muted-foreground">
          <Loader2 className="size-4 animate-spin" />
        </div>
      ) : (
        <ul className="flex flex-col gap-1.5">
          {rows.map((row) => {
            const isAdded = added.has(row.stock_move_id);
            return (
              <li
                key={row.stock_move_id}
                className="flex items-center justify-between gap-3 rounded-md border border-border bg-card px-3 py-2"
              >
                <div className="flex min-w-0 items-center gap-2.5">
                  <Package className="size-3.5 shrink-0 text-muted-foreground" />
                  <div className="min-w-0">
                    <p
                      className="truncate text-sm font-medium text-foreground"
                      title={`${row.picking_name} ${row.product_name}`}
                    >
                      {row.picking_name}
                      <span className="ml-2 font-normal text-muted-foreground">
                        {row.product_name}
                      </span>
                    </p>
                    <p className="text-xs text-muted-foreground tabular-nums">
                      {/* Unsigned, as on the line it adds: a return's figure
                          is negative only because it is owed back to us. */}
                      {formatQuantity(Math.abs(Number(row.quantity_outstanding)))} outstanding at{" "}
                      {Number(row.unit_cost).toLocaleString("en-US", {
                        minimumFractionDigits: 2,
                        maximumFractionDigits: 2,
                      })}
                      {row.age_days !== null && ` · ${row.age_days}d old`}
                    </p>
                  </div>
                </div>
                <button
                  type="button"
                  disabled={isAdded}
                  onClick={() => add(row)}
                  title={isAdded ? "Already added to this document" : undefined}
                  className="shrink-0 rounded-md border border-border px-2.5 py-1 text-xs font-medium text-foreground transition-colors hover:bg-muted disabled:cursor-not-allowed disabled:opacity-50"
                >
                  {isAdded ? "Added" : "Add line"}
                </button>
              </li>
            );
          })}
        </ul>
      )}
    </div>
  );
}
