import { cn } from "@/lib/utils";
import { formatCurrency } from "@/lib/accounting";

export function Money({
  value,
  currency = "USD",
  /** Color by sign: negative → destructive, positive → emerald. */
  sign = false,
  strong = false,
  /** Reversal amount: color negatives violet instead of red so they don't read
   *  as "owing". Only meaningful together with `sign`. */
  reversed = false,
  /** Render a muted em-dash for exactly-zero values (ledger debit/credit cells). */
  dashZero = false,
  className,
}: {
  value: number | string;
  currency?: string;
  sign?: boolean;
  strong?: boolean;
  reversed?: boolean;
  dashZero?: boolean;
  className?: string;
}) {
  const num = typeof value === "string" ? parseFloat(value || "0") : value;

  if (dashZero && num === 0) {
    return <span className={cn("font-mono tabular-nums text-muted-foreground/50", className)}>—</span>;
  }

  return (
    <span
      className={cn(
        "font-mono tabular-nums whitespace-nowrap",
        strong ? "font-semibold" : "font-medium",
        sign
          ? num < 0
            ? reversed
              ? "text-violet-600 dark:text-violet-400"
              : "text-destructive"
            : "text-emerald-600 dark:text-emerald-400"
          : "text-foreground",
        className,
      )}
    >
      {num < 0 ? `-${formatCurrency(Math.abs(num), currency)}` : formatCurrency(num, currency)}
    </span>
  );
}
