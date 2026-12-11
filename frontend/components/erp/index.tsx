"use client";

/**
 * The ERPNext-style form language (NAP-193 / Figma `cEtXfsfgi1PeZhIjkvTe8T`).
 *
 * The reference frames are ERPNext v15 screenshots, so what is being copied is a
 * *visual language*, not a data model — see `docs/erpnext-design-language.md`.
 * These primitives carry the look; the fields on any given screen stay ours.
 *
 * What makes it read the way it does, in order of how much it matters:
 *
 * 1. **Full-width hairlines** between sections, with a lot of vertical air. No
 *    cards, no shadows, no nested boxes.
 * 2. **A big empty left gutter.** The form does not start at the left edge. This
 *    is most of why the screens feel calm rather than dense.
 * 3. **Label above a borderless filled input.** The fill does the work a border
 *    would, so a column of fields reads as one block instead of ten outlines.
 * 4. **Helper text under the control**, used generously.
 *
 * Every band here carries `shrink-0`, and that is load bearing rather than
 * decorative. These sit in `flex flex-col` pages whose content area has
 * `flex-1`; without it the browser takes any overflow out of the bands, and a
 * row with no vertical padding of its own — the tab row — collapses to nothing
 * while still being findable with Ctrl+F.
 *
 * Deliberately NOT tokens in `globals.css`: this is one module's skin, and
 * promoting it to app-wide tokens would restyle Accounting and Procedures by
 * accident.
 */

import { Fragment, createContext, useContext, useEffect, useId, useRef } from "react";
import Link from "next/link";
import { cn } from "@/lib/utils";
import { ariaSort, type SortState } from "@/lib/list-sort";
import { SortHeader } from "@/components/shared/SortHeader";

// ── Page header ───────────────────────────────────────────────────────────────

export interface Crumb {
  label: string;
  href?: string;
}

/**
 * Where a screen sits, as links back up the way it was reached.
 *
 * There is no back button, so this trail is the way back — which only works if
 * every part of it goes somewhere. Some screens drew their trail as plain text,
 * so "Reporting" above Product Moves looked like a link and was not. Sidebar
 * folders with no page of their own (Operations, Configuration) are left out of
 * trails rather than shown as text that reads as clickable.
 *
 * `current` is the screen itself: plain text by default, or the page's own
 * heading when the caller wants it to be the `h1`.
 */
export function Breadcrumbs({
  trail,
  current,
  className,
}: {
  trail: Crumb[];
  current: React.ReactNode;
  className?: string;
}) {
  return (
    <nav
      aria-label="Breadcrumb"
      className={cn("flex min-w-0 items-center gap-1.5 text-sm", className)}
    >
      {trail.map((crumb) => (
        <Fragment key={crumb.label}>
          {crumb.href ? (
            <Link
              href={crumb.href}
              className="shrink-0 text-muted-foreground underline-offset-2 hover:text-foreground hover:underline"
            >
              {crumb.label}
            </Link>
          ) : (
            <span className="shrink-0 text-muted-foreground">{crumb.label}</span>
          )}
          <span aria-hidden="true" className="text-muted-foreground">
            /
          </span>
        </Fragment>
      ))}
      {typeof current === "string" ? (
        <span aria-current="page" className="truncate font-semibold text-foreground">
          {current}
        </span>
      ) : (
        current
      )}
    </nav>
  );
}

/**
 * Breadcrumb, title, status, actions.
 *
 * The primary action carries the brand colour. It was `bg-foreground` first,
 * matching the black Save in the mockups, on the reasoning that the orange
 * would fight the rest of the page — and it did read as a neutral control
 * instead of the one thing you are meant to press. Flipped on request
 * 2026-08-28.
 */
export function PageHeader({
  crumbs,
  title,
  status,
  actions,
}: {
  crumbs?: Crumb[];
  title: string;
  status?: React.ReactNode;
  actions?: React.ReactNode;
}) {
  return (
    <header className="flex shrink-0 flex-wrap items-center gap-x-3 gap-y-2 border-b border-border bg-card px-6 py-3">
      <div className="flex min-w-0 flex-1 items-center gap-1.5 text-sm">
        <Breadcrumbs
          trail={crumbs ?? []}
          current={
            <h1 aria-current="page" className="truncate font-semibold text-foreground">
              {title}
            </h1>
          }
        />
        {status}
      </div>
      {actions && <div className="flex items-center gap-2">{actions}</div>}
    </header>
  );
}

/** `Enabled` / `Not Saved` — a tint, never a solid fill. */
export function StatusPill({
  tone = "neutral",
  children,
}: {
  tone?: "neutral" | "good" | "warn" | "info";
  children: React.ReactNode;
}) {
  return (
    <span
      className={cn(
        "shrink-0 rounded-md px-1.5 py-0.5 text-xs font-medium",
        tone === "info" && "bg-blue-500/10 text-blue-600 dark:text-blue-400",
        tone === "good" &&
          "bg-emerald-500/10 text-emerald-600 dark:text-emerald-400",
        tone === "warn" && "bg-amber-500/10 text-amber-700 dark:text-amber-400",
        tone === "neutral" && "bg-muted text-muted-foreground",
      )}
    >
      {children}
    </span>
  );
}

/** The primary action, in the brand colour. */
export function PrimaryButton({
  children,
  onClick,
  disabled,
  title,
  type = "button",
}: {
  children: React.ReactNode;
  onClick?: () => void;
  disabled?: boolean;
  /** Says why the action is disabled (CB rules: disabled buttons explain why). */
  title?: string;
  type?: "button" | "submit";
}) {
  return (
    <button
      type={type}
      onClick={onClick}
      disabled={disabled}
      title={title}
      className="flex h-8 items-center gap-1.5 rounded-md bg-primary px-4 text-sm font-medium text-primary-foreground hover:opacity-90 disabled:opacity-50"
    >
      {children}
    </button>
  );
}

export function GhostButton({
  children,
  onClick,
  disabled,
  title,
  type = "button",
}: {
  children: React.ReactNode;
  onClick?: () => void;
  disabled?: boolean;
  title?: string;
  type?: "button" | "submit";
}) {
  return (
    <button
      type={type}
      title={title}
      onClick={onClick}
      disabled={disabled}
      className="flex h-8 items-center gap-1.5 rounded-md bg-muted px-3 text-sm font-medium text-foreground hover:bg-muted/70 disabled:opacity-50"
    >
      {children}
    </button>
  );
}

// ── Tabs ──────────────────────────────────────────────────────────────────────

/** Plain text, 2px underline on the active one. No pills, no boxes. */
export function TabRow<T extends string>({
  tabs,
  value,
  onChange,
}: {
  tabs: { key: T; label: string }[];
  value: T;
  onChange: (key: T) => void;
}) {
  return (
    <div
      role="tablist"
      className="flex shrink-0 gap-5 overflow-x-auto border-b border-border bg-card px-6"
    >
      {tabs.map((tab) => (
        <button
          key={tab.key}
          role="tab"
          aria-selected={value === tab.key}
          onClick={() => onChange(tab.key)}
          className={cn(
            "shrink-0 border-b-2 py-2.5 text-sm transition-colors",
            value === tab.key
              ? "border-foreground font-medium text-foreground"
              : "border-transparent text-muted-foreground hover:text-foreground",
          )}
        >
          {tab.label}
        </button>
      ))}
    </div>
  );
}

// ── Sections and fields ───────────────────────────────────────────────────────

/**
 * One hairline-separated band of the form.
 *
 * The left gutter is a percentage rather than a fixed pixel count so it degrades
 * on a laptop instead of squeezing the fields into a ribbon. `gutter={false}`
 * drops it, for a form whose saved record is laid out flush left — a transfer's
 * detail page is, and its create form jumping right before saving read as the
 * page having shifted.
 */
export function FormSection({
  heading,
  columns = 2,
  gutter = true,
  grid,
  children,
}: {
  heading?: string;
  columns?: 1 | 2 | 3;
  gutter?: boolean;
  /** Grid columns of the page's own, in place of `columns`. */
  grid?: string;
  children: React.ReactNode;
}) {
  return (
    <section className="border-b border-border last:border-0">
      <div className={cn("px-6 py-8", gutter && "lg:pl-[12%] xl:pl-[16%]")}>
        {heading && (
          <h2 className="mb-5 text-sm font-semibold text-foreground">
            {heading}
          </h2>
        )}
        <div
          className={cn(
            "grid gap-x-10 gap-y-5",
            grid ?? [columns === 2 && "md:grid-cols-2", columns === 3 && "md:grid-cols-2 xl:grid-cols-3"],
          )}
        >
          {children}
        </div>
      </div>
    </section>
  );
}

/**
 * Label above, red asterisk when required, helper text beneath.
 *
 * The label and its control are associated through a context-carried id rather
 * than by wrapping the control in the `<label>`. Wrapping is the easy way and it
 * is what this replaced, but it cannot survive a field whose control sits beside
 * helper text or a second element — and an orphaned label is invisible to a
 * screen reader while looking perfectly fine on screen.
 *
 * `htmlFor` overrides the generated id for the rare hand-wired case.
 */
const FieldIdContext = createContext<string | undefined>(undefined);

export function Field({
  label,
  required,
  help,
  htmlFor,
  className,
  children,
}: {
  label: string;
  required?: boolean;
  help?: React.ReactNode;
  htmlFor?: string;
  className?: string;
  children: React.ReactNode;
}) {
  const generated = useId();
  const id = htmlFor ?? generated;
  return (
    <div className={cn("flex flex-col gap-1.5", className)}>
      <label htmlFor={id} className="text-[13px] leading-tight text-foreground">
        {label}
        {required && <span className="ml-0.5 text-destructive">*</span>}
      </label>
      <FieldIdContext.Provider value={id}>{children}</FieldIdContext.Provider>
      {help && (
        <p className="text-[13px] leading-snug text-muted-foreground">{help}</p>
      )}
    </div>
  );
}

/** The id its `Field` is labelling, unless the caller set one explicitly. */
function useFieldId(explicit?: string) {
  const fromField = useContext(FieldIdContext);
  return explicit ?? fromField;
}

/** The borderless filled control. Shared by input, select and textarea so a
 *  column of mixed fields lines up. */
export const controlClass =
  "w-full rounded-md border border-transparent bg-muted/70 px-3 text-sm text-foreground " +
  "placeholder:text-muted-foreground/70 focus:border-ring focus:bg-card focus:outline-none " +
  "focus:ring-1 focus:ring-ring disabled:cursor-default disabled:text-muted-foreground";

export function ErpInput(props: React.InputHTMLAttributes<HTMLInputElement>) {
  const id = useFieldId(props.id);
  return (
    <input
      {...props}
      id={id}
      className={cn(controlClass, "h-9", props.className)}
    />
  );
}

export function ErpSelect(
  props: React.SelectHTMLAttributes<HTMLSelectElement>,
) {
  const id = useFieldId(props.id);
  return (
    <select
      {...props}
      id={id}
      className={cn(controlClass, "h-9", props.className)}
    />
  );
}

export function ErpTextarea(
  props: React.TextareaHTMLAttributes<HTMLTextAreaElement>,
) {
  const id = useFieldId(props.id);
  return (
    <textarea
      {...props}
      id={id}
      className={cn(controlClass, "py-2", props.className)}
    />
  );
}

/**
 * Square checkbox, black when checked, with an optional helper paragraph.
 *
 * `accent-*` colours the native control, which keeps the keyboard and screen
 * reader behaviour a hand-rolled div would throw away.
 */
export function CheckField({
  label,
  help,
  checked,
  disabled,
  onChange,
  className,
}: {
  label: string;
  help?: React.ReactNode;
  checked: boolean;
  disabled?: boolean;
  onChange: (checked: boolean) => void;
  className?: string;
}) {
  return (
    <div className={cn("flex flex-col gap-1", className)}>
      <label className="flex items-start gap-2.5 text-[13px] text-foreground">
        <input
          type="checkbox"
          checked={checked}
          disabled={disabled}
          onChange={(e) => onChange(e.target.checked)}
          className="mt-0.5 size-4 shrink-0 rounded-[3px] accent-[hsl(var(--foreground))]"
        />
        <span className="font-medium">{label}</span>
      </label>
      {help && (
        <p className="pl-[26px] text-[13px] leading-snug text-muted-foreground">
          {help}
        </p>
      )}
    </div>
  );
}

// ── Right rail ────────────────────────────────────────────────────────────────

/** Thumbnail, name, code, then quiet link rows and audit lines. */
export function SideRail({
  children,
  className,
}: {
  children: React.ReactNode;
  className?: string;
}) {
  return (
    <aside
      className={cn(
        "w-full shrink-0 border-border lg:w-64 lg:border-l",
        className,
      )}
    >
      {children}
    </aside>
  );
}

export function RailSection({ children }: { children: React.ReactNode }) {
  return (
    <div className="border-b border-border px-4 py-4 last:border-0">
      {children}
    </div>
  );
}

export function RailLink({
  children,
  onClick,
  href,
}: {
  children: React.ReactNode;
  onClick?: () => void;
  href?: string;
}) {
  const cls =
    "block w-full rounded-md px-2 py-1.5 text-left text-[13px] text-muted-foreground hover:bg-muted hover:text-foreground";
  return href ? (
    <Link href={href} className={cls}>
      {children}
    </Link>
  ) : (
    <button type="button" onClick={onClick} className={cls}>
      {children}
    </button>
  );
}

/** "Last Edited By Administrator · 19 minutes ago" */
export function RailMeta({
  label,
  value,
  detail,
}: {
  label: string;
  value: React.ReactNode;
  detail?: React.ReactNode;
}) {
  return (
    <div className="mb-3 last:mb-0">
      <p className="text-[13px] text-muted-foreground">
        {label} <span className="font-medium text-foreground">{value}</span>
      </p>
      {detail && (
        <p className="text-[13px] text-muted-foreground">{detail}</p>
      )}
    </div>
  );
}


// ── List views ────────────────────────────────────────────────────────────────

/**
 * The row of filters that sits above a list.
 *
 * Borderless filled controls in a line, exactly like the form fields — so the
 * filter bar reads as part of the table rather than as a toolbar bolted on top.
 * Wraps rather than scrolls: a filter you cannot see is a filter you forget is
 * applied.
 */
export function FilterBar({ children }: { children: React.ReactNode }) {
  return (
    <div className="flex shrink-0 flex-wrap items-center gap-2 border-b border-border bg-card px-4 py-2.5">
      {children}
    </div>
  );
}

/** A compact filter control. Placeholder does the labelling — the reference bar
 *  has no labels, and at this size a label above each one would double its
 *  height for no gain. */
export function FilterInput(
  props: React.InputHTMLAttributes<HTMLInputElement>,
) {
  return (
    <input
      {...props}
      className={cn(
        controlClass,
        "h-8 w-full min-w-0 sm:w-48",
        props.className,
      )}
    />
  );
}

export function FilterSelect(
  props: React.SelectHTMLAttributes<HTMLSelectElement>,
) {
  return (
    <select
      {...props}
      className={cn(
        controlClass,
        "h-8 w-full min-w-0 sm:w-44",
        props.className,
      )}
    />
  );
}

/** The inline checkbox filter — "Has Variants" in the reference. */
export function FilterCheck({
  label,
  checked,
  onChange,
}: {
  label: string;
  checked: boolean;
  onChange: (checked: boolean) => void;
}) {
  return (
    <label className="flex h-8 shrink-0 items-center gap-1.5 px-1 text-[13px] text-foreground">
      <input
        type="checkbox"
        checked={checked}
        onChange={(e) => onChange(e.target.checked)}
        className="size-3.5 rounded-[3px] accent-[hsl(var(--foreground))]"
      />
      {label}
    </label>
  );
}

/**
 * `20 · 100 · 500 · 2500` — how many rows to pull.
 *
 * Chips rather than a select because the whole point is seeing the options
 * without opening anything; a select of four numbers is a click to learn what a
 * glance could have told you.
 */
export function PageSizeChips({
  sizes,
  value,
  onChange,
}: {
  sizes: number[];
  value: number;
  onChange: (size: number) => void;
}) {
  return (
    <div className="flex items-center gap-0.5 rounded-md bg-muted p-0.5">
      {sizes.map((size) => (
        <button
          key={size}
          type="button"
          aria-pressed={value === size}
          onClick={() => onChange(size)}
          className={cn(
            "rounded px-2 py-1 text-xs tabular-nums",
            value === size
              ? "bg-card font-medium text-foreground shadow-sm"
              : "text-muted-foreground hover:text-foreground",
          )}
        >
          {size}
        </button>
      ))}
    </div>
  );
}

/**
 * `51–100 of 1,234  ‹ 2 / 25 ›` — where a server-paged list is, and the way on.
 *
 * The figures are the server's: `total` is every row the filter matches, not
 * the rows on screen, which is the number a person reading a board wants. The
 * spinner shows while the next page is on its way; the rows already on screen
 * stay where they are until it lands, so turning a page never blanks the list.
 */
export function Pager({
  page,
  pages,
  size,
  total,
  onPage,
  busy = false,
  sizes,
  onSize,
  noun = "rows",
}: {
  page: number;
  pages: number;
  size: number;
  total: number;
  onPage: (page: number) => void;
  busy?: boolean;
  sizes?: number[];
  onSize?: (size: number) => void;
  /** What is being counted, for the empty reading: "No receipts". */
  noun?: string;
}) {
  const last = Math.max(pages, 1);
  const start = total === 0 ? 0 : (page - 1) * size + 1;
  const end = Math.min(page * size, total);
  const arrow =
    "flex size-7 items-center justify-center rounded-md text-muted-foreground hover:bg-muted hover:text-foreground disabled:pointer-events-none disabled:opacity-40";
  return (
    /* Everything on the left. The bottom-right corner belongs to the floating
       Search inventory button, which would otherwise sit on top of Next. */
    <div className="flex w-full flex-wrap items-center gap-x-4 gap-y-2">
      <span
        className="flex items-center gap-2 text-[13px] tabular-nums text-muted-foreground"
        aria-live="polite"
      >
        {total === 0
          ? `No ${noun}`
          : `${start.toLocaleString()}–${end.toLocaleString()} of ${total.toLocaleString()}`}
        {busy && (
          <span
            role="status"
            aria-label="Loading"
            className="size-3 animate-spin rounded-full border-2 border-muted-foreground/30 border-t-muted-foreground"
          />
        )}
      </span>
      <div className="flex items-center gap-2">
        {sizes && onSize && (
          <PageSizeChips sizes={sizes} value={size} onChange={onSize} />
        )}
        <div className="flex items-center gap-1">
          <button
            type="button"
            className={arrow}
            aria-label="Previous page"
            disabled={page <= 1}
            onClick={() => onPage(page - 1)}
          >
            <svg viewBox="0 0 24 24" className="size-4" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true">
              <path d="m15 18-6-6 6-6" />
            </svg>
          </button>
          <span className="min-w-12 text-center text-[13px] tabular-nums text-foreground">
            {Math.min(page, last)} / {last}
          </span>
          <button
            type="button"
            className={arrow}
            aria-label="Next page"
            disabled={page >= last}
            onClick={() => onPage(page + 1)}
          >
            <svg viewBox="0 0 24 24" className="size-4" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true">
              <path d="m9 18 6-6-6-6" />
            </svg>
          </button>
        </div>
      </div>
    </div>
  );
}

/** Header cell for an ERP-style list. Light grey band, no shouting caps. */
export function Th({
  align = "left",
  className,
  title,
  colSpan,
  children,
}: {
  align?: "left" | "right" | "center";
  className?: string;
  /** A column whose heading needs a sentence behind it — "Coming", "Forecast".
   *  Abbreviating in the head and explaining on hover beats a wider column. */
  title?: string;
  colSpan?: number;
  children?: React.ReactNode;
}) {
  return (
    <th
      title={title}
      colSpan={colSpan}
      className={cn(
        "whitespace-nowrap px-4 py-2.5 text-[13px] font-normal text-muted-foreground",
        align === "right" && "text-right",
        align === "center" && "text-center",
        align === "left" && "text-left",
        className,
      )}
    >
      {children}
    </th>
  );
}

/** A `Th` whose heading sorts the list when clicked — ascending first, then
 *  descending (`lib/list-sort.ts`). Every list column that maps to a backend
 *  sort key uses this instead of a plain `Th`. */
export function SortableTh({
  field,
  state,
  onSort,
  align = "left",
  className,
  children,
}: {
  field: string;
  state: SortState;
  onSort: (field: string) => void;
  align?: "left" | "right" | "center";
  className?: string;
  children: React.ReactNode;
}) {
  return (
    <th
      aria-sort={ariaSort(field, state)}
      className={cn(
        "whitespace-nowrap px-4 py-2.5 text-[13px] font-normal text-muted-foreground",
        align === "right" && "text-right",
        align === "center" && "text-center",
        align === "left" && "text-left",
        className,
      )}
    >
      <SortHeader field={field} state={state} onSort={onSort} align={align}>
        {children}
      </SortHeader>
    </th>
  );
}

/** The blue status link from the reference list. A link in colour, not a badge —
 *  the reference uses it for a value you can act on, not a decoration. */
export function StatusLink({
  tone = "info",
  children,
}: {
  tone?: "info" | "muted";
  children: React.ReactNode;
}) {
  return (
    <span
      className={cn(
        "text-[13px]",
        tone === "info" && "text-blue-600 dark:text-blue-400",
        tone === "muted" && "text-muted-foreground",
      )}
    >
      {children}
    </span>
  );
}


/**
 * The shape every list screen shares: header, a band of filters, the table, and
 * an optional footer.
 *
 * It exists so a new list is a small diff rather than a bespoke restyle — and
 * so the eight inventory boards cannot quietly drift apart from each other the
 * way they had before.
 *
 * The body scrolls, the header and footer do not: on a long list the filters you
 * applied and the page you are on should not be somewhere off-screen.
 */
export function ListPage({
  title,
  crumbs,
  status,
  actions,
  filters,
  footer,
  scrollKey,
  children,
}: {
  title: string;
  crumbs?: Crumb[];
  status?: React.ReactNode;
  actions?: React.ReactNode;
  filters?: React.ReactNode;
  footer?: React.ReactNode;
  /** Changing this scrolls the body back to the top — pass the page number,
   *  so page 3 opens at its first row rather than where page 2 was left. */
  scrollKey?: string | number;
  children: React.ReactNode;
}) {
  const body = useRef<HTMLDivElement>(null);
  useEffect(() => {
    body.current?.scrollTo?.({ top: 0 });
  }, [scrollKey]);
  return (
    <div className="flex h-full min-h-0 flex-col">
      <PageHeader
        crumbs={crumbs}
        title={title}
        status={status}
        actions={actions}
      />
      {filters && <FilterBar>{filters}</FilterBar>}
      {/* `relative` keeps anything absolutely positioned — a screen-reader
          label, a popover — inside the scroller rather than stretching the
          page past its footer. */}
      <div ref={body} className="relative min-h-0 flex-1 overflow-auto bg-card">
        {children}
      </div>
      {footer && (
        <div className="flex shrink-0 items-center justify-between gap-3 border-t border-border bg-card px-4 py-2.5">
          {footer}
        </div>
      )}
    </div>
  );
}

/** The table skin: light-grey header band, hairline rows, no card around it. */
export function ListTable({
  head,
  children,
  minWidth,
}: {
  head: React.ReactNode;
  children: React.ReactNode;
  /** Set when the columns genuinely need more room than the viewport. */
  minWidth?: string;
}) {
  return (
    <table className={cn("w-full text-sm", minWidth)}>
      <thead className="border-b border-border bg-muted/40">
        <tr>{head}</tr>
      </thead>
      <tbody className="divide-y divide-border">{children}</tbody>
    </table>
  );
}

/** A body row. `onClick` makes it a navigable row and adds the affordance. */
export function Tr({
  onClick,
  highlight,
  className,
  children,
  ...rest
}: {
  onClick?: () => void;
  highlight?: boolean;
  className?: string;
  children: React.ReactNode;
  /** Rows carry state a stylesheet cannot — which row a scan just meant, for
   *  one. Passed through rather than enumerated, so a new one needs no change
   *  here. */
  [dataAttr: `data-${string}`]: string | undefined;
}) {
  return (
    <tr
      {...rest}
      onClick={onClick}
      className={cn(
        onClick && "cursor-pointer",
        highlight ? "bg-primary/5 hover:bg-primary/10" : "hover:bg-muted/40",
        className,
      )}
    >
      {children}
    </tr>
  );
}

export function Td({
  align = "left",
  className,
  colSpan,
  title,
  children,
}: {
  align?: "left" | "right" | "center";
  className?: string;
  colSpan?: number;
  title?: string;
  children?: React.ReactNode;
}) {
  return (
    <td
      colSpan={colSpan}
      title={title}
      className={cn(
        "px-4 py-2.5",
        align === "right" && "text-right",
        align === "center" && "text-center",
        className,
      )}
    >
      {children}
    </td>
  );
}

/** Nothing here yet — said plainly, with the reason if there is one. */
export function EmptyState({
  icon,
  title,
  hint,
}: {
  icon?: React.ReactNode;
  title: string;
  hint?: React.ReactNode;
}) {
  return (
    <div className="flex flex-col items-center justify-center gap-2 py-20 text-center">
      {icon}
      <p className="text-sm font-medium text-foreground">{title}</p>
      {hint && (
        <p className="max-w-sm text-[13px] text-muted-foreground">{hint}</p>
      )}
    </div>
  );
}
