import { cn } from "@/lib/utils";
import { CONSULTANT_STATUS_LABELS, type ConsultantStatus } from "@/lib/consultant-management";

const STATUS_CLASSES: Record<ConsultantStatus, string> = {
  onboarding: "bg-blue-50 text-blue-700 dark:bg-blue-950 dark:text-blue-300",
  active: "bg-emerald-50 text-emerald-700 dark:bg-emerald-950 dark:text-emerald-300",
  on_leave: "bg-amber-50 text-amber-700 dark:bg-amber-950 dark:text-amber-300",
  contract_ended: "bg-muted text-muted-foreground",
  terminated: "bg-rose-50 text-rose-700 dark:bg-rose-950 dark:text-rose-300",
};

export function ConsultantStatusBadge({
  status,
  className,
}: {
  status: ConsultantStatus;
  className?: string;
}) {
  return (
    <span
      className={cn(
        "inline-flex items-center rounded-full px-2.5 py-0.5 text-xs font-medium",
        STATUS_CLASSES[status],
        className,
      )}
    >
      {CONSULTANT_STATUS_LABELS[status] ?? status}
    </span>
  );
}
