"use client";

/**
 * Student register.
 *
 * Search, filters and the sorted column live in the URL (`useUrlFilters`), so
 * a filtered view is a shareable link. Pagination and bulk delete as every
 * list page must; a student with class history can't be deleted (mark them
 * withdrawn instead), and the server says which ones it refused and why.
 * Those reasons are shown in a banner rather than dropped.
 */

import { useMemo, useState } from "react";
import Link from "next/link";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { AccessDenied } from "@/components/shared/AccessDenied";
import { ConfirmDialog } from "@/components/shared/ConfirmDialog";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { SearchableSelect } from "@/components/shared/SearchableSelect";
import {
  FilterCheck,
  FilterInput,
  FilterSelect,
  GhostButton,
  ListPage,
  ListTable,
  Pager,
  PrimaryButton,
  SortableTh,
  StatusPill,
  Td,
  Th,
  Tr,
} from "@/components/erp";
import { useSettings } from "@/context/settings-context";
import { nextSort, sortParam, type SortDir } from "@/lib/list-sort";
import { queryKeys } from "@/lib/query-keys";
import { useUrlFilters } from "@/lib/use-url-filters";
import {
  GENDER_LABELS,
  MAX_LEN,
  STUDENT_STATUS_LABELS,
  STUDENT_STATUS_TONE,
  bulkDeleteStudents,
  fetchAcademicYears,
  fetchClassOptions,
  fetchStudents,
  type BulkDeleteResult,
  type Gender,
  type StudentStatus,
} from "@/lib/school";

import { StudentPhoto } from "./StudentPhoto";

const FILTER_DEFAULTS = {
  q: "",
  // "all" is an explicit choice; the default view is the students on roll.
  status: "active" as StudentStatus | "all",
  gender: "" as Gender | "",
  class_id: "",
  without_class: false,
  page: 1,
  sort: "",
  dir: "asc" as SortDir,
};

const PAGE_SIZE = 25;

function StudentListInner() {
  const { filters, setFilters } = useUrlFilters(FILTER_DEFAULTS);
  const queryClient = useQueryClient();
  const { formatDate } = useSettings();

  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [confirmOpen, setConfirmOpen] = useState(false);
  const [deleteResult, setDeleteResult] = useState<BulkDeleteResult | null>(null);

  const { data: years } = useQuery({
    queryKey: queryKeys.school.years(),
    queryFn: fetchAcademicYears,
  });
  const currentYear = years?.find((y) => y.is_current) ?? null;

  const { data: classes } = useQuery({
    queryKey: queryKeys.school.classes.options({ academic_year_id: currentYear?.id ?? "" }),
    queryFn: () => fetchClassOptions({ academic_year_id: currentYear?.id, limit: 200 }),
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
    status: filters.status === "all" ? undefined : filters.status,
    gender: filters.gender || undefined,
    class_id: filters.class_id || undefined,
    without_class: filters.without_class || undefined,
    sort: sortParam(filters.sort, filters.dir),
    page: filters.page,
    size: PAGE_SIZE,
  };
  const sortState = { sort: filters.sort, dir: filters.dir };

  const { data, isFetching, error } = useQuery({
    queryKey: queryKeys.school.students.list(params),
    queryFn: () => fetchStudents(params),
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

  const deleteMutation = useMutation({
    mutationFn: () => bulkDeleteStudents([...selected]),
    onSuccess: (result) => {
      setSelected(new Set());
      setConfirmOpen(false);
      setDeleteResult(result);
      queryClient.invalidateQueries({ queryKey: queryKeys.school.students.all() });
      queryClient.invalidateQueries({ queryKey: queryKeys.school.dashboard() });
    },
  });

  const filtered =
    Boolean(filters.q) ||
    filters.status !== "active" ||
    Boolean(filters.gender) ||
    Boolean(filters.class_id) ||
    filters.without_class;

  return (
    <>
      <ListPage
        title="Students"
        crumbs={[{ label: "School", href: "/school" }]}
        actions={
          <div className="flex flex-wrap items-center gap-2">
            {selected.size > 0 && (
              <PermissionGate appId="school" action="delete">
                <GhostButton onClick={() => setConfirmOpen(true)}>
                  Delete ({selected.size})
                </GhostButton>
              </PermissionGate>
            )}
            <PermissionGate appId="school" action="update">
              <Link href="/school/students/photos">
                <GhostButton>Upload photos</GhostButton>
              </Link>
            </PermissionGate>
            <PermissionGate appId="school" action="create">
              <Link href="/school/students/import">
                <GhostButton>Import</GhostButton>
              </Link>
              <Link href="/school/students/new">
                <PrimaryButton>New Student</PrimaryButton>
              </Link>
            </PermissionGate>
          </div>
        }
        filters={
          <>
            <FilterInput
              type="search"
              placeholder="Search number, name, phone…"
              aria-label="Search students"
              maxLength={MAX_LEN.search}
              value={filters.q}
              onChange={(e) => changeFilters({ q: e.target.value, page: 1 })}
            />
            <FilterSelect
              value={filters.status}
              onChange={(e) =>
                changeFilters({ status: e.target.value as StudentStatus | "all", page: 1 })
              }
              aria-label="Status"
            >
              <option value="all">All statuses</option>
              {(Object.keys(STUDENT_STATUS_LABELS) as StudentStatus[]).map((s) => (
                <option key={s} value={s}>
                  {STUDENT_STATUS_LABELS[s]}
                </option>
              ))}
            </FilterSelect>
            <FilterSelect
              value={filters.gender}
              onChange={(e) => changeFilters({ gender: e.target.value as Gender | "", page: 1 })}
              aria-label="Gender"
            >
              <option value="">All genders</option>
              {(Object.keys(GENDER_LABELS) as Gender[]).map((g) => (
                <option key={g} value={g}>
                  {GENDER_LABELS[g]}
                </option>
              ))}
            </FilterSelect>
            <SearchableSelect
              className="sm:w-44"
              value={filters.class_id}
              onChange={(id) => changeFilters({ class_id: id, without_class: false, page: 1 })}
              options={classOptions}
              placeholder="All classes"
              searchPlaceholder="Search classes…"
            />
            <FilterCheck
              label="Without a class"
              checked={filters.without_class}
              onChange={(checked) =>
                changeFilters({ without_class: checked, class_id: checked ? "" : filters.class_id, page: 1 })
              }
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
              noun="students"
            />
          ) : undefined
        }
        scrollKey={filters.page}
      >
        {error && (
          <div className="border-b border-destructive/30 bg-destructive/5 px-6 py-3 text-sm text-destructive">
            {error instanceof Error ? error.message : "Couldn't load the students."}
          </div>
        )}
        {deleteResult && (
          <div
            role="status"
            className="flex items-start justify-between gap-4 border-b border-border bg-muted/40 px-6 py-3 text-sm"
          >
            <div>
              <p className="font-medium text-foreground">
                {deleteResult.deleted} student{deleteResult.deleted === 1 ? "" : "s"} deleted.
                {deleteResult.failed.length > 0 &&
                  ` ${deleteResult.failed.length} could not be deleted:`}
              </p>
              {deleteResult.failed.length > 0 && (
                <ul className="mt-1 list-disc space-y-0.5 pl-5 text-muted-foreground">
                  {deleteResult.failed.map((f) => (
                    <li key={f.id}>{f.reason}</li>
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
          minWidth="min-w-[1100px]"
          head={
            <>
              <Th className="w-10">
                <input
                  type="checkbox"
                  checked={allOnPageSelected}
                  onChange={toggleAll}
                  aria-label="Select all on this page"
                  className="size-3.5 cursor-pointer"
                />
              </Th>
              <SortableTh field="student_number" state={sortState} onSort={onSort}>
                Student no.
              </SortableTh>
              <SortableTh field="last_name" state={sortState} onSort={onSort}>
                Name
              </SortableTh>
              <SortableTh field="current_class" state={sortState} onSort={onSort}>
                Class
              </SortableTh>
              <SortableTh field="gender" state={sortState} onSort={onSort}>
                Gender
              </SortableTh>
              <SortableTh field="date_of_birth" state={sortState} onSort={onSort}>
                Date of birth
              </SortableTh>
              <SortableTh field="admission_date" state={sortState} onSort={onSort}>
                Admitted
              </SortableTh>
              <SortableTh field="status" state={sortState} onSort={onSort}>
                Status
              </SortableTh>
              <Th>Primary guardian</Th>
            </>
          }
        >
          {rows.map((s) => {
            const name = `${s.last_name}, ${[s.first_name, s.middle_name].filter(Boolean).join(" ")}`;
            return (
              <Tr key={s.id} highlight={selected.has(s.id)}>
                <Td>
                  <input
                    type="checkbox"
                    checked={selected.has(s.id)}
                    onChange={() => toggleOne(s.id)}
                    aria-label={`Select ${s.full_name}`}
                    className="size-3.5 cursor-pointer"
                  />
                </Td>
                <Td>
                  <Link
                    href={`/school/students/${s.id}`}
                    className="font-mono text-primary underline-offset-2 hover:underline"
                  >
                    {s.student_number}
                  </Link>
                </Td>
                <Td className="max-w-[16rem]" title={name}>
                  <Link
                    href={`/school/students/${s.id}`}
                    className="flex min-w-0 items-center gap-2 hover:underline"
                  >
                    <StudentPhoto
                      studentId={s.id}
                      name={s.full_name}
                      version={s.photo_version}
                      size="xs"
                    />
                    <span className="truncate">{name}</span>
                  </Link>
                </Td>
                <Td className="max-w-[12rem] truncate" title={s.current_class?.name}>
                  {s.current_class ? (
                    <Link
                      href={`/school/classes/${s.current_class.class_id}`}
                      className="underline-offset-2 hover:underline"
                    >
                      {s.current_class.name}
                    </Link>
                  ) : (
                    <span className="text-muted-foreground">—</span>
                  )}
                </Td>
                <Td>{s.gender ? GENDER_LABELS[s.gender] : "—"}</Td>
                <Td>{s.date_of_birth ? formatDate(s.date_of_birth) : "—"}</Td>
                <Td>{s.admission_date ? formatDate(s.admission_date) : "—"}</Td>
                <Td>
                  <StatusPill tone={STUDENT_STATUS_TONE[s.status]}>
                    {STUDENT_STATUS_LABELS[s.status]}
                  </StatusPill>
                </Td>
                <Td className="max-w-[14rem] truncate" title={s.primary_guardian ?? undefined}>
                  {s.primary_guardian ?? <span className="text-muted-foreground">—</span>}
                </Td>
              </Tr>
            );
          })}
          {rows.length === 0 && (
            <Tr>
              <Td colSpan={9} align="center">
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

      <ConfirmDialog
        open={confirmOpen}
        title={`Delete ${selected.size} student${selected.size === 1 ? "" : "s"}?`}
        message={
          <>
            This permanently removes {selected.size === 1 ? "the student" : "these students"}{" "}and
            their guardian links. A student with class history can&apos;t be deleted; set their
            status to <strong>Withdrawn</strong> instead, which keeps their record.
          </>
        }
        confirmLabel="Delete permanently"
        destructive
        pending={deleteMutation.isPending}
        error={deleteMutation.error ?? undefined}
        onConfirm={() => deleteMutation.mutate()}
        onCancel={() => {
          deleteMutation.reset();
          setConfirmOpen(false);
        }}
      />
    </>
  );
}

export function StudentListContent() {
  return (
    <PermissionGate appId="school" action="read" fallback={<AccessDenied />}>
      <StudentListInner />
    </PermissionGate>
  );
}
