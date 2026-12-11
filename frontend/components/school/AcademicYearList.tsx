"use client";

/**
 * Academic years. A school has a handful, so the API returns them whole and
 * the headings sort in the browser (`sortRows`). "Set current" and Delete
 * need `configure`; a year with classes can't be deleted (the API says how
 * many, and the dialog shows it).
 */

import { useMemo, useState } from "react";
import Link from "next/link";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { AccessDenied } from "@/components/shared/AccessDenied";
import { ConfirmDialog } from "@/components/shared/ConfirmDialog";
import { PermissionGate } from "@/components/shared/PermissionGate";
import {
  FilterInput,
  ListPage,
  ListTable,
  PrimaryButton,
  SortableTh,
  StatusPill,
  Td,
  Th,
  Tr,
} from "@/components/erp";
import { useSettings } from "@/context/settings-context";
import { formErrorFrom } from "@/lib/api-errors";
import { nextSort, sortRows, type SortDir } from "@/lib/list-sort";
import { queryKeys } from "@/lib/query-keys";
import {
  MAX_LEN,
  YEAR_STATE_LABELS,
  deleteAcademicYear,
  fetchAcademicYears,
  setCurrentYear,
  type AcademicYear,
} from "@/lib/school";
import { toast } from "@/lib/toast";
import { useAppPermissions } from "@/lib/use-app-permissions";
import { useUrlFilters } from "@/lib/use-url-filters";

const FILTER_DEFAULTS = { q: "", sort: "", dir: "asc" as SortDir };

const STATE_TONE = { upcoming: "info", active: "good", completed: "neutral" } as const;
const STATE_ORDER = { upcoming: 0, active: 1, completed: 2 } as const;

function YearListInner() {
  const { filters, setFilters } = useUrlFilters(FILTER_DEFAULTS);
  const { formatDate } = useSettings();
  const queryClient = useQueryClient();
  const canConfigure = useAppPermissions("school").has("configure");
  const [toDelete, setToDelete] = useState<AcademicYear | null>(null);

  const { data: years, error } = useQuery({
    queryKey: queryKeys.school.years(),
    queryFn: fetchAcademicYears,
  });

  const sortState = { sort: filters.sort, dir: filters.dir };
  const rows = useMemo(() => {
    const q = filters.q.trim().toLowerCase();
    const matched = (years ?? []).filter((y) => !q || y.name.toLowerCase().includes(q));
    if (!filters.sort) return matched; // the API's order: newest first
    return sortRows(matched, sortState, {
      name: (y) => y.name,
      start_date: (y) => y.start_date,
      end_date: (y) => y.end_date,
      state: (y) => STATE_ORDER[y.state],
      class_count: (y) => y.class_count,
      student_count: (y) => y.student_count,
    });
    // sortState is derived from filters, which is in the list.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [years, filters.q, filters.sort, filters.dir]);

  const invalidate = () => {
    queryClient.invalidateQueries({ queryKey: queryKeys.school.years() });
    queryClient.invalidateQueries({ queryKey: queryKeys.school.dashboard() });
  };

  const currentMutation = useMutation({
    mutationFn: (id: string) => setCurrentYear(id),
    onSuccess: (year) => {
      invalidate();
      toast(`${year.name} is now the current year`);
    },
    onError: (err) =>
      toast(formErrorFrom(err, "Couldn't change the current year.") ?? "Couldn't change the current year.", "error"),
  });

  const deleteMutation = useMutation({
    mutationFn: (id: string) => deleteAcademicYear(id),
    onSuccess: () => {
      setToDelete(null);
      invalidate();
      toast("Deleted");
    },
  });

  const onSort = (field: string) => setFilters(nextSort(sortState, field));
  const colCount = canConfigure ? 9 : 8;

  return (
    <>
      <ListPage
        title="Academic Years"
        crumbs={[{ label: "School", href: "/school" }]}
        actions={
          <PermissionGate appId="school" action="configure">
            <Link href="/school/config/academic-years/new">
              <PrimaryButton>New Academic Year</PrimaryButton>
            </Link>
          </PermissionGate>
        }
        filters={
          <FilterInput
            type="search"
            placeholder="Search by name…"
            aria-label="Search academic years"
            maxLength={MAX_LEN.search}
            value={filters.q}
            onChange={(e) => setFilters({ q: e.target.value })}
          />
        }
      >
        {error && (
          <div className="border-b border-destructive/30 bg-destructive/5 px-6 py-3 text-sm text-destructive">
            {formErrorFrom(error, "Couldn't load the academic years.")}
          </div>
        )}
        <ListTable
          minWidth="min-w-[960px]"
          head={
            <>
              <SortableTh field="name" state={sortState} onSort={onSort}>Name</SortableTh>
              <SortableTh field="start_date" state={sortState} onSort={onSort}>Start</SortableTh>
              <SortableTh field="end_date" state={sortState} onSort={onSort}>End</SortableTh>
              <Th align="right">Terms</Th>
              <SortableTh field="state" state={sortState} onSort={onSort}>State</SortableTh>
              <Th>Current</Th>
              <SortableTh field="class_count" state={sortState} onSort={onSort} align="right">
                Classes
              </SortableTh>
              <SortableTh field="student_count" state={sortState} onSort={onSort} align="right">
                Students
              </SortableTh>
              {canConfigure && <Th className="w-0"><span className="sr-only">Actions</span></Th>}
            </>
          }
        >
          {rows.map((y) => (
            <Tr key={y.id}>
              <Td className="max-w-[14rem] truncate" title={y.name}>
                <Link
                  href={`/school/config/academic-years/${y.id}`}
                  className="text-primary underline-offset-2 hover:underline"
                >
                  {y.name}
                </Link>
              </Td>
              <Td className="whitespace-nowrap">{formatDate(y.start_date)}</Td>
              <Td className="whitespace-nowrap">{formatDate(y.end_date)}</Td>
              <Td align="right" className="tabular-nums">{y.terms.length}</Td>
              <Td>
                <StatusPill tone={STATE_TONE[y.state]}>{YEAR_STATE_LABELS[y.state]}</StatusPill>
              </Td>
              <Td>{y.is_current ? <StatusPill tone="good">Current</StatusPill> : null}</Td>
              <Td align="right" className="tabular-nums">{y.class_count}</Td>
              <Td align="right" className="tabular-nums">{y.student_count}</Td>
              {canConfigure && (
                <Td className="whitespace-nowrap">
                  <div className="flex items-center justify-end gap-3 text-[13px]">
                    {!y.is_current && (
                      <button
                        type="button"
                        className="text-primary hover:underline disabled:opacity-50"
                        disabled={currentMutation.isPending}
                        onClick={() => currentMutation.mutate(y.id)}
                      >
                        Set current
                      </button>
                    )}
                    <button
                      type="button"
                      className="text-destructive hover:underline disabled:cursor-not-allowed disabled:opacity-50"
                      disabled={y.class_count > 0}
                      title={
                        y.class_count > 0
                          ? `${y.name} has classes. Delete its classes first.`
                          : `Delete ${y.name}`
                      }
                      onClick={() => {
                        deleteMutation.reset();
                        setToDelete(y);
                      }}
                    >
                      Delete
                    </button>
                  </div>
                </Td>
              )}
            </Tr>
          ))}
          {rows.length === 0 && (
            <Tr>
              <Td colSpan={colCount} align="center">
                <span className="text-muted-foreground">
                  {years === undefined
                    ? "Loading academic years…"
                    : filters.q
                      ? "No academic year matches this search."
                      : "No academic years yet."}
                </span>
              </Td>
            </Tr>
          )}
        </ListTable>
      </ListPage>

      <ConfirmDialog
        open={toDelete !== null}
        title={`Delete ${toDelete?.name ?? "academic year"}?`}
        message={
          <>
            This removes the year and its {toDelete?.terms.length ?? 0} term
            {toDelete?.terms.length === 1 ? "" : "s"}. A year with classes can&apos;t be deleted.
          </>
        }
        confirmLabel="Delete"
        destructive
        pending={deleteMutation.isPending}
        error={deleteMutation.error ?? undefined}
        onConfirm={() => toDelete && deleteMutation.mutate(toDelete.id)}
        onCancel={() => setToDelete(null)}
      />
    </>
  );
}

export function AcademicYearList() {
  return (
    <PermissionGate appId="school" action="read" fallback={<AccessDenied />}>
      <YearListInner />
    </PermissionGate>
  );
}
