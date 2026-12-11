"use client";

import { useState } from "react";
import { LifeBuoy } from "lucide-react";
import { cn } from "@/lib/utils";
import { NewSupportTicketModal } from "@/components/shared/NewSupportTicketModal";

/** Topbar entry point for filing a support ticket from anywhere in the app. */
export function ReportIssueButton() {
  const [open, setOpen] = useState(false);

  return (
    <>
      <button
        aria-label="Report an issue"
        title="Report an issue"
        onClick={() => setOpen(true)}
        className={cn(
          "flex items-center justify-center size-8 rounded-full",
          "bg-muted hover:bg-primary/20 text-muted-foreground hover:text-primary",
          "transition-colors duration-150",
        )}
      >
        <LifeBuoy className="size-4" />
      </button>
      <NewSupportTicketModal open={open} onClose={() => setOpen(false)} />
    </>
  );
}
