"use client";

/**
 * The subject register. Paged and sorted on the server; search, filters, sort
 * and page live in the URL (CB-16). Bulk delete skips subjects a programme or
 * class still uses and lists them with the reason the API gave.
 */

import { useState } from "react";
import Link from "next/link";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { AccessDenied } from "@/components/shared/AccessDenied";
import { ConfirmDialog } from "@/components/shared/ConfirmDialog";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { SearchableSelect } from "@/components/shared/SearchableSelect";
import {
  FilterInput,
  FilterSelect,
  GhostButton,
  ListPage,
  ListTable,
  Pager,
  PrimaryButton,
  SortableTh,
  StatusPill,
  Td,
  Th,
  Tr,
} from "@/components/erp";
import { nextSort, sortParam, type SortDir } from "@/lib/list-sort";
import { queryKeys } from "@/lib/query-keys";
import {
  MAX_LEN,
  bulkDeleteSubjects,
  fetchProgrammes,
  fetchSubjects,
  type BulkDeleteFailure,
} from "@/lib/school";
import { toast } from "@/lib/toast";
import { useAppPermissions } from "@/lib/use-app-permissions";
import { useUrlFilters } from "@/lib/use-url-filters";

const PAGE_SIZE = 50;

const FILTER_DEFAULTS = {
  q: "",
  is_active: "true",
  is_core: "",
  programme_id: "",
  page: 1,
  sort: "",
  dir: "asc" as SortDir,
};

const toBool = (v: string) => (v === "true" ? true : v === "false" ? false : undefined);

function SubjectListInner() {
  const { filters, setFilters } = useUrlFilters(FILTER_DEFAULTS);
  const queryClient = useQueryClient();
  const canConfigure = useAppPermissions("school").has("configure");
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [confirmOpen, setConfirmOpen] = useState(false);
  const [failures, setFailures] = useState<BulkDeleteFailure[]>([]);

  const { data: programmes = [] } = useQuery({
    queryKey: queryKeys.school.programmes.list(""),
    queryFn: () => fetchProgrammes(),
  });

  const params = {
    q: filters.q.trim() || undefined,
    is_active: toBool(filters.is_active),
    is_core: toBool(filters.is_core),
    programme_id: filters.programme_id || undefined,
    sort: sortParam(filters.sort, filters.dir),
    page: filters.page,
    size: PAGE_SIZE,
  };
  const sortState = { sort: filters.sort, dir: filters.dir };

  const { data, isFetching, error } = useQuery({
    queryKey: queryKeys.school.subjects.list(params),
    queryFn: () => fetchSubjects(params),
    placeholderData: (prev) => prev,
  });
  const rows = data?.items ?? [];

  const allOnPageSelected = rows.length > 0 && rows.every((r) => selected.has(r.id));
  const toggleAll = () =>
    setSelected((prev) => {
      const next = new Set(prev);
      if (allOnPageSelected) rows.forEach((r) => next.delete(r.id));
      else rows.forEach((r) => next.add(r.id));
      return next;
    });
  const toggleOne = (id: string) =>
    setSelected((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });

  const changeFilters = (patch: Partial<typeof FILTER_DEFAULTS>) => {
    setSelected(new Set());
    setFilters({ page: 1, ...patch });
  };
  const onSort = (field: string) => changeFilters(nextSort(sortState, field));

  const deleteMutation = useMutation({
    mutationFn: () => bulkDeleteSubjects([...selected]),
    onSuccess: (result) => {
      setSelected(new Set());
      setConfirmOpen(false);
      setFailures(result.failed);
      if (result.deleted > 0) {
        toast(`Deleted ${result.deleted} subject${result.deleted === 1 ? "" : "s"}`);
      }
      queryClient.invalidateQueries({ queryKey: queryKeys.school.subjects.all() });
      queryClient.invalidateQueries({ queryKey: queryKeys.school.programmes.all() });
    },
  });

  const programmeOptions = [
    { value: "", label: "All programmes" },
    ...programmes.map((p) => ({ value: p.id, label: `${p.code} · ${p.name}` })),
  ];
  const filtered = Boolean(
    filters.q || filters.is_active !== "true" || filters.is_core || filters.programme_id,
  );
  const colCount = canConfigure ? 7 : 6;

  return (
    <>
      <ListPage
        title="Subjects"
        crumbs={[{ label: "School", href: "/school" }]}
        scrollKey={filters.page}
        actions={
          canConfigure ? (
            <div className="flex flex-wrap items-center gap-2">
              {selected.size > 0 && (
                <GhostButton
                  onClick={() => {
                    deleteMutation.reset();
                    setConfirmOpen(true);
                  }}
                >
                  Delete ({selected.size})
                </GhostButton>
              )}
              <Link href="/school/config/subjects/new">
                <PrimaryButton>New Subject</PrimaryButton>
              </Link>
            </div>
          ) : undefined
        }
        filters={
          <>
            <FilterInput
              type="search"
              placeholder="Search by code, name or description…"
              aria-label="Search subjects"
              maxLength={MAX_LEN.search}
              value={filters.q}
              onChange={(e) => changeFilters({ q: e.target.value })}
            />
            <FilterSelect
              aria-label="Status"
              value={filters.is_active}
              onChange={(e) => changeFilters({ is_active: e.target.value })}
            >
              <option value="true">Active</option>
              <option value="false">Inactive</option>
              <option value="all">Active and inactive</option>
            </FilterSelect>
            <FilterSelect
              aria-label="Core or elective"
              value={filters.is_core}
              onChange={(e) => changeFilters({ is_core: e.target.value })}
            >
              <option value="">Core and elective</option>
              <option value="true">Core</option>
              <option value="false">Elective</option>
            </FilterSelect>
            <SearchableSelect
              className="w-64"
              value={filters.programme_id}
              onChange={(v) => changeFilters({ programme_id: v })}
              options={programmeOptions}
              placeholder="All programmes"
              searchPlaceholder="Search programmes…"
            />
          </>
        }
        footer={
          <Pager
            page={filters.page}
            pages={data?.pages ?? 1}
            size={PAGE_SIZE}
            total={data?.total ?? 0}
            busy={isFetching}
            noun={filtered ? "matching subjects" : "subjects"}
            onPage={(page) => {
              setSelected(new Set());
              setFilters({ page });
            }}
          />
        }
      >
        {error && (
          <div className="border-b border-destructive/30 bg-destructive/5 px-6 py-3 text-sm text-destructive">
            Couldn&apos;t load the subjects.
          </div>
        )}
        {failures.length > 0 && (
          <div className="border-b border-amber-500/30 bg-amber-500/5 px-6 py-3 text-sm">
            <div className="flex items-start justify-between gap-3">
              <p className="font-medium text-amber-700 dark:text-amber-400">
                {failures.length} subject{failures.length === 1 ? " was" : "s were"} not deleted
              </p>
              <button
                type="button"
                onClick={() => setFailures([])}
                className="text-xs text-muted-foreground hover:text-foreground"
              >
                Dismiss
              </button>
            </div>
            <ul className="mt-2 space-y-1 text-muted-foreground">
              {failures.map((f) => (
                <li key={f.id}>
                  <span className="font-medium text-foreground">{f.label}</span>: {f.reason}
                </li>
              ))}
            </ul>
          </div>
        )}
        <ListTable
          minWidth="min-w-[760px]"
          head={
            <>
              {canConfigure && (
                <Th className="w-0">
                  <input
                    type="checkbox"
                    aria-label="Select every subject on this page"
                    checked={allOnPageSelected}
                    onChange={toggleAll}
                    className="size-3.5"
                  />
                </Th>
              )}
              <SortableTh field="code" state={sortState} onSort={onSort}>Code</SortableTh>
              <SortableTh field="name" state={sortState} onSort={onSort}>Name</SortableTh>
              <SortableTh field="is_core" state={sortState} onSort={onSort}>Type</SortableTh>
              <Th>Programmes</Th>
              <Th align="right">Classes</Th>
              <SortableTh field="is_active" state={sortState} onSort={onSort}>Status</SortableTh>
            </>
          }
        >
          {rows.map((s) => (
            <Tr key={s.id} highlight={selected.has(s.id)}>
              {canConfigure && (
                <Td>
                  <input
                    type="checkbox"
                    aria-label={`Select ${s.name}`}
                    checked={selected.has(s.id)}
                    onChange={() => toggleOne(s.id)}
                    className="size-3.5"
                  />
                </Td>
              )}
              <Td className="font-mono text-[13px]">
                <Link href={`/school/config/subjects/${s.id}`} className="hover:underline">
                  {s.code}
                </Link>
              </Td>
              <Td className="max-w-[18rem] truncate" title={s.name}>
                <Link href={`/school/config/subjects/${s.id}`} className="text-primary hover:underline">
                  {s.name}
                </Link>
              </Td>
              <Td>{s.is_core ? "Core" : "Elective"}</Td>
              <Td
                className="max-w-[16rem] truncate text-muted-foreground"
                title={s.programmes.map((p) => p.name).join(", ")}
              >
                {s.programmes.length ? s.programmes.map((p) => p.name).join(", ") : "None"}
              </Td>
              <Td align="right" className="tabular-nums">{s.class_count}</Td>
              <Td>
                {s.is_active ? (
                  <StatusPill tone="good">Active</StatusPill>
                ) : (
                  <StatusPill tone="neutral">Inactive</StatusPill>
                )}
              </Td>
            </Tr>
          ))}
          {rows.length === 0 && (
            <Tr>
              <Td colSpan={colCount} align="center">
                <span className="text-muted-foreground">
                  {data === undefined
                    ? "Loading subjects…"
                    : filtered
                      ? "No subject matches these filters."
                      : "No subjects yet."}
                </span>
              </Td>
            </Tr>
          )}
        </ListTable>
      </ListPage>

      <ConfirmDialog
        open={confirmOpen}
        title={`Delete ${selected.size} subject${selected.size === 1 ? "" : "s"}?`}
        message="A subject a programme or class uses can't be deleted and will be listed as not deleted; mark it inactive instead."
        confirmLabel="Delete"
        destructive
        pending={deleteMutation.isPending}
        error={deleteMutation.error ?? undefined}
        onConfirm={() => deleteMutation.mutate()}
        onCancel={() => setConfirmOpen(false)}
      />
    </>
  );
}

export function SubjectList() {
  return (
    <PermissionGate appId="school" action="read" fallback={<AccessDenied />}>
      <SubjectListInner />
    </PermissionGate>
  );
}
