import { cn } from "@/lib/utils";
import { formatCurrency } from "@/lib/accounting";

export function KpiCard({
  icon: Icon,
  label,
  value,
  currency = "USD",
  /** Soft icon-chip color classes (e.g. ACCOUNT_CLASS_ICON.asset). */
  iconClass,
  /** Color the value by sign (negative → destructive). */
  signed = false,
}: {
  icon: React.ElementType;
  label: string;
  value: number;
  currency?: string;
  iconClass?: string;
  signed?: boolean;
}) {
  return (
    <div className="rounded-xl border border-border bg-card px-5 py-4 shadow-sm">
      <div className="flex items-center gap-2.5">
        <span
          className={cn(
            "flex size-7 items-center justify-center rounded-lg",
            iconClass ?? "bg-primary/10 text-primary",
          )}
        >
          <Icon className="size-4" />
        </span>
        <span className="text-xs font-medium text-muted-foreground">{label}</span>
      </div>
      <p
        className={cn(
          "mt-3 font-mono text-2xl font-bold tabular-nums tracking-tight",
          signed && value < 0 ? "text-destructive" : "text-foreground",
        )}
      >
        {value < 0
          ? `-${formatCurrency(Math.abs(value), currency)}`
          : formatCurrency(value, currency)}
      </p>
    </div>
  );
}
