"use client";

/**
 * Pagination + bulk delete for the HR register and configuration lists
 * (CLAUDE.md "Frontend page types": every list ships with both).
 *
 * - `pageSlice` pages a list the API returned whole (the small config lists);
 *   the employee register pages on the server and only uses `ListPager`.
 * - `ListPager` is the hand-rolled "Showing X–Y of Z" + prev/next pattern the
 *   older modules use.
 * - `BulkDeleteControl` is the "Delete (N)" button, gated on the app's delete
 *   permission, confirmed through `ConfirmDialog`, that reports per-row
 *   failures ("2 not deleted: used by 3 employees").
 */

import { useState } from "react";
import { ChevronLeft, ChevronRight, Trash2 } from "lucide-react";

import { Button } from "@/components/ui/button";
import { ConfirmDialog } from "@/components/shared/ConfirmDialog";
import { PermissionGate } from "@/components/shared/PermissionGate";
import type { BulkDeleteOutcome } from "@/lib/hr";

export const LIST_PAGE_SIZE = 25;

export function pageSlice<T>(rows: readonly T[], page: number, size = LIST_PAGE_SIZE) {
  const pages = Math.max(1, Math.ceil(rows.length / size));
  const current = Math.min(Math.max(1, page), pages);
  return {
    rows: rows.slice((current - 1) * size, current * size),
    page: current,
    pages,
    total: rows.length,
  };
}

export function ListPager({
  page,
  pageSize = LIST_PAGE_SIZE,
  total,
  onPage,
}: {
  page: number;
  pageSize?: number;
  total: number;
  onPage: (page: number) => void;
}) {
  const pages = Math.max(1, Math.ceil(total / pageSize));
  if (total === 0) return null;
  const first = (page - 1) * pageSize + 1;
  const last = Math.min(page * pageSize, total);
  return (
    <div className="mt-3 flex items-center justify-between text-xs text-muted-foreground">
      <span>
        Showing {first}–{last} of {total}
      </span>
      {pages > 1 && (
        <div className="flex items-center gap-1">
          <button
            type="button"
            disabled={page <= 1}
            onClick={() => onPage(page - 1)}
            aria-label="Previous page"
            title="Previous page"
            className="flex size-7 items-center justify-center rounded-md border border-border transition-colors hover:bg-muted/50 disabled:cursor-not-allowed disabled:opacity-40"
          >
            <ChevronLeft className="size-3.5" />
          </button>
          <span className="px-2">
            {page} / {pages}
          </span>
          <button
            type="button"
            disabled={page >= pages}
            onClick={() => onPage(page + 1)}
            aria-label="Next page"
            title="Next page"
            className="flex size-7 items-center justify-center rounded-md border border-border transition-colors hover:bg-muted/50 disabled:cursor-not-allowed disabled:opacity-40"
          >
            <ChevronRight className="size-3.5" />
          </button>
        </div>
      )}
    </div>
  );
}

/** "2 not deleted: used by 3 employees; …" — one line per distinct reason. */
export function bulkFailureSummary(outcome: BulkDeleteOutcome): string | null {
  if (outcome.failed.length === 0) return null;
  const reasons = Array.from(new Set(outcome.failed.map((f) => f.reason)));
  const n = outcome.failed.length;
  return `${n} not deleted: ${reasons.join(" ")}`;
}

export function BulkDeleteControl({
  appId,
  selectedCount,
  noun,
  onDelete,
  onDone,
}: {
  appId: string;
  selectedCount: number;
  /** Plural noun for the dialog, e.g. "job titles". */
  noun: string;
  onDelete: () => Promise<BulkDeleteOutcome>;
  /** Called after the run with its outcome (clear selection, refetch). */
  onDone: (outcome: BulkDeleteOutcome) => void;
}) {
  const [open, setOpen] = useState(false);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const [failure, setFailure] = useState<string | null>(null);

  async function confirm() {
    setPending(true);
    setError(null);
    try {
      const outcome = await onDelete();
      onDone(outcome);
      const summary = bulkFailureSummary(outcome);
      if (summary) {
        setFailure(summary);
      } else {
        setOpen(false);
      }
    } catch (err) {
      setError(err);
    } finally {
      setPending(false);
    }
  }

  if (selectedCount === 0 && !open) return null;

  return (
    <PermissionGate appId={appId} action="delete">
      <Button
        variant="destructive"
        size="sm"
        className="h-8 gap-1.5 text-xs"
        onClick={() => {
          setError(null);
          setFailure(null);
          setOpen(true);
        }}
        disabled={selectedCount === 0}
      >
        <Trash2 className="size-3.5" />
        Delete ({selectedCount})
      </Button>
      <ConfirmDialog
        open={open}
        title={failure ? "Some items were not deleted" : `Delete ${selectedCount} ${noun}?`}
        message={failure ?? "This cannot be undone. Items still in use are skipped."}
        confirmLabel={failure ? "Close" : "Delete"}
        destructive={!failure}
        pending={pending}
        error={error}
        onConfirm={failure ? () => setOpen(false) : confirm}
        onCancel={() => setOpen(false)}
      />
    </PermissionGate>
  );
}

/** Header checkbox that selects / clears every row on the current page. */
export function SelectAllCheckbox({
  ids,
  selected,
  onChange,
}: {
  ids: string[];
  selected: Set<string>;
  onChange: (next: Set<string>) => void;
}) {
  const all = ids.length > 0 && ids.every((id) => selected.has(id));
  return (
    <input
      type="checkbox"
      aria-label="Select all on this page"
      checked={all}
      onChange={() => {
        const next = new Set(selected);
        if (all) ids.forEach((id) => next.delete(id));
        else ids.forEach((id) => next.add(id));
        onChange(next);
      }}
      className="size-3.5 rounded border-border accent-primary"
    />
  );
}

export function RowCheckbox({
  id,
  label,
  selected,
  onChange,
}: {
  id: string;
  label: string;
  selected: Set<string>;
  onChange: (next: Set<string>) => void;
}) {
  return (
    <input
      type="checkbox"
      aria-label={`Select ${label}`}
      checked={selected.has(id)}
      onClick={(e) => e.stopPropagation()}
      onChange={() => {
        const next = new Set(selected);
        if (next.has(id)) next.delete(id);
        else next.add(id);
        onChange(next);
      }}
      className="size-3.5 rounded border-border accent-primary"
    />
  );
}
