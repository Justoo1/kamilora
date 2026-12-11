import { cn } from "@/lib/utils";

// Shared across all five QADM areas (Audit/Finding/Document Format/CAPA now;
// Deviation in a later phase) so one status vocabulary reads the same
// everywhere: amber=draft/pending, blue=in-progress/review, emerald=closed/
// approved, rose=overdue/rejected/cancelled, muted=neutral/on-hold.
const STATUS_CLASSES: Record<string, string> = {
  draft: "bg-amber-50 text-amber-700 dark:bg-amber-950 dark:text-amber-300",
  open: "bg-amber-50 text-amber-700 dark:bg-amber-950 dark:text-amber-300",
  pending: "bg-amber-50 text-amber-700 dark:bg-amber-950 dark:text-amber-300",
  dm_action: "bg-blue-50 text-blue-700 dark:bg-blue-950 dark:text-blue-300",
  qa_action: "bg-blue-50 text-blue-700 dark:bg-blue-950 dark:text-blue-300",
  in_progress: "bg-blue-50 text-blue-700 dark:bg-blue-950 dark:text-blue-300",
  sd_action: "bg-blue-50 text-blue-700 dark:bg-blue-950 dark:text-blue-300",
  disposition_pending: "bg-blue-50 text-blue-700 dark:bg-blue-950 dark:text-blue-300",
  investigation: "bg-blue-50 text-blue-700 dark:bg-blue-950 dark:text-blue-300",
  action_planning: "bg-blue-50 text-blue-700 dark:bg-blue-950 dark:text-blue-300",
  implementation: "bg-blue-50 text-blue-700 dark:bg-blue-950 dark:text-blue-300",
  pending_effectiveness_check: "bg-blue-50 text-blue-700 dark:bg-blue-950 dark:text-blue-300",
  completed: "bg-emerald-50 text-emerald-700 dark:bg-emerald-950 dark:text-emerald-300",
  closed: "bg-emerald-50 text-emerald-700 dark:bg-emerald-950 dark:text-emerald-300",
  on_hold: "bg-muted text-muted-foreground",
  waived: "bg-muted text-muted-foreground",
  cancelled: "bg-rose-50 text-rose-700 dark:bg-rose-950 dark:text-rose-300",
};

export function StatusBadge({
  status,
  label,
}: {
  status: string;
  label: string;
}) {
  return (
    <span
      className={cn(
        "inline-flex items-center rounded-full px-2.5 py-0.5 text-xs font-medium",
        STATUS_CLASSES[status] ?? "bg-muted text-muted-foreground",
      )}
    >
      {label}
    </span>
  );
}
