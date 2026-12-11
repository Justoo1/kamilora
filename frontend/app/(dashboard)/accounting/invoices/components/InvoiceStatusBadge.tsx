import { cn } from "@/lib/utils";
import { getPaymentState, type InvoiceStatus, type PaymentState } from "@/lib/accounting";

const PAYMENT_STATE_CONFIG: Record<PaymentState, { label: string; className: string }> = {
  draft:    { label: "Draft",    className: "bg-muted text-muted-foreground" },
  unpaid:   { label: "Unpaid",   className: "bg-amber-100 text-amber-700 dark:bg-amber-900/30 dark:text-amber-400" },
  partial:  { label: "Partial",  className: "bg-blue-100 text-blue-700 dark:bg-blue-900/30 dark:text-blue-400" },
  paid:     { label: "Paid",     className: "bg-emerald-100 text-emerald-700 dark:bg-emerald-900/30 dark:text-emerald-400" },
  reversed: { label: "Reversed", className: "bg-violet-100 text-violet-700 dark:bg-violet-900/30 dark:text-violet-400" },
  cancelled: { label: "Cancelled", className: "bg-rose-100 text-rose-700 dark:bg-rose-900/30 dark:text-rose-400 line-through" },
};

export function InvoiceStatusBadge({
  status,
  amountTotal,
  amountResidual,
  className,
}: {
  status: InvoiceStatus;
  amountTotal: string;
  amountResidual: string;
  className?: string;
}) {
  const paymentState = getPaymentState(status, amountTotal, amountResidual);
  const { label, className: stateClass } = PAYMENT_STATE_CONFIG[paymentState];
  return (
    <span
      className={cn(
        "inline-flex items-center rounded-full px-2.5 py-0.5 text-xs font-medium",
        stateClass,
        className,
      )}
    >
      {label}
    </span>
  );
}
