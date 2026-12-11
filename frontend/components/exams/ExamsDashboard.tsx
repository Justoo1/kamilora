"use client";

/**
 * Exams home for a term (the current one unless another is picked): how far
 * score entry has got in every class, which classes' term reports are
 * published, and, for a teacher, their own class subjects with a link
 * straight to each score sheet.
 *
 * Tiles are `attendance/StatTile` (loading shows a number-sized bar, never
 * "—"; nothing entered yet shows zeros, CB-30).
 */

import { useMemo } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useQuery } from "@tanstack/react-query";
import { ClipboardList, FileText, Lock, School, Table2 } from "lucide-react";

import { StatTile } from "@/components/attendance/StatTile";
import { AccessDenied } from "@/components/shared/AccessDenied";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { SearchableSelect } from "@/components/shared/SearchableSelect";
import { ListTable, PageHeader, StatusPill, Td, Th, Tr } from "@/components/erp";
import { useSettings } from "@/context/settings-context";
import { formErrorFrom } from "@/lib/api-errors";
import {
  REPORT_STATUS_LABELS,
  getDashboard,
  progressPercent,
  type DashboardSubject,
} from "@/lib/exams";
import { queryKeys } from "@/lib/query-keys";
import { fetchAcademicYears, termOptions } from "@/lib/school";
import { useUrlFilters } from "@/lib/use-url-filters";
import { cn } from "@/lib/utils";

/** `term`: "" = the current term (the server's default). */
const FILTER_DEFAULTS = { term: "" };

/** A thin bar with "12 / 30" beside it. */
export function ProgressCell({ entered, expected }: { entered: number; expected: number }) {
  const pct = progressPercent(entered, expected);
  return (
    <div className="flex items-center gap-2">
      <div
        className="h-1.5 w-24 overflow-hidden rounded-full bg-muted"
        role="progressbar"
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={pct}
        aria-label={`${entered} of ${expected} scores entered`}
      >
        <div
          className={cn("h-full rounded-full", pct >= 100 ? "bg-emerald-500" : "bg-primary")}
          style={{ width: `${pct}%` }}
        />
      </div>
      <span className="whitespace-nowrap text-[13px] tabular-nums text-muted-foreground">
        {entered} / {expected}
      </span>
    </div>
  );
}

function MySubjectCard({ subject, termId }: { subject: DashboardSubject; termId: string }) {
  const href = `/exams/scores?class_subject_id=${subject.class_subject_id}&term_id=${termId}`;
  return (
    <Link
      href={href}
      className="flex h-full flex-col gap-2 rounded-xl border border-border bg-card px-4 py-3 shadow-sm hover:border-primary/40 hover:bg-muted/30"
    >
      <div className="flex items-start justify-between gap-2">
        <p className="min-w-0 truncate text-sm font-medium text-foreground" title={subject.name}>
          {subject.name}
        </p>
        {subject.locked && (
          <span title="Term reports are published: scores are read-only until they are reopened.">
            <StatusPill tone="neutral">
              <Lock className="mr-1 inline size-3" aria-hidden="true" />
              Locked
            </StatusPill>
          </span>
        )}
      </div>
      <p className="text-xs text-muted-foreground">
        {subject.assessments} assessment{subject.assessments === 1 ? "" : "s"}
      </p>
      <ProgressCell entered={subject.scores_entered} expected={subject.scores_expected} />
    </Link>
  );
}

function ExamsDashboardInner() {
  const router = useRouter();
  const { formatDate } = useSettings();
  const { filters, setFilters } = useUrlFilters(FILTER_DEFAULTS);

  const { data: years } = useQuery({
    queryKey: queryKeys.school.years(),
    queryFn: fetchAcademicYears,
  });
  const termOpts = useMemo(() => termOptions(years ?? []), [years]);

  const termId = filters.term || undefined;
  const { data, isLoading, error } = useQuery({
    queryKey: queryKeys.exams.dashboard(termId),
    queryFn: () => getDashboard(termId),
  });

  const classes = data?.classes ?? [];
  const totals = classes.reduce(
    (acc, c) => ({
      assessments: acc.assessments + c.assessments,
      entered: acc.entered + c.scores_entered,
      expected: acc.expected + c.scores_expected,
    }),
    { assessments: 0, entered: 0, expected: 0 },
  );
  const loading = isLoading;
  const shownTerm = data?.term?.id ?? "";

  return (
    <div className="flex h-full min-h-0 flex-col">
      <PageHeader
        title="Exams"
        actions={
          <div className="flex flex-wrap items-center gap-2">
            <label htmlFor="exams-dashboard-term" className="sr-only">
              Term
            </label>
            <SearchableSelect
              id="exams-dashboard-term"
              className="w-64"
              value={filters.term || shownTerm}
              onChange={(id) => setFilters({ term: id })}
              options={termOpts}
              placeholder="Current term"
              searchPlaceholder="Search terms…"
            />
          </div>
        }
      />
      <div className="min-h-0 flex-1 overflow-y-auto">
        {error && (
          <div className="border-b border-destructive/30 bg-destructive/5 px-6 py-3 text-sm text-destructive">
            {formErrorFrom(error, "Couldn't load the exams dashboard.")}
          </div>
        )}
        {data && !data.term && (
          <p className="border-b border-border px-6 py-3 text-sm text-muted-foreground">
            There is no current term. Set one under School → Configuration → Academic Years, or
            pick a term above.
          </p>
        )}
        {data?.term && (
          <p className="px-6 pt-5 text-[13px] text-muted-foreground">
            <span className="font-medium text-foreground">{data.term.name}</span>
            {data.academic_year ? ` · ${data.academic_year.name}` : ""}
            {data.term_start && data.term_end
              ? ` · ${formatDate(data.term_start)} – ${formatDate(data.term_end)}`
              : ""}
          </p>
        )}

        <div className="grid gap-4 px-6 pt-4 sm:grid-cols-2 xl:grid-cols-4">
          <StatTile label="Classes" value={classes.length} icon={School} loading={loading} />
          <StatTile
            label="Assessments"
            value={totals.assessments}
            icon={ClipboardList}
            loading={loading}
            href="/exams/assessments"
          />
          <StatTile
            label="Scores entered"
            value={`${progressPercent(totals.entered, totals.expected)}%`}
            hint={`${totals.entered} of ${totals.expected}`}
            icon={Table2}
            tone={totals.expected > 0 && totals.entered >= totals.expected ? "good" : "neutral"}
            loading={loading}
          />
          <StatTile
            label="Term reports published"
            value={`${data?.reports_published ?? 0} / ${data?.reports_total ?? 0}`}
            icon={FileText}
            tone={
              data && data.reports_total > 0 && data.reports_published >= data.reports_total
                ? "good"
                : "neutral"
            }
            loading={loading}
            href="/exams/reports"
          />
        </div>

        {(data?.my_subjects.length ?? 0) > 0 && (
          <section className="px-6 pt-8">
            <h2 className="mb-3 text-sm font-semibold text-foreground">My subjects</h2>
            <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
              {data!.my_subjects.map((s) => (
                <MySubjectCard key={s.class_subject_id} subject={s} termId={shownTerm} />
              ))}
            </div>
          </section>
        )}

        <section className="px-6 py-8">
          <h2 className="mb-3 text-sm font-semibold text-foreground">Classes</h2>
          <div className="overflow-x-auto rounded-xl border border-border bg-card">
            <ListTable
              minWidth="min-w-[760px]"
              head={
                <>
                  <Th>Class</Th>
                  <Th>Grade level</Th>
                  <Th align="right">Subjects</Th>
                  <Th align="right">Assessments</Th>
                  <Th>Scores entered</Th>
                  <Th>Term reports</Th>
                </>
              }
            >
              {classes.map((c) => (
                <Tr
                  key={c.school_class.id}
                  onClick={() =>
                    router.push(`/exams/results?class_id=${c.school_class.id}&term_id=${shownTerm}`)
                  }
                >
                  <Td className="max-w-[14rem] truncate font-medium" title={c.school_class.name}>
                    {c.school_class.name}
                  </Td>
                  <Td className="max-w-[10rem] truncate" title={c.grade_level.name}>
                    {c.grade_level.name}
                  </Td>
                  <Td align="right" className="tabular-nums">{c.subjects}</Td>
                  <Td align="right" className="tabular-nums">{c.assessments}</Td>
                  <Td>
                    <ProgressCell entered={c.scores_entered} expected={c.scores_expected} />
                  </Td>
                  <Td>
                    {c.report_set_id && c.report_status ? (
                      <Link
                        href={`/exams/reports/${c.report_set_id}`}
                        onClick={(e) => e.stopPropagation()}
                        className="hover:underline"
                      >
                        <StatusPill tone={c.report_status === "published" ? "good" : "info"}>
                          {REPORT_STATUS_LABELS[c.report_status]}
                        </StatusPill>
                      </Link>
                    ) : (
                      <span className="text-[13px] text-muted-foreground">Not started</span>
                    )}
                  </Td>
                </Tr>
              ))}
              {classes.length === 0 && (
                <Tr>
                  <Td colSpan={6} align="center">
                    <span className="text-muted-foreground">
                      {loading ? "Loading classes…" : "No classes in this term's academic year."}
                    </span>
                  </Td>
                </Tr>
              )}
            </ListTable>
          </div>
        </section>
      </div>
    </div>
  );
}

export function ExamsDashboard() {
  return (
    <PermissionGate appId="exams" action="read" fallback={<AccessDenied />}>
      <ExamsDashboardInner />
    </PermissionGate>
  );
}
