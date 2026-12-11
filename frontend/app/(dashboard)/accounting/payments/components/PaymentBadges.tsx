import { cn } from "@/lib/utils";
import { PAYMENT_RECORD_STATE_LABELS } from "@/lib/accounting";

// ── PaymentStateBadge ─────────────────────────────────────────────────────────

// Labels come from the one map in lib/accounting.ts (CB-17); only the colours live here.
const STATE_CLASSES: Record<string, string> = {
  draft:     "bg-muted text-muted-foreground",
  posted:    "bg-blue-100 text-blue-700 dark:bg-blue-900/30 dark:text-blue-400",
  cancelled: "bg-red-100 text-red-700 dark:bg-red-900/30 dark:text-red-400",
};

export function PaymentStateBadge({ state, className }: { state: string; className?: string }) {
  const config = {
    label: PAYMENT_RECORD_STATE_LABELS[state] ?? PAYMENT_RECORD_STATE_LABELS.draft,
    className: STATE_CLASSES[state] ?? STATE_CLASSES.draft,
  };
  return (
    <span
      className={cn(
        "inline-flex items-center rounded-full px-2.5 py-0.5 text-xs font-medium",
        config.className,
        className,
      )}
    >
      {config.label}
    </span>
  );
}

// ── PaymentTypeBadge ──────────────────────────────────────────────────────────

const TYPE_CONFIG: Record<string, { label: string; className: string }> = {
  inbound:  { label: "Inbound",  className: "bg-emerald-100 text-emerald-700 dark:bg-emerald-900/30 dark:text-emerald-400" },
  outbound: { label: "Outbound", className: "bg-orange-100 text-orange-700 dark:bg-orange-900/30 dark:text-orange-400" },
};

export function PaymentTypeBadge({
  paymentType,
  className,
}: {
  paymentType: string | null;
  className?: string;
}) {
  if (!paymentType) {
    return (
      <span
        className={cn(
          "inline-flex items-center rounded-full px-2.5 py-0.5 text-xs font-medium bg-muted text-muted-foreground",
          className,
        )}
      >
        —
      </span>
    );
  }
  const config = TYPE_CONFIG[paymentType] ?? TYPE_CONFIG.inbound;
  return (
    <span
      className={cn(
        "inline-flex items-center rounded-full px-2.5 py-0.5 text-xs font-medium",
        config.className,
        className,
      )}
    >
      {config.label}
    </span>
  );
}
