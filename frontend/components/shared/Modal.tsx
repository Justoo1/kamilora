"use client";

import { useEffect } from "react";
import { X } from "lucide-react";

export function Modal({
  open,
  onClose,
  title,
  children,
  maxWidth = "max-w-md",
}: {
  open: boolean;
  onClose: () => void;
  title: string;
  children: React.ReactNode;
  maxWidth?: string;
}) {
  useEffect(() => {
    if (!open) return;
    // Skip an Escape something inside already handled (an open dropdown calls
    // preventDefault), so it closes the dropdown rather than the whole modal.
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && !e.defaultPrevented && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, onClose]);

  if (!open) return null;

  return (
    /* The panel is capped at the viewport and its body scrolls.
     *
     *  Before this there was no height limit anywhere: a modal simply grew, and
     *  a tall one — the product category form once Inventory Valuation is set
     *  to Automated, which reveals five account pickers — ran off the top and
     *  bottom of the screen with its Save and Cancel buttons somewhere below
     *  the fold and no way to reach them. The overlay is `fixed inset-0`, so
     *  the page behind could not be scrolled to bring them back either.
     *
     *  `dvh` rather than `vh` so a phone's collapsing address bar does not
     *  hide the last row. The buttons live inside `children` for every caller,
     *  so they scroll into reach rather than being pinned — pinning them would
     *  mean every modal in the app declaring a footer. */
    <div className="fixed inset-0 z-50 flex items-center justify-center p-4">
      <div className="absolute inset-0 bg-black/60" onClick={onClose} />
      {/* `role="dialog"` + `aria-modal` so a screen reader announces this as a
          dialog and treats the page behind it as inert; `aria-labelledby`
          points at the heading, so the announcement carries the modal's own
          title rather than "dialog". */}
      <div
        role="dialog"
        aria-modal="true"
        aria-labelledby="modal-title"
        className={`relative z-10 flex max-h-[calc(100dvh-2rem)] w-full flex-col rounded-2xl border border-border bg-card shadow-2xl ${maxWidth}`}
      >
        {/* Padding moved off the panel and onto the two regions, so the
            scrollbar runs inside the rounded edge instead of over it. */}
        <div className="flex shrink-0 items-center justify-between px-6 pt-6 pb-5">
          <h2
            id="modal-title"
            className="text-base font-semibold text-foreground"
          >
            {title}
          </h2>
          <button
            onClick={onClose}
            aria-label="Close"
            className="flex items-center justify-center size-7 rounded-full text-muted-foreground hover:text-foreground hover:bg-muted transition-colors"
          >
            <X className="size-4" />
          </button>
        </div>
        <div className="min-h-0 flex-1 overflow-y-auto px-6 pb-6">
          {children}
        </div>
      </div>
    </div>
  );
}
