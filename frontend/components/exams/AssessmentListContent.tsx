"use client";

/**
 * Every assessment (class test, project, end-of-term paper) of a year, newest
 * first. Search (name), filters (year, class, subject, term, type, my
 * subjects) and the sorted column live in the URL (`useUrlFilters`). A row
 * opens the assessment; "Scores" opens its score sheet. Deleting (a row or a
 * selection) is a Manager's, always confirmed, and refused for the published
 * terms the server names.
 */

import { useMemo, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Lock, Trash2 } from "lucide-react";

import { AccessDenied } from "@/components/shared/AccessDenied";
import { ConfirmDialog } from "@/components/shared/ConfirmDialog";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { SearchableSelect } from "@/components/shared/SearchableSelect";
import {
  FilterCheck,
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
import { useSettings } from "@/context/settings-context";
import { formErrorFrom } from "@/lib/api-errors";
import {
  COMPONENT_LABELS,
  EXM_LIMITS,
  bulkDeleteAssessments,
  deleteAssessment,
  formatMark,
  listAssessmentTypes,
  listAssessments,
  type Assessment,
  type BulkDeleteResult,
} from "@/lib/exams";
import { nextSort, sortParam, type SortDir } from "@/lib/list-sort";
import { queryKeys } from "@/lib/query-keys";
import {
  fetchAcademicYears,
  fetchClassOptions,
  fetchSubjectOptions,
  termOptions,
} from "@/lib/school";
import { useAppPermissions } from "@/lib/use-app-permissions";
import { useUrlFilters } from "@/lib/use-url-filters";

import { ProgressCell } from "./ExamsDashboard";

/** `year`: "" = the current academic year, "all" = every year, else a year's id. */
const FILTER_DEFAULTS = {
  q: "",
  year: "",
  class_id: "",
  subject_id: "",
  term_id: "",
  type_id: "",
  mine: false,
  page: 1,
  sort: "",
  dir: "asc" as SortDir,
};

const PAGE_SIZE = 25;

export function sheetHref(classSubjectId: string, termId: string): string {
  return `/exams/scores?class_subject_id=${classSubjectId}&term_id=${termId}`;
}

function AssessmentListInner() {
  const router = useRouter();
  const queryClient = useQueryClient();
  const { filters, setFilters } = useUrlFilters(FILTER_DEFAULTS);
  const { formatDate } = useSettings();
  const perms = useAppPermissions("exams");

  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [confirmOpen, setConfirmOpen] = useState(false);
  const [rowToDelete, setRowToDelete] = useState<Assessment | null>(null);
  const [deleteResult, setDeleteResult] = useState<BulkDeleteResult | null>(null);

  const { data: years } = useQuery({
    queryKey: queryKeys.school.years(),
    queryFn: fetchAcademicYears,
  });
  const currentYear = years?.find((y) => y.is_current) ?? null;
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

  const { data: subjects } = useQuery({
    queryKey: queryKeys.school.subjects.options(),
    queryFn: fetchSubjectOptions,
  });
  const subjectOptions = useMemo(
    () => [
      { value: "", label: "All subjects" },
      ...(subjects ?? []).map((s) => ({ value: s.id, label: s.name })),
    ],
    [subjects],
  );

  const termOpts = useMemo(
    () => [
      { value: "", label: "All terms" },
      ...termOptions((years ?? []).filter((y) => !yearId || y.id === yearId)),
    ],
    [years, yearId],
  );

  const { data: types } = useQuery({
    queryKey: queryKeys.exams.assessmentTypes(true),
    queryFn: () => listAssessmentTypes(true),
  });
  const typeOptions = useMemo(
    () => [
      { value: "", label: "All types" },
      ...(types ?? []).map((t) => ({
        value: t.id,
        label: `${t.name}${t.is_active ? "" : " (inactive)"}`,
      })),
    ],
    [types],
  );

  const params = {
    q: filters.q.trim() || undefined,
    academic_year_id: yearId,
    class_id: filters.class_id || undefined,
    subject_id: filters.subject_id || undefined,
    term_id: filters.term_id || undefined,
    type_id: filters.type_id || undefined,
    mine: filters.mine || undefined,
    sort: sortParam(filters.sort, filters.dir),
    page: filters.page,
    size: PAGE_SIZE,
  };
  const sortState = { sort: filters.sort, dir: filters.dir };

  const { data, isFetching, error } = useQuery({
    queryKey: queryKeys.exams.assessments.list(params),
    queryFn: () => listAssessments(params),
    enabled: years !== undefined,
  });
  const rows = data?.items ?? [];
  const selectable = rows.filter((r) => !r.locked);
  const allOnPageSelected =
    selectable.length > 0 && selectable.every((r) => selected.has(r.id));

  const toggleAll = () =>
    setSelected((prev) => {
      const next = new Set(prev);
      if (allOnPageSelected) selectable.forEach((r) => next.delete(r.id));
      else selectable.forEach((r) => next.add(r.id));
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
    queryClient.invalidateQueries({ queryKey: queryKeys.exams.all() });
  };

  const bulkMutation = useMutation({
    mutationFn: () => bulkDeleteAssessments([...selected]),
    onSuccess: (result) => {
      setSelected(new Set());
      setConfirmOpen(false);
      setDeleteResult(result);
      afterDelete();
    },
  });

  const rowMutation = useMutation({
    mutationFn: (id: string) => deleteAssessment(id),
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
    Boolean(filters.subject_id) ||
    Boolean(filters.term_id) ||
    Boolean(filters.type_id) ||
    filters.mine;

  const colSpan = perms.canDelete ? 11 : 9;

  return (
    <>
      <ListPage
        title="Assessments"
        crumbs={[{ label: "Exams", href: "/exams" }]}
        actions={
          <div className="flex flex-wrap items-center gap-2">
            {selected.size > 0 && perms.canDelete && (
              <GhostButton onClick={() => setConfirmOpen(true)}>Delete ({selected.size})</GhostButton>
            )}
            {perms.canCreate && (
              <PrimaryButton onClick={() => router.push("/exams/assessments/new")}>
                New Assessment
              </PrimaryButton>
            )}
          </div>
        }
        filters={
          <>
            <FilterInput
              type="search"
              placeholder="Search assessments…"
              aria-label="Search assessments by name"
              maxLength={EXM_LIMITS.search}
              value={filters.q}
              onChange={(e) => changeFilters({ q: e.target.value, page: 1 })}
            />
            <label htmlFor="assessments-year" className="sr-only">
              Academic year
            </label>
            <SearchableSelect
              id="assessments-year"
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
              className="sm:w-48"
              value={filters.class_id}
              onChange={(id) => changeFilters({ class_id: id, page: 1 })}
              options={classOptions}
              placeholder="All classes"
              searchPlaceholder="Search classes…"
            />
            <SearchableSelect
              className="sm:w-48"
              value={filters.subject_id}
              onChange={(id) => changeFilters({ subject_id: id, page: 1 })}
              options={subjectOptions}
              placeholder="All subjects"
              searchPlaceholder="Search subjects…"
            />
            <SearchableSelect
              className="sm:w-56"
              value={filters.term_id}
              onChange={(id) => changeFilters({ term_id: id, page: 1 })}
              options={termOpts}
              placeholder="All terms"
              searchPlaceholder="Search terms…"
            />
            <SearchableSelect
              className="sm:w-44"
              value={filters.type_id}
              onChange={(id) => changeFilters({ type_id: id, page: 1 })}
              options={typeOptions}
              placeholder="All types"
              searchPlaceholder="Search types…"
            />
            <FilterCheck
              label="My subjects"
              checked={filters.mine}
              onChange={(v) => changeFilters({ mine: v, page: 1 })}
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
              noun="assessments"
            />
          ) : undefined
        }
        scrollKey={filters.page}
      >
        {error && (
          <div className="border-b border-destructive/30 bg-destructive/5 px-6 py-3 text-sm text-destructive">
            {formErrorFrom(error, "Couldn't load the assessments.")}
          </div>
        )}
        {deleteResult && (
          <div
            role="status"
            className="flex items-start justify-between gap-4 border-b border-border bg-muted/40 px-6 py-3 text-sm"
          >
            <div>
              <p className="font-medium text-foreground">
                {deleteResult.deleted} assessment{deleteResult.deleted === 1 ? "" : "s"} deleted.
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
          minWidth="min-w-[1150px]"
          head={
            <>
              {perms.canDelete && (
                <Th className="w-10">
                  <input
                    type="checkbox"
                    checked={allOnPageSelected}
                    onChange={toggleAll}
                    disabled={selectable.length === 0}
                    aria-label="Select all on this page"
                    className="size-3.5 cursor-pointer"
                  />
                </Th>
              )}
              <SortableTh field="date" state={sortState} onSort={onSort}>
                Date
              </SortableTh>
              <SortableTh field="name" state={sortState} onSort={onSort}>
                Name
              </SortableTh>
              <SortableTh field="class" state={sortState} onSort={onSort}>
                Class
              </SortableTh>
              <SortableTh field="subject" state={sortState} onSort={onSort}>
                Subject
              </SortableTh>
              <SortableTh field="term" state={sortState} onSort={onSort}>
                Term
              </SortableTh>
              <SortableTh field="type" state={sortState} onSort={onSort}>
                Type
              </SortableTh>
              <SortableTh field="max_marks" state={sortState} onSort={onSort} align="right">
                Out of
              </SortableTh>
              <SortableTh field="entered" state={sortState} onSort={onSort}>
                Scores entered
              </SortableTh>
              <Th>
                <span className="sr-only">Score sheet</span>
              </Th>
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
              onClick={() => router.push(`/exams/assessments/${r.id}`)}
            >
              {perms.canDelete && (
                <Td>
                  <input
                    type="checkbox"
                    checked={selected.has(r.id)}
                    disabled={r.locked}
                    title={r.locked ? "Term reports are published: reopen them first." : undefined}
                    onChange={() => toggleOne(r.id)}
                    onClick={(e) => e.stopPropagation()}
                    aria-label={`Select ${r.name}, ${r.school_class.name} ${r.subject.name}`}
                    className="size-3.5 cursor-pointer disabled:cursor-not-allowed"
                  />
                </Td>
              )}
              <Td className="whitespace-nowrap">
                {r.date ? formatDate(r.date) : <span className="text-muted-foreground">—</span>}
              </Td>
              <Td className="max-w-[16rem]">
                <div className="flex items-center gap-1.5">
                  <span className="truncate font-medium" title={r.name}>
                    {r.name}
                  </span>
                  {r.locked && (
                    <span title="Term reports are published: read-only until they are reopened.">
                      <Lock className="size-3.5 shrink-0 text-muted-foreground" aria-label="Locked" />
                    </span>
                  )}
                </div>
              </Td>
              <Td className="max-w-[10rem] truncate" title={r.school_class.name}>
                {r.school_class.name}
              </Td>
              <Td className="max-w-[12rem] truncate" title={r.subject.name}>
                {r.subject.name}
              </Td>
              <Td className="max-w-[12rem] truncate" title={`${r.term.name} · ${r.academic_year.name}`}>
                {r.term.name}
              </Td>
              <Td className="max-w-[12rem]">
                <div className="flex flex-col">
                  <span className="truncate" title={r.type.name}>
                    {r.type.name}
                  </span>
                  <span className="text-xs text-muted-foreground">
                    {COMPONENT_LABELS[r.component]}
                  </span>
                </div>
              </Td>
              <Td align="right" className="tabular-nums">{formatMark(r.max_marks)}</Td>
              <Td>
                <ProgressCell entered={r.scores_entered} expected={r.scores_expected} />
              </Td>
              <Td>
                <Link
                  href={sheetHref(r.class_subject_id, r.term.id)}
                  onClick={(e) => e.stopPropagation()}
                  className="whitespace-nowrap text-[13px] text-primary hover:underline"
                >
                  {r.can_edit && !r.locked ? "Enter scores" : "Scores"}
                </Link>
              </Td>
              {perms.canDelete && (
                <Td align="right">
                  <button
                    type="button"
                    aria-label={`Delete ${r.name}, ${r.school_class.name} ${r.subject.name}`}
                    title={
                      r.locked
                        ? "Term reports are published: reopen them to delete this assessment."
                        : "Delete assessment"
                    }
                    disabled={r.locked}
                    onClick={(e) => {
                      e.stopPropagation();
                      rowMutation.reset();
                      setRowToDelete(r);
                    }}
                    className="rounded p-1 text-muted-foreground hover:bg-destructive/10 hover:text-destructive disabled:cursor-not-allowed disabled:opacity-40"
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
                    ? "Loading assessments…"
                    : filtered
                      ? "No assessments match these filters."
                      : "No assessments have been set yet."}
                </span>
              </Td>
            </Tr>
          )}
        </ListTable>
      </ListPage>

      <ConfirmDialog
        open={confirmOpen}
        title={`Delete ${selected.size} assessment${selected.size === 1 ? "" : "s"}?`}
        message={
          <>
            This permanently removes {selected.size === 1 ? "the assessment" : "these assessments"}{" "}
            and every score entered on {selected.size === 1 ? "it" : "them"}. Students&apos;
            results change to match.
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
        title="Delete this assessment?"
        message={
          rowToDelete ? (
            <>
              <strong>{rowToDelete.name}</strong> ({rowToDelete.school_class.name},{" "}
              {rowToDelete.subject.name}, {rowToDelete.term.name}) is removed for good with its{" "}
              {rowToDelete.scores_entered} score{rowToDelete.scores_entered === 1 ? "" : "s"}.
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

export function AssessmentListContent() {
  return (
    <PermissionGate appId="exams" action="read" fallback={<AccessDenied />}>
      <AssessmentListInner />
    </PermissionGate>
  );
}
