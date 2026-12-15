"use client";

/**
 * The students downloaded to this device, read-only. Search (name or
 * student number), the class filter and the sorted column live in the URL
 * like every list; the list is paged on the device. The class shown is the
 * student's class today (the device's date, in the school's time zone).
 */

import { useMemo } from "react";
import Link from "next/link";

import {
  FilterInput,
  ListPage,
  ListTable,
  Pager,
  SortableTh,
  StatusPill,
  Td,
  Tr,
} from "@/components/erp";
import { SearchableSelect } from "@/components/shared/SearchableSelect";
import { useSettings } from "@/context/settings-context";
import { nextSort, sortRows, type SortDir } from "@/lib/list-sort";
import { studentOrder, todayIn } from "@/lib/offline/roster";
import type { OfflineClass, OfflineStudent, SchoolBundle } from "@/lib/offline/types";
import { useOfflineBundle } from "@/lib/offline/use-bundle";
import {
  GENDER_LABELS,
  MAX_LEN,
  STUDENT_STATUS_LABELS,
  STUDENT_STATUS_TONE,
  type Gender,
  type StudentStatus,
} from "@/lib/school";
import { useUrlFilters } from "@/lib/use-url-filters";

import {
  DeviceLoading,
  DeviceReadError,
  NothingDownloaded,
  byMineThenName,
  classHref,
  classesOn,
  listName,
  studentHref,
} from "./common";

const FILTER_DEFAULTS = { q: "", class_id: "", page: 1, sort: "", dir: "asc" as SortDir };
export const STUDENTS_PAGE_SIZE = 25;

export const genderLabel = (g: string | null) => (g ? (GENDER_LABELS[g as Gender] ?? g) : null);
export const statusLabel = (s: string) => STUDENT_STATUS_LABELS[s as StudentStatus] ?? s;
export const statusTone = (s: string) => STUDENT_STATUS_TONE[s as StudentStatus] ?? "neutral";

interface Row {
  student: OfflineStudent;
  cls: OfflineClass | null;
  guardian: string | null;
}

const ACCESSORS = {
  student_number: (r: Row) => r.student.student_number,
  name: (r: Row) => `${r.student.last_name} ${r.student.first_name}`,
  class: (r: Row) => r.cls?.name,
  gender: (r: Row) => genderLabel(r.student.gender),
  status: (r: Row) => statusLabel(r.student.status),
  guardian: (r: Row) => r.guardian,
};

function StudentList({ school }: { school: SchoolBundle }) {
  const { filters, setFilters } = useUrlFilters(FILTER_DEFAULTS);
  const { formatDateTime } = useSettings();
  const today = todayIn(school.time_zone);

  const all = useMemo<Row[]>(() => {
    const current = classesOn(school, today);
    return [...school.students].sort(studentOrder).map((s) => ({
      student: s,
      cls: current.get(s.id) ?? null,
      guardian: (s.guardians.find((g) => g.is_primary) ?? s.guardians[0])?.name ?? null,
    }));
  }, [school, today]);

  const classOptions = useMemo(
    () => [
      { value: "", label: "All classes" },
      ...[...school.classes].sort(byMineThenName).map((c) => ({ value: c.id, label: c.name })),
    ],
    [school],
  );

  const q = filters.q.trim().toLowerCase();
  const matching = all.filter((r) => {
    if (filters.class_id && r.cls?.id !== filters.class_id) return false;
    if (!q) return true;
    const s = r.student;
    return (
      s.full_name.toLowerCase().includes(q) ||
      listName(s).toLowerCase().includes(q) ||
      s.student_number.toLowerCase().includes(q)
    );
  });
  const sortState = { sort: filters.sort, dir: filters.dir };
  const sorted = sortRows(matching, sortState, ACCESSORS);
  const total = sorted.length;
  const pages = Math.max(1, Math.ceil(total / STUDENTS_PAGE_SIZE));
  const page = Math.min(Math.max(1, filters.page), pages);
  const rows = sorted.slice((page - 1) * STUDENTS_PAGE_SIZE, page * STUDENTS_PAGE_SIZE);
  const filtered = Boolean(q) || Boolean(filters.class_id);
  const onSort = (field: string) => setFilters({ ...nextSort(sortState, field), page: 1 });

  return (
    <ListPage
      title="Students"
      crumbs={[{ label: "Offline", href: "/offline" }]}
      filters={
        <>
          <FilterInput
            type="search"
            placeholder="Search name or number…"
            aria-label="Search students"
            maxLength={MAX_LEN.search}
            value={filters.q}
            onChange={(e) => setFilters({ q: e.target.value, page: 1 })}
          />
          <label htmlFor="offline-students-class" className="sr-only">
            Filter by class
          </label>
          <SearchableSelect
            id="offline-students-class"
            className="sm:w-44"
            value={filters.class_id}
            onChange={(id) => setFilters({ class_id: id, page: 1 })}
            options={classOptions}
            placeholder="All classes"
            searchPlaceholder="Search classes…"
          />
          <span className="text-[13px] text-muted-foreground">
            As downloaded {formatDateTime(school.generated_at)}
          </span>
        </>
      }
      footer={
        <Pager
          page={page}
          pages={pages}
          size={STUDENTS_PAGE_SIZE}
          total={total}
          onPage={(p) => setFilters({ page: p })}
          noun="students"
        />
      }
      scrollKey={page}
    >
      <ListTable
        minWidth="min-w-[900px]"
        head={
          <>
            <SortableTh field="student_number" state={sortState} onSort={onSort}>
              Student no.
            </SortableTh>
            <SortableTh field="name" state={sortState} onSort={onSort}>
              Name
            </SortableTh>
            <SortableTh field="class" state={sortState} onSort={onSort}>
              Class
            </SortableTh>
            <SortableTh field="gender" state={sortState} onSort={onSort}>
              Gender
            </SortableTh>
            <SortableTh field="status" state={sortState} onSort={onSort}>
              Status
            </SortableTh>
            <SortableTh field="guardian" state={sortState} onSort={onSort}>
              Primary guardian
            </SortableTh>
          </>
        }
      >
        {rows.map(({ student: s, cls, guardian }) => (
          <Tr key={s.id} data-testid={`student-${s.id}`}>
            <Td>
              <Link
                href={studentHref(s.id)}
                className="font-mono text-primary underline-offset-2 hover:underline"
              >
                {s.student_number}
              </Link>
            </Td>
            <Td className="max-w-[16rem] truncate" title={listName(s)}>
              <Link href={studentHref(s.id)} className="hover:underline">
                {listName(s)}
              </Link>
            </Td>
            <Td className="max-w-[12rem] truncate" title={cls?.name}>
              {cls ? (
                <Link href={classHref(cls.id)} className="underline-offset-2 hover:underline">
                  {cls.name}
                </Link>
              ) : (
                <span className="text-muted-foreground">—</span>
              )}
            </Td>
            <Td>{genderLabel(s.gender) ?? <span className="text-muted-foreground">—</span>}</Td>
            <Td>
              <StatusPill tone={statusTone(s.status)}>{statusLabel(s.status)}</StatusPill>
            </Td>
            <Td className="max-w-[14rem] truncate" title={guardian ?? undefined}>
              {guardian ?? <span className="text-muted-foreground">—</span>}
            </Td>
          </Tr>
        ))}
        {rows.length === 0 && (
          <Tr>
            <Td colSpan={6} align="center">
              <span className="text-muted-foreground">
                {filtered ? "No students match these filters." : "No students were downloaded to this device."}
              </span>
            </Td>
          </Tr>
        )}
      </ListTable>
    </ListPage>
  );
}

export function OfflineStudents() {
  const school = useOfflineBundle("school");
  if (school.loading || school.error || !school.data) {
    return (
      <ListPage title="Students" crumbs={[{ label: "Offline", href: "/offline" }]}>
        {school.loading ? (
          <DeviceLoading />
        ) : school.error ? (
          <DeviceReadError message={school.error} />
        ) : (
          <NothingDownloaded />
        )}
      </ListPage>
    );
  }
  return <StudentList school={school.data} />;
}
