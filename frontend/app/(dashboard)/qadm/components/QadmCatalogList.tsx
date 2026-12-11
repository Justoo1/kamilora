"use client";

import { type ReactNode } from "react";
import { useRouter } from "next/navigation";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { Plus, Upload } from "lucide-react";

import { FilterCheck, GhostButton, PrimaryButton } from "@/components/erp";
import { PermissionGate } from "@/components/shared/PermissionGate";
import type { BulkDeleteResult } from "@/lib/qadm";
import { rememberRecordIds } from "@/lib/record-pager";
import { nextSort, sortRows as sortByColumn, type SortDir } from "@/lib/list-sort";
import { useUrlFilters } from "@/lib/use-url-filters";
import {
  QADM_PAGE_SIZES,
  QadmRecordList,
  QadmSearch,
  type QadmColumn,
} from "./QadmRecordList";

const FILTER_DEFAULTS = {
  q: "",
  inactive: false,
  page: 1,
  size: QADM_PAGE_SIZES[0],
  sort: "",
  dir: "asc" as SortDir,
};


export function ActiveBadge({ active }: { active: boolean }) {
  return (
    <span
      className={
        "inline-flex items-center rounded-full px-2.5 py-0.5 text-xs font-medium " +
        (active
          ? "bg-emerald-50 text-emerald-700 dark:bg-emerald-950 dark:text-emerald-300"
          : "bg-muted text-muted-foreground")
      }
    >
      {active ? "Active" : "Inactive"}
    </span>
  );
}

/**
 * A catalog list (audit types, in-life audit types, document format types).
 * The catalog endpoints return a plain array — not a Page — so paging and
 * column sorting (`sortRows`) are done client-side over the fetched array;
 * search goes to the API's `q` (escaped `%`/`_`). Search, sort, page and the
 * "Show inactive" toggle all live in the URL (CB-16).
 */
export function QadmCatalogList<T extends { id: string }>({
  title,
  noun,
  icon,
  emptyTitle,
  emptyHint,
  columns,
  queryKey,
  invalidateKey,
  fetchRows,
  sortRows,
  sortAccessors,
  searchPlaceholder,
  rowHref,
  rowLabel,
  pagerScope,
  newLabel,
  newPath,
  importPath,
  bulkDelete,
}: {
  title: string;
  noun: string;
  icon: ReactNode;
  emptyTitle: string;
  emptyHint: string;
  columns: QadmColumn<T>[];
  queryKey: (includeInactive: boolean, q: string) => readonly unknown[];
  invalidateKey: readonly unknown[];
  fetchRows: (includeInactive: boolean, q?: string) => Promise<T[]>;
  /** Default order when no heading has been clicked. */
  sortRows?: (a: T, b: T) => number;
  /** Values the sortable headings sort by, keyed by column `sortKey`. */
  sortAccessors: Record<string, (row: T) => string | number | boolean | null | undefined>;
  searchPlaceholder: string;
  rowHref: (row: T) => string;
  rowLabel: (row: T) => string;
  /** The record page's pager scope (lib/qadm.ts `*_PAGER_SCOPE`). */
  pagerScope: string;
  newLabel: string;
  newPath: string;
  importPath: string;
  bulkDelete: (ids: string[]) => Promise<BulkDeleteResult>;
}) {
  const router = useRouter();
  const { filters, setFilters } = useUrlFilters(FILTER_DEFAULTS);
  const { q, page, size } = filters;
  const includeInactive = filters.inactive;
  const sortState = { sort: filters.sort, dir: filters.dir };

  const { data = [], isLoading, error } = useQuery({
    queryKey: queryKey(includeInactive, q.trim()),
    queryFn: () => fetchRows(includeInactive, q.trim() || undefined),
    placeholderData: keepPreviousData,
  });

  const base = sortRows ? [...data].sort(sortRows) : data;
  const sorted = filters.sort ? sortByColumn(base, sortState, sortAccessors) : base;
  const pages = Math.max(1, Math.ceil(sorted.length / size));
  const safePage = Math.min(page, pages);
  const rows = sorted.slice((safePage - 1) * size, safePage * size);

  return (
    <QadmRecordList<T>
      title={title}
      crumbs={[{ label: "QADM", href: "/qadm" }, { label: "Configuration" }]}
      noun={noun}
      icon={icon}
      emptyTitle={q ? `No ${noun}s match your search` : emptyTitle}
      emptyHint={q ? "Try a different name or code." : emptyHint}
      sort={sortState}
      onSort={(field) => setFilters({ ...nextSort(filters, field), page: 1 })}
      columns={columns}
      rows={rows}
      loading={isLoading}
      error={error}
      rowHref={rowHref}
      rowLabel={rowLabel}
      // Every matching row in the order shown, across all client-side pages.
      onOpen={(row) => rememberRecordIds(pagerScope, sorted.map((r) => r.id), row.id)}
      deleteAction="configure"
      bulkDelete={bulkDelete}
      invalidateKey={invalidateKey}
      pager={{
        page: safePage,
        pages,
        size,
        total: sorted.length,
        onPage: (p) => setFilters({ page: p }),
        onSize: (s) => setFilters({ size: s, page: 1 }),
      }}
      filters={
        <>
          <QadmSearch
            value={q}
            onChange={(value) => setFilters({ q: value, page: 1 })}
            placeholder={searchPlaceholder}
          />
          <FilterCheck
            label="Show inactive"
            checked={includeInactive}
            onChange={(v) => setFilters({ inactive: v, page: 1 })}
          />
        </>
      }
      actions={
        <PermissionGate appId="qadm" action="configure">
          <GhostButton onClick={() => router.push(importPath)}>
            <Upload className="size-3.5" />
            Import
          </GhostButton>
          <PrimaryButton onClick={() => router.push(newPath)}>
            <Plus className="size-3.5" />
            {newLabel}
          </PrimaryButton>
        </PermissionGate>
      }
    />
  );
}
