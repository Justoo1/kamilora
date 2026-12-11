/**
 * Shared Tailwind class strings for the dense "ledger" tables used across
 * accounting (COA, account detail, general ledger, journal entries). Codifies
 * the design's `.tbl` look so every table reads identically.
 */
export const ledger = {
  /** Card wrapper around a table. */
  card: "rounded-xl border border-border bg-card overflow-hidden shadow-sm",
  /** Scroll container for the table inside the card. */
  scroll: "overflow-auto",
  table: "w-full text-sm",
  /** Header cell — pass `text-left` / `text-right` for alignment. */
  th: "sticky top-0 z-10 bg-muted px-4 py-2.5 text-left text-[11px] font-semibold uppercase tracking-wider text-muted-foreground whitespace-nowrap",
  thRight: "sticky top-0 z-10 bg-muted px-4 py-2.5 text-right text-[11px] font-semibold uppercase tracking-wider text-muted-foreground whitespace-nowrap",
  thCenter: "sticky top-0 z-10 bg-muted px-4 py-2.5 text-center text-[11px] font-semibold uppercase tracking-wider text-muted-foreground whitespace-nowrap",
  /** Body row. */
  row: "border-b border-border last:border-0 transition-colors",
  rowHover: "hover:bg-muted/30",
  rowClickable: "cursor-pointer hover:bg-muted/30",
  /** Active/selected row — brand accent left rail + soft tint. */
  rowActive: "bg-accent/60 shadow-[inset_3px_0_0_hsl(var(--primary))]",
  /** Group header row cell (spans full width). */
  groupCell: "bg-muted/50 px-4 py-2.5 text-sm font-bold tracking-tight text-foreground",
  /** Subtotal / footer row cell. */
  subtotalRow: "border-t border-border bg-muted/40",
  /** Body cell helpers. */
  cell: "px-4 py-2.5 align-middle",
  code: "font-mono text-xs font-medium text-muted-foreground",
  ref: "font-mono text-xs font-semibold text-primary hover:underline",
  muted: "text-muted-foreground",
} as const;
