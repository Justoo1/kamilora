"use client";

/**
 * A class's attendance over one term: totals, then one row per student.
 *
 * `?class_id=&term_id=&sort=` are in the URL; `sort` is the API's own value
 * (`rate`, `-absent`, …) so the link and the request say the same thing.
 * With no term chosen the server picks the running term (else the last one
 * started), and the term picker then shows which one it picked.
 *
 * Students who left the class before the term ended are still listed (their
 * marks count towards the totals) but muted.
 */

import { useMemo, useState } from "react";
import Link from "next/link";
import { useQuery } from "@tanstack/react-query";
import { Clock, FileCheck, Percent, ClipboardList, UserCheck, UserX } from "lucide-react";

import { AccessDenied } from "@/components/shared/AccessDenied";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { RecordNotFound } from "@/components/shared/RecordNotFound";
import { SearchableSelect } from "@/components/shared/SearchableSelect";
import {
  EmptyState,
  GhostButton,
  ListTable,
  PageHeader,
  SortableTh,
  Td,
  Th,
  Tr,
} from "@/components/erp";
import { useSettings } from "@/context/settings-context";
import { formErrorFrom, isNotFound } from "@/lib/api-errors";
import { fetchClassSummary, fetchClassSummaryPdf, formatRate } from "@/lib/attendance";
import { nextSort, sortParam, type SortState } from "@/lib/list-sort";
import { queryKeys } from "@/lib/query-keys";
import { fetchAcademicYears, fetchClassOptions } from "@/lib/school";
import { useUrlFilters } from "@/lib/use-url-filters";
import { cn } from "@/lib/utils";

import { StatTile } from "./StatTile";

/** `year`: "" = the current academic year, "all" = every year, else a year's id. */
const FILTER_DEFAULTS = { year: "", class_id: "", term_id: "", sort: "" };

/** "-rate" → { sort: "rate", dir: "desc" }. */
function sortStateOf(sort: string): SortState {
  return sort.startsWith("-") ? { sort: sort.slice(1), dir: "desc" } : { sort, dir: "asc" };
}

function ClassSummaryInner() {
  const { filters, setFilters } = useUrlFilters(FILTER_DEFAULTS);
  const { formatDate } = useSettings();
  const [pdfPending, setPdfPending] = useState(false);
  const [pdfError, setPdfError] = useState<string | null>(null);

  const { data: years } = useQuery({
    queryKey: queryKeys.school.years(),
    queryFn: fetchAcademicYears,
  });
  const currentYear = years?.find((y) => y.is_current) ?? null;
  // No current year (or "all" picked): every year's classes.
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

  const params = {
    class_id: filters.class_id,
    term_id: filters.term_id || undefined,
    sort: filters.sort || undefined,
  };
  const { data, isLoading, error } = useQuery({
    queryKey: queryKeys.attendance.classSummary(params),
    queryFn: () => fetchClassSummary(params),
    enabled: Boolean(filters.class_id),
    retry: (count, err) => !isNotFound(err) && count < 2,
  });

  const classOptions = useMemo(() => {
    const opts = (classes ?? []).map((c) => ({
      value: c.id,
      label: yearId ? c.name : `${c.name} · ${c.academic_year}`,
    }));
    // A link can open a class of another year: keep it pickable by name.
    if (filters.class_id && data && !opts.some((o) => o.value === filters.class_id))
      opts.unshift({ value: filters.class_id, label: data.class_name });
    return opts;
  }, [classes, yearId, filters.class_id, data]);

  const termOpts = useMemo(
    () =>
      (data?.terms ?? []).map((t) => ({
        value: t.id,
        label: `${t.name} (${formatDate(t.start_date)} – ${formatDate(t.end_date)})`,
      })),
    [data, formatDate],
  );

  const sortState = sortStateOf(filters.sort);
  const onSort = (field: string) => {
    const next = nextSort(sortState, field);
    setFilters({ sort: sortParam(next.sort, next.dir) ?? "" });
  };

  const downloadPdf = async () => {
    setPdfError(null);
    setPdfPending(true);
    // Opened before the request so the browser counts it as the click's own
    // window rather than a popup.
    const win = window.open("", "_blank");
    try {
      const blob = await fetchClassSummaryPdf({
        class_id: filters.class_id,
        term_id: filters.term_id || data?.term.id,
        sort: filters.sort || undefined,
      });
      const url = URL.createObjectURL(blob);
      if (win) win.location.href = url;
      else window.open(url, "_blank", "noopener");
      setTimeout(() => URL.revokeObjectURL(url), 60_000);
    } catch (err) {
      win?.close();
      setPdfError(formErrorFrom(err, "Couldn't create the PDF."));
    } finally {
      setPdfPending(false);
    }
  };

  const loading = isLoading || !data;
  const counts = data?.counts;

  return (
    <div className="flex h-full min-h-0 flex-col">
      <PageHeader
        crumbs={[{ label: "Attendance", href: "/attendance" }]}
        title={data ? `Class summary · ${data.class_name}` : "Class summary"}
        actions={
          <GhostButton
            onClick={downloadPdf}
            disabled={!data || pdfPending}
            title={!filters.class_id ? "Pick a class first" : !data ? "Loading the summary…" : undefined}
          >
            {pdfPending ? "Preparing PDF…" : "Download PDF"}
          </GhostButton>
        }
      />
      <div className="flex shrink-0 flex-wrap items-end gap-3 border-b border-border bg-card px-6 py-3">
        <div className="flex w-full flex-col gap-1 sm:w-48">
          <label htmlFor="summary-year" className="text-[13px] text-foreground">
            Academic year
          </label>
          <SearchableSelect
            id="summary-year"
            value={yearValue}
            onChange={(id) =>
              setFilters({ year: id === currentYear?.id ? "" : id, class_id: "", term_id: "" })
            }
            options={yearOptions}
            placeholder="All years"
            searchPlaceholder="Search years…"
          />
        </div>
        <div className="flex w-full flex-col gap-1 sm:w-72">
          <label htmlFor="summary-class" className="text-[13px] text-foreground">
            Class
          </label>
          <SearchableSelect
            id="summary-class"
            value={filters.class_id}
            onChange={(id) => setFilters({ class_id: id, term_id: "" })}
            options={classOptions}
            placeholder="Pick a class"
            searchPlaceholder="Search classes…"
          />
        </div>
        <div className="flex w-full flex-col gap-1 sm:w-80">
          <label htmlFor="summary-term" className="text-[13px] text-foreground">
            Term
          </label>
          <SearchableSelect
            id="summary-term"
            value={filters.term_id || data?.term.id || ""}
            onChange={(id) => setFilters({ term_id: id })}
            options={termOpts}
            placeholder={filters.class_id ? "Current term" : "Pick a class first"}
            searchPlaceholder="Search terms…"
            disabled={!data}
          />
        </div>
      </div>

      <div className="min-h-0 flex-1 space-y-6 overflow-y-auto p-6">
        {pdfError && (
          <div className="rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
            {pdfError}
          </div>
        )}
        {!filters.class_id ? (
          <EmptyState title="Pick a class to see its attendance for a term." />
        ) : isNotFound(error) ? (
          <RecordNotFound listHref="/attendance/registers" listLabel="Registers" what="class or term" />
        ) : error && !data ? (
          <div className="rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
            {formErrorFrom(error, "Couldn't load the summary.")}
          </div>
        ) : (
          <>
            {data && (
              <p className="text-sm text-muted-foreground">
                <span className="font-medium text-foreground">{data.term.name}</span>,{" "}
                {data.academic_year.name} · {formatDate(data.term.start_date)} –{" "}
                {formatDate(data.term.end_date)}
              </p>
            )}
            <div className="grid grid-cols-2 gap-4 md:grid-cols-3 xl:grid-cols-6">
              <StatTile label="Registers taken" icon={ClipboardList} loading={loading} value={data?.registers_taken ?? 0} />
              <StatTile label="Attendance rate" icon={Percent} tone="good" loading={loading} value={formatRate(data?.rate)} />
              <StatTile label="Present" icon={UserCheck} tone="good" loading={loading} value={counts?.present ?? 0} />
              <StatTile label="Absent" icon={UserX} tone="warn" loading={loading} value={counts?.absent ?? 0} />
              <StatTile label="Late" icon={Clock} tone="info" loading={loading} value={counts?.late ?? 0} />
              <StatTile label="Excused" icon={FileCheck} loading={loading} value={counts?.excused ?? 0} />
            </div>

            <div className="overflow-x-auto rounded-xl border border-border bg-card">
              <ListTable
                minWidth="min-w-[860px]"
                head={
                  <>
                    <Th>Student no.</Th>
                    <SortableTh field="name" state={sortState} onSort={onSort}>
                      Name
                    </SortableTh>
                    <Th align="right">Present</Th>
                    <SortableTh field="absent" state={sortState} onSort={onSort} align="right">
                      Absent
                    </SortableTh>
                    <Th align="right">Late</Th>
                    <Th align="right">Excused</Th>
                    <Th align="right">Marked</Th>
                    <SortableTh field="rate" state={sortState} onSort={onSort} align="right">
                      Rate
                    </SortableTh>
                  </>
                }
              >
                {(data?.students ?? []).map((s) => (
                  <Tr key={s.student_id} className={cn(!s.in_class && "text-muted-foreground")}>
                    <Td className="font-mono text-xs">{s.student_number}</Td>
                    <Td className="max-w-[18rem] truncate" title={s.full_name}>
                      <Link
                        href={`/attendance/students/${s.student_id}?academic_year_id=${data!.academic_year.id}`}
                        className={cn(
                          "underline-offset-2 hover:underline",
                          s.in_class ? "text-primary" : "text-muted-foreground",
                        )}
                      >
                        {s.full_name}
                      </Link>
                      {!s.in_class && <span className="ml-2 text-xs">(left the class)</span>}
                    </Td>
                    <Td align="right" className="tabular-nums">{s.present}</Td>
                    <Td align="right" className="tabular-nums">{s.absent}</Td>
                    <Td align="right" className="tabular-nums">{s.late}</Td>
                    <Td align="right" className="tabular-nums">{s.excused}</Td>
                    <Td align="right" className="tabular-nums">{s.marked}</Td>
                    <Td align="right" className="tabular-nums">{formatRate(s.rate)}</Td>
                  </Tr>
                ))}
                {(data?.students.length ?? 0) === 0 && (
                  <Tr>
                    <Td colSpan={8} align="center">
                      <span className="text-muted-foreground">
                        {loading ? "Loading students…" : "No students were in this class during the term."}
                      </span>
                    </Td>
                  </Tr>
                )}
              </ListTable>
            </div>
          </>
        )}
      </div>
    </div>
  );
}

export function ClassSummaryContent() {
  return (
    <PermissionGate appId="attendance" action="read" fallback={<AccessDenied />}>
      <ClassSummaryInner />
    </PermissionGate>
  );
}
