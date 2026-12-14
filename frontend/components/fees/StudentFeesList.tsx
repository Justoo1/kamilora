"use client";

/**
 * Students with what they were billed, have paid, owe and owe overdue. The
 * class is the one they are in this academic year. Search, the class
 * filter, "owing" / "overdue" / "include students who left", the sorted
 * column and the page live in the URL. A row opens the student's fees.
 */

import { useMemo } from "react";
import { useRouter } from "next/navigation";
import { useQuery } from "@tanstack/react-query";

import { AccessDenied } from "@/components/shared/AccessDenied";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { SearchableSelect } from "@/components/shared/SearchableSelect";
import {
  FilterCheck,
  FilterInput,
  ListPage,
  ListTable,
  Pager,
  SortableTh,
  StatusPill,
  Td,
  Th,
  Tr,
} from "@/components/erp";
import { formErrorFrom } from "@/lib/api-errors";
import { FEE_LIMITS, formatMoney, getSettings, listStudents } from "@/lib/fees";
import { nextSort, sortParam, type SortDir } from "@/lib/list-sort";
import { queryKeys } from "@/lib/query-keys";
import {
  STUDENT_STATUS_LABELS,
  fetchAcademicYears,
  fetchClassOptions,
  type StudentStatus,
} from "@/lib/school";
import { useUrlFilters } from "@/lib/use-url-filters";

const FILTER_DEFAULTS = {
  q: "",
  class_id: "",
  owing: false,
  overdue: false,
  left: false,
  page: 1,
  sort: "",
  dir: "asc" as SortDir,
};
const PAGE_SIZE = 50;

function StudentFeesListInner() {
  const router = useRouter();
  const { filters, setFilters } = useUrlFilters(FILTER_DEFAULTS);

  const { data: settings } = useQuery({
    queryKey: queryKeys.fees.settings(),
    queryFn: getSettings,
  });
  const currency = settings?.currency;

  const { data: years } = useQuery({
    queryKey: queryKeys.school.years(),
    queryFn: fetchAcademicYears,
  });
  const yearId = years?.find((y) => y.is_current)?.id;
  const { data: classes } = useQuery({
    queryKey: queryKeys.school.classes.options({ academic_year_id: yearId ?? "", limit: 200 }),
    queryFn: () => fetchClassOptions({ academic_year_id: yearId, limit: 200 }),
    enabled: years !== undefined,
  });
  const classOptions = useMemo(
    () => [
      { value: "", label: "All classes" },
      ...(classes ?? []).map((c) => ({ value: c.id, label: c.name })),
    ],
    [classes],
  );

  const params = {
    q: filters.q.trim() || undefined,
    class_id: filters.class_id || undefined,
    owing: filters.owing || undefined,
    overdue: filters.overdue || undefined,
    include_left: filters.left || undefined,
    sort: sortParam(filters.sort, filters.dir),
    page: filters.page,
    size: PAGE_SIZE,
  };
  const sortState = { sort: filters.sort, dir: filters.dir };
  const { data, isFetching, error } = useQuery({
    queryKey: queryKeys.fees.students.list(params),
    queryFn: () => listStudents(params),
  });
  const rows = data?.items ?? [];
  const onSort = (field: string) => setFilters({ ...nextSort(sortState, field), page: 1 });
  const filtered =
    Boolean(filters.q) || Boolean(filters.class_id) || filters.owing || filters.overdue;

  return (
    <ListPage
      title="Students"
      crumbs={[{ label: "Fees", href: "/fees" }]}
      filters={
        <>
          <FilterInput
            type="search"
            placeholder="Search students…"
            aria-label="Search students by number or name"
            maxLength={FEE_LIMITS.search}
            value={filters.q}
            onChange={(e) => setFilters({ q: e.target.value, page: 1 })}
          />
          <SearchableSelect
            className="sm:w-48"
            value={filters.class_id}
            onChange={(id) => setFilters({ class_id: id, page: 1 })}
            options={classOptions}
            placeholder="All classes"
            searchPlaceholder="Search classes…"
          />
          <FilterCheck
            label="Owing"
            checked={filters.owing}
            onChange={(v) => setFilters({ owing: v, page: 1 })}
          />
          <FilterCheck
            label="Overdue"
            checked={filters.overdue}
            onChange={(v) => setFilters({ overdue: v, page: 1 })}
          />
          <FilterCheck
            label="Include students who left"
            checked={filters.left}
            onChange={(v) => setFilters({ left: v, page: 1 })}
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
            onPage={(page) => setFilters({ page })}
            busy={isFetching}
            noun="students"
          />
        ) : undefined
      }
      scrollKey={filters.page}
    >
      {error && (
        <div className="border-b border-destructive/30 bg-destructive/5 px-6 py-3 text-sm text-destructive">
          {formErrorFrom(error, "Couldn't load the students.")}
        </div>
      )}
      <ListTable
        minWidth="min-w-[1000px]"
        head={
          <>
            <SortableTh field="number" state={sortState} onSort={onSort}>Number</SortableTh>
            <SortableTh field="name" state={sortState} onSort={onSort}>Student</SortableTh>
            <SortableTh field="class" state={sortState} onSort={onSort}>Class</SortableTh>
            <Th>Bill to</Th>
            <SortableTh field="billed" state={sortState} onSort={onSort} align="right">Billed</SortableTh>
            <SortableTh field="paid" state={sortState} onSort={onSort} align="right">Paid</SortableTh>
            <SortableTh field="balance" state={sortState} onSort={onSort} align="right">Balance</SortableTh>
            <SortableTh field="overdue" state={sortState} onSort={onSort} align="right">Overdue</SortableTh>
          </>
        }
      >
        {rows.map((r) => (
          <Tr key={r.id} onClick={() => router.push(`/fees/students/${r.id}`)}>
            <Td className="whitespace-nowrap tabular-nums">{r.student_number}</Td>
            <Td className="max-w-[16rem]">
              <div className="flex items-center gap-1.5">
                <span className="truncate font-medium" title={r.full_name}>{r.full_name}</span>
                {r.status !== "active" && (
                  <StatusPill tone="neutral">
                    {STUDENT_STATUS_LABELS[r.status as StudentStatus] ?? r.status}
                  </StatusPill>
                )}
              </div>
            </Td>
            <Td className="max-w-[10rem] truncate" title={r.school_class?.name}>
              {r.school_class?.name ?? <span className="text-muted-foreground">—</span>}
            </Td>
            <Td className="max-w-[14rem] truncate" title={r.guardian?.name}>
              {r.guardian?.name ?? <span className="text-muted-foreground">No primary guardian</span>}
            </Td>
            <Td align="right" className="whitespace-nowrap tabular-nums">{formatMoney(r.billed, currency)}</Td>
            <Td align="right" className="whitespace-nowrap tabular-nums">{formatMoney(r.paid, currency)}</Td>
            <Td align="right" className="whitespace-nowrap font-medium tabular-nums">
              {formatMoney(r.balance, currency)}
            </Td>
            <Td
              align="right"
              className={
                r.overdue > 0
                  ? "whitespace-nowrap tabular-nums text-destructive"
                  : "whitespace-nowrap tabular-nums text-muted-foreground"
              }
            >
              {formatMoney(r.overdue, currency)}
            </Td>
          </Tr>
        ))}
        {rows.length === 0 && (
          <Tr>
            <Td colSpan={8} align="center">
              <span className="text-muted-foreground">
                {data === undefined
                  ? "Loading students…"
                  : filtered
                    ? "No students match these filters."
                    : "No students yet."}
              </span>
            </Td>
          </Tr>
        )}
      </ListTable>
    </ListPage>
  );
}

export function StudentFeesList() {
  return (
    <PermissionGate appId="fees" action="read" fallback={<AccessDenied />}>
      <StudentFeesListInner />
    </PermissionGate>
  );
}
