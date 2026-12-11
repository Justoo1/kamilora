import { cn } from "@/lib/utils";

const STATE_META: Record<string, { label: string; className: string; dot: string }> = {
  posted:     { label: "Posted",     className: "bg-emerald-50 text-emerald-700 dark:bg-emerald-950 dark:text-emerald-300", dot: "bg-emerald-500" },
  paid:       { label: "Paid",       className: "bg-emerald-50 text-emerald-700 dark:bg-emerald-950 dark:text-emerald-300", dot: "bg-emerald-500" },
  draft:      { label: "Draft",      className: "bg-muted text-muted-foreground", dot: "bg-muted-foreground" },
  open:       { label: "Open",       className: "bg-amber-50 text-amber-700 dark:bg-amber-950 dark:text-amber-300", dot: "bg-amber-500" },
  reconciled: { label: "Reconciled", className: "bg-blue-50 text-blue-700 dark:bg-blue-950 dark:text-blue-300", dot: "bg-blue-500" },
  cancelled:  { label: "Cancelled",  className: "bg-rose-50 text-rose-700 dark:bg-rose-950 dark:text-rose-300", dot: "bg-rose-500" },
};

export function StatePill({ state, className }: { state: string; className?: string }) {
  const meta = STATE_META[state] ?? STATE_META.draft;
  return (
    <span
      className={cn(
        "inline-flex items-center gap-1.5 rounded-full px-2 py-0.5 text-xs font-semibold",
        meta.className,
        className,
      )}
    >
      <span className={cn("size-1.5 rounded-full", meta.dot)} />
      {meta.label}
    </span>
  );
}
