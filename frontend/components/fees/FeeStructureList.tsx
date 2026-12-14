"use client";

/**
 * Fee structures: what a grade level pays in an academic year, optionally
 * for one programme only (the programme's structure wins over the grade
 * level's). Search, filters (year, grade level, programme) and the sorted
 * column live in the URL. A row opens the structure; deleting (a row or a
 * selection) is `configure`'s, always confirmed.
 */

import { useMemo, useState } from "react";
import { useRouter } from "next/navigation";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Trash2 } from "lucide-react";

import { AccessDenied } from "@/components/shared/AccessDenied";
import { ConfirmDialog } from "@/components/shared/ConfirmDialog";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { SearchableSelect } from "@/components/shared/SearchableSelect";
import {
  FilterInput,
  GhostButton,
  ListPage,
  ListTable,
  Pager,
  PrimaryButton,
  SortableTh,
  Td,
  Th,
  Tr,
} from "@/components/erp";
import { formErrorFrom } from "@/lib/api-errors";
import {
  FEE_LIMITS,
  bulkDeleteStructures,
  deleteStructure,
  formatMoney,
  getSettings,
  listStructures,
  type BulkDeleteResult,
  type StructureListItem,
} from "@/lib/fees";
import { nextSort, sortParam, type SortDir } from "@/lib/list-sort";
import { queryKeys } from "@/lib/query-keys";
import { fetchAcademicYears, fetchGradeLevels, fetchProgrammes } from "@/lib/school";
import { useAppPermissions } from "@/lib/use-app-permissions";
import { useUrlFilters } from "@/lib/use-url-filters";

export const STRUCTURES_HREF = "/fees/config/structures";

const FILTER_DEFAULTS = {
  q: "",
  year: "",
  grade_level_id: "",
  programme_id: "",
  page: 1,
  sort: "",
  dir: "asc" as SortDir,
};
const PAGE_SIZE = 25;

function StructureListInner() {
  const router = useRouter();
  const queryClient = useQueryClient();
  const { filters, setFilters } = useUrlFilters(FILTER_DEFAULTS);
  const canConfigure = useAppPermissions("fees").has("configure");

  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [confirmOpen, setConfirmOpen] = useState(false);
  const [rowToDelete, setRowToDelete] = useState<StructureListItem | null>(null);
  const [deleteResult, setDeleteResult] = useState<BulkDeleteResult | null>(null);

  const { data: settings } = useQuery({
    queryKey: queryKeys.fees.settings(),
    queryFn: getSettings,
  });
  const currency = settings?.currency;

  const { data: years } = useQuery({
    queryKey: queryKeys.school.years(),
    queryFn: fetchAcademicYears,
  });
  const yearOptions = useMemo(
    () => [
      { value: "", label: "All years" },
      ...(years ?? []).map((y) => ({
        value: y.id,
        label: `${y.name}${y.is_current ? " (current)" : ""}`,
      })),
    ],
    [years],
  );
  const { data: levels } = useQuery({
    queryKey: queryKeys.school.gradeLevels(true),
    queryFn: () => fetchGradeLevels(true),
  });
  const levelOptions = useMemo(
    () => [
      { value: "", label: "All grade levels" },
      ...(levels ?? []).map((l) => ({ value: l.id, label: l.name })),
    ],
    [levels],
  );
  const { data: programmes } = useQuery({
    queryKey: queryKeys.school.programmes.list(""),
    queryFn: () => fetchProgrammes(),
  });
  const programmeOptions = useMemo(
    () => [
      { value: "", label: "All programmes" },
      ...(programmes ?? []).map((p) => ({ value: p.id, label: p.name })),
    ],
    [programmes],
  );

  const params = {
    q: filters.q.trim() || undefined,
    academic_year_id: filters.year || undefined,
    grade_level_id: filters.grade_level_id || undefined,
    programme_id: filters.programme_id || undefined,
    sort: sortParam(filters.sort, filters.dir),
    page: filters.page,
    size: PAGE_SIZE,
  };
  const sortState = { sort: filters.sort, dir: filters.dir };

  const { data, isFetching, error } = useQuery({
    queryKey: queryKeys.fees.structures.list(params),
    queryFn: () => listStructures(params),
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
    setFilters(patch);
  };
  const onSort = (field: string) => changeFilters({ ...nextSort(sortState, field), page: 1 });

  const afterDelete = () =>
    queryClient.invalidateQueries({ queryKey: queryKeys.fees.structures.all() });

  const bulkMutation = useMutation({
    mutationFn: () => bulkDeleteStructures([...selected]),
    onSuccess: (result) => {
      setSelected(new Set());
      setConfirmOpen(false);
      setDeleteResult(result);
      afterDelete();
    },
  });
  const rowMutation = useMutation({
    mutationFn: (id: string) => deleteStructure(id),
    onSuccess: () => {
      setRowToDelete(null);
      setDeleteResult({ deleted: 1, failed: [] });
      afterDelete();
    },
  });

  const filtered =
    Boolean(filters.q) ||
    Boolean(filters.year) ||
    Boolean(filters.grade_level_id) ||
    Boolean(filters.programme_id);
  const colSpan = canConfigure ? 8 : 6;

  return (
    <>
      <ListPage
        title="Fee structures"
        crumbs={[{ label: "Fees", href: "/fees" }]}
        actions={
          canConfigure ? (
            <div className="flex flex-wrap items-center gap-2">
              {selected.size > 0 && (
                <GhostButton onClick={() => setConfirmOpen(true)}>Delete ({selected.size})</GhostButton>
              )}
              <PrimaryButton onClick={() => router.push(`${STRUCTURES_HREF}/new`)}>
                New Structure
              </PrimaryButton>
            </div>
          ) : undefined
        }
        filters={
          <>
            <FilterInput
              type="search"
              placeholder="Search structures…"
              aria-label="Search fee structures by grade level, programme, year or notes"
              maxLength={FEE_LIMITS.search}
              value={filters.q}
              onChange={(e) => changeFilters({ q: e.target.value, page: 1 })}
            />
            <SearchableSelect
              className="sm:w-44"
              value={filters.year}
              onChange={(id) => changeFilters({ year: id, page: 1 })}
              options={yearOptions}
              placeholder="All years"
              searchPlaceholder="Search years…"
            />
            <SearchableSelect
              className="sm:w-48"
              value={filters.grade_level_id}
              onChange={(id) => changeFilters({ grade_level_id: id, page: 1 })}
              options={levelOptions}
              placeholder="All grade levels"
              searchPlaceholder="Search grade levels…"
            />
            <SearchableSelect
              className="sm:w-48"
              value={filters.programme_id}
              onChange={(id) => changeFilters({ programme_id: id, page: 1 })}
              options={programmeOptions}
              placeholder="All programmes"
              searchPlaceholder="Search programmes…"
            />
          </>
        }
        footer={
          data ? (
            <Pager
              page={data.page}
              pages={data.pages}
              size={data.size}
              total={data.total}
              onPage={(page) => changeFilters({ page })}
              busy={isFetching}
              noun="fee structures"
            />
          ) : undefined
        }
        scrollKey={filters.page}
      >
        {error && (
          <div className="border-b border-destructive/30 bg-destructive/5 px-6 py-3 text-sm text-destructive">
            {formErrorFrom(error, "Couldn't load the fee structures.")}
          </div>
        )}
        {deleteResult && (
          <div
            role="status"
            className="flex items-start justify-between gap-4 border-b border-border bg-muted/40 px-6 py-3 text-sm"
          >
            <div>
              <p className="font-medium text-foreground">
                {deleteResult.deleted} fee structure{deleteResult.deleted === 1 ? "" : "s"} deleted.
                {deleteResult.failed.length > 0 &&
                  ` ${deleteResult.failed.length} could not be deleted:`}
              </p>
              {deleteResult.failed.length > 0 && (
                <ul className="mt-1 list-disc space-y-0.5 pl-5 text-muted-foreground">
                  {deleteResult.failed.map((f) => (
                    <li key={f.id}>
                      <span className="font-medium text-foreground">{f.label}</span>: {f.reason}
                    </li>
                  ))}
                </ul>
              )}
            </div>
            <button
              type="button"
              onClick={() => setDeleteResult(null)}
              className="shrink-0 text-xs text-muted-foreground hover:text-foreground"
            >
              Dismiss
            </button>
          </div>
        )}
        <ListTable
          minWidth="min-w-[900px]"
          head={
            <>
              {canConfigure && (
                <Th className="w-10">
                  <input
                    type="checkbox"
                    checked={allOnPageSelected}
                    onChange={toggleAll}
                    disabled={rows.length === 0}
                    aria-label="Select all on this page"
                    className="size-3.5 cursor-pointer"
                  />
                </Th>
              )}
              <SortableTh field="year" state={sortState} onSort={onSort}>Academic year</SortableTh>
              <SortableTh field="grade_level" state={sortState} onSort={onSort}>Grade level</SortableTh>
              <SortableTh field="programme" state={sortState} onSort={onSort}>Programme</SortableTh>
              <Th align="right">Lines</Th>
              <Th align="right">Every term</Th>
              <Th>Notes</Th>
              {canConfigure && <Th><span className="sr-only">Actions</span></Th>}
            </>
          }
        >
          {rows.map((r) => (
            <Tr
              key={r.id}
              highlight={selected.has(r.id)}
              onClick={() => router.push(`${STRUCTURES_HREF}/${r.id}`)}
            >
              {canConfigure && (
                <Td>
                  <input
                    type="checkbox"
                    checked={selected.has(r.id)}
                    onChange={() => toggleOne(r.id)}
                    onClick={(e) => e.stopPropagation()}
                    aria-label={`Select ${r.title}`}
                    className="size-3.5 cursor-pointer"
                  />
                </Td>
              )}
              <Td className="whitespace-nowrap">{r.academic_year.name}</Td>
              <Td className="max-w-[14rem] truncate font-medium" title={r.grade_level.name}>
                {r.grade_level.name}
              </Td>
              <Td className="max-w-[14rem] truncate" title={r.programme?.name}>
                {r.programme ? r.programme.name : <span className="text-muted-foreground">All programmes</span>}
              </Td>
              <Td align="right" className="tabular-nums">{r.line_count}</Td>
              <Td align="right" className="tabular-nums whitespace-nowrap">
                {formatMoney(r.base_per_term, currency)}
              </Td>
              <Td className="max-w-[16rem] truncate text-muted-foreground" title={r.notes ?? undefined}>
                {r.notes || "—"}
              </Td>
              {canConfigure && (
                <Td align="right">
                  <button
                    type="button"
                    aria-label={`Delete ${r.title}`}
                    title="Delete structure"
                    onClick={(e) => {
                      e.stopPropagation();
                      rowMutation.reset();
                      setRowToDelete(r);
                    }}
                    className="rounded p-1 text-muted-foreground hover:bg-destructive/10 hover:text-destructive"
                  >
                    <Trash2 className="size-4" aria-hidden="true" />
                  </button>
                </Td>
              )}
            </Tr>
          ))}
          {rows.length === 0 && (
            <Tr>
              <Td colSpan={colSpan} align="center">
                <span className="text-muted-foreground">
                  {data === undefined
                    ? "Loading fee structures…"
                    : filtered
                      ? "No fee structures match these filters."
                      : "No fee structures yet."}
                </span>
              </Td>
            </Tr>
          )}
        </ListTable>
      </ListPage>

      <ConfirmDialog
        open={confirmOpen}
        title={`Delete ${selected.size} fee structure${selected.size === 1 ? "" : "s"}?`}
        message="Bills already made keep their lines; later billing runs won't find these structures."
        confirmLabel="Delete permanently"
        destructive
        pending={bulkMutation.isPending}
        error={bulkMutation.error ?? undefined}
        onConfirm={() => bulkMutation.mutate()}
        onCancel={() => {
          bulkMutation.reset();
          setConfirmOpen(false);
        }}
      />
      <ConfirmDialog
        open={rowToDelete !== null}
        title={`Delete ${rowToDelete?.title ?? "this structure"}?`}
        message="Bills already made keep their lines; later billing runs won't find this structure."
        confirmLabel="Delete permanently"
        destructive
        pending={rowMutation.isPending}
        error={rowMutation.error ?? undefined}
        onConfirm={() => rowToDelete && rowMutation.mutate(rowToDelete.id)}
        onCancel={() => {
          rowMutation.reset();
          setRowToDelete(null);
        }}
      />
    </>
  );
}

export function FeeStructureList() {
  return (
    <PermissionGate appId="fees" action="read" fallback={<AccessDenied />}>
      <StructureListInner />
    </PermissionGate>
  );
}
