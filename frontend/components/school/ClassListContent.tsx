"use client";

/**
 * Class register. One academic year at a time by default (the current one),
 * since a school's list of classes repeats every year; "All years" shows the
 * history. Search, filters and sort live in the URL (CB-16); bulk delete
 * reports the classes it refused (a class that has had students is history).
 */

import { useMemo, useState } from "react";
import Link from "next/link";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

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
  StatusPill,
  Td,
  Th,
  Tr,
} from "@/components/erp";
import { nextSort, sortParam, type SortDir } from "@/lib/list-sort";
import { queryKeys } from "@/lib/query-keys";
import { useUrlFilters } from "@/lib/use-url-filters";
import {
  MAX_LEN,
  bulkDeleteClasses,
  fetchAcademicYears,
  fetchClasses,
  fetchGradeLevels,
  fetchProgrammes,
  type BulkDeleteFailure,
} from "@/lib/school";

import { ClassFailureList } from "./ClassFailureList";

/** `year`: "" = the current academic year, "all" = every year, else an id. */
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

function ClassListInner() {
  const { filters, setFilters } = useUrlFilters(FILTER_DEFAULTS);
  const queryClient = useQueryClient();
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [confirmOpen, setConfirmOpen] = useState(false);
  const [failures, setFailures] = useState<BulkDeleteFailure[]>([]);

  const { data: years } = useQuery({
    queryKey: queryKeys.school.years(),
    queryFn: fetchAcademicYears,
  });
  const { data: gradeLevels = [] } = useQuery({
    queryKey: queryKeys.school.gradeLevels(true),
    queryFn: () => fetchGradeLevels(true),
  });
  const { data: programmes = [] } = useQuery({
    queryKey: queryKeys.school.programmes.list(""),
    queryFn: () => fetchProgrammes(),
  });

  const currentYear = years?.find((y) => y.is_current) ?? null;
  // "" resolves to the current year once the years have loaded; with no
  // current year set, it shows every year rather than nothing.
  const yearId =
    filters.year === "all" ? undefined : filters.year || currentYear?.id || undefined;

  const params = {
    q: filters.q.trim() || undefined,
    academic_year_id: yearId,
    grade_level_id: filters.grade_level_id || undefined,
    programme_id: filters.programme_id || undefined,
    sort: sortParam(filters.sort, filters.dir),
    page: filters.page,
    size: PAGE_SIZE,
  };
  const sortState = { sort: filters.sort, dir: filters.dir };

  const { data, isFetching } = useQuery({
    queryKey: queryKeys.school.classes.list(params),
    queryFn: () => fetchClasses(params),
    // Wait for the years so the first request already carries the current year.
    enabled: years !== undefined,
  });
  const rows = data?.items ?? [];

  const yearOptions = useMemo(
    () => [
      {
        value: "",
        label: currentYear ? `Current year (${currentYear.name})` : "Current year",
      },
      { value: "all", label: "All years" },
      ...(years ?? []).map((y) => ({ value: y.id, label: y.name })),
    ],
    [years, currentYear],
  );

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

  const deleteMutation = useMutation({
    mutationFn: () => bulkDeleteClasses([...selected]),
    onSuccess: (result) => {
      setSelected(new Set());
      setConfirmOpen(false);
      setFailures(result.failed);
      queryClient.invalidateQueries({ queryKey: queryKeys.school.classes.all() });
      queryClient.invalidateQueries({ queryKey: queryKeys.school.dashboard() });
    },
  });

  const filtered = Boolean(
    filters.q || filters.year || filters.grade_level_id || filters.programme_id,
  );

  return (
    <>
      <ListPage
        title="Classes"
        crumbs={[{ label: "School", href: "/school" }]}
        actions={
          <div className="flex flex-wrap items-center gap-2">
            {selected.size > 0 && (
              <PermissionGate appId="school" action="delete">
                <GhostButton onClick={() => setConfirmOpen(true)}>
                  Delete ({selected.size})
                </GhostButton>
              </PermissionGate>
            )}
            <PermissionGate appId="school" action="create">
              <Link href="/school/classes/new">
                <PrimaryButton>New Class</PrimaryButton>
              </Link>
            </PermissionGate>
          </div>
        }
        filters={
          <>
            <FilterInput
              type="search"
              placeholder="Search class, room, grade level…"
              aria-label="Search classes"
              maxLength={MAX_LEN.search}
              value={filters.q}
              onChange={(e) => changeFilters({ q: e.target.value, page: 1 })}
            />
            <SearchableSelect
              className="sm:w-52"
              value={filters.year}
              onChange={(v) => changeFilters({ year: v, page: 1 })}
              options={yearOptions}
              placeholder="Current year"
              searchPlaceholder="Search years…"
            />
            <SearchableSelect
              className="sm:w-44"
              value={filters.grade_level_id}
              onChange={(v) => changeFilters({ grade_level_id: v, page: 1 })}
              options={[
                { value: "", label: "All grade levels" },
                ...gradeLevels.map((g) => ({ value: g.id, label: g.name })),
              ]}
              placeholder="All grade levels"
              searchPlaceholder="Search grade levels…"
            />
            <SearchableSelect
              className="sm:w-44"
              value={filters.programme_id}
              onChange={(v) => changeFilters({ programme_id: v, page: 1 })}
              options={[
                { value: "", label: "All programmes" },
                ...programmes.map((p) => ({ value: p.id, label: p.name })),
              ]}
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
              noun="classes"
            />
          ) : undefined
        }
        scrollKey={filters.page}
      >
        {failures.length > 0 && (
          <div className="px-6 py-3">
            <ClassFailureList
              heading={`${failures.length} class${failures.length === 1 ? " was" : "es were"} not deleted`}
              failures={failures}
              onDismiss={() => setFailures([])}
            />
          </div>
        )}
        <ListTable
          minWidth="min-w-[960px]"
          head={
            <>
              <Th className="w-10">
                <input
                  type="checkbox"
                  checked={allOnPageSelected}
                  onChange={toggleAll}
                  aria-label="Select all on this page"
                  className="size-3.5 cursor-pointer"
                />
              </Th>
              <SortableTh field="name" state={sortState} onSort={onSort}>
                Name
              </SortableTh>
              <SortableTh field="academic_year" state={sortState} onSort={onSort}>
                Academic year
              </SortableTh>
              <SortableTh field="grade_level" state={sortState} onSort={onSort}>
                Grade level
              </SortableTh>
              <Th>Programme</Th>
              <Th>Class teacher</Th>
              <SortableTh field="student_count" state={sortState} onSort={onSort} align="right">
                Students
              </SortableTh>
              <SortableTh field="room" state={sortState} onSort={onSort}>
                Room
              </SortableTh>
            </>
          }
        >
          {rows.map((c) => (
            <Tr key={c.id} highlight={selected.has(c.id)}>
              <Td>
                <input
                  type="checkbox"
                  checked={selected.has(c.id)}
                  onChange={() => toggleOne(c.id)}
                  aria-label={`Select ${c.name}`}
                  className="size-3.5 cursor-pointer"
                />
              </Td>
              <Td className="max-w-[14rem] truncate" title={c.name}>
                <Link
                  href={`/school/classes/${c.id}`}
                  className="font-medium text-primary underline-offset-2 hover:underline"
                >
                  {c.name}
                </Link>
              </Td>
              <Td>
                <span className="flex items-center gap-1.5">
                  {c.academic_year.name}
                  {c.academic_year_is_current && <StatusPill tone="good">Current</StatusPill>}
                </span>
              </Td>
              <Td>{c.grade_level.name}</Td>
              <Td className="max-w-[12rem] truncate" title={c.programme?.name}>
                {c.programme?.name ?? <span className="text-muted-foreground">—</span>}
              </Td>
              <Td className="max-w-[12rem] truncate" title={c.class_teacher?.name}>
                {c.class_teacher?.name ?? <span className="text-muted-foreground">Not set</span>}
              </Td>
              <Td align="right" className="tabular-nums">
                {c.student_count}
                {c.capacity != null && (
                  <span className="text-muted-foreground"> / {c.capacity}</span>
                )}
              </Td>
              <Td className="max-w-[10rem] truncate" title={c.room ?? undefined}>
                {c.room ?? <span className="text-muted-foreground">—</span>}
              </Td>
            </Tr>
          ))}
          {rows.length === 0 && (
            <Tr>
              <Td colSpan={8} align="center">
                <span className="text-muted-foreground">
                  {data === undefined
                    ? "Loading classes…"
                    : filtered
                      ? "No classes match these filters."
                      : "No classes this year yet."}
                </span>
              </Td>
            </Tr>
          )}
        </ListTable>
      </ListPage>

      <ConfirmDialog
        open={confirmOpen}
        title={`Delete ${selected.size} class${selected.size === 1 ? "" : "es"}?`}
        message="Only a class that has never had a student can be deleted. A class with students, past or present, is kept as the school's history and will be listed as not deleted."
        confirmLabel="Delete"
        destructive
        pending={deleteMutation.isPending}
        error={deleteMutation.error ?? undefined}
        onConfirm={() => deleteMutation.mutate()}
        onCancel={() => {
          deleteMutation.reset();
          setConfirmOpen(false);
        }}
      />
    </>
  );
}

export function ClassListContent() {
  return (
    <PermissionGate appId="school" action="read" fallback={<AccessDenied />}>
      <ClassListInner />
    </PermissionGate>
  );
}
