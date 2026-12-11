import { cn } from "@/lib/utils";

interface PartnerRoleBadgeProps {
  isCustomer: boolean;
  isVendor: boolean;
  className?: string;
}

export function PartnerRoleBadge({ isCustomer, isVendor, className }: PartnerRoleBadgeProps) {
  if (!isCustomer && !isVendor) return null;
  return (
    <div className={cn("flex items-center gap-1 flex-wrap", className)}>
      {isCustomer && (
        <span className="inline-flex items-center rounded-full px-2 py-0.5 text-[10px] font-medium bg-emerald-100 text-emerald-700 dark:bg-emerald-900/30 dark:text-emerald-300">
          Customer
        </span>
      )}
      {isVendor && (
        <span className="inline-flex items-center rounded-full px-2 py-0.5 text-[10px] font-medium bg-sky-100 text-sky-700 dark:bg-sky-900/30 dark:text-sky-300">
          Vendor
        </span>
      )}
    </div>
  );
}
