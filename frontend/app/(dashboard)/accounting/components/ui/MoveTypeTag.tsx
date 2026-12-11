import { cn } from "@/lib/utils";

export const MOVE_TYPE_LABEL: Record<string, string> = {
  out_invoice: "Customer Invoice",
  in_invoice:  "Vendor Bill",
  out_refund:  "Customer Credit",
  in_refund:   "Vendor Credit",
  payment:     "Payment",
  misc:        "Miscellaneous",
  // Not a move type of its own: a `misc` entry in the Inventory Valuation
  // journal (STJ), which the journal list names as stock.
  stock:       "Inventory Valuation",
};

export const MOVE_TYPE_BADGE: Record<string, string> = {
  out_invoice: "bg-blue-50 text-blue-700 dark:bg-blue-950 dark:text-blue-300",
  in_invoice:  "bg-orange-50 text-orange-700 dark:bg-orange-950 dark:text-orange-300",
  out_refund:  "bg-sky-50 text-sky-700 dark:bg-sky-950 dark:text-sky-300",
  in_refund:   "bg-amber-50 text-amber-700 dark:bg-amber-950 dark:text-amber-300",
  payment:     "bg-emerald-50 text-emerald-700 dark:bg-emerald-950 dark:text-emerald-300",
  misc:        "bg-muted text-muted-foreground",
  stock:       "bg-violet-50 text-violet-700 dark:bg-violet-950 dark:text-violet-300",
};

export function MoveTypeTag({ type, className }: { type: string; className?: string }) {
  return (
    <span
      className={cn(
        "inline-flex items-center rounded-md px-2 py-0.5 text-xs font-semibold",
        MOVE_TYPE_BADGE[type] ?? "bg-muted text-muted-foreground",
        className,
      )}
    >
      {MOVE_TYPE_LABEL[type] ?? type}
    </span>
  );
}
