import { Star } from "lucide-react";

import { cn } from "@/lib/utils";

/** Priority as filled stars — nothing at all for Low (0), as on Odoo's cards. */
export function Stars({ value, className }: { value: number; className?: string }) {
  if (value <= 0) return null;
  return (
    <span className={cn("inline-flex items-center gap-px", className)} aria-label={`Priority ${value}`}>
      {Array.from({ length: value }).map((_, i) => (
        <Star key={i} className="size-3 fill-amber-400 text-amber-400" />
      ))}
    </span>
  );
}
