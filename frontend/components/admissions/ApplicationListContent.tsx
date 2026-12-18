"use client";

/**
 * Applications for admission, as a list or a board (`view=board`).
 *
 * Search, the status tab, the grade level and source filters, the sorted
 * column, the page and the view live in the URL (CB-16), so what is on screen
 * is a link that can be shared. Ticked rows or cards can have their status
 * changed together or be deleted together; the server says which ones it left
 * alone and why, and those reasons are shown rather than dropped.
 */

import { useMemo, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Kanban, List, Paperclip, Plus, X } from "lucide-react";

import { AccessDenied } from "@/components/shared/AccessDenied";
import { ConfirmDialog } from "@/components/shared/ConfirmDialog";
import { Modal } from "@/components/shared/Modal";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { SearchableSelect } from "@/components/shared/SearchableSelect";
import {
  ErpSelect,
  ErpTextarea,
  Field,
  FilterBar,
  FilterInput,
  FilterSelect,
  GhostButton,
  ListTable,
  PageHeader,
  Pager,
  PrimaryButton,
  SortableTh,
  Td,
  Th,
  Tr,
} from "@/components/erp";
import { Button } from "@/components/ui/button";
import { useSettings } from "@/context/settings-context";
import { formErrorFrom } from "@/lib/api-errors";
import { nextSort, sortParam, type SortDir } from "@/lib/list-sort";
import { queryKeys } from "@/lib/query-keys";
import { toast } from "@/lib/toast";
import { useAppPermissions } from "@/lib/use-app-permissions";
import { useUrlFilters } from "@/lib/use-url-filters";
import { cn } from "@/lib/utils";
import {
  ADMISSIONS_APP,
  ADM_LIMITS,
  APPLICATION_STATUSES,
  FEE_STATE_LABELS,
  FEE_STATES,
  SOURCE_LABELS,
  STATUS_LABELS,
  bulkChangeStatus,
  bulkDeleteApplications,
  fetchApplications,
  fetchOptions,
  fetchStatusCounts,
  type ApplicationSource,
  type FeeState,
  type ApplicationStatus,
  type BulkFailure,
  type BulkResult,
} from "@/lib/admissions";

import { ApplicationBoard } from "./ApplicationBoard";
import {
  BulkFailureBanner,
  BulkFailureList,
  FAMILY_EMAIL_HELP,
  StatusBadge,
  bulkStatusChoices,
  noteLabel,
  pluralApplications,
  statusesNeedingNote,
  toldToFamily,
} from "./shared";

const PAGE_SIZE = 25;

type View = "list" | "board";

const FILTER_DEFAULTS = {
  q: "",
  status: "",
  grade_level_id: "",
  source: "",
  fee_state: "",
  view: "list" as View,
  page: 1,
  sort: "",
  dir: "asc" as SortDir,
};

const SOURCES = Object.keys(SOURCE_LABELS) as ApplicationSource[];
const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

// ── Changing the status of the ticked applications ────────────────────────────

function BulkStatusDialog({
  ids,
  choices,
  onChanged,
  onClose,
}: {
  ids: string[];
  /** The statuses this user may set. */
  choices: ApplicationStatus[];
  /** Called once the server has answered, whatever it refused. */
  onChanged: (result: BulkResult) => void;
  onClose: () => void;
}) {
  const [status, setStatus] = useState<ApplicationStatus | "">("");
  const [note, setNote] = useState("");
  const [result, setResult] = useState<BulkResult | null>(null);

  const change = useMutation({
    mutationFn: (to: ApplicationStatus) => bulkChangeStatus(ids, to, note.trim() || null),
    onSuccess: (answer) => {
      onChanged(answer);
      if (answer.failed.length > 0) setResult(answer);
      else onClose();
    },
  });

  if (result) {
    return (
      <Modal open onClose={onClose} title="Change status">
        <div className="space-y-4">
          <p className="text-sm text-foreground">
            {result.done} changed. {result.failed.length} could not be changed:
          </p>
          <BulkFailureList failures={result.failed} className="text-muted-foreground" />
          <div className="flex justify-end">
            <Button type="button" onClick={onClose}>
              Done
            </Button>
          </div>
        </div>
      </Modal>
    );
  }

  const family = status !== "" && toldToFamily(status);
  const needing = status === "" ? [] : statusesNeedingNote(status);
  const help = [
    family ? FAMILY_EMAIL_HELP : "",
    needing.length > 0 ? `Needed for applications whose status is ${needing.join(" or ")}.` : "",
  ]
    .filter(Boolean)
    .join(" ");

  return (
    <Modal open onClose={onClose} title="Change status">
      <form
        className="space-y-4"
        onSubmit={(e) => {
          e.preventDefault();
          if (status !== "") change.mutate(status);
        }}
      >
        <p className="text-sm text-muted-foreground">
          {pluralApplications(ids.length)}{" "}selected. Any that can&apos;t move to the new status are left as they are and
          listed here.
        </p>
        <Field label="New status" required>
          <ErpSelect
            value={status}
            onChange={(e) => {
              setStatus(e.target.value as ApplicationStatus | "");
              if (change.error) change.reset();
            }}
          >
            <option value="">Choose a status</option>
            {choices.map((choice) => (
              <option key={choice} value={choice}>
                {STATUS_LABELS[choice]}
              </option>
            ))}
          </ErpSelect>
        </Field>
        <Field label={`${status === "" ? "Reason" : noteLabel(status)} (optional)`} help={help || undefined}>
          <ErpTextarea
            rows={4}
            maxLength={ADM_LIMITS.decisionNote}
            value={note}
            onChange={(e) => setNote(e.target.value)}
          />
        </Field>
        {change.error && (
          <p role="alert" className="rounded-md border border-destructive/40 bg-destructive/10 p-3 text-sm text-destructive">
            {formErrorFrom(change.error, "Couldn't change the status.") ?? "Couldn't change the status."}
          </p>
        )}
        <div className="flex justify-end gap-2">
          <Button type="button" variant="outline" onClick={onClose} disabled={change.isPending}>
            Cancel
          </Button>
          <Button
            type="submit"
            disabled={status === "" || change.isPending}
            title={status === "" ? "Choose a status first" : undefined}
          >
            {change.isPending ? "Working…" : "Change status"}
          </Button>
        </div>
      </form>
    </Modal>
  );
}

// ── The page ──────────────────────────────────────────────────────────────────

function StatusTab({
  label,
  count,
  pressed,
  onClick,
}: {
  label: string;
  count: number | undefined;
  pressed: boolean;
  onClick: () => void;
}) {
  return (
    <button
      type="button"
      aria-pressed={pressed}
      onClick={onClick}
      className={cn(
        "flex shrink-0 items-center gap-1.5 rounded-md px-2.5 py-1 text-[13px] transition-colors",
        pressed ? "bg-foreground text-background" : "bg-muted text-foreground hover:bg-muted/70",
      )}
    >
      {label}
      {count !== undefined && <span className="tabular-nums opacity-75">{count}</span>}
    </button>
  );
}

function ApplicationListInner() {
  const router = useRouter();
  const queryClient = useQueryClient();
  const { formatDate } = useSettings();
  const { filters, setFilters } = useUrlFilters(FILTER_DEFAULTS);
  const perms = useAppPermissions(ADMISSIONS_APP);

  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [statusOpen, setStatusOpen] = useState(false);
  const [confirmOpen, setConfirmOpen] = useState(false);
  const [deleteFailures, setDeleteFailures] = useState<{ done: number; failed: BulkFailure[] } | null>(null);

  // A value typed into the URL by hand that is not a real choice is ignored.
  const view: View = filters.view === "board" ? "board" : "list";
  const status = (APPLICATION_STATUSES as readonly string[]).includes(filters.status)
    ? (filters.status as ApplicationStatus)
    : undefined;
  const source = SOURCES.includes(filters.source as ApplicationSource) ? (filters.source as ApplicationSource) : undefined;
  const gradeLevelId = UUID.test(filters.grade_level_id) ? filters.grade_level_id : undefined;
  const feeState = FEE_STATES.includes(filters.fee_state as FeeState) ? (filters.fee_state as FeeState) : undefined;

  const shared = { q: filters.q.trim() || undefined, grade_level_id: gradeLevelId, source, fee_state: feeState };
  const params = {
    ...shared,
    status,
    sort: sortParam(filters.sort, filters.dir),
    page: filters.page,
    size: PAGE_SIZE,
  };
  const sortState = { sort: filters.sort, dir: filters.dir };
  const sharedFiltered = Boolean(shared.q || gradeLevelId || source || feeState);
  const filtered = sharedFiltered || Boolean(status);

  const { data, isFetching, error } = useQuery({
    queryKey: queryKeys.admissions.applications.list(params),
    queryFn: () => fetchApplications(params),
    placeholderData: (prev) => prev,
    enabled: view === "list",
  });
  const rows = data?.items ?? [];

  const { data: counts } = useQuery({
    queryKey: queryKeys.admissions.applications.counts(),
    queryFn: fetchStatusCounts,
  });
  const countOf = (s: ApplicationStatus) => (counts ? (counts.find((row) => row.status === s)?.count ?? 0) : undefined);
  const countAll = counts ? counts.reduce((sum, row) => sum + row.count, 0) : undefined;

  const { data: options } = useQuery({
    queryKey: queryKeys.admissions.options(),
    queryFn: fetchOptions,
  });
  const gradeOptions = useMemo(
    () => [
      { value: "", label: "All grade levels" },
      ...(options?.grade_levels ?? []).map((level) => ({ value: level.id, label: level.name })),
    ],
    [options],
  );

  const statusChoices = bulkStatusChoices(perms.canUpdate, perms.has("decide"));
  const selectable = statusChoices.length > 0 || perms.canDelete;

  const refresh = () => queryClient.invalidateQueries({ queryKey: queryKeys.admissions.applications.all() });

  const remove = useMutation({
    mutationFn: () => bulkDeleteApplications([...selected]),
    onSuccess: (result) => {
      setSelected(new Set());
      setConfirmOpen(false);
      setDeleteFailures(result.failed.length > 0 ? result : null);
      if (result.done > 0) toast(`${pluralApplications(result.done)} deleted`);
      refresh();
    },
  });

  /** A selection that outlived a filter change would act on rows no longer on
   *  screen, so it is cleared with every change. */
  const changeFilters = (patch: Partial<typeof FILTER_DEFAULTS>) => {
    setSelected(new Set());
    setFilters({ page: 1, ...patch });
  };
  const onSort = (field: string) => changeFilters(nextSort(sortState, field));

  const allOnPageSelected = rows.length > 0 && rows.every((row) => selected.has(row.id));
  const toggleAll = () =>
    setSelected((prev) => {
      const next = new Set(prev);
      if (allOnPageSelected) rows.forEach((row) => next.delete(row.id));
      else rows.forEach((row) => next.add(row.id));
      return next;
    });
  const toggleOne = (id: string) =>
    setSelected((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });

  const colCount = selectable ? 9 : 8;

  return (
    <>
      <div className="flex h-full min-h-0 min-w-0 flex-col">
        <PageHeader
          title="Applications"
          crumbs={[{ label: "School", href: "/school" }]}
          actions={
            perms.canCreate ? (
              <PrimaryButton onClick={() => router.push("/admissions/applications/new")}>
                <Plus className="size-3.5" aria-hidden="true" />
                New application
              </PrimaryButton>
            ) : undefined
          }
        />

        <FilterBar>
          <FilterInput
            type="search"
            className="sm:w-72"
            placeholder="Search by reference, child or guardian"
            aria-label="Search applications"
            maxLength={ADM_LIMITS.search}
            value={filters.q}
            onChange={(e) => changeFilters({ q: e.target.value })}
          />
          <SearchableSelect
            className="w-full sm:w-48"
            value={gradeLevelId ?? ""}
            onChange={(id) => changeFilters({ grade_level_id: id })}
            options={gradeOptions}
            placeholder="All grade levels"
            searchPlaceholder="Search grade levels"
          />
          <FilterSelect
            aria-label="Source"
            value={source ?? ""}
            onChange={(e) => changeFilters({ source: e.target.value })}
          >
            <option value="">All sources</option>
            {SOURCES.map((s) => (
              <option key={s} value={s}>
                {SOURCE_LABELS[s]}
              </option>
            ))}
          </FilterSelect>
          <FilterSelect
            aria-label="Application fee"
            value={feeState ?? ""}
            onChange={(e) => changeFilters({ fee_state: e.target.value })}
          >
            <option value="">Any fee state</option>
            {FEE_STATES.map((f) => (
              <option key={f} value={f}>
                {f === "not_required" ? "No fee asked" : `Fee ${FEE_STATE_LABELS[f].toLowerCase()}`}
              </option>
            ))}
          </FilterSelect>
          <div
            role="group"
            aria-label="View"
            className="flex shrink-0 overflow-hidden rounded-md border border-border text-[13px] sm:ml-auto"
          >
            {(["list", "board"] as const).map((v) => (
              <button
                key={v}
                type="button"
                aria-pressed={view === v}
                onClick={() => {
                  if (v === view) return;
                  setSelected(new Set());
                  setFilters({ view: v });
                }}
                className={cn(
                  "flex h-8 items-center gap-1.5 px-3 transition-colors",
                  view === v ? "bg-foreground text-background" : "bg-card text-muted-foreground hover:text-foreground",
                )}
              >
                {v === "list" ? (
                  <List className="size-3.5" aria-hidden="true" />
                ) : (
                  <Kanban className="size-3.5" aria-hidden="true" />
                )}
                {v === "list" ? "List" : "Board"}
              </button>
            ))}
          </div>
        </FilterBar>

        {/* The board has a column for every status, so the tabs are the list's. */}
        {view === "list" && (
          <div
            role="group"
            aria-label="Status"
            className="flex shrink-0 gap-1.5 overflow-x-auto border-b border-border bg-card px-4 py-2"
          >
            <StatusTab label="All" count={countAll} pressed={!status} onClick={() => changeFilters({ status: "" })} />
            {APPLICATION_STATUSES.map((s) => (
              <StatusTab
                key={s}
                label={STATUS_LABELS[s]}
                count={countOf(s)}
                pressed={status === s}
                onClick={() => changeFilters({ status: s })}
              />
            ))}
          </div>
        )}

        {selectable && selected.size > 0 && (
          <div
            role="group"
            aria-label="Selected applications"
            className="flex shrink-0 flex-wrap items-center gap-2 border-b border-border bg-primary/5 px-4 py-2 text-[13px]"
          >
            <span className="font-medium text-foreground">{selected.size} selected</span>
            {statusChoices.length > 0 && <GhostButton onClick={() => setStatusOpen(true)}>Change status</GhostButton>}
            {perms.canDelete && (
              <GhostButton
                onClick={() => {
                  remove.reset();
                  setConfirmOpen(true);
                }}
              >
                Delete ({selected.size})
              </GhostButton>
            )}
            <button
              type="button"
              onClick={() => setSelected(new Set())}
              className="ml-auto flex items-center gap-1 text-muted-foreground hover:text-foreground"
            >
              <X className="size-3.5" aria-hidden="true" />
              Clear selection
            </button>
          </div>
        )}

        <div className="flex min-h-0 min-w-0 flex-1 flex-col bg-card">
          {deleteFailures && (
            <BulkFailureBanner
              summary={`${pluralApplications(deleteFailures.done)} deleted. ${deleteFailures.failed.length} could not be deleted:`}
              failures={deleteFailures.failed}
              onDismiss={() => setDeleteFailures(null)}
            />
          )}

          {view === "board" ? (
            <ApplicationBoard
              filters={shared}
              filtered={sharedFiltered}
              selectable={selectable}
              selected={selected}
              onToggle={toggleOne}
            />
          ) : (
            <div className="min-h-0 flex-1 overflow-auto">
              {error && (
                <div role="alert" className="border-b border-destructive/30 bg-destructive/5 px-6 py-3 text-sm text-destructive">
                  {formErrorFrom(error, "Couldn't load the applications.")}
                </div>
              )}
              <ListTable
                minWidth="min-w-[1040px]"
                head={
                  <>
                    {selectable && (
                      <Th className="w-10">
                        <input
                          type="checkbox"
                          aria-label="Select every application on this page"
                          checked={allOnPageSelected}
                          onChange={toggleAll}
                          className="size-3.5 cursor-pointer"
                        />
                      </Th>
                    )}
                    <SortableTh field="reference" state={sortState} onSort={onSort}>Reference</SortableTh>
                    <SortableTh field="child_name" state={sortState} onSort={onSort}>Child</SortableTh>
                    <SortableTh field="date_of_birth" state={sortState} onSort={onSort}>Date of birth</SortableTh>
                    <SortableTh field="grade_level" state={sortState} onSort={onSort}>Applying for</SortableTh>
                    <SortableTh field="guardian_name" state={sortState} onSort={onSort}>Guardian</SortableTh>
                    <SortableTh field="status" state={sortState} onSort={onSort}>Status</SortableTh>
                    <SortableTh field="fee_state" state={sortState} onSort={onSort}>Fee</SortableTh>
                    <SortableTh field="created_at" state={sortState} onSort={onSort}>Received</SortableTh>
                  </>
                }
              >
                {rows.map((row) => {
                  const contact = [row.contact_phone, row.contact_email].filter(Boolean).join(" · ");
                  const documents = `${row.document_count} document${row.document_count === 1 ? "" : "s"}`;
                  return (
                    <Tr key={row.id} highlight={selected.has(row.id)}>
                      {selectable && (
                        <Td>
                          <input
                            type="checkbox"
                            aria-label={`Select ${row.child_name}`}
                            checked={selected.has(row.id)}
                            onChange={() => toggleOne(row.id)}
                            className="size-3.5 cursor-pointer"
                          />
                        </Td>
                      )}
                      <Td className="max-w-[10rem] truncate font-mono text-[13px]" title={row.reference}>
                        {row.reference}
                      </Td>
                      <Td className="max-w-[16rem]">
                        <span className="flex items-center gap-2">
                          <Link
                            href={`/admissions/applications/${row.id}`}
                            title={row.child_name}
                            className="truncate font-medium text-primary underline-offset-2 hover:underline"
                          >
                            {row.child_name}
                          </Link>
                          {row.document_count > 0 && (
                            <span
                              title={documents}
                              className="inline-flex shrink-0 items-center gap-0.5 text-xs tabular-nums text-muted-foreground"
                            >
                              <Paperclip className="size-3" aria-hidden="true" />
                              {row.document_count}
                              <span className="sr-only"> {row.document_count === 1 ? "document" : "documents"}</span>
                            </span>
                          )}
                        </span>
                      </Td>
                      <Td className="whitespace-nowrap">{formatDate(row.date_of_birth)}</Td>
                      <Td className="max-w-[10rem] truncate" title={row.grade_level.name}>
                        {row.grade_level.name}
                      </Td>
                      <Td className="max-w-[16rem]">
                        <span className="block truncate" title={row.guardian_name ?? undefined}>
                          {row.guardian_name ?? <span className="text-muted-foreground">Not given</span>}
                        </span>
                        {contact && (
                          <span className="block truncate text-xs text-muted-foreground" title={contact}>
                            {contact}
                          </span>
                        )}
                      </Td>
                      <Td>
                        <StatusBadge status={row.status} />
                      </Td>
                      <Td className="whitespace-nowrap">
                        {row.fee_state === "not_required" ? (
                          <span className="text-muted-foreground">—</span>
                        ) : (
                          <span className={row.fee_state === "unpaid" ? "text-amber-700 dark:text-amber-400" : undefined}>
                            {FEE_STATE_LABELS[row.fee_state]}
                          </span>
                        )}
                      </Td>
                      <Td className="whitespace-nowrap text-muted-foreground">{formatDate(row.created_at)}</Td>
                    </Tr>
                  );
                })}
                {rows.length === 0 && (
                  <Tr>
                    <Td colSpan={colCount} align="center">
                      <span className="text-muted-foreground">
                        {error
                          ? "Nothing to show."
                          : data === undefined
                            ? "Loading applications…"
                            : filtered
                              ? "No applications match these filters."
                              : "No applications yet."}
                      </span>
                    </Td>
                  </Tr>
                )}
              </ListTable>
            </div>
          )}
        </div>

        {view === "list" && (
          <div className="flex shrink-0 items-center justify-between gap-3 border-t border-border bg-card px-4 py-2.5">
            <Pager
              page={data?.page ?? filters.page}
              pages={data?.pages ?? 1}
              size={data?.size ?? PAGE_SIZE}
              total={data?.total ?? 0}
              busy={isFetching}
              noun={filtered ? "matching applications" : "applications"}
              onPage={(page) => {
                setSelected(new Set());
                setFilters({ page });
              }}
            />
          </div>
        )}
      </div>

      {statusOpen && (
        <BulkStatusDialog
          ids={[...selected]}
          choices={statusChoices}
          onChanged={(result) => {
            setSelected(new Set());
            toast(`${result.done} changed`, result.done > 0 ? "success" : "warning");
            refresh();
          }}
          onClose={() => setStatusOpen(false)}
        />
      )}

      <ConfirmDialog
        open={confirmOpen}
        title={`Delete ${pluralApplications(selected.size)}?`}
        message="They are deleted for good, with their documents. An application that became a student can't be deleted."
        confirmLabel="Delete permanently"
        destructive
        pending={remove.isPending}
        error={remove.error ? formErrorFrom(remove.error, "Couldn't delete the applications.") : undefined}
        onConfirm={() => remove.mutate()}
        onCancel={() => setConfirmOpen(false)}
      />
    </>
  );
}

export function ApplicationListContent() {
  return (
    <PermissionGate appId={ADMISSIONS_APP} action="read" fallback={<AccessDenied />}>
      <ApplicationListInner />
    </PermissionGate>
  );
}
