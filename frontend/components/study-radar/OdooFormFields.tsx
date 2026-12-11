"use client";

/**
 * The dense, label-left field rhythm the legacy Odoo screens used — kept
 * local to the study detail page (and the tab it hands props into) rather
 * than promoted into `components/ui`, since the rest of this app's forms use
 * the label-above convention and this page is deliberately the one exception.
 */

import type { ReactNode } from "react";
import Link from "next/link";
import { ExternalLink } from "lucide-react";
import { cn } from "@/lib/utils";

export function FieldRow({
  label,
  htmlFor,
  children,
  className,
}: {
  label: string;
  /** The id of the field inside — renders a real `<label>` bound to it
   *  instead of a plain span, so the field stays reachable by its label
   *  (screen readers, `getByLabelText`) the way a label-above field would be. */
  htmlFor?: string;
  children: ReactNode;
  className?: string;
}) {
  const LabelTag = htmlFor ? "label" : "span";
  return (
    <div className={cn("flex items-start gap-3 py-1", className)}>
      <LabelTag
        {...(htmlFor ? { htmlFor } : {})}
        className="w-40 shrink-0 pt-1.5 text-xs text-muted-foreground"
      >
        {label}
      </LabelTag>
      <div className="flex-1 min-w-0">{children}</div>
    </div>
  );
}

const underline =
  "w-full border-0 border-b border-border bg-transparent px-0 py-1.5 text-sm text-foreground focus:outline-none focus:border-primary";

export function TextField({
  id,
  value,
  onChange,
  placeholder,
}: {
  id: string;
  value: string;
  onChange: (value: string) => void;
  placeholder?: string;
}) {
  return (
    <input
      id={id}
      value={value}
      placeholder={placeholder}
      onChange={(e) => onChange(e.target.value)}
      className={underline}
    />
  );
}

export function NumberField({
  id,
  value,
  onChange,
  min = 0,
}: {
  id: string;
  /** Numeric-as-string, same "" == unset convention as `TextField`. */
  value: string;
  onChange: (value: string) => void;
  min?: number;
}) {
  return (
    <input
      id={id}
      type="number"
      min={min}
      value={value}
      onChange={(e) => onChange(e.target.value)}
      className={underline}
    />
  );
}

export function SelectField({
  id,
  value,
  options,
  onChange,
  highlight,
}: {
  id: string;
  value: string;
  options: { id: string; label: string }[];
  onChange: (value: string) => void;
  /** The pale tint the legacy screen gives certain reference-value pickers. */
  highlight?: boolean;
}) {
  return (
    <select
      id={id}
      value={value}
      onChange={(e) => onChange(e.target.value)}
      className={cn(underline, "cursor-pointer", highlight && "bg-violet-50 dark:bg-violet-950/30")}
    >
      <option value="">—</option>
      {options.map((option) => (
        <option key={option.id} value={option.id}>
          {option.label}
        </option>
      ))}
    </select>
  );
}

/** Plain display text — for values the reader can see here but not edit here
 *  (read-only classification fields, computed dates). */
export function ReadText({
  value,
  tone = "default",
  highlight,
}: {
  value: ReactNode;
  tone?: "default" | "primary" | "muted";
  highlight?: boolean;
}) {
  const empty = value === null || value === undefined || value === "";
  return (
    <span
      className={cn(
        "block truncate py-1.5 text-sm",
        highlight && !empty && "rounded bg-violet-50 px-1.5 dark:bg-violet-950/30",
        empty
          ? "text-muted-foreground"
          : tone === "primary"
            ? "font-semibold text-primary"
            : tone === "muted"
              ? "text-muted-foreground"
              : "text-foreground",
      )}
    >
      {empty ? "—" : value}
    </span>
  );
}

/** A field the legacy screen carries but this app does not track — said
 *  plainly rather than rendered as a live input that would go nowhere. */
export function UntrackedField() {
  return (
    <span className="block py-1.5 text-sm italic text-muted-foreground/60">
      Not tracked
    </span>
  );
}

/** A many2one's "open the record" affordance — wired only where this app
 *  actually has a page to send the reader to. */
export function OpenRecordLink({ href }: { href: string }) {
  return (
    <Link
      href={href}
      title="Open record"
      className="ml-1 inline-flex align-middle text-muted-foreground hover:text-primary"
    >
      <ExternalLink className="h-3 w-3" />
    </Link>
  );
}
