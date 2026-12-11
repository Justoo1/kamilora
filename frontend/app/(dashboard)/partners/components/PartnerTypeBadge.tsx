import { Building2, User } from "lucide-react";
import { cn } from "@/lib/utils";
import type { PartnerType } from "@/lib/partners";

interface PartnerTypeBadgeProps {
  type: PartnerType;
  className?: string;
}

export function PartnerTypeBadge({ type, className }: PartnerTypeBadgeProps) {
  if (type === "company") {
    return (
      <span
        className={cn(
          "inline-flex items-center gap-1 rounded-full border border-border px-2 py-0.5 text-[10px] font-medium text-muted-foreground",
          className,
        )}
      >
        <Building2 className="size-3" />
        Company
      </span>
    );
  }
  return (
    <span
      className={cn(
        "inline-flex items-center gap-1 rounded-full border border-border px-2 py-0.5 text-[10px] font-medium text-muted-foreground",
        className,
      )}
    >
      <User className="size-3" />
      Individual
    </span>
  );
}
