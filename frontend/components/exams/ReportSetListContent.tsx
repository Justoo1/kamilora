"use client";

/**
 * Term reports: one row per class and term, draft or published.
 *
 * Search (class name), filters (year, term, class, status) and the sorted
 * column live in the URL. "New term reports" makes one class's draft;
 * "Create for all classes" (for whoever publishes) makes a draft for every
 * class of a term that has none. Only drafts can be deleted; the server
 * says which of a selection it refused and why.
 */

import { useMemo, useState } from "react";
import { useRouter } from "next/navigation";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Plus } from "lucide-react";

import { AccessDenied } from "@/components/shared/AccessDenied";
import { ConfirmDialog } from "@/components/shared/ConfirmDialog";
import { Modal } from "@/components/shared/Modal";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { SearchableSelect } from "@/components/shared/SearchableSelect";
import {
  Field,
  FilterInput,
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
import { clearField, fieldErrorsFrom, formErrorFrom, type FieldErrors } from "@/lib/api-errors";
import {
  EXM_LIMITS,
  REPORT_STATUS_LABELS,
  REPORT_STATUS_TONE,
  bulkCreateReportSets,
  bulkDeleteReportSets,
  createReportSet,
  listReportSets,
  type BulkDeleteResult,
  type ReportSetListItem,
  type ReportStatus,
} from "@/lib/exams";
import { nextSort, sortParam, type SortDir } from "@/lib/list-sort";
import { queryKeys } from "@/lib/query-keys";
import { defaultTermId, fetchAcademicYears, fetchClassOptions, termOptions, type AcademicYear } from "@/lib/school";
import { toast } from "@/lib/toast";
import { useAppPermissions } from "@/lib/use-app-permissions";
import { useUrlFilters } from "@/lib/use-url-filters";

/** `year`: "" = the current academic year, "all" = every year, else a year's id. */
const FILTER_DEFAULTS = {
  q: "",
  year: "",
  term_id: "",
  class_id: "",
  status: "",
  page: 1,
  sort: "",
  dir: "asc" as SortDir,
};

const PAGE_SIZE = 25;

const STATUS_OPTIONS = [
  { value: "", label: "Draft and published" },
  { value: "draft", label: REPORT_STATUS_LABELS.draft },
  { value: "published", label: REPORT_STATUS_LABELS.published },
];

function ReportSetListInner() {
  const router = useRouter();
  const { filters, setFilters } = useUrlFilters(FILTER_DEFAULTS);
  const queryClient = useQueryClient();
  const { formatDateTime } = useSettings();
  const perms = useAppPermissions("exams");
  const canPublish = perms.has("publish");

  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [confirmOpen, setConfirmOpen] = useState(false);
  const [deleteResult, setDeleteResult] = useState<BulkDeleteResult | null>(null);
  const [newOpen, setNewOpen] = useState(false);
  const [allOpen, setAllOpen] = useState(false);

  const { data: years } = useQuery({
    queryKey: queryKeys.school.years(),
    queryFn: fetchAcademicYears,
  });
  const currentYear = years?.find((y) => y.is_current) ?? null;
  const yearId = filters.year === "all" ? undefined : filters.year || currentYear?.id || undefined;
  const yearValue = filters.year || currentYear?.id || "all";
  const yearOptions = useMemo(
    () => [
      ...(years ?? []).map((y) => ({ value: y.id, label: `${y.name}${y.is_current ? " (current)" : ""}` })),
      { value: "all", label: "All years" },
    ],
    [years],
  );
  const termOpts = useMemo(
    () => [{ value: "", label: "All terms" }, ...termOptions((years ?? []).filter((y) => !yearId || y.id === yearId))],
    [years, yearId],
  );
  const { data: classes } = useQuery({
    queryKey: queryKeys.school.classes.options({ academic_year_id: yearId ?? "", limit: 200 }),
    queryFn: () => fetchClassOptions({ academic_year_id: yearId, limit: 200 }),
    enabled: years !== undefined,
  });
  const classOptions = useMemo(
    () => [
      { value: "", label: "All classes" },
      ...(classes ?? []).map((c) => ({ value: c.id, label: yearId ? c.name : `${c.name} · ${c.academic_year}` })),
    ],
    [classes, yearId],
  );

  const params = {
    q: filters.q.trim() || undefined,
    academic_year_id: yearId,
    term_id: filters.term_id || undefined,
    class_id: filters.class_id || undefined,
    status: (filters.status || undefined) as ReportStatus | undefined,
    sort: sortParam(filters.sort, filters.dir),
    page: filters.page,
    size: PAGE_SIZE,
  };
  const sortState = { sort: filters.sort, dir: filters.dir };

  const { data, isFetching, error } = useQuery({
    queryKey: queryKeys.exams.reportSets.list(params),
    queryFn: () => listReportSets(params),
    enabled: years !== undefined,
  });
  const rows = data?.items ?? [];
  const drafts = rows.filter((r) => r.status === "draft");
  const allOnPageSelected = drafts.length > 0 && drafts.every((r) => selected.has(r.id));

  const changeFilters = (patch: Partial<typeof FILTER_DEFAULTS>) => {
    setSelected(new Set());
    setFilters(patch);
  };
  const onSort = (field: string) => changeFilters({ ...nextSort(sortState, field), page: 1 });

  const toggleAll = () =>
    setSelected((prev) => {
      const next = new Set(prev);
      if (allOnPageSelected) drafts.forEach((r) => next.delete(r.id));
      else drafts.forEach((r) => next.add(r.id));
      return next;
    });
  const toggleOne = (id: string) =>
    setSelected((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });

  const bulkMutation = useMutation({
    mutationFn: () => bulkDeleteReportSets([...selected]),
    onSuccess: (result) => {
      setSelected(new Set());
      setConfirmOpen(false);
      setDeleteResult(result);
      queryClient.invalidateQueries({ queryKey: queryKeys.exams.all() });
    },
  });

  const filtered =
    Boolean(filters.q) || Boolean(filters.year) || Boolean(filters.term_id) || Boolean(filters.class_id) || Boolean(filters.status);
  const colSpan = perms.canDelete ? 8 : 7;

  return (
    <>
      <ListPage
        title="Term reports"
        crumbs={[{ label: "Exams", href: "/exams" }]}
        actions={
          <div className="flex flex-wrap items-center gap-2">
            {selected.size > 0 && perms.canDelete && (
              <GhostButton onClick={() => setConfirmOpen(true)}>Delete ({selected.size})</GhostButton>
            )}
            {canPublish && (
              <GhostButton onClick={() => setAllOpen(true)}>Create for all classes</GhostButton>
            )}
            {perms.canUpdate && (
              <PrimaryButton onClick={() => setNewOpen(true)}>
                <Plus className="size-3.5" aria-hidden="true" />
                New term reports
              </PrimaryButton>
            )}
          </div>
        }
        filters={
          <>
            <FilterInput
              type="search"
              placeholder="Search class…"
              aria-label="Search term reports by class"
              maxLength={EXM_LIMITS.search}
              value={filters.q}
              onChange={(e) => changeFilters({ q: e.target.value, page: 1 })}
            />
            <SearchableSelect
              className="sm:w-44"
              value={yearValue}
              onChange={(id) =>
                changeFilters({ year: id === currentYear?.id ? "" : id, class_id: "", term_id: "", page: 1 })
              }
              options={yearOptions}
              placeholder="All years"
              searchPlaceholder="Search years…"
            />
            <SearchableSelect
              className="sm:w-56"
              value={filters.term_id}
              onChange={(id) => changeFilters({ term_id: id, page: 1 })}
              options={termOpts}
              placeholder="All terms"
              searchPlaceholder="Search terms…"
            />
            <SearchableSelect
              className="sm:w-52"
              value={filters.class_id}
              onChange={(id) => changeFilters({ class_id: id, page: 1 })}
              options={classOptions}
              placeholder="All classes"
              searchPlaceholder="Search classes…"
            />
            <SearchableSelect
              className="sm:w-48"
              value={filters.status}
              onChange={(v) => changeFilters({ status: v, page: 1 })}
              options={STATUS_OPTIONS}
              placeholder="Draft and published"
              searchPlaceholder="Search…"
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
              noun="term reports"
            />
          ) : undefined
        }
        scrollKey={filters.page}
      >
        {error && (
          <div className="border-b border-destructive/30 bg-destructive/5 px-6 py-3 text-sm text-destructive">
            {formErrorFrom(error, "Couldn't load the term reports.")}
          </div>
        )}
        {deleteResult && (
          <div role="status" className="flex items-start justify-between gap-4 border-b border-border bg-muted/40 px-6 py-3 text-sm">
            <div>
              <p className="font-medium text-foreground">
                {deleteResult.deleted} term report{deleteResult.deleted === 1 ? "" : "s"} deleted.
                {deleteResult.failed.length > 0 && ` ${deleteResult.failed.length} could not be deleted:`}
              </p>
              {deleteResult.failed.length > 0 && (
                <ul className="mt-1 list-disc space-y-0.5 pl-5 text-muted-foreground">
                  {deleteResult.failed.map((f) => (
                    <li key={f.id}>
                      <span className="font-medium text-foreground">{f.label}</span>: {f.reason}
                    </li>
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
          minWidth="min-w-[900px]"
          head={
            <>
              {perms.canDelete && (
                <Th className="w-10">
                  <input
                    type="checkbox"
                    checked={allOnPageSelected}
                    onChange={toggleAll}
                    disabled={drafts.length === 0}
                    title={drafts.length === 0 ? "Only drafts can be deleted" : undefined}
                    aria-label="Select all drafts on this page"
                    className="size-3.5 cursor-pointer"
                  />
                </Th>
              )}
              <SortableTh field="class" state={sortState} onSort={onSort}>
                Class
              </SortableTh>
              <SortableTh field="term" state={sortState} onSort={onSort}>
                Term
              </SortableTh>
              <SortableTh field="status" state={sortState} onSort={onSort}>
                Status
              </SortableTh>
              <SortableTh field="students" state={sortState} onSort={onSort} align="right">
                Students
              </SortableTh>
              <Th align="right">Comments written</Th>
              <SortableTh field="published_at" state={sortState} onSort={onSort}>
                Published
              </SortableTh>
              <Th>Published by</Th>
            </>
          }
        >
          {rows.map((r) => (
            <ReportSetRow
              key={r.id}
              row={r}
              selectable={perms.canDelete}
              selected={selected.has(r.id)}
              onToggle={() => toggleOne(r.id)}
              onOpen={() => router.push(`/exams/reports/${r.id}`)}
              formatDateTime={formatDateTime}
            />
          ))}
          {rows.length === 0 && (
            <Tr>
              <Td colSpan={colSpan} align="center">
                <span className="text-muted-foreground">
                  {data === undefined
                    ? "Loading term reports…"
                    : filtered
                      ? "No term reports match these filters."
                      : "No term reports yet."}
                </span>
              </Td>
            </Tr>
          )}
        </ListTable>
      </ListPage>

      <ConfirmDialog
        open={confirmOpen}
        title={`Delete ${selected.size} draft term report${selected.size === 1 ? "" : "s"}?`}
        message={
          <>
            The comments written on {selected.size === 1 ? "this draft" : "these drafts"} are removed for good.
            Scores are not affected. Published term reports are never deleted.
          </>
        }
        confirmLabel="Delete permanently"
        destructive
        pending={bulkMutation.isPending}
        error={bulkMutation.error ?? undefined}
        onConfirm={() => bulkMutation.mutate()}
        onCancel={() => {
          bulkMutation.reset();
          setConfirmOpen(false);
        }}
      />
      {newOpen && (
        <NewReportSetDialog
          years={years ?? []}
          initialYearId={yearId ?? currentYear?.id ?? ""}
          onClose={() => setNewOpen(false)}
          onCreated={(id) => {
            queryClient.invalidateQueries({ queryKey: queryKeys.exams.all() });
            toast("Term reports created");
            router.push(`/exams/reports/${id}`);
          }}
        />
      )}
      {allOpen && (
        <CreateAllDialog
          years={years ?? []}
          onClose={() => setAllOpen(false)}
          onDone={(created) => {
            setAllOpen(false);
            queryClient.invalidateQueries({ queryKey: queryKeys.exams.all() });
            toast(
              created === 0
                ? "Every class already has term reports for that term"
                : `Term reports created for ${created} class${created === 1 ? "" : "es"}`,
            );
          }}
        />
      )}
    </>
  );
}

function ReportSetRow({
  row,
  selectable,
  selected,
  onToggle,
  onOpen,
  formatDateTime,
}: {
  row: ReportSetListItem;
  selectable: boolean;
  selected: boolean;
  onToggle: () => void;
  onOpen: () => void;
  formatDateTime: (iso: string) => string;
}) {
  const draft = row.status === "draft";
  return (
    <Tr highlight={selected} onClick={onOpen}>
      {selectable && (
        <Td>
          <input
            type="checkbox"
            checked={selected}
            disabled={!draft}
            title={draft ? undefined : "Published term reports can't be deleted. Reopen them first."}
            onChange={onToggle}
            onClick={(e) => e.stopPropagation()}
            aria-label={`Select the term reports of ${row.school_class.name}, ${row.term.name}`}
            className="size-3.5 cursor-pointer disabled:cursor-not-allowed"
          />
        </Td>
      )}
      <Td className="max-w-[14rem] truncate" title={`${row.school_class.name} · ${row.academic_year.name}`}>
        {row.school_class.name}
      </Td>
      <Td className="max-w-[12rem] truncate" title={`${row.term.name} · ${row.academic_year.name}`}>
        {row.term.name} <span className="text-muted-foreground">· {row.academic_year.name}</span>
      </Td>
      <Td>
        <StatusPill tone={REPORT_STATUS_TONE[row.status]}>{REPORT_STATUS_LABELS[row.status]}</StatusPill>
      </Td>
      <Td align="right" className="tabular-nums">
        {row.students}
      </Td>
      <Td align="right" className="tabular-nums">
        {row.comments_written} / {row.students}
      </Td>
      <Td className="whitespace-nowrap">
        {row.published_at ? formatDateTime(row.published_at) : <span className="text-muted-foreground">—</span>}
      </Td>
      <Td className="max-w-[12rem] truncate" title={row.published_by?.name}>
        {row.published_by?.name ?? <span className="text-muted-foreground">—</span>}
      </Td>
    </Tr>
  );
}

/** One class's draft for a term. Errors land under their field. */
function NewReportSetDialog({
  years,
  initialYearId,
  onClose,
  onCreated,
}: {
  years: AcademicYear[];
  initialYearId: string;
  onClose: () => void;
  onCreated: (id: string) => void;
}) {
  const [yearId, setYearId] = useState(initialYearId);
  const year = years.find((y) => y.id === yearId);
  const [classId, setClassId] = useState("");
  const [termId, setTermId] = useState(
    () => year?.terms.find((t) => t.is_current)?.id ?? year?.terms[0]?.id ?? "",
  );
  const [errors, setErrors] = useState<FieldErrors>({});

  const { data: classes } = useQuery({
    queryKey: queryKeys.school.classes.options({ academic_year_id: yearId, limit: 200 }),
    queryFn: () => fetchClassOptions({ academic_year_id: yearId, limit: 200 }),
    enabled: Boolean(yearId),
  });

  const mutation = useMutation({
    mutationFn: () => createReportSet({ class_id: classId, term_id: termId }),
    onSuccess: (set) => onCreated(set.id),
    onError: (err) => setErrors(fieldErrorsFrom(err)),
  });

  const submit = () => {
    const next: FieldErrors = {};
    if (!classId) next.class_id = "Class is required.";
    if (!termId) next.term_id = "Term is required.";
    setErrors(next);
    if (Object.keys(next).length === 0) mutation.mutate();
  };

  const banner = mutation.error ? formErrorFrom(mutation.error, "Couldn't create the term reports.") : null;

  return (
    <Modal open onClose={onClose} title="New term reports" maxWidth="max-w-lg">
      <div className="space-y-4">
        {banner && (
          <div role="alert" className="rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
            {banner}
          </div>
        )}
        <Field label="Academic year" required>
          <SearchableSelect
            value={yearId}
            onChange={(id) => {
              setYearId(id);
              const y = years.find((x) => x.id === id);
              setClassId("");
              setTermId(y?.terms.find((t) => t.is_current)?.id ?? y?.terms[0]?.id ?? "");
              setErrors({});
            }}
            options={years.map((y) => ({ value: y.id, label: `${y.name}${y.is_current ? " (current)" : ""}` }))}
            placeholder="Pick a year"
            searchPlaceholder="Search years…"
          />
        </Field>
        <Field label="Class" required>
          <SearchableSelect
            value={classId}
            onChange={(id) => {
              setClassId(id);
              setErrors((p) => clearField(p, "class_id"));
            }}
            options={(classes ?? []).map((c) => ({ value: c.id, label: c.name }))}
            placeholder="Pick a class"
            searchPlaceholder="Search classes…"
          />
          {errors.class_id && <p className="text-xs text-destructive">{errors.class_id}</p>}
        </Field>
        <Field label="Term" required>
          <SearchableSelect
            value={termId}
            onChange={(id) => {
              setTermId(id);
              setErrors((p) => clearField(p, "term_id"));
            }}
            options={(year?.terms ?? []).map((t) => ({ value: t.id, label: t.name }))}
            placeholder="Pick a term"
            searchPlaceholder="Search terms…"
          />
          {errors.term_id && <p className="text-xs text-destructive">{errors.term_id}</p>}
        </Field>
        <div className="flex justify-end gap-2">
          <GhostButton onClick={onClose} disabled={mutation.isPending}>
            Cancel
          </GhostButton>
          <PrimaryButton onClick={submit} disabled={mutation.isPending}>
            {mutation.isPending ? "Creating…" : "Create"}
          </PrimaryButton>
        </div>
      </div>
    </Modal>
  );
}

/** Drafts for every class of a term that has none, after a confirmation. */
function CreateAllDialog({
  years,
  onClose,
  onDone,
}: {
  years: AcademicYear[];
  onClose: () => void;
  onDone: (created: number) => void;
}) {
  const [termId, setTermId] = useState(() => defaultTermId(years));
  const [error, setError] = useState<string | null>(null);
  const label = termOptions(years).find((t) => t.value === termId)?.label;

  const mutation = useMutation({
    mutationFn: () => bulkCreateReportSets(termId),
    onSuccess: (res) => onDone(res.created),
    onError: (err) => setError(formErrorFrom(err, "Couldn't create the term reports.") ?? fieldErrorsFrom(err).term_id ?? null),
  });

  return (
    <Modal open onClose={onClose} title="Create term reports for all classes" maxWidth="max-w-lg">
      <div className="space-y-4">
        <p className="text-sm text-muted-foreground">
          Every class of the term&apos;s academic year that has no term reports for it gets a draft. Classes
          that already have them are left as they are.
        </p>
        {error && (
          <div role="alert" className="rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
            {error}
          </div>
        )}
        <Field label="Term" required>
          <SearchableSelect
            value={termId}
            onChange={(id) => {
              setTermId(id);
              setError(null);
            }}
            options={termOptions(years)}
            placeholder="Pick a term"
            searchPlaceholder="Search terms…"
          />
        </Field>
        <div className="flex justify-end gap-2">
          <GhostButton onClick={onClose} disabled={mutation.isPending}>
            Cancel
          </GhostButton>
          <PrimaryButton
            onClick={() => mutation.mutate()}
            disabled={!termId || mutation.isPending}
            title={!termId ? "Pick a term first" : undefined}
          >
            {mutation.isPending ? "Creating…" : label ? `Create for ${label}` : "Create"}
          </PrimaryButton>
        </div>
      </div>
    </Modal>
  );
}

export function ReportSetListContent() {
  return (
    <PermissionGate appId="exams" action="read" fallback={<AccessDenied />}>
      <ReportSetListInner />
    </PermissionGate>
  );
}
