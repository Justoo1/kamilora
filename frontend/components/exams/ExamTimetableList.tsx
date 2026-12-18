"use client";

/**
 * Exam timetables: one row per timetable (a term's papers). Search (name,
 * notes), filters (year, term, status), the sorted column and page live in
 * the URL. Everyone who reads Exams sees them; an Exams Manager
 * (``schedule``) creates them and deletes drafts (a published one goes back
 * to draft first, on its page).
 */

import { useMemo, useState } from "react";
import { useRouter } from "next/navigation";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Plus } from "lucide-react";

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
import { useSettings } from "@/context/settings-context";
import { formErrorFrom } from "@/lib/api-errors";
import {
  TIMETABLE_STATUS_LABELS,
  bulkDeleteExamTimetables,
  fetchExamTimetables,
  type BulkDeleteResult,
  type TimetableStatus,
} from "@/lib/exams";
import { nextSort, sortParam, type SortDir } from "@/lib/list-sort";
import { queryKeys } from "@/lib/query-keys";
import { fetchAcademicYears, termOptions } from "@/lib/school";
import { toast } from "@/lib/toast";
import { useAppPermissions } from "@/lib/use-app-permissions";
import { useUrlFilters } from "@/lib/use-url-filters";

import { ExamTimetableForm } from "./ExamTimetableForm";

const FILTER_DEFAULTS = {
  q: "",
  year: "",
  term_id: "",
  status: "",
  page: 1,
  sort: "",
  dir: "asc" as SortDir,
};

const PAGE_SIZE = 25;

const STATUS_OPTIONS = [
  { value: "", label: "Draft and published" },
  { value: "draft", label: TIMETABLE_STATUS_LABELS.draft },
  { value: "published", label: TIMETABLE_STATUS_LABELS.published },
];

export const TIMETABLE_STATUS_TONE: Record<TimetableStatus, "neutral" | "good"> = {
  draft: "neutral",
  published: "good",
};

const plural = (n: number, one: string, many = `${one}s`) => `${n} ${n === 1 ? one : many}`;

function ExamTimetableListInner() {
  const router = useRouter();
  const { filters, setFilters } = useUrlFilters(FILTER_DEFAULTS);
  const queryClient = useQueryClient();
  const { formatDate } = useSettings();
  const canSchedule = useAppPermissions("exams").has("schedule");

  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [confirmOpen, setConfirmOpen] = useState(false);
  const [deleteResult, setDeleteResult] = useState<BulkDeleteResult | null>(null);
  const [newOpen, setNewOpen] = useState(false);

  const { data: years } = useQuery({
    queryKey: queryKeys.school.years(),
    queryFn: fetchAcademicYears,
  });
  const currentYear = years?.find((y) => y.is_current) ?? null;
  const yearId = filters.year === "all" ? undefined : filters.year || currentYear?.id || undefined;
  const yearValue = filters.year || currentYear?.id || "all";
  const yearOptions = useMemo(
    () => [
      ...(years ?? []).map((y) => ({ value: y.id, label: `${y.name}${y.is_current ? " (current)" : ""}` })),
      { value: "all", label: "All years" },
    ],
    [years],
  );
  const termOpts = useMemo(
    () => [{ value: "", label: "All terms" }, ...termOptions((years ?? []).filter((y) => !yearId || y.id === yearId))],
    [years, yearId],
  );

  const params = {
    q: filters.q.trim() || undefined,
    academic_year_id: yearId,
    term_id: filters.term_id || undefined,
    status: (filters.status || undefined) as TimetableStatus | undefined,
    sort: sortParam(filters.sort, filters.dir),
    page: filters.page,
    size: PAGE_SIZE,
  };
  const sortState = { sort: filters.sort, dir: filters.dir };

  const { data, isFetching, error } = useQuery({
    queryKey: queryKeys.exams.timetables.list(params),
    queryFn: () => fetchExamTimetables(params),
    placeholderData: (prev) => prev,
    enabled: years !== undefined,
  });
  const rows = data?.items ?? [];
  const drafts = rows.filter((r) => r.status === "draft");

  const bulk = useMutation({
    mutationFn: () => bulkDeleteExamTimetables([...selected]),
    onSuccess: (result) => {
      setSelected(new Set());
      setConfirmOpen(false);
      setDeleteResult(result.failed.length ? result : null);
      if (result.deleted > 0) toast(`Deleted ${plural(result.deleted, "exam timetable")}`);
      queryClient.invalidateQueries({ queryKey: queryKeys.exams.timetables.all() });
    },
  });

  const changeFilters = (patch: Partial<typeof FILTER_DEFAULTS>) => {
    setSelected(new Set());
    setFilters({ page: 1, ...patch });
  };
  const onSort = (field: string) => changeFilters(nextSort(sortState, field));

  const allOnPageSelected = drafts.length > 0 && drafts.every((r) => selected.has(r.id));
  const toggleAll = () =>
    setSelected((prev) => {
      const next = new Set(prev);
      if (allOnPageSelected) drafts.forEach((r) => next.delete(r.id));
      else drafts.forEach((r) => next.add(r.id));
      return next;
    });
  const toggleOne = (id: string) =>
    setSelected((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });

  const filtered = Boolean(filters.q || filters.year || filters.term_id || filters.status);
  const colSpan = canSchedule ? 8 : 7;

  return (
    <>
      <ListPage
        title="Exam timetables"
        crumbs={[{ label: "Exams", href: "/exams" }]}
        scrollKey={filters.page}
        actions={
          canSchedule ? (
            <div className="flex flex-wrap items-center gap-2">
              {selected.size > 0 && (
                <GhostButton
                  onClick={() => {
                    bulk.reset();
                    setConfirmOpen(true);
                  }}
                >
                  Delete ({selected.size})
                </GhostButton>
              )}
              <PrimaryButton onClick={() => setNewOpen(true)}>
                <Plus className="size-3.5" aria-hidden="true" />
                New exam timetable
              </PrimaryButton>
            </div>
          ) : undefined
        }
        filters={
          <>
            <FilterInput
              type="search"
              placeholder="Search by name or notes…"
              aria-label="Search exam timetables"
              maxLength={200}
              value={filters.q}
              onChange={(e) => changeFilters({ q: e.target.value })}
            />
            <SearchableSelect
              className="sm:w-44"
              value={yearValue}
              onChange={(id) => changeFilters({ year: id === currentYear?.id ? "" : id, term_id: "" })}
              options={yearOptions}
              placeholder="All years"
              searchPlaceholder="Search years…"
            />
            <SearchableSelect
              className="sm:w-56"
              value={filters.term_id}
              onChange={(id) => changeFilters({ term_id: id })}
              options={termOpts}
              placeholder="All terms"
              searchPlaceholder="Search terms…"
            />
            <SearchableSelect
              className="sm:w-48"
              value={filters.status}
              onChange={(v) => changeFilters({ status: v })}
              options={STATUS_OPTIONS}
              placeholder="Draft and published"
              searchPlaceholder="Search…"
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
            noun={`${filtered ? "matching " : ""}exam timetables`}
            onPage={(page) => {
              setSelected(new Set());
              setFilters({ page });
            }}
          />
        }
      >
        {error && (
          <div className="border-b border-destructive/30 bg-destructive/5 px-6 py-3 text-sm text-destructive">
            {formErrorFrom(error, "Couldn't load the exam timetables.")}
          </div>
        )}
        {deleteResult && (
          <div
            role="alert"
            className="flex items-start justify-between gap-4 border-b border-amber-300/60 bg-amber-50 px-6 py-3 text-sm text-amber-900 dark:bg-amber-950/30 dark:text-amber-200"
          >
            <ul className="list-disc pl-5">
              {deleteResult.failed.map((f) => (
                <li key={f.id}>
                  {f.label}: {f.reason}
                </li>
              ))}
            </ul>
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
              {canSchedule && (
                <Th className="w-10">
                  <input
                    type="checkbox"
                    checked={allOnPageSelected}
                    onChange={toggleAll}
                    disabled={drafts.length === 0}
                    title={drafts.length === 0 ? "Only drafts can be deleted" : undefined}
                    aria-label="Select all drafts on this page"
                    className="size-3.5 cursor-pointer"
                  />
                </Th>
              )}
              <SortableTh field="name" state={sortState} onSort={onSort}>Name</SortableTh>
              <Th>Term</Th>
              <SortableTh field="start_date" state={sortState} onSort={onSort}>First day</SortableTh>
              <SortableTh field="end_date" state={sortState} onSort={onSort}>Last day</SortableTh>
              <Th align="right">Sittings</Th>
              <Th align="right">Classes</Th>
              <SortableTh field="status" state={sortState} onSort={onSort}>Status</SortableTh>
            </>
          }
        >
          {rows.map((r) => (
            <Tr key={r.id} highlight={selected.has(r.id)} onClick={() => router.push(`/exams/timetables/${r.id}`)}>
              {canSchedule && (
                <Td>
                  <input
                    type="checkbox"
                    aria-label={`Select ${r.name}`}
                    onClick={(e) => e.stopPropagation()}
                    checked={selected.has(r.id)}
                    onChange={() => toggleOne(r.id)}
                    disabled={r.status !== "draft"}
                    title={r.status !== "draft" ? "Put it back to draft before deleting it" : undefined}
                    className="size-3.5 cursor-pointer"
                  />
                </Td>
              )}
              <Td className="max-w-[18rem] truncate font-medium" title={r.name}>{r.name}</Td>
              <Td className="whitespace-nowrap">
                {r.term.name} · {r.academic_year.name}
              </Td>
              <Td className="whitespace-nowrap">{formatDate(r.start_date)}</Td>
              <Td className="whitespace-nowrap">{formatDate(r.end_date)}</Td>
              <Td align="right" className="tabular-nums">{r.sittings}</Td>
              <Td align="right" className="tabular-nums">{r.classes}</Td>
              <Td>
                <div className="flex flex-wrap items-center gap-1.5">
                  <StatusPill tone={TIMETABLE_STATUS_TONE[r.status]}>{TIMETABLE_STATUS_LABELS[r.status]}</StatusPill>
                  {r.needs_publish && <StatusPill tone="warn">Changed since publishing</StatusPill>}
                </div>
              </Td>
            </Tr>
          ))}
          {rows.length === 0 && (
            <Tr>
              <Td colSpan={colSpan} align="center">
                <span className="text-muted-foreground">
                  {data === undefined && !error
                    ? "Loading exam timetables…"
                    : filtered
                      ? "No exam timetable matches these filters."
                      : "No exam timetables yet."}
                </span>
              </Td>
            </Tr>
          )}
        </ListTable>
      </ListPage>

      <ConfirmDialog
        open={confirmOpen}
        title={`Delete ${plural(selected.size, "exam timetable")}?`}
        message="Their sittings go with them. Assessments and scores are not affected."
        confirmLabel="Delete"
        destructive
        pending={bulk.isPending}
        error={bulk.error ?? undefined}
        onConfirm={() => bulk.mutate()}
        onCancel={() => setConfirmOpen(false)}
      />
      {newOpen && (
        <ExamTimetableForm
          timetable={null}
          onClose={() => setNewOpen(false)}
          onSaved={(tt) => {
            setNewOpen(false);
            toast("Saved");
            queryClient.invalidateQueries({ queryKey: queryKeys.exams.timetables.all() });
            router.push(`/exams/timetables/${tt.id}`);
          }}
        />
      )}
    </>
  );
}

export function ExamTimetableList() {
  return (
    <PermissionGate appId="exams" action="read" fallback={<AccessDenied />}>
      <ExamTimetableListInner />
    </PermissionGate>
  );
}
