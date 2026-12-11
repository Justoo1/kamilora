"use client";

/**
 * One student's results for an academic year, a table per term: each
 * subject's class score, exam score, total, grade and position, then the
 * average, position in the class and aggregate, with the term report's
 * status and a link to it.
 *
 * Self-contained so it can sit both on `/exams/students/[id]` and as an
 * "Exams" tab on the school's student page. The year is the caller's to
 * keep when it wants it in the URL (`yearId` + `onYearChange`). Empty = the
 * server's default (the year of the student's latest class).
 *
 * Needs `exams:read`; without it the panel says so instead of erroring.
 */

import { useMemo, useState } from "react";
import Link from "next/link";
import { useQuery } from "@tanstack/react-query";

import { SearchableSelect } from "@/components/shared/SearchableSelect";
import { ListTable, StatusPill, Td, Th, Tr } from "@/components/erp";
import { formErrorFrom, isNotFound } from "@/lib/api-errors";
import {
  REPORT_STATUS_LABELS,
  REPORT_STATUS_TONE,
  formatMark,
  getStudentResults,
  ordinal,
  type StudentTermResult,
} from "@/lib/exams";
import { queryKeys } from "@/lib/query-keys";
import { fetchAcademicYears } from "@/lib/school";
import { useAppPermissions } from "@/lib/use-app-permissions";

/** "3rd of 40", or "—" before there is a position. */
export function positionOf(position: number | null, outOf: number): string {
  return position === null ? "—" : `${ordinal(position)} of ${outOf}`;
}

export function StudentResultsPanel({
  studentId,
  yearId,
  onYearChange,
}: {
  studentId: string;
  /** Controlled year ("" = the server's default). Leave out to let the panel keep it. */
  yearId?: string;
  onYearChange?: (yearId: string) => void;
}) {
  const perms = useAppPermissions("exams");
  const [ownYear, setOwnYear] = useState("");
  const year = yearId ?? ownYear;
  const setYear = onYearChange ?? setOwnYear;

  const { data: years } = useQuery({
    queryKey: queryKeys.school.years(),
    queryFn: fetchAcademicYears,
    enabled: perms.canRead,
  });
  const yearOptions = useMemo(
    () => (years ?? []).map((y) => ({ value: y.id, label: y.is_current ? `${y.name} (current)` : y.name })),
    [years],
  );

  const params = { student_id: studentId, academic_year_id: year || undefined };
  const { data, isLoading, error } = useQuery({
    queryKey: queryKeys.exams.studentResults(params),
    queryFn: () => getStudentResults(params),
    enabled: perms.canRead,
    retry: (count, err) => !isNotFound(err) && count < 2,
  });

  if (!perms.canRead) {
    return <p className="text-sm text-muted-foreground">You don&apos;t have access to exam results.</p>;
  }

  return (
    <div className="space-y-5">
      <div className="flex w-full flex-col gap-1 sm:w-64">
        <label htmlFor={`exm-year-${studentId}`} className="text-[13px] text-foreground">
          Academic year
        </label>
        <SearchableSelect
          id={`exm-year-${studentId}`}
          value={year || data?.academic_year?.id || ""}
          onChange={setYear}
          options={yearOptions}
          placeholder="Latest year"
          searchPlaceholder="Search years…"
        />
      </div>

      {error && !data ? (
        <div className="rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
          {formErrorFrom(error, "Couldn't load this student's results.")}
        </div>
      ) : isLoading || !data ? (
        <p className="text-sm text-muted-foreground">Loading…</p>
      ) : data.terms.length === 0 ? (
        <p className="text-sm text-muted-foreground">
          {data.academic_year
            ? `No results in ${data.academic_year.name} yet.`
            : "This student has not been in a class yet, so there are no results."}
        </p>
      ) : (
        data.terms.map((t) => <TermResults key={t.term.id} term={t} />)
      )}
    </div>
  );
}

function TermResults({ term }: { term: StudentTermResult }) {
  const showAggregate = term.aggregate !== null;
  return (
    <section data-testid={`term-${term.term.id}`}>
      <div className="mb-2 flex flex-wrap items-center gap-x-4 gap-y-1">
        <h3 className="text-sm font-semibold text-foreground">
          {term.term.name} · {term.school_class.name}
        </h3>
        <span className="text-sm text-muted-foreground">
          Average <span className="font-medium tabular-nums text-foreground">{formatMark(term.average)}</span>
        </span>
        <span className="text-sm text-muted-foreground">
          Position{" "}
          <span className="font-medium tabular-nums text-foreground">{positionOf(term.position, term.out_of)}</span>
        </span>
        {showAggregate && (
          <span className="text-sm text-muted-foreground">
            Aggregate <span className="font-medium tabular-nums text-foreground">{term.aggregate}</span>
          </span>
        )}
        {term.report_status ? (
          <StatusPill tone={REPORT_STATUS_TONE[term.report_status]}>
            Report {REPORT_STATUS_LABELS[term.report_status].toLowerCase()}
          </StatusPill>
        ) : (
          <StatusPill tone="neutral">No term report</StatusPill>
        )}
        {term.report_set_id && (
          <Link
            href={`/exams/reports/${term.report_set_id}`}
            className="text-sm text-primary underline-offset-2 hover:underline"
          >
            Open term reports
          </Link>
        )}
      </div>
      <div className="overflow-x-auto rounded-lg border border-border">
        <ListTable
          minWidth="min-w-[640px]"
          head={
            <>
              <Th>Subject</Th>
              <Th align="right">Class score</Th>
              <Th align="right">Exam score</Th>
              <Th align="right">Total</Th>
              <Th>Grade</Th>
              <Th align="right">Position</Th>
            </>
          }
        >
          {term.subjects.map((s) => (
            <Tr key={s.subject.id}>
              <Td className="max-w-[16rem] truncate" title={s.subject.name}>
                {s.subject.name}
                {s.result.missing > 0 && (
                  <span className="ml-2 text-xs text-amber-700 dark:text-amber-400">
                    {s.result.missing} not entered
                  </span>
                )}
              </Td>
              <Td align="right" className="tabular-nums">{formatMark(s.result.class_score)}</Td>
              <Td align="right" className="tabular-nums">{formatMark(s.result.exam_score)}</Td>
              <Td align="right" className="font-medium tabular-nums">{formatMark(s.result.total)}</Td>
              <Td title={s.result.interpretation ?? undefined}>{s.result.grade ?? "—"}</Td>
              <Td align="right" className="tabular-nums">{ordinal(s.result.position)}</Td>
            </Tr>
          ))}
          {term.subjects.length === 0 && (
            <Tr>
              <Td colSpan={6} align="center">
                <span className="text-muted-foreground">No subjects in this term.</span>
              </Td>
            </Tr>
          )}
          {term.subjects.length > 0 && (
            <Tr className="font-medium">
              <Td>Total</Td>
              <Td />
              <Td />
              <Td align="right" className="tabular-nums">{formatMark(term.total)}</Td>
              <Td />
              <Td />
            </Tr>
          )}
        </ListTable>
      </div>
    </section>
  );
}
