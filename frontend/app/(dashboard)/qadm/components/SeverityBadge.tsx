import { cn } from "@/lib/utils";
import type { FindingSeverity } from "@/lib/qadm";
import { FINDING_SEVERITY_LABELS } from "@/lib/qadm";

const SEVERITY_CLASSES: Record<FindingSeverity, string> = {
  critical: "bg-rose-50 text-rose-700 dark:bg-rose-950 dark:text-rose-300",
  major: "bg-amber-50 text-amber-700 dark:bg-amber-950 dark:text-amber-300",
  minor: "bg-blue-50 text-blue-700 dark:bg-blue-950 dark:text-blue-300",
  observation: "bg-muted text-muted-foreground",
};

export function SeverityBadge({ severity }: { severity: FindingSeverity }) {
  return (
    <span
      className={cn(
        "inline-flex items-center rounded-full px-2.5 py-0.5 text-xs font-medium",
        SEVERITY_CLASSES[severity],
      )}
    >
      {FINDING_SEVERITY_LABELS[severity]}
    </span>
  );
}
