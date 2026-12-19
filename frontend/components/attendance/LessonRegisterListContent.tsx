"use client";

/**
 * Every lesson register taken, newest first (Phase 13).
 *
 * Search (class, subject, teacher), filters (year, class, term, teacher,
 * date range) and the sorted column live in the URL (`useUrlFilters`). A row
 * opens that lesson's register. Deleting (one row, or a selection) is a
 * Manager's and always confirmed; the server notes each deletion on the
 * class's audit trail and, in the "by lesson" mode, works the day's register
 * out again from the lessons left.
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
  SortableTh,
  Td,
  Th,
  Tr,
} from "@/components/erp";
import { useSettings } from "@/context/settings-context";
import {
  ATT_LIMITS,
  bulkDeleteLessonRegisters,
  periodTimes,
  deleteLessonRegister,
  fetchLessonRegisters,
  lessonHref,
  type BulkDeleteResult,
  type LessonRegisterListItem,
} from "@/lib/attendance";
import { nextSort, sortParam, type SortDir } from "@/lib/list-sort";
import { queryKeys } from "@/lib/query-keys";
import {
  fetchAcademicYears,
  fetchClassOptions,
  fetchTeacherOptions,
  termOptions,
} from "@/lib/school";
import { useAppPermissions } from "@/lib/use-app-permissions";
import { useUrlFilters } from "@/lib/use-url-filters";

/** `year`: "" = the current academic year, "all" = every year, else a year's id. */
const FILTER_DEFAULTS = {
  q: "",
  year: "",
  class_id: "",
  term_id: "",
  teacher_id: "",
  date_from: "",
  date_to: "",
  page: 1,
  sort: "",
  dir: "asc" as SortDir,
};

const PAGE_SIZE = 25;

function LessonRegisterListInner() {
  const router = useRouter();
  const { filters, setFilters } = useUrlFilters(FILTER_DEFAULTS);
  const queryClient = useQueryClient();
  const { formatDate, formatDateTime } = useSettings();
  const perms = useAppPermissions("attendance");

  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [confirmOpen, setConfirmOpen] = useState(false);
  const [rowToDelete, setRowToDelete] = useState<LessonRegisterListItem | null>(null);
  const [deleteResult, setDeleteResult] = useState<BulkDeleteResult | null>(null);

  const { data: years } = useQuery({
    queryKey: queryKeys.school.years(),
    queryFn: fetchAcademicYears,
  });
  const currentYear = years?.find((y) => y.is_current) ?? null;
  // No current year (or "all" picked): every year's registers.
  const yearId =
    filters.year === "all" ? undefined : filters.year || currentYear?.id || undefined;
  const yearValue = filters.year || currentYear?.id || "all";
  const yearOptions = useMemo(
    () => [
      ...(years ?? []).map((y) => ({
        value: y.id,
        label: `${y.name}${y.is_current ? " (current)" : ""}`,
      })),
      { value: "all", label: "All years" },
    ],
    [years],
  );

  const { data: classes } = useQuery({
    queryKey: queryKeys.school.classes.options({ academic_year_id: yearId ?? "", limit: 200 }),
    queryFn: () => fetchClassOptions({ academic_year_id: yearId, limit: 200 }),
    enabled: years !== undefined,
  });
  const classOptions = useMemo(
    () => [
      { value: "", label: "All classes" },
      ...(classes ?? []).map((c) => ({
        value: c.id,
        label: yearId ? c.name : `${c.name} · ${c.academic_year}`,
      })),
    ],
    [classes, yearId],
  );
  const { data: teachers } = useQuery({
    queryKey: queryKeys.school.teachers.options(),
    queryFn: fetchTeacherOptions,
  });
  const teacherOptions = useMemo(
    () => [
      { value: "", label: "All teachers" },
      ...(teachers ?? []).map((t) => ({ value: t.id, label: t.name })),
    ],
    [teachers],
  );
  const termOpts = useMemo(
    () => [
      { value: "", label: "All terms" },
      ...termOptions((years ?? []).filter((y) => !yearId || y.id === yearId)),
    ],
    [years, yearId],
  );

  const dateOrderError =
    filters.date_from && filters.date_to && filters.date_to < filters.date_from
      ? "Date to must be on or after Date from."
      : null;

  const params = {
    q: filters.q.trim() || undefined,
    academic_year_id: yearId,
    class_id: filters.class_id || undefined,
    term_id: filters.term_id || undefined,
    teacher_id: filters.teacher_id || undefined,
    date_from: filters.date_from || undefined,
    date_to: filters.date_to || undefined,
    sort: sortParam(filters.sort, filters.dir),
    page: filters.page,
    size: PAGE_SIZE,
  };
  const sortState = { sort: filters.sort, dir: filters.dir };

  const { data, isFetching, error } = useQuery({
    queryKey: queryKeys.attendance.lessonRegisters.list(params),
    queryFn: () => fetchLessonRegisters(params),
    // Wait for the years, or the first request would be every year's.
    enabled: !dateOrderError && years !== undefined,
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

  /** A selection that survives a filter change would delete rows the reader
   *  can no longer see, so it is cleared with every change. */
  const changeFilters = (patch: Partial<typeof FILTER_DEFAULTS>) => {
    setSelected(new Set());
    setFilters(patch);
  };
  const onSort = (field: string) => changeFilters({ ...nextSort(sortState, field), page: 1 });

  const afterDelete = () => {
    queryClient.invalidateQueries({ queryKey: queryKeys.attendance.all() });
  };

  const bulkMutation = useMutation({
    mutationFn: () => bulkDeleteLessonRegisters([...selected]),
    onSuccess: (result) => {
      setSelected(new Set());
      setConfirmOpen(false);
      setDeleteResult(result);
      afterDelete();
    },
  });

  const rowMutation = useMutation({
    mutationFn: (id: string) => deleteLessonRegister(id),
    onSuccess: () => {
      setRowToDelete(null);
      setDeleteResult({ deleted: 1, failed: [] });
      afterDelete();
    },
  });

  const filtered =
    Boolean(filters.q) ||
    Boolean(filters.year) ||
    Boolean(filters.class_id) ||
    Boolean(filters.term_id) ||
    Boolean(filters.teacher_id) ||
    Boolean(filters.date_from) ||
    Boolean(filters.date_to);

  const colSpan = perms.canDelete ? 15 : 13;

  return (
    <>
      <ListPage
        title="Lesson registers"
        crumbs={[{ label: "Attendance", href: "/attendance" }]}
        actions={
          <div className="flex flex-wrap items-center gap-2">
            {selected.size > 0 && (
              <PermissionGate appId="attendance" action="delete">
                <GhostButton onClick={() => setConfirmOpen(true)}>Delete ({selected.size})</GhostButton>
              </PermissionGate>
            )}
          </div>
        }
        filters={
          <>
            <FilterInput
              type="search"
              placeholder="Search class, subject or teacher…"
              aria-label="Search lesson registers by class, subject or teacher"
              maxLength={ATT_LIMITS.search}
              value={filters.q}
              onChange={(e) => changeFilters({ q: e.target.value, page: 1 })}
            />
            <label htmlFor="registers-year" className="sr-only">
              Academic year
            </label>
            <SearchableSelect
              id="registers-year"
              className="sm:w-44"
              value={yearValue}
              onChange={(id) =>
                changeFilters({
                  year: id === currentYear?.id ? "" : id,
                  class_id: "",
                  term_id: "",
                  page: 1,
                })
              }
              options={yearOptions}
              placeholder="All years"
              searchPlaceholder="Search years…"
            />
            <SearchableSelect
              className="sm:w-52"
              value={filters.class_id}
              onChange={(id) => changeFilters({ class_id: id, page: 1 })}
              options={classOptions}
              placeholder="All classes"
              searchPlaceholder="Search classes…"
            />
            <SearchableSelect
              className="sm:w-52"
              value={filters.teacher_id}
              onChange={(id) => changeFilters({ teacher_id: id, page: 1 })}
              options={teacherOptions}
              placeholder="All teachers"
              searchPlaceholder="Search teachers…"
            />
            <SearchableSelect
              className="sm:w-56"
              value={filters.term_id}
              onChange={(id) => changeFilters({ term_id: id, page: 1 })}
              options={termOpts}
              placeholder="All terms"
              searchPlaceholder="Search terms…"
            />
            <label className="flex items-center gap-1.5 text-[13px] text-muted-foreground">
              From
              <FilterInput
                type="date"
                aria-label="Date from"
                className="sm:w-40"
                value={filters.date_from}
                onChange={(e) => changeFilters({ date_from: e.target.value, page: 1 })}
              />
            </label>
            <label className="flex items-center gap-1.5 text-[13px] text-muted-foreground">
              To
              <FilterInput
                type="date"
                aria-label="Date to"
                className="sm:w-40"
                min={filters.date_from || undefined}
                value={filters.date_to}
                onChange={(e) => changeFilters({ date_to: e.target.value, page: 1 })}
              />
            </label>
            {dateOrderError && <p className="w-full text-xs text-destructive">{dateOrderError}</p>}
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
              noun="lesson registers"
            />
          ) : undefined
        }
        scrollKey={filters.page}
      >
        {error && (
          <div className="border-b border-destructive/30 bg-destructive/5 px-6 py-3 text-sm text-destructive">
            {error instanceof Error ? error.message : "Couldn't load the lesson registers."}
          </div>
        )}
        {deleteResult && (
          <div
            role="status"
            className="flex items-start justify-between gap-4 border-b border-border bg-muted/40 px-6 py-3 text-sm"
          >
            <div>
              <p className="font-medium text-foreground">
                {deleteResult.deleted} lesson register{deleteResult.deleted === 1 ? "" : "s"} deleted.
                {deleteResult.failed.length > 0 && ` ${deleteResult.failed.length} could not be deleted:`}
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
          minWidth="min-w-[1300px]"
          head={
            <>
              {perms.canDelete && (
                <Th className="w-10">
                  <input
                    type="checkbox"
                    checked={allOnPageSelected}
                    onChange={toggleAll}
                    aria-label="Select all on this page"
                    className="size-3.5 cursor-pointer"
                  />
                </Th>
              )}
              <SortableTh field="date" state={sortState} onSort={onSort}>
                Date
              </SortableTh>
              <SortableTh field="period" state={sortState} onSort={onSort}>
                Period
              </SortableTh>
              <SortableTh field="class" state={sortState} onSort={onSort}>
                Class
              </SortableTh>
              <SortableTh field="subject" state={sortState} onSort={onSort}>
                Subject
              </SortableTh>
              <SortableTh field="teacher" state={sortState} onSort={onSort}>
                Teacher
              </SortableTh>
              <SortableTh field="term" state={sortState} onSort={onSort}>
                Term
              </SortableTh>
              <SortableTh field="present" state={sortState} onSort={onSort} align="right">
                Present
              </SortableTh>
              <SortableTh field="absent" state={sortState} onSort={onSort} align="right">
                Absent
              </SortableTh>
              <SortableTh field="late" state={sortState} onSort={onSort} align="right">
                Late
              </SortableTh>
              <SortableTh field="excused" state={sortState} onSort={onSort} align="right">
                Excused
              </SortableTh>
              <SortableTh field="total" state={sortState} onSort={onSort} align="right">
                Total
              </SortableTh>
              <SortableTh field="taken_by" state={sortState} onSort={onSort}>
                Taken by
              </SortableTh>
              <SortableTh field="taken_at" state={sortState} onSort={onSort}>
                Taken at
              </SortableTh>
              {perms.canDelete && (
                <Th>
                  <span className="sr-only">Actions</span>
                </Th>
              )}
            </>
          }
        >
          {rows.map((r) => (
            <Tr
              key={r.id}
              highlight={selected.has(r.id)}
              onClick={() => router.push(lessonHref(r.class_id, r.period.id, r.date))}
            >
              {perms.canDelete && (
                <Td>
                  <input
                    type="checkbox"
                    checked={selected.has(r.id)}
                    onChange={() => toggleOne(r.id)}
                    onClick={(e) => e.stopPropagation()}
                    aria-label={`Select the register of ${r.class_name}, ${r.subject} on ${formatDate(r.date)}`}
                    className="size-3.5 cursor-pointer"
                  />
                </Td>
              )}
              <Td className="whitespace-nowrap">{formatDate(r.date)}</Td>
              <Td className="whitespace-nowrap" title={periodTimes(r.period)}>
                {r.period.name}
              </Td>
              <Td className="max-w-[12rem] truncate" title={`${r.class_name} · ${r.academic_year}`}>
                {r.class_name}
              </Td>
              <Td className="max-w-[12rem] truncate" title={r.subject}>
                {r.subject}
              </Td>
              <Td className="max-w-[12rem] truncate" title={r.teacher?.name}>
                {r.teacher?.name ?? <span className="text-muted-foreground">—</span>}
              </Td>
              <Td className="max-w-[12rem] truncate" title={`${r.term_name} · ${r.academic_year}`}>
                {r.term_name}
              </Td>
              <Td align="right" className="tabular-nums">{r.present}</Td>
              <Td align="right" className="tabular-nums">{r.absent}</Td>
              <Td align="right" className="tabular-nums">{r.late}</Td>
              <Td align="right" className="tabular-nums">{r.excused}</Td>
              <Td align="right" className="tabular-nums">{r.total}</Td>
              <Td className="max-w-[12rem] truncate" title={r.taken_by?.name}>
                {r.taken_by?.name ?? <span className="text-muted-foreground">—</span>}
              </Td>
              <Td className="whitespace-nowrap">{formatDateTime(r.taken_at)}</Td>
              {perms.canDelete && (
                <Td align="right">
                  <button
                    type="button"
                    aria-label={`Delete the register of ${r.class_name}, ${r.subject} on ${formatDate(r.date)}`}
                    title="Delete lesson register"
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
                  {dateOrderError
                    ? dateOrderError
                    : data === undefined
                      ? "Loading lesson registers…"
                      : filtered
                        ? "No lesson registers match these filters."
                        : "No lesson registers have been taken yet."}
                </span>
              </Td>
            </Tr>
          )}
        </ListTable>
      </ListPage>

      <ConfirmDialog
        open={confirmOpen}
        title={`Delete ${selected.size} lesson register${selected.size === 1 ? "" : "s"}?`}
        message={
          <>
            This permanently removes {selected.size === 1 ? "the register" : "these registers"} and
            every mark on {selected.size === 1 ? "it" : "them"}. Each deletion is noted on the
            class&apos;s audit trail. When the school takes attendance by lesson, the day&apos;s
            register is worked out again from the lessons left.
          </>
        }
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
        title="Delete this lesson register?"
        message={
          rowToDelete ? (
            <>
              The register of <strong>{rowToDelete.class_name}</strong>, {rowToDelete.subject}{" "}
              ({rowToDelete.period.name}) on {formatDate(rowToDelete.date)} ({rowToDelete.present} present, {rowToDelete.absent}{" "}
              absent, {rowToDelete.late} late, {rowToDelete.excused}{" "}excused) is removed for good.
              The deletion is noted on the class&apos;s audit trail.
            </>
          ) : null
        }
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

export function LessonRegisterListContent() {
  return (
    <PermissionGate appId="attendance" action="read" fallback={<AccessDenied />}>
      <LessonRegisterListInner />
    </PermissionGate>
  );
}
