import { cn } from "@/lib/utils";

/**
 * Semantic accounting-class colors (Odoo-style): Asset=blue, Liability=rose,
 * Equity=violet, Income=emerald, Expense=amber. These are NOT brand-dependent —
 * they convey account meaning and stay fixed across company brand colors.
 */
export const ACCOUNT_CLASS_BADGE: Record<string, { label: string; className: string }> = {
  asset:     { label: "Asset",     className: "bg-blue-100 text-blue-700 dark:bg-blue-900/30 dark:text-blue-400" },
  liability: { label: "Liability", className: "bg-rose-100 text-rose-700 dark:bg-rose-900/30 dark:text-rose-400" },
  equity:    { label: "Equity",    className: "bg-violet-100 text-violet-700 dark:bg-violet-900/30 dark:text-violet-400" },
  income:    { label: "Income",    className: "bg-emerald-100 text-emerald-700 dark:bg-emerald-900/30 dark:text-emerald-400" },
  expense:   { label: "Expense",   className: "bg-amber-100 text-amber-700 dark:bg-amber-900/30 dark:text-amber-400" },
};

/** Soft icon-chip colors per class, for KPI / position dots. */
export const ACCOUNT_CLASS_ICON: Record<string, string> = {
  asset:     "bg-blue-100 text-blue-600 dark:bg-blue-900/30 dark:text-blue-400",
  liability: "bg-rose-100 text-rose-600 dark:bg-rose-900/30 dark:text-rose-400",
  equity:    "bg-violet-100 text-violet-600 dark:bg-violet-900/30 dark:text-violet-400",
  income:    "bg-emerald-100 text-emerald-600 dark:bg-emerald-900/30 dark:text-emerald-400",
  expense:   "bg-amber-100 text-amber-600 dark:bg-amber-900/30 dark:text-amber-400",
};

export function AccountClassBadge({ type, className }: { type: string; className?: string }) {
  const badge = ACCOUNT_CLASS_BADGE[type] ?? { label: type, className: "bg-muted text-muted-foreground" };
  return (
    <span
      className={cn(
        "inline-flex items-center rounded-md px-2 py-0.5 text-xs font-semibold",
        badge.className,
        className,
      )}
    >
      {badge.label}
    </span>
  );
}
