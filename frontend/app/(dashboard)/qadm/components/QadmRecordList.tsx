"use client";

import { useCallback, useState, type ReactNode } from "react";
import { useRouter } from "next/navigation";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { AlertCircle, Search, Trash2 } from "lucide-react";

import {
  EmptyState,
  FilterInput,
  GhostButton,
  ListPage,
  ListTable,
  Pager,
  SortableTh,
  Td,
  Th,
  Tr,
  type Crumb,
} from "@/components/erp";
import { ConfirmDialog } from "@/components/shared/ConfirmDialog";
import { Modal } from "@/components/shared/Modal";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { Button } from "@/components/ui/button";
import { useAppPermissions, type PermissionAction } from "@/lib/use-app-permissions";
import type { BulkDeleteResult } from "@/lib/qadm";
import { formErrorFrom } from "@/lib/api-errors";
import type { SortState } from "@/lib/list-sort";

// ── Selection ───────────────────────────────────────────────────────────

export interface Selection {
  selected: Set<string>;
  toggle: (id: string) => void;
  setMany: (ids: string[], on: boolean) => void;
  remove: (ids: string[]) => void;
  clear: () => void;
}

export function useSelection(): Selection {
  const [selected, setSelected] = useState<Set<string>>(() => new Set());
  const toggle = useCallback((id: string) => {
    setSelected((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  }, []);
  const setMany = useCallback((ids: string[], on: boolean) => {
    setSelected((prev) => {
      const next = new Set(prev);
      for (const id of ids) {
        if (on) next.add(id);
        else next.delete(id);
      }
      return next;
    });
  }, []);
  const remove = useCallback((ids: string[]) => setMany(ids, false), [setMany]);
  const clear = useCallback(() => setSelected(new Set()), []);
  return { selected, toggle, setMany, remove, clear };
}

export const ONLY_DRAFT_HINT = "Only draft records can be deleted";

export function RowCheckbox({
  checked,
  disabled,
  title,
  label,
  onChange,
}: {
  checked: boolean;
  disabled?: boolean;
  title?: string;
  label: string;
  onChange: () => void;
}) {
  return (
    <input
      type="checkbox"
      aria-label={label}
      title={disabled ? title : undefined}
      checked={checked}
      disabled={disabled}
      onClick={(e) => e.stopPropagation()}
      onChange={onChange}
      className="size-3.5 rounded-[3px] accent-[hsl(var(--foreground))] disabled:opacity-40"
    />
  );
}

// ── Bulk delete dialog ──────────────────────────────────────────────────

/**
 * Confirm, run, then show what was skipped and why. The backend deletes what
 * it can and reports the rest (non-draft, signed or in-use records), so the
 * outcome is never silently partial.
 */
export function BulkDeleteDialog(props: {
  open: boolean;
  ids: string[];
  noun: string;
  nameOf: (id: string) => string;
  run: (ids: string[]) => Promise<BulkDeleteResult>;
  invalidateKey: readonly unknown[];
  onDeleted: (ids: string[]) => void;
  onClose: () => void;
}) {
  if (!props.open) return null;
  return <BulkDeleteDialogInner {...props} />;
}

function BulkDeleteDialogInner({
  ids,
  noun,
  nameOf,
  run,
  invalidateKey,
  onDeleted,
  onClose,
}: {
  ids: string[];
  noun: string;
  nameOf: (id: string) => string;
  run: (ids: string[]) => Promise<BulkDeleteResult>;
  invalidateKey: readonly unknown[];
  onDeleted: (ids: string[]) => void;
  onClose: () => void;
}) {
  const qc = useQueryClient();
  const mutation = useMutation({
    mutationFn: () => run(ids),
    onSuccess: (result) => {
      void qc.invalidateQueries({ queryKey: invalidateKey });
      const skipped = new Set(result.skipped.map((s) => s.id));
      onDeleted(ids.filter((id) => !skipped.has(id)));
      if (result.skipped.length === 0) onClose();
    },
  });

  const result = mutation.data;
  if (result && result.skipped.length > 0) {
    return (
      <Modal open onClose={onClose} title="Some records were not deleted" maxWidth="max-w-lg">
        <div className="space-y-4">
          <p className="text-sm text-muted-foreground">
            {result.deleted} {noun}
            {result.deleted === 1 ? "" : "s"} deleted. {result.skipped.length} could not be
            deleted:
          </p>
          <ul className="max-h-64 space-y-1.5 overflow-auto rounded-md border border-border p-3 text-sm">
            {result.skipped.map((s) => (
              <li key={s.id}>
                <span className="font-medium text-foreground">{nameOf(s.id)}</span>
                <span className="text-muted-foreground"> — {s.reason}</span>
              </li>
            ))}
          </ul>
          <div className="flex justify-end pt-2">
            <Button type="button" onClick={onClose}>
              Close
            </Button>
          </div>
        </div>
      </Modal>
    );
  }

  return (
    <ConfirmDialog
      open
      title={`Delete ${ids.length} ${noun}${ids.length === 1 ? "" : "s"}?`}
      message={`This permanently deletes the selected ${noun}s. Only draft or unused records can be deleted; any others are skipped and listed afterwards.`}
      confirmLabel="Delete"
      pending={mutation.isPending}
      error={mutation.error}
      onConfirm={() => mutation.mutate()}
      onCancel={onClose}
    />
  );
}

// ── The list ────────────────────────────────────────────────────────────

export interface QadmColumn<T> {
  label: string;
  render: (row: T) => ReactNode;
  className?: string;
  /** The API/client sort key — makes the heading clickable. */
  sortKey?: string;
}

/**
 * The register's search box (CB-16, QADM-BUG-25). Controlled by the page's
 * `useUrlFilters` state, so the search is part of a shareable link.
 */
export function QadmSearch({
  value,
  onChange,
  placeholder,
}: {
  value: string;
  onChange: (value: string) => void;
  placeholder: string;
}) {
  return (
    <div className="relative w-full sm:w-64">
      <Search
        aria-hidden="true"
        className="pointer-events-none absolute left-2.5 top-1/2 size-3.5 -translate-y-1/2 text-muted-foreground"
      />
      <FilterInput
        type="search"
        aria-label={placeholder}
        placeholder={placeholder}
        value={value}
        maxLength={200}
        onChange={(e) => onChange(e.target.value)}
        className="pl-8 sm:w-64"
      />
    </div>
  );
}

export interface QadmPager {
  page: number;
  pages: number;
  size: number;
  total: number;
  onPage: (page: number) => void;
  onSize?: (size: number) => void;
  busy?: boolean;
}

export const QADM_PAGE_SIZES = [25, 50, 100];

/**
 * One list screen for every QADM record type: shared erp kit (header, filters,
 * table, pager), a checkbox column, and a "Delete (N)" bulk action behind a
 * ConfirmDialog. `customBody` swaps the table for another presentation (the
 * Document Formats kanban) while keeping the header, selection, pager and
 * delete flow.
 */
export function QadmRecordList<T extends { id: string }>({
  title,
  crumbs,
  noun,
  icon,
  emptyTitle,
  emptyHint,
  columns,
  rows,
  loading,
  error,
  rowHref,
  rowLabel,
  onOpen,
  isDeletable,
  deleteAction,
  bulkDelete,
  invalidateKey,
  pager,
  actions,
  filters,
  customBody,
  sort,
  onSort,
}: {
  title: string;
  crumbs: Crumb[];
  noun: string;
  icon: ReactNode;
  emptyTitle: string;
  emptyHint: string;
  columns: QadmColumn<T>[];
  rows: T[];
  loading: boolean;
  error: Error | null;
  rowHref: (row: T) => string;
  rowLabel: (row: T) => string;
  /** Runs just before a row opens — the register remembers its order there
   *  for the record page's pager (lib/record-pager). */
  onOpen?: (row: T) => void;
  /** Rows that can't be deleted get a disabled checkbox. Omit when "in use"
   *  isn't knowable client-side (catalogs) — the backend skips those. */
  isDeletable?: (row: T) => boolean;
  deleteAction: PermissionAction;
  bulkDelete: (ids: string[]) => Promise<BulkDeleteResult>;
  invalidateKey: readonly unknown[];
  pager: QadmPager;
  actions?: ReactNode;
  filters?: ReactNode;
  customBody?: (ctx: { selection: Selection; canDelete: boolean }) => ReactNode;
  /** Click-a-heading sort state (`lib/list-sort.ts`). */
  sort?: SortState;
  onSort?: (field: string) => void;
}) {
  const router = useRouter();
  const perms = useAppPermissions("qadm");
  const canDelete = perms.has(deleteAction);
  const selection = useSelection();
  const [confirming, setConfirming] = useState(false);

  const deletableIds = rows.filter((r) => !isDeletable || isDeletable(r)).map((r) => r.id);
  const allOnPage =
    deletableIds.length > 0 && deletableIds.every((id) => selection.selected.has(id));
  const count = selection.selected.size;
  const nameById = (id: string) => {
    const row = rows.find((r) => r.id === id);
    return row ? rowLabel(row) : id;
  };

  const deleteButton = count > 0 && (
    <PermissionGate appId="qadm" action={deleteAction}>
      <GhostButton onClick={() => setConfirming(true)}>
        <Trash2 className="size-3.5" />
        Delete ({count})
      </GhostButton>
    </PermissionGate>
  );

  return (
    <>
      <ListPage
        title={title}
        crumbs={crumbs}
        scrollKey={pager.page}
        actions={
          <>
            {deleteButton}
            {actions}
          </>
        }
        filters={filters}
        footer={
          <Pager
            page={pager.page}
            pages={pager.pages}
            size={pager.size}
            total={pager.total}
            onPage={pager.onPage}
            sizes={QADM_PAGE_SIZES}
            onSize={pager.onSize}
            busy={pager.busy}
            noun={`${noun}s`}
          />
        }
      >
        {error && (
          <div className="m-4 flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
            <AlertCircle className="size-4 shrink-0" /> {formErrorFrom(error, "Couldn't load this list.")}
          </div>
        )}

        {!loading && rows.length === 0 && !error ? (
          <EmptyState
            icon={<span className="text-primary/20 [&>svg]:size-12">{icon}</span>}
            title={emptyTitle}
            hint={emptyHint}
          />
        ) : customBody ? (
          customBody({ selection, canDelete })
        ) : (
          <ListTable
            head={
              <>
                {canDelete && (
                  <Th className="w-10">
                    <input
                      type="checkbox"
                      aria-label="Select all on this page"
                      checked={allOnPage}
                      disabled={deletableIds.length === 0}
                      onChange={() => selection.setMany(deletableIds, !allOnPage)}
                      className="size-3.5 rounded-[3px] accent-[hsl(var(--foreground))]"
                    />
                  </Th>
                )}
                {columns.map((c) =>
                  c.sortKey && sort && onSort ? (
                    <SortableTh
                      key={c.label}
                      field={c.sortKey}
                      state={sort}
                      onSort={onSort}
                      className={c.className}
                    >
                      {c.label}
                    </SortableTh>
                  ) : (
                    <Th key={c.label} className={c.className}>
                      {c.label}
                    </Th>
                  ),
                )}
              </>
            }
          >
            {loading ? (
              <Tr>
                <Td colSpan={columns.length + (canDelete ? 1 : 0)} className="text-muted-foreground">
                  Loading…
                </Td>
              </Tr>
            ) : (
              rows.map((row) => {
                const deletable = !isDeletable || isDeletable(row);
                return (
                  <Tr
                    key={row.id}
                    onClick={() => {
                      onOpen?.(row);
                      router.push(rowHref(row));
                    }}
                  >
                    {canDelete && (
                      <Td className="w-10">
                        <RowCheckbox
                          label={`Select ${rowLabel(row)}`}
                          checked={selection.selected.has(row.id)}
                          disabled={!deletable}
                          title={ONLY_DRAFT_HINT}
                          onChange={() => selection.toggle(row.id)}
                        />
                      </Td>
                    )}
                    {columns.map((c) => (
                      <Td key={c.label} className={c.className}>
                        {c.render(row)}
                      </Td>
                    ))}
                  </Tr>
                );
              })
            )}
          </ListTable>
        )}
      </ListPage>

      <BulkDeleteDialog
        open={confirming}
        ids={[...selection.selected]}
        noun={noun}
        nameOf={nameById}
        run={bulkDelete}
        invalidateKey={invalidateKey}
        onDeleted={(ids) => selection.remove(ids)}
        onClose={() => setConfirming(false)}
      />
    </>
  );
}
