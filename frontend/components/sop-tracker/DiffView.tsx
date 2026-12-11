"use client";

import { useMemo, useSyncExternalStore } from "react";
import { FileText } from "lucide-react";

import { cn } from "@/lib/utils";
import { sanitizeDiffHtml } from "@/lib/rich-text";

const noop = () => () => {};

/** SSR-safe "are we on the client" — no effects, no hydration warnings.
 *  Mirrors `RichTextView.tsx`'s own guard: DOMPurify needs a DOM, and "use
 *  client" components still render once on the server for the initial HTML. */
function useIsClient() {
  return useSyncExternalStore(
    noop,
    () => true,
    () => false,
  );
}

// Shared GitHub-style diff styling — used everywhere a version's `.sop-diff-*`
// HTML diff (from the backend) is rendered, so it always looks the same. The
// backend renders a split two-column diff (removed lines on the left, added
// on the right) as a CSS grid of cells, with inline word highlighting on
// changed lines, so text wraps within each column instead of overflowing a
// narrow panel.
const DIFF_VIEW_CLASSES = [
  "text-xs font-mono",
  "[&_.sop-diff-meta]:px-3 [&_.sop-diff-meta]:py-1.5 [&_.sop-diff-meta]:text-[10px] [&_.sop-diff-meta]:text-muted-foreground [&_.sop-diff-meta]:border-b [&_.sop-diff-meta]:border-border [&_.sop-diff-meta]:bg-muted/10",
  "[&_.sop-diff-section]:border-b [&_.sop-diff-section]:border-border [&_.sop-diff-section:last-child]:border-b-0",
  "[&_.sop-diff-heading]:px-3 [&_.sop-diff-heading]:py-1.5 [&_.sop-diff-heading]:text-[10px] [&_.sop-diff-heading]:font-semibold [&_.sop-diff-heading]:uppercase [&_.sop-diff-heading]:tracking-wide [&_.sop-diff-heading]:text-muted-foreground [&_.sop-diff-heading]:bg-muted/30 [&_.sop-diff-heading]:border-b [&_.sop-diff-heading]:border-border",
  "[&_.sop-diff-body]:grid [&_.sop-diff-body]:grid-cols-2 [&_.sop-diff-body]:py-1",
  "[&_.sop-diff-cell]:flex [&_.sop-diff-cell]:gap-2 [&_.sop-diff-cell]:px-3 [&_.sop-diff-cell]:py-0.5 [&_.sop-diff-cell]:min-w-0",
  "[&_.sop-diff-cell-left]:border-r [&_.sop-diff-cell-left]:border-border",
  "[&_.sop-diff-marker]:w-3 [&_.sop-diff-marker]:shrink-0 [&_.sop-diff-marker]:text-center [&_.sop-diff-marker]:select-none [&_.sop-diff-marker]:text-muted-foreground/50",
  "[&_.sop-diff-text]:flex-1 [&_.sop-diff-text]:min-w-0 [&_.sop-diff-text]:whitespace-pre-wrap [&_.sop-diff-text]:break-words [&_.sop-diff-text]:leading-5",
  "[&_.sop-diff-cell-add]:bg-emerald-500/10",
  "[&_.sop-diff-marker-add]:text-emerald-600",
  "[&_.sop-diff-cell-del]:bg-destructive/10",
  "[&_.sop-diff-marker-del]:text-destructive",
  "[&_.sop-diff-cell-empty]:bg-muted/5",
  "[&_.sop-diff-word-add]:bg-emerald-500/30 [&_.sop-diff-word-add]:rounded-sm [&_.sop-diff-word-add]:px-0.5",
  "[&_.sop-diff-word-del]:bg-destructive/25 [&_.sop-diff-word-del]:rounded-sm [&_.sop-diff-word-del]:px-0.5 [&_.sop-diff-word-del]:line-through",
  "[&_.sop-diff-skip]:col-span-2 [&_.sop-diff-skip]:px-3 [&_.sop-diff-skip]:py-1 [&_.sop-diff-skip]:text-center [&_.sop-diff-skip]:text-[10px] [&_.sop-diff-skip]:italic [&_.sop-diff-skip]:text-muted-foreground [&_.sop-diff-skip]:bg-muted/10",
  "[&_.sop-diff-empty]:px-3 [&_.sop-diff-empty]:py-2 [&_.sop-diff-empty]:text-xs [&_.sop-diff-empty]:text-muted-foreground",
].join(" ");

// If the diffed content itself contains escaped angle-bracket text (i.e. the
// user typed literal "<...>" inside rich-text content), the diff HTML would
// show that as visible "&lt;...&gt;" — a false signal that markup changed.
// Rather than render something misleading, show a fallback message instead.
const HTML_SOURCE_RE = /&lt;\/?[a-zA-Z]/;

export function DiffView({
  html,
  noDiffMessage = "No diff available.",
  htmlSourceMessage = "This revision modifies formatted content that can't be rendered as a line diff.",
  className,
}: {
  html: string | null | undefined;
  noDiffMessage?: string;
  htmlSourceMessage?: React.ReactNode;
  className?: string;
}) {
  const isClient = useIsClient();
  const clean = useMemo(
    () => (isClient && html ? sanitizeDiffHtml(html) : ""),
    [isClient, html],
  );

  if (!html) {
    return <p className="text-xs text-muted-foreground">{noDiffMessage}</p>;
  }

  if (HTML_SOURCE_RE.test(html)) {
    return (
      <div className="flex items-center gap-2 rounded-md border border-border bg-muted/20 px-3 py-2 text-xs text-muted-foreground">
        <FileText className="size-3.5 shrink-0" />
        <span>{htmlSourceMessage}</span>
      </div>
    );
  }

  return (
    <div
      className={cn("overflow-x-auto rounded-lg border border-border", DIFF_VIEW_CLASSES, className)}
      dangerouslySetInnerHTML={{ __html: clean }}
    />
  );
}
