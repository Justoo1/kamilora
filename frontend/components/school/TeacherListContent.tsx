"use client";

/**
 * Teachers: the employees the school has marked as teaching staff. A teacher
 * is an HR employee plus this flag, so adding one picks an employee rather
 * than typing a person. Deactivating keeps their past classes and subjects;
 * delete is only for a teacher added by mistake (nothing assigned, ever).
 */

import { useMemo, useState } from "react";
import Link from "next/link";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { CalendarDays, Clock } from "lucide-react";

import { AccessDenied } from "@/components/shared/AccessDenied";
import { ConfirmDialog } from "@/components/shared/ConfirmDialog";
import { Modal } from "@/components/shared/Modal";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { SearchableSelect } from "@/components/shared/SearchableSelect";
import {
  ErpTextarea,
  Field,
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
import { clearField, fieldErrorsFrom, formErrorFrom, type FieldErrors } from "@/lib/api-errors";
import { nextSort, sortParam, type SortDir } from "@/lib/list-sort";
import { queryKeys } from "@/lib/query-keys";
import { toast } from "@/lib/toast";
import { useAppPermissions } from "@/lib/use-app-permissions";
import { useUrlFilters } from "@/lib/use-url-filters";
import {
  MAX_LEN,
  bulkDeleteTeachers,
  createTeacher,
  fetchEmployeeOptions,
  fetchTeachers,
  updateTeacher,
  type BulkDeleteFailure,
  type Teacher,
} from "@/lib/school";

import { ClassFailureList, ClassFieldError } from "./ClassFailureList";
import { TeacherTimesDialog } from "./TeacherTimesDialog";

/** `active`: "" = all, "true" = active only, "false" = inactive only. */
const FILTER_DEFAULTS = {
  q: "",
  active: "",
  page: 1,
  sort: "",
  dir: "asc" as SortDir,
};

const PAGE_SIZE = 25;

function invalidateTeachers(queryClient: ReturnType<typeof useQueryClient>) {
  queryClient.invalidateQueries({ queryKey: queryKeys.school.teachers.all() });
  queryClient.invalidateQueries({ queryKey: queryKeys.school.dashboard() });
}

function AddTeacherDialog({ onClose }: { onClose: () => void }) {
  const queryClient = useQueryClient();
  const [employeeId, setEmployeeId] = useState("");
  const [notes, setNotes] = useState("");
  const [errors, setErrors] = useState<FieldErrors>({});

  // The picker filters its own list; 50 matches from the server is the first
  // page of a big staff, so the search box also goes to the server.
  const [search, setSearch] = useState("");
  const { data: employees = [], isFetching } = useQuery({
    queryKey: queryKeys.school.teachers.employees(search),
    queryFn: () => fetchEmployeeOptions(search || undefined),
  });
  const options = useMemo(
    () =>
      employees
        .filter((e) => !e.is_teacher || e.id === employeeId)
        .map((e) => ({
          value: e.id,
          label: e.employee_number ? `${e.name} (${e.employee_number})` : e.name,
        })),
    [employees, employeeId],
  );
  const alreadyTeachers = employees.filter((e) => e.is_teacher);

  const mutation = useMutation({
    mutationFn: () => createTeacher({ employee_id: employeeId, notes: notes.trim() || null }),
    onSuccess: (t) => {
      invalidateTeachers(queryClient);
      toast(`${t.name} added as a teacher`);
      onClose();
    },
    onError: (err) => setErrors(fieldErrorsFrom(err)),
  });

  const submit = (e: React.FormEvent) => {
    e.preventDefault();
    if (!employeeId) {
      setErrors({ employee_id: "Employee is required." });
      return;
    }
    mutation.mutate();
  };

  const bannerError =
    mutation.error && !errors.employee_id && !errors.notes
      ? formErrorFrom(mutation.error, "Couldn't add the teacher.")
      : null;

  return (
    <Modal open onClose={onClose} title="Add teacher" maxWidth="max-w-lg">
      <form onSubmit={submit} className="space-y-4" noValidate>
        <Field
          label="Employee"
          required
          help="Teachers come from your employees. Add the person in HR first if they aren't listed."
        >
          <div className="mb-2">
            <input
              type="search"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              maxLength={MAX_LEN.search}
              placeholder="Find an employee by name or number…"
              aria-label="Find an employee"
              className="h-8 w-full rounded-md border border-input bg-background px-2 text-sm"
            />
          </div>
          <SearchableSelect
            value={employeeId}
            onChange={(v) => {
              setEmployeeId(v);
              setErrors((p) => clearField(p, "employee_id"));
            }}
            options={options}
            placeholder={
              isFetching ? "Loading…" : options.length ? "Choose an employee" : "No employee found"
            }
            searchPlaceholder="Filter these employees…"
          />
          <ClassFieldError message={errors.employee_id} />
          {alreadyTeachers.length > 0 && (
            <p className="mt-1 text-xs text-muted-foreground">
              Already a teacher: {alreadyTeachers.map((e) => e.name).join(", ")}
            </p>
          )}
        </Field>
        <Field label="Notes">
          <ErpTextarea
            rows={3}
            value={notes}
            maxLength={MAX_LEN.longText}
            onChange={(e) => {
              setNotes(e.target.value);
              setErrors((p) => clearField(p, "notes"));
            }}
          />
          <ClassFieldError message={errors.notes} />
        </Field>

        {bannerError && (
          <div className="rounded-md border border-destructive/30 bg-destructive/5 px-3 py-2 text-sm text-destructive">
            {bannerError}
          </div>
        )}

        <div className="flex justify-end gap-2">
          <GhostButton onClick={onClose}>Cancel</GhostButton>
          <PrimaryButton type="submit" disabled={mutation.isPending}>
            {mutation.isPending ? "Adding…" : "Add teacher"}
          </PrimaryButton>
        </div>
      </form>
    </Modal>
  );
}

function TeacherListInner() {
  const { filters, setFilters } = useUrlFilters(FILTER_DEFAULTS);
  const perms = useAppPermissions("school");
  const canConfigure = perms.has("configure");
  const canUpdate = perms.canUpdate;
  const queryClient = useQueryClient();
  const [timesFor, setTimesFor] = useState<Teacher | null>(null);
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [confirmDelete, setConfirmDelete] = useState(false);
  const [failures, setFailures] = useState<BulkDeleteFailure[]>([]);
  const [addOpen, setAddOpen] = useState(false);
  const [deactivating, setDeactivating] = useState<Teacher | null>(null);

  const params = {
    q: filters.q.trim() || undefined,
    is_active: filters.active === "" ? undefined : filters.active === "true",
    sort: sortParam(filters.sort, filters.dir),
    page: filters.page,
    size: PAGE_SIZE,
  };
  const sortState = { sort: filters.sort, dir: filters.dir };

  const { data, isFetching } = useQuery({
    queryKey: queryKeys.school.teachers.list(params),
    queryFn: () => fetchTeachers(params),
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

  const changeFilters = (patch: Partial<typeof FILTER_DEFAULTS>) => {
    setSelected(new Set());
    setFilters(patch);
  };
  const onSort = (field: string) => changeFilters({ ...nextSort(sortState, field), page: 1 });

  const deleteMutation = useMutation({
    mutationFn: () => bulkDeleteTeachers([...selected]),
    onSuccess: (result) => {
      setSelected(new Set());
      setConfirmDelete(false);
      setFailures(result.failed);
      if (result.deleted > 0)
        toast(`${result.deleted} teacher${result.deleted === 1 ? "" : "s"} removed`);
      invalidateTeachers(queryClient);
    },
  });

  const activeMutation = useMutation({
    mutationFn: ({ teacher, active }: { teacher: Teacher; active: boolean }) =>
      updateTeacher(teacher.id, { is_active: active }),
    onSuccess: (t) => {
      setDeactivating(null);
      toast(t.is_active ? `${t.name} is active again` : `${t.name} marked inactive`);
      invalidateTeachers(queryClient);
    },
    onError: (err, { active }) => {
      // Deactivating reports its error in the open confirm; reactivating has
      // no dialog, so say it here.
      if (active) {
        const fallback = "Couldn't update the teacher.";
        toast(formErrorFrom(err, fallback) ?? fallback, "error");
      }
    },
  });

  const toggleActive = (t: Teacher) => {
    if (t.is_active) setDeactivating(t);
    else activeMutation.mutate({ teacher: t, active: true });
  };

  const filtered = Boolean(filters.q || filters.active);
  const colCount = canConfigure ? 9 : 8;

  return (
    <>
      <ListPage
        title="Teachers"
        crumbs={[{ label: "School", href: "/school" }]}
        actions={
          canConfigure ? (
            <div className="flex flex-wrap items-center gap-2">
              {selected.size > 0 && (
                <GhostButton onClick={() => setConfirmDelete(true)}>
                  Delete ({selected.size})
                </GhostButton>
              )}
              <PrimaryButton onClick={() => setAddOpen(true)}>Add teacher</PrimaryButton>
            </div>
          ) : undefined
        }
        filters={
          <>
            <FilterInput
              type="search"
              placeholder="Search name, employee no., email…"
              aria-label="Search teachers"
              maxLength={MAX_LEN.search}
              value={filters.q}
              onChange={(e) => changeFilters({ q: e.target.value, page: 1 })}
            />
            <FilterSelect
              aria-label="Active"
              value={filters.active}
              onChange={(e) => changeFilters({ active: e.target.value, page: 1 })}
            >
              <option value="">Active and inactive</option>
              <option value="true">Active</option>
              <option value="false">Inactive</option>
            </FilterSelect>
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
              noun="teachers"
            />
          ) : undefined
        }
        scrollKey={filters.page}
      >
        {failures.length > 0 && (
          <div className="px-6 py-3">
            <ClassFailureList
              heading={`${failures.length} teacher${failures.length === 1 ? " was" : "s were"} not removed`}
              failures={failures}
              onDismiss={() => setFailures([])}
            />
          </div>
        )}
        <ListTable
          minWidth="min-w-[960px]"
          head={
            <>
              {canConfigure && (
                <Th className="w-10">
                  <input
                    type="checkbox"
                    checked={allOnPageSelected}
                    onChange={toggleAll}
                    aria-label="Select all on this page"
                    className="size-3.5 cursor-pointer"
                  />
                </Th>
              )}
              <SortableTh field="name" state={sortState} onSort={onSort}>
                Name
              </SortableTh>
              <SortableTh field="employee_number" state={sortState} onSort={onSort}>
                Employee no.
              </SortableTh>
              <Th>Department</Th>
              <Th>Email</Th>
              <Th>Class teacher of</Th>
              <Th align="right">Teaches</Th>
              <SortableTh field="is_active" state={sortState} onSort={onSort}>
                Active
              </SortableTh>
              <Th className="w-0"><span className="sr-only">Teaching times and timetable</span></Th>
            </>
          }
        >
          {rows.map((t) => (
            <Tr key={t.id} highlight={selected.has(t.id)}>
              {canConfigure && (
                <Td>
                  <input
                    type="checkbox"
                    checked={selected.has(t.id)}
                    onChange={() => toggleOne(t.id)}
                    aria-label={`Select ${t.name}`}
                    className="size-3.5 cursor-pointer"
                  />
                </Td>
              )}
              <Td className="max-w-[14rem] truncate font-medium" title={t.name}>
                {t.name}
              </Td>
              <Td className="tabular-nums">
                {t.employee_number ?? <span className="text-muted-foreground">—</span>}
              </Td>
              <Td className="max-w-[12rem] truncate" title={t.department ?? undefined}>
                {t.department ?? <span className="text-muted-foreground">—</span>}
              </Td>
              <Td className="max-w-[14rem] truncate" title={t.work_email ?? undefined}>
                {t.work_email ?? <span className="text-muted-foreground">—</span>}
              </Td>
              <Td
                className="max-w-[12rem] truncate"
                title={t.class_teacher_of.map((c) => c.name).join(", ") || undefined}
              >
                {t.class_teacher_of.length > 0 ? (
                  t.class_teacher_of.map((c) => c.name).join(", ")
                ) : (
                  <span className="text-muted-foreground">—</span>
                )}
              </Td>
              <Td align="right" className="tabular-nums" title={t.teaches.join("\n") || undefined}>
                {t.teaches.length > 0 ? (
                  `${t.teaches.length} subject${t.teaches.length === 1 ? "" : "s"}`
                ) : (
                  <span className="text-muted-foreground">—</span>
                )}
              </Td>
              <Td>
                {canConfigure ? (
                  <button
                    type="button"
                    onClick={() => toggleActive(t)}
                    disabled={activeMutation.isPending}
                    title={t.is_active ? "Mark inactive" : "Mark active"}
                    className="disabled:opacity-60"
                  >
                    <StatusPill tone={t.is_active ? "good" : "neutral"}>
                      {t.is_active ? "Active" : "Inactive"}
                    </StatusPill>
                  </button>
                ) : (
                  <StatusPill tone={t.is_active ? "good" : "neutral"}>
                    {t.is_active ? "Active" : "Inactive"}
                  </StatusPill>
                )}
              </Td>
              <Td>
                <div className="flex items-center">
                  <button
                    type="button"
                    onClick={() => setTimesFor(t)}
                    aria-label={`Teaching times of ${t.name}`}
                    title="Teaching times: when they can't teach"
                    className="flex size-7 items-center justify-center rounded-md text-muted-foreground hover:bg-muted hover:text-foreground"
                  >
                    <Clock className="size-3.5" />
                  </button>
                  <Link
                    href={`/school/timetable?view=teacher&teacher_id=${t.id}`}
                    aria-label={`Timetable of ${t.name}`}
                    title="Timetable"
                    className="flex size-7 items-center justify-center rounded-md text-muted-foreground hover:bg-muted hover:text-foreground"
                  >
                    <CalendarDays className="size-3.5" />
                  </Link>
                </div>
              </Td>
            </Tr>
          ))}
          {rows.length === 0 && (
            <Tr>
              <Td colSpan={colCount} align="center">
                <span className="text-muted-foreground">
                  {data === undefined
                    ? "Loading teachers…"
                    : filtered
                      ? "No teachers match these filters."
                      : "No teachers yet. Add one from your employees."}
                </span>
              </Td>
            </Tr>
          )}
        </ListTable>
      </ListPage>

      {addOpen && <AddTeacherDialog onClose={() => setAddOpen(false)} />}
      {timesFor && (
        <TeacherTimesDialog
          teacher={timesFor}
          canEdit={canUpdate}
          onClose={() => setTimesFor(null)}
        />
      )}

      <ConfirmDialog
        open={deactivating !== null}
        title={`Mark ${deactivating?.name ?? "teacher"} inactive?`}
        message="They stay on the classes and subjects they already have, but can't be picked as a class teacher or subject teacher until made active again."
        confirmLabel="Mark inactive"
        pending={activeMutation.isPending}
        error={activeMutation.error ?? undefined}
        onConfirm={() =>
          deactivating && activeMutation.mutate({ teacher: deactivating, active: false })
        }
        onCancel={() => {
          activeMutation.reset();
          setDeactivating(null);
        }}
      />

      <ConfirmDialog
        open={confirmDelete}
        title={`Remove ${selected.size} teacher${selected.size === 1 ? "" : "s"}?`}
        message="This removes the teacher flag only; the employee stays in HR. A teacher who has ever been a class teacher or taught a class subject is kept and listed as not removed: mark them inactive instead."
        confirmLabel="Remove"
        destructive
        pending={deleteMutation.isPending}
        error={deleteMutation.error ?? undefined}
        onConfirm={() => deleteMutation.mutate()}
        onCancel={() => {
          deleteMutation.reset();
          setConfirmDelete(false);
        }}
      />
    </>
  );
}

export function TeacherListContent() {
  return (
    <PermissionGate appId="school" action="read" fallback={<AccessDenied />}>
      <TeacherListInner />
    </PermissionGate>
  );
}
