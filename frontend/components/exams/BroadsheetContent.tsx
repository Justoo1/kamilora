"use client";

/**
 * The class broadsheet: every student against every subject for a term,
 * with the total, average, position and (when the class's grading scale
 * shows one) aggregate (`/exams/results?year=&class_id=&term_id=&sort=`).
 *
 * Once the class's term reports are published the figures are the frozen
 * ones, and the page says so; before that they are live, worked out from the
 * scores as they stand. A blank cell is a subject the student doesn't take.
 */

import { useMemo, useState } from "react";
import Link from "next/link";
import { useQuery } from "@tanstack/react-query";
import { Download, FileText } from "lucide-react";

import { AccessDenied } from "@/components/shared/AccessDenied";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { RecordNotFound } from "@/components/shared/RecordNotFound";
import { SearchableSelect } from "@/components/shared/SearchableSelect";
import { EmptyState, GhostButton, PageHeader, SortableTh, StatusPill } from "@/components/erp";
import { formErrorFrom, isNotFound } from "@/lib/api-errors";
import {
  broadsheetPdf,
  broadsheetXlsx,
  formatMark,
  getBroadsheet,
  ordinal,
  type BroadsheetStudent,
  type SubjectResult,
} from "@/lib/exams";
import { nextSort, sortParam, type SortState } from "@/lib/list-sort";
import { queryKeys } from "@/lib/query-keys";
import { fetchAcademicYears, fetchClassOptions } from "@/lib/school";
import { useUrlFilters } from "@/lib/use-url-filters";
import { cn } from "@/lib/utils";

import { fileSlug, openPdf, saveBlob } from "./files";

/** `year`: "" = the current academic year, else a year's id. `sort`: name,
 *  position or average, "-" first for descending; "" = by position. */
const FILTER_DEFAULTS = { year: "", class_id: "", term_id: "", sort: "" };

function sortStateOf(sort: string): SortState {
  if (!sort) return { sort: "position", dir: "asc" };
  return sort.startsWith("-") ? { sort: sort.slice(1), dir: "desc" } : { sort, dir: "asc" };
}

const byName = (a: BroadsheetStudent, b: BroadsheetStudent) =>
  a.full_name.localeCompare(b.full_name) || a.student_number.localeCompare(b.student_number);

/** Students with no result sort last whichever way the column is turned. */
export function sortStudents(students: BroadsheetStudent[], state: SortState): BroadsheetStudent[] {
  const dir = state.dir === "desc" ? -1 : 1;
  const nullsLast = (a: number | null, b: number | null) =>
    a === null && b === null ? 0 : a === null ? 1 : b === null ? -1 : (a - b) * dir;
  return [...students].sort((a, b) => {
    if (state.sort === "name") return byName(a, b) * dir;
    if (state.sort === "average") return nullsLast(a.average, b.average) || byName(a, b);
    return nullsLast(a.position, b.position) || byName(a, b);
  });
}

function resultTitle(subject: string, r: SubjectResult): string {
  return [
    subject,
    `Class score ${formatMark(r.class_score)}`,
    `Exam score ${formatMark(r.exam_score)}`,
    `Total ${formatMark(r.total)}`,
    r.grade ? `Grade ${r.grade}${r.interpretation ? ` (${r.interpretation})` : ""}` : null,
    `Position ${ordinal(r.position)}`,
    r.missing > 0 ? `${r.missing} score${r.missing === 1 ? "" : "s"} not entered` : null,
  ]
    .filter(Boolean)
    .join(" · ");
}

function BroadsheetInner() {
  const { filters, setFilters } = useUrlFilters(FILTER_DEFAULTS);
  const [busy, setBusy] = useState<"pdf" | "xlsx" | null>(null);
  const [fileError, setFileError] = useState<string | null>(null);

  const { data: years } = useQuery({
    queryKey: queryKeys.school.years(),
    queryFn: fetchAcademicYears,
  });
  const currentYear = years?.find((y) => y.is_current) ?? null;
  const yearId = filters.year || currentYear?.id || years?.[0]?.id || "";
  const year = years?.find((y) => y.id === yearId);
  const yearOptions = useMemo(
    () =>
      (years ?? []).map((y) => ({ value: y.id, label: `${y.name}${y.is_current ? " (current)" : ""}` })),
    [years],
  );
  const termOpts = useMemo(
    () =>
      (year?.terms ?? []).map((t) => ({ value: t.id, label: `${t.name}${t.is_current ? " (current)" : ""}` })),
    [year],
  );
  const termId =
    filters.term_id ||
    year?.terms.find((t) => t.is_current)?.id ||
    year?.terms[0]?.id ||
    "";

  const { data: classes } = useQuery({
    queryKey: queryKeys.school.classes.options({ academic_year_id: yearId, limit: 200 }),
    queryFn: () => fetchClassOptions({ academic_year_id: yearId, limit: 200 }),
    enabled: Boolean(yearId),
  });

  const key = { class_id: filters.class_id, term_id: termId };
  const { data, isLoading, error } = useQuery({
    queryKey: queryKeys.exams.broadsheet(key.class_id, key.term_id),
    queryFn: () => getBroadsheet(key),
    enabled: Boolean(key.class_id && key.term_id),
    retry: (count, err) => !isNotFound(err) && count < 2,
  });

  const classOptions = useMemo(() => {
    const opts = (classes ?? []).map((c) => ({ value: c.id, label: c.name }));
    if (data && !opts.some((o) => o.value === data.school_class.id))
      opts.unshift({ value: data.school_class.id, label: data.school_class.name });
    return opts;
  }, [classes, data]);

  const sortState = sortStateOf(filters.sort);
  const onSort = (field: string) => {
    const next = nextSort(sortState, field);
    const value = sortParam(next.sort, next.dir) ?? "";
    setFilters({ sort: value === "position" ? "" : value });
  };
  const students = useMemo(() => sortStudents(data?.students ?? [], sortState), [data, sortState]);

  const download = async (kind: "pdf" | "xlsx") => {
    if (!data) return;
    setBusy(kind);
    setFileError(null);
    try {
      if (kind === "pdf") await openPdf(() => broadsheetPdf(key));
      else
        saveBlob(
          await broadsheetXlsx(key),
          `${fileSlug(data.school_class.name, data.term.name, data.academic_year.name)}-broadsheet.xlsx`,
        );
    } catch (err) {
      setFileError(formErrorFrom(err, `Couldn't create the ${kind === "pdf" ? "PDF" : "spreadsheet"}.`));
    } finally {
      setBusy(null);
    }
  };

  const noData = !data ? "Pick a class and term first" : undefined;

  return (
    <div className="flex h-full min-h-0 flex-col">
      <PageHeader
        crumbs={[{ label: "Exams", href: "/exams" }]}
        title={data ? `Broadsheet · ${data.school_class.name}` : "Results"}
        status={
          data ? (
            data.published ? (
              <StatusPill tone="good">Published figures</StatusPill>
            ) : (
              <StatusPill tone="neutral">Live — not published</StatusPill>
            )
          ) : undefined
        }
        actions={
          <div className="flex flex-wrap items-center gap-2">
            <GhostButton onClick={() => void download("pdf")} disabled={!data || busy !== null} title={noData}>
              <FileText className="size-3.5" aria-hidden="true" />
              {busy === "pdf" ? "Preparing PDF…" : "PDF"}
            </GhostButton>
            <GhostButton onClick={() => void download("xlsx")} disabled={!data || busy !== null} title={noData}>
              <Download className="size-3.5" aria-hidden="true" />
              {busy === "xlsx" ? "Exporting…" : "XLSX"}
            </GhostButton>
          </div>
        }
      />
      <div className="flex shrink-0 flex-wrap items-end gap-3 border-b border-border bg-card px-6 py-3">
        <div className="flex w-full flex-col gap-1 sm:w-48">
          <label htmlFor="results-year" className="text-[13px] text-foreground">
            Academic year
          </label>
          <SearchableSelect
            id="results-year"
            value={yearId}
            onChange={(id) =>
              setFilters({ year: id === currentYear?.id ? "" : id, class_id: "", term_id: "" })
            }
            options={yearOptions}
            placeholder="Pick a year"
            searchPlaceholder="Search years…"
          />
        </div>
        <div className="flex w-full flex-col gap-1 sm:w-64">
          <label htmlFor="results-class" className="text-[13px] text-foreground">
            Class
          </label>
          <SearchableSelect
            id="results-class"
            value={filters.class_id}
            onChange={(id) => setFilters({ class_id: id })}
            options={classOptions}
            placeholder="Pick a class"
            searchPlaceholder="Search classes…"
          />
        </div>
        <div className="flex w-full flex-col gap-1 sm:w-56">
          <label htmlFor="results-term" className="text-[13px] text-foreground">
            Term
          </label>
          <SearchableSelect
            id="results-term"
            value={termId}
            onChange={(id) => setFilters({ term_id: id })}
            options={termOpts}
            placeholder={year && year.terms.length === 0 ? "This year has no terms" : "Pick a term"}
            searchPlaceholder="Search terms…"
          />
        </div>
      </div>

      <div className="min-h-0 flex-1 space-y-4 overflow-y-auto p-6">
        {fileError && (
          <div role="alert" className="rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
            {fileError}
          </div>
        )}
        {!filters.class_id ? (
          <EmptyState title="Pick a class and a term to see its broadsheet." />
        ) : isNotFound(error) ? (
          <RecordNotFound listHref="/exams/results" listLabel="Results" what="class or term" />
        ) : error && !data ? (
          <div className="rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
            {formErrorFrom(error, "Couldn't load the broadsheet.")}
          </div>
        ) : isLoading || !data ? (
          <div className="h-8 w-64 animate-pulse rounded bg-muted/40" />
        ) : (
          <>
            <div className="flex flex-wrap gap-x-5 gap-y-1 text-sm text-muted-foreground">
              <span>
                <span className="font-medium text-foreground">{data.term.name}</span>, {data.academic_year.name}
              </span>
              <span>{data.grade_level.name}</span>
              <span>
                Class score {data.class_score_weight}% · Exam score {data.exam_weight}% · Pass mark{" "}
                {formatMark(data.pass_mark)}
              </span>
              <span>{data.scale ? `Graded on ${data.scale.name}` : "No grading scale"}</span>
              {data.report_set_id && (
                <Link
                  href={`/exams/reports/${data.report_set_id}`}
                  className="text-primary underline-offset-2 hover:underline"
                >
                  Term reports
                </Link>
              )}
            </div>
            {data.missing_scores > 0 && !data.published && (
              <div
                role="status"
                className="rounded-lg border border-amber-500/30 bg-amber-500/5 px-4 py-3 text-sm text-amber-800 dark:text-amber-300"
              >
                {data.missing_scores} score{data.missing_scores === 1 ? " is" : "s are"} not entered yet, so
                these results are not final.{" "}
                <Link
                  href={`/exams/scores?term_id=${data.term.id}`}
                  className="font-medium underline underline-offset-2"
                >
                  Open the score sheets
                </Link>
              </div>
            )}

            {data.subjects.length === 0 ? (
              <EmptyState title={`${data.school_class.name} has no subjects.`} hint="Add them on the class page in School." />
            ) : (
              <div className="overflow-x-auto rounded-xl border border-border bg-card">
                <table className="w-full min-w-[720px] border-separate border-spacing-0 text-sm">
                  <thead className="bg-muted/40">
                    <tr>
                      <SortableTh
                        field="name"
                        state={sortState}
                        onSort={onSort}
                        className="sticky left-0 z-10 border-b border-border bg-muted"
                      >
                        Student
                      </SortableTh>
                      {data.subjects.map((s) => (
                        <th
                          key={s.class_subject_id}
                          className="border-b border-border px-2 py-2.5 text-center text-[12px] font-normal text-muted-foreground"
                          title={`${s.subject.name}${s.is_elective ? " (elective)" : ""}`}
                        >
                          <Link
                            href={`/exams/scores?term_id=${data.term.id}&class_subject_id=${s.class_subject_id}`}
                            className="text-foreground underline-offset-2 hover:underline"
                          >
                            {s.code}
                          </Link>
                          {s.is_elective && <span className="block text-[10px]">elective</span>}
                        </th>
                      ))}
                      <th className="border-b border-l border-border px-2 py-2.5 text-right text-[13px] font-normal text-muted-foreground">
                        Total
                      </th>
                      <SortableTh field="average" state={sortState} onSort={onSort} align="right" className="border-b border-border">
                        Average
                      </SortableTh>
                      <SortableTh field="position" state={sortState} onSort={onSort} align="right" className="border-b border-border">
                        Position
                      </SortableTh>
                      {data.show_aggregate && (
                        <th className="border-b border-border px-2 py-2.5 text-right text-[13px] font-normal text-muted-foreground">
                          Aggregate
                        </th>
                      )}
                    </tr>
                  </thead>
                  <tbody>
                    {students.map((st) => (
                      <tr key={st.id} data-testid={`student-${st.id}`} className="hover:bg-muted/40">
                        <td className="sticky left-0 z-10 max-w-[14rem] border-b border-border bg-card px-4 py-2">
                          <Link
                            href={`/exams/students/${st.id}?academic_year_id=${data.academic_year.id}`}
                            className="block truncate font-medium text-primary underline-offset-2 hover:underline"
                            title={st.full_name}
                          >
                            {st.full_name}
                          </Link>
                          <span className="font-mono text-[11px] text-muted-foreground">{st.student_number}</span>
                        </td>
                        {data.subjects.map((s) => {
                          const r = st.subjects[s.class_subject_id];
                          return (
                            <td
                              key={s.class_subject_id}
                              className="border-b border-border px-2 py-2 text-center tabular-nums"
                              title={r ? resultTitle(s.subject.name, r) : `Doesn't take ${s.subject.name}`}
                            >
                              {r ? (
                                <>
                                  <span className={cn(r.missing > 0 && "text-amber-700 dark:text-amber-400")}>
                                    {formatMark(r.total)}
                                  </span>
                                  {r.grade && <span className="block text-[11px] text-muted-foreground">{r.grade}</span>}
                                </>
                              ) : (
                                <span className="text-muted-foreground/50">·</span>
                              )}
                            </td>
                          );
                        })}
                        <td className="border-b border-l border-border px-2 py-2 text-right tabular-nums">
                          {formatMark(st.total)}
                        </td>
                        <td className="border-b border-border px-4 py-2 text-right font-medium tabular-nums">
                          {formatMark(st.average)}
                        </td>
                        <td className="border-b border-border px-4 py-2 text-right tabular-nums">
                          {ordinal(st.position)}
                        </td>
                        {data.show_aggregate && (
                          <td
                            className="border-b border-border px-2 py-2 text-right tabular-nums"
                            title={st.aggregate_note ?? undefined}
                          >
                            {st.aggregate ?? <span className="text-muted-foreground">—</span>}
                          </td>
                        )}
                      </tr>
                    ))}
                    {students.length === 0 && (
                      <tr>
                        <td
                          colSpan={data.subjects.length + (data.show_aggregate ? 5 : 4)}
                          className="px-4 py-6 text-center text-muted-foreground"
                        >
                          There were no students in {data.school_class.name} this term.
                        </td>
                      </tr>
                    )}
                  </tbody>
                </table>
              </div>
            )}
            <p className="text-xs text-muted-foreground">
              Each cell is the subject total out of 100 with its grade; hover for the class and exam scores and
              the subject position. Average and position count only the subjects the student takes.
            </p>
          </>
        )}
      </div>
    </div>
  );
}

export function BroadsheetContent() {
  return (
    <PermissionGate appId="exams" action="read" fallback={<AccessDenied />}>
      <BroadsheetInner />
    </PermissionGate>
  );
}
