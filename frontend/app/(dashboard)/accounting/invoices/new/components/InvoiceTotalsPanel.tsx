import { formatCurrency } from "@/lib/accounting";
import type { TaxResponse } from "@/lib/accounting";
import type { LineItem } from "./InvoiceLineEditor";
import { computeLineTotal, computeLineAmounts, roundMoney } from "./InvoiceLineEditor";

interface Props {
  lines: LineItem[];
  currency: string;
  taxes?: TaxResponse[];
}

export function InvoiceTotalsPanel({ lines, currency, taxes = [] }: Props) {
  // Each figure is rounded to cents per line before it is summed, so the
  // panel adds up the amounts the user sees (CB-09), and none can go below
  // zero (CB-06).
  const grossSubtotal = lines.reduce((sum, l) => {
    const qty = parseFloat(l.quantity);
    const price = parseFloat(l.price_unit);
    if (!isFinite(qty) || !isFinite(price) || qty <= 0 || price < 0) return sum;
    return sum + roundMoney(qty * price);
  }, 0);
  const subtotal = lines.reduce((sum, l) => sum + roundMoney(computeLineTotal(l)), 0);
  const discountTotal = Math.max(roundMoney(grossSubtotal - subtotal), 0);
  const taxTotal = Math.max(
    lines.reduce((sum, l) => sum + roundMoney(computeLineAmounts(l, taxes).tax), 0),
    0,
  );
  const grandTotal = Math.max(roundMoney(subtotal + taxTotal), 0);

  return (
    <div className="ml-auto w-full max-w-xs rounded-lg border border-border bg-card/50 px-5 py-4 text-sm">
      <div className="flex justify-between gap-8 text-muted-foreground">
        <span>Subtotal</span>
        <span className="tabular-nums font-medium text-foreground">
          {formatCurrency(grossSubtotal, currency)}
        </span>
      </div>
      {discountTotal > 0 && (
        <div className="mt-1.5 flex justify-between gap-8 text-muted-foreground">
          <span>Discount</span>
          <span className="tabular-nums text-destructive">
            -{formatCurrency(discountTotal, currency)}
          </span>
        </div>
      )}
      <div className="mt-1.5 flex justify-between gap-8 text-muted-foreground">
        <span>Tax</span>
        <span className="tabular-nums">{formatCurrency(taxTotal, currency)}</span>
      </div>
      <div className="mt-3 flex justify-between gap-8 border-t border-border pt-3">
        <span className="font-semibold text-foreground">Grand Total</span>
        <span className="tabular-nums font-semibold text-foreground text-base">
          {formatCurrency(grandTotal, currency)}
        </span>
      </div>
    </div>
  );
}
