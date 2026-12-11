"use client";

/**
 * One student's attendance for an academic year: counts and rate per term,
 * then every day they were not marked present (newest first), each linking
 * to that day's register.
 *
 * Self-contained so it can sit both on `/attendance/students/[id]` and as an
 * "Attendance" tab on the school's student page. The year is the caller's
 * to keep when it wants it in the URL (`yearId` + `onYearChange`); left out,
 * the panel keeps it itself. Empty = the current year (the server's default).
 *
 * Needs `attendance:read`; without it the panel says so instead of erroring.
 */

import { useMemo, useState } from "react";
import Link from "next/link";
import { useQuery } from "@tanstack/react-query";

import { SearchableSelect } from "@/components/shared/SearchableSelect";
import { ListTable, StatusPill, Td, Th, Tr } from "@/components/erp";
import { useSettings } from "@/context/settings-context";
import { formErrorFrom, isNotFound } from "@/lib/api-errors";
import {
  ATTENDANCE_STATUS_LABELS,
  ATTENDANCE_STATUS_TONE,
  fetchStudentSummary,
  formatRate,
  takeHref,
} from "@/lib/attendance";
import { queryKeys } from "@/lib/query-keys";
import { fetchAcademicYears } from "@/lib/school";
import { useAppPermissions } from "@/lib/use-app-permissions";

export function StudentAttendancePanel({
  studentId,
  yearId,
  onYearChange,
}: {
  studentId: string;
  /** Controlled year ("" = current). Leave out to let the panel keep it. */
  yearId?: string;
  onYearChange?: (yearId: string) => void;
}) {
  const perms = useAppPermissions("attendance");
  const [ownYear, setOwnYear] = useState("");
  const year = yearId ?? ownYear;
  const setYear = onYearChange ?? setOwnYear;
  const { formatDate } = useSettings();

  const { data: years } = useQuery({
    queryKey: queryKeys.school.years(),
    queryFn: fetchAcademicYears,
    enabled: perms.canRead,
  });
  const yearOptions = useMemo(
    () =>
      (years ?? []).map((y) => ({
        value: y.id,
        label: y.is_current ? `${y.name} (current)` : y.name,
      })),
    [years],
  );

  const params = { student_id: studentId, academic_year_id: year || undefined };
  const { data, isLoading, error } = useQuery({
    queryKey: queryKeys.attendance.studentSummary(params),
    queryFn: () => fetchStudentSummary(params),
    enabled: perms.canRead,
    retry: (count, err) => !isNotFound(err) && count < 2,
  });

  if (!perms.canRead) {
    return (
      <p className="text-sm text-muted-foreground">
        You don&apos;t have access to attendance records.
      </p>
    );
  }

  const totals = data?.counts;

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-end gap-3">
        <div className="flex w-full flex-col gap-1 sm:w-64">
          <label htmlFor={`att-year-${studentId}`} className="text-[13px] text-foreground">
            Academic year
          </label>
          <SearchableSelect
            id={`att-year-${studentId}`}
            value={year || data?.academic_year.id || ""}
            onChange={setYear}
            options={yearOptions}
            placeholder="Current year"
            searchPlaceholder="Search years…"
          />
        </div>
        {data && (
          <p className="pb-2 text-sm text-muted-foreground">
            Attendance rate{" "}
            <span className="font-semibold tabular-nums text-foreground">{formatRate(data.rate)}</span>
          </p>
        )}
      </div>

      {error && !data ? (
        <div className="rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
          {formErrorFrom(error, "Couldn't load this student's attendance.")}
        </div>
      ) : (
        <>
          <div className="overflow-x-auto rounded-lg border border-border">
            <ListTable
              minWidth="min-w-[640px]"
              head={
                <>
                  <Th>Term</Th>
                  <Th align="right">Present</Th>
                  <Th align="right">Absent</Th>
                  <Th align="right">Late</Th>
                  <Th align="right">Excused</Th>
                  <Th align="right">Marked</Th>
                  <Th align="right">Rate</Th>
                </>
              }
            >
              {(data?.terms ?? []).map((t) => (
                <Tr key={t.term.id}>
                  <Td className="max-w-[14rem] truncate" title={t.term.name}>
                    {t.term.name}
                  </Td>
                  <Td align="right" className="tabular-nums">{t.counts.present}</Td>
                  <Td align="right" className="tabular-nums">{t.counts.absent}</Td>
                  <Td align="right" className="tabular-nums">{t.counts.late}</Td>
                  <Td align="right" className="tabular-nums">{t.counts.excused}</Td>
                  <Td align="right" className="tabular-nums">{t.counts.total}</Td>
                  <Td align="right" className="tabular-nums">{formatRate(t.rate)}</Td>
                </Tr>
              ))}
              {data && totals && (
                <Tr className="font-medium">
                  <Td>Year</Td>
                  <Td align="right" className="tabular-nums">{totals.present}</Td>
                  <Td align="right" className="tabular-nums">{totals.absent}</Td>
                  <Td align="right" className="tabular-nums">{totals.late}</Td>
                  <Td align="right" className="tabular-nums">{totals.excused}</Td>
                  <Td align="right" className="tabular-nums">{totals.total}</Td>
                  <Td align="right" className="tabular-nums">{formatRate(data.rate)}</Td>
                </Tr>
              )}
              {isLoading && (
                <Tr>
                  <Td colSpan={7} align="center">
                    <span className="text-muted-foreground">Loading…</span>
                  </Td>
                </Tr>
              )}
            </ListTable>
          </div>

          <div>
            <h3 className="mb-2 text-sm font-semibold text-foreground">
              Days not present ({data?.days.length ?? 0})
            </h3>
            <div className="overflow-x-auto rounded-lg border border-border">
              <ListTable
                minWidth="min-w-[640px]"
                head={
                  <>
                    <Th>Date</Th>
                    <Th>Class</Th>
                    <Th>Status</Th>
                    <Th align="right">Minutes late</Th>
                    <Th>Reason</Th>
                  </>
                }
              >
                {(data?.days ?? []).map((d) => (
                  <Tr key={`${d.register_id}`}>
                    <Td className="whitespace-nowrap">
                      <Link
                        href={takeHref(d.class_id, d.date)}
                        className="text-primary underline-offset-2 hover:underline"
                      >
                        {formatDate(d.date)}
                      </Link>
                    </Td>
                    <Td className="max-w-[12rem] truncate" title={d.class_name}>
                      {d.class_name}
                    </Td>
                    <Td>
                      <StatusPill tone={ATTENDANCE_STATUS_TONE[d.status]}>
                        {ATTENDANCE_STATUS_LABELS[d.status]}
                      </StatusPill>
                    </Td>
                    <Td align="right" className="tabular-nums">
                      {d.minutes_late ?? <span className="text-muted-foreground">—</span>}
                    </Td>
                    <Td className="max-w-[20rem] truncate" title={d.reason ?? undefined}>
                      {d.reason ?? <span className="text-muted-foreground">—</span>}
                    </Td>
                  </Tr>
                ))}
                {data && data.days.length === 0 && (
                  <Tr>
                    <Td colSpan={5} align="center">
                      <span className="text-muted-foreground">
                        {data.counts.total === 0
                          ? `Not marked on any register in ${data.academic_year.name} yet.`
                          : `Present on every register taken in ${data.academic_year.name}.`}
                      </span>
                    </Td>
                  </Tr>
                )}
              </ListTable>
            </div>
          </div>
        </>
      )}
    </div>
  );
}
