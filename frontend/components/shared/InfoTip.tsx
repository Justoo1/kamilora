"use client";

import type { ReactNode } from "react";
import { Info } from "lucide-react";
import {
  Tooltip,
  TooltipContent,
  TooltipProvider,
  TooltipTrigger,
} from "@/components/ui/tooltip";
import { cn } from "@/lib/utils";

/**
 * The (i) after a field label: what the setting does, on hover or keyboard
 * focus. Explanations of a setting live here rather than as notes beside the
 * controls, so the screen stays a list of short labels.
 *
 * An "i", not a circled "!": AlertCircle is this app's error icon, and a "!"
 * beside a label reads as something wrong with the field.
 */
export function InfoTip({
  label,
  children,
  className,
}: {
  /** The field's label; the button is announced as "About <label>". */
  label: string;
  children: ReactNode;
  className?: string;
}) {
  return (
    <TooltipProvider delayDuration={200}>
      <Tooltip>
        <TooltipTrigger asChild>
          <button
            type="button"
            aria-label={`About ${label}`}
            className={cn(
              "inline-flex size-4 shrink-0 items-center justify-center rounded-full",
              "text-muted-foreground transition-colors hover:text-foreground",
              "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring",
              className,
            )}
          >
            <Info className="size-3.5" aria-hidden="true" />
          </button>
        </TooltipTrigger>
        <TooltipContent side="top" sideOffset={6} className="max-w-64 leading-relaxed">
          {children}
        </TooltipContent>
      </Tooltip>
    </TooltipProvider>
  );
}
