"use client";

import { useEffect, useRef } from "react";
import Link from "next/link";

import { ChevronLeft, ChevronRight } from "lucide-react";

import { useRecordPager, type FetchRecordPage } from "@/lib/record-pager";

import { cn } from "@/lib/utils";

/**
 * "63 / 217 ‹ ›" — steps to the previous / next record of the list this one
 * was opened from (see lib/record-pager.ts). Renders nothing when the record
 * wasn't opened from a list.
 *
 * The arrows are real links, so the page's unsaved-changes guard
 * (useUnsavedChanges) asks before leaving a dirty form, and a middle-click
 * opens the neighbour in a new tab. Alt+P / Alt+N step too, as in Odoo.
 */
export function RecordPager({
  scope,
  id,
  hrefFor,
  fetchPage,
  className,
}: {
  scope: string;
  id: string;
  hrefFor: (id: string) => string;
  fetchPage?: FetchRecordPage;
  className?: string;
}) {
  const pager = useRecordPager(scope, id, fetchPage);
  const prevRef = useRef<HTMLAnchorElement>(null);
  const nextRef = useRef<HTMLAnchorElement>(null);
  const shown = pager !== null;

  useEffect(() => {
    if (!shown) return;
    function onKeyDown(e: KeyboardEvent) {
      if (!e.altKey || e.ctrlKey || e.metaKey || e.shiftKey) return;
      // e.code, not e.key: on a Mac Option+N types "˜", not "n".
      const target = e.code === "KeyP" ? prevRef : e.code === "KeyN" ? nextRef : null;
      if (!target?.current) return;
      e.preventDefault();
      // A click, so it goes through the same unsaved-changes guard as a mouse click.
      target.current.click();
    }
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [shown]);

  if (!pager) return null;

  return (
    <div className={cn("flex items-center gap-1 shrink-0 text-xs text-muted-foreground", className)}>
      <span className="px-1.5 tabular-nums whitespace-nowrap" aria-label={`Record ${pager.position} of ${pager.total}`}>
        {pager.position} / {pager.total}
      </span>
      <PagerArrow ref={prevRef} href={pager.prevId && hrefFor(pager.prevId)} label="Previous record" shortcut="Alt+P">
        <ChevronLeft className="size-3.5" />
      </PagerArrow>
      <PagerArrow ref={nextRef} href={pager.nextId && hrefFor(pager.nextId)} label="Next record" shortcut="Alt+N">
        <ChevronRight className="size-3.5" />
      </PagerArrow>
    </div>
  );
}

const ARROW =
  "flex items-center justify-center size-7 rounded-md border border-border transition-colors";

function PagerArrow({
  ref,
  href,
  label,
  shortcut,
  children,
}: {
  ref: React.Ref<HTMLAnchorElement>;
  href: string | undefined;
  label: string;
  shortcut: string;
  children: React.ReactNode;
}) {
  if (!href) {
    return (
      <span
        aria-disabled="true"
        aria-label={label}
        title="Loading the next page of the list…"
        className={cn(ARROW, "opacity-40 cursor-wait")}
      >
        {children}
      </span>
    );
  }
  return (
    <Link
      ref={ref}
      href={href}
      aria-label={label}
      title={`${label} (${shortcut})`}
      className={cn(ARROW, "hover:bg-muted/50 hover:text-foreground")}
    >
      {children}
    </Link>
  );
}
