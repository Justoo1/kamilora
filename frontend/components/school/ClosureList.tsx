"use client";

/**
 * School closures (holidays, breaks, days the school is shut), edited in
 * place like the periods. Paged and sorted on the server; search, the
 * upcoming/past filter, the date range, sort and page live in the URL
 * (CB-16). Two closures can't overlap, and a closure can't cover days that
 * already have registers: the API's messages land under the field they name.
 * Timetables publish no lesson on a closure day, and no register is taken.
 */

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Pencil, Trash2, Wand2 } from "lucide-react";

import { AccessDenied } from "@/components/shared/AccessDenied";
import { ConfirmDialog } from "@/components/shared/ConfirmDialog";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { SetupPresetDialog } from "@/components/school/SetupPresetDialog";
import {
  ErpInput,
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
import {
  clearField,
  fieldErrorsFrom,
  formErrorFrom,
  type FieldErrors,
} from "@/lib/api-errors";
import { nextSort, sortParam, type SortDir } from "@/lib/list-sort";
import { queryKeys } from "@/lib/query-keys";
import {
  CLOSURE_STATE_LABELS,
  CLOSURE_WHEN_LABELS,
  MAX_LEN,
  bulkDeleteClosures,
  createClosure,
  deleteClosure,
  fetchClosures,
  updateClosure,
  type Closure,
  type ClosureInput,
  type ClosureState,
  type ClosureWhen,
} from "@/lib/school";
import { toast } from "@/lib/toast";
import { useAppPermissions } from "@/lib/use-app-permissions";
import { useUnsavedChanges } from "@/lib/use-unsaved-changes";
import { useUrlFilters } from "@/lib/use-url-filters";

const PAGE_SIZE = 50;

const FILTER_DEFAULTS = {
  q: "",
  when: "upcoming",
  from: "",
  to: "",
  page: 1,
  sort: "",
  dir: "asc" as SortDir,
};

const STATE_TONE: Record<ClosureState, "info" | "warn" | "neutral"> = {
  upcoming: "info",
  current: "warn",
  past: "neutral",
};

interface Draft {
  id: string | null; // null = new row
  name: string;
  start_date: string; // "YYYY-MM-DD"
  end_date: string;
  note: string;
}

function FieldError({ message }: { message?: string }) {
  return message ? <p className="mt-1 text-xs text-destructive">{message}</p> : null;
}

const daysLabel = (n: number) => `${n} day${n === 1 ? "" : "s"}`;
const plural = (n: number) => `${n} closure${n === 1 ? "" : "s"}`;

function toInput(d: Draft): ClosureInput {
  return {
    name: d.name.trim(),
    start_date: d.start_date,
    end_date: d.end_date,
    note: d.note.trim() || null,
  };
}

function ClosureInner() {
  const { filters, setFilters } = useUrlFilters(FILTER_DEFAULTS);
  const { formatDate } = useSettings();
  const queryClient = useQueryClient();
  const canConfigure = useAppPermissions("school").has("configure");

  const [draft, setDraft] = useState<Draft | null>(null);
  const [presetOpen, setPresetOpen] = useState(false);
  const [errors, setErrors] = useState<FieldErrors>({});
  const [rowError, setRowError] = useState<string | null>(null);
  const [toDelete, setToDelete] = useState<Closure | null>(null);
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [bulkOpen, setBulkOpen] = useState(false);

  const when = (Object.keys(CLOSURE_WHEN_LABELS) as ClosureWhen[]).includes(
    filters.when as ClosureWhen,
  )
    ? (filters.when as ClosureWhen)
    : "upcoming";
  const params = {
    q: filters.q.trim() || undefined,
    when,
    date_from: filters.from || undefined,
    date_to: filters.to || undefined,
    sort: sortParam(filters.sort, filters.dir),
    page: filters.page,
    size: PAGE_SIZE,
  };
  const sortState = { sort: filters.sort, dir: filters.dir };

  const { data, isFetching, error } = useQuery({
    queryKey: queryKeys.school.closures.list(params),
    queryFn: () => fetchClosures(params),
    placeholderData: (prev) => prev,
  });
  const rows = data?.items ?? [];

  const original = draft?.id ? rows.find((c) => c.id === draft.id) : undefined;
  const dirty = draft
    ? draft.id === null
      ? Boolean(draft.name.trim() || draft.note.trim())
      : !!original &&
        (draft.name.trim() !== original.name ||
          draft.start_date !== original.start_date ||
          draft.end_date !== original.end_date ||
          (draft.note.trim() || null) !== original.note)
    : false;

  const invalidate = () => {
    queryClient.invalidateQueries({ queryKey: queryKeys.school.closures.all() });
    queryClient.invalidateQueries({ queryKey: queryKeys.school.timetable.all() });
    queryClient.invalidateQueries({ queryKey: queryKeys.school.dashboard() });
    queryClient.invalidateQueries({ queryKey: queryKeys.attendance.all() });
  };

  const closeEditor = () => {
    setDraft(null);
    setErrors({});
    setRowError(null);
  };

  const saveMutation = useMutation({
    mutationFn: (d: Draft) => (d.id ? updateClosure(d.id, toInput(d)) : createClosure(toInput(d))),
    onSuccess: () => {
      closeEditor();
      invalidate();
      toast("Saved");
    },
    onError: (err) => {
      setErrors(fieldErrorsFrom(err));
      setRowError(formErrorFrom(err, "Couldn't save the closure."));
    },
  });

  const deleteMutation = useMutation({
    mutationFn: (id: string) => deleteClosure(id),
    onSuccess: (_, id) => {
      setToDelete(null);
      setSelected((prev) => {
        const next = new Set(prev);
        next.delete(id);
        return next;
      });
      invalidate();
      toast("Deleted");
    },
  });

  const bulkMutation = useMutation({
    mutationFn: () => bulkDeleteClosures([...selected]),
    onSuccess: (result) => {
      setSelected(new Set());
      setBulkOpen(false);
      if (result.deleted > 0) toast(`Deleted ${plural(result.deleted)}`);
      invalidate();
    },
  });

  const { guard, dialog } = useUnsavedChanges(dirty && !saveMutation.isPending);

  const startEdit = (closure: Closure | null) =>
    guard(() => {
      setErrors({});
      setRowError(null);
      setDraft(
        closure
          ? {
              id: closure.id,
              name: closure.name,
              start_date: closure.start_date,
              end_date: closure.end_date,
              note: closure.note ?? "",
            }
          : { id: null, name: "", start_date: "", end_date: "", note: "" },
      );
    });

  const save = () => {
    if (!draft) return;
    const next: FieldErrors = {};
    if (!draft.name.trim()) next.name = "Name is required.";
    if (!draft.start_date) next.start_date = "Start date is required.";
    if (!draft.end_date) next.end_date = "End date is required.";
    else if (draft.start_date && draft.end_date < draft.start_date)
      next.end_date = "End date must be on or after Start date.";
    setErrors(next);
    setRowError(null);
    if (Object.keys(next).length) return;
    saveMutation.mutate(draft);
  };

  const changeFilters = (patch: Partial<typeof FILTER_DEFAULTS>) => {
    setSelected(new Set());
    setFilters({ page: 1, ...patch });
  };
  const onSort = (field: string) => changeFilters(nextSort(sortState, field));
  const patch = (p: Partial<Draft>, field: string) => {
    setDraft((d) => (d ? { ...d, ...p } : d));
    setErrors((prev) => clearField(prev, field));
    setRowError(null);
  };

  const onKeyDown = (e: React.KeyboardEvent) => {
    if (e.key === "Enter") {
      e.preventDefault();
      save();
    }
    if (e.key === "Escape") guard(closeEditor);
  };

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

  const filtered = Boolean(filters.q || filters.from || filters.to);
  const noun = `${filtered ? "matching " : ""}${when === "all" ? "" : `${when} `}closures`;
  const colCount = canConfigure ? 8 : 6;

  const editorRow = (key: string) =>
    draft && (
      <Tr key={key} highlight>
        {canConfigure && <Td />}
        <Td>
          <ErpInput
            aria-label="Closure name"
            value={draft.name}
            maxLength={MAX_LEN.closureName}
            autoFocus
            placeholder="Easter break"
            onChange={(e) => patch({ name: e.target.value }, "name")}
            onKeyDown={onKeyDown}
          />
          <FieldError message={errors.name} />
          {rowError && <p className="mt-1 text-xs text-destructive">{rowError}</p>}
        </Td>
        <Td>
          <ErpInput
            aria-label="Start date"
            type="date"
            className="w-40"
            value={draft.start_date}
            onChange={(e) => patch({ start_date: e.target.value }, "start_date")}
            onKeyDown={onKeyDown}
          />
          <FieldError message={errors.start_date} />
        </Td>
        <Td>
          <ErpInput
            aria-label="End date"
            type="date"
            className="w-40"
            min={draft.start_date || undefined}
            value={draft.end_date}
            onChange={(e) => patch({ end_date: e.target.value }, "end_date")}
            onKeyDown={onKeyDown}
          />
          <FieldError message={errors.end_date} />
        </Td>
        <Td />
        <Td />
        <Td>
          <ErpInput
            aria-label="Note"
            value={draft.note}
            maxLength={MAX_LEN.closureNote}
            placeholder="Optional"
            onChange={(e) => patch({ note: e.target.value }, "note")}
            onKeyDown={onKeyDown}
          />
          <FieldError message={errors.note} />
        </Td>
        <Td>
          <div className="flex items-center justify-end gap-2">
            <GhostButton onClick={() => guard(closeEditor)}>Cancel</GhostButton>
            <PrimaryButton
              onClick={save}
              disabled={saveMutation.isPending || (draft.id !== null && !dirty)}
              title={draft.id !== null && !dirty ? "Nothing has changed yet" : undefined}
            >
              {saveMutation.isPending ? "Saving…" : "Save"}
            </PrimaryButton>
          </div>
        </Td>
      </Tr>
    );

  return (
    <>
      <ListPage
        title="Closures"
        crumbs={[{ label: "School", href: "/school" }]}
        scrollKey={filters.page}
        actions={
          canConfigure ? (
            <div className="flex flex-wrap items-center gap-2">
              {selected.size > 0 && (
                <GhostButton
                  onClick={() => {
                    bulkMutation.reset();
                    setBulkOpen(true);
                  }}
                >
                  Delete ({selected.size})
                </GhostButton>
              )}
              <GhostButton
                onClick={() => guard(() => {
                  closeEditor();
                  setPresetOpen(true);
                })}
                title="Add Ghana's public holidays and GES breaks for an academic year"
              >
                <Wand2 className="size-3.5" />
                Fill in for me
              </GhostButton>
              <PrimaryButton
                onClick={() => startEdit(null)}
                disabled={draft?.id === null}
                title={draft?.id === null ? "Finish the new closure first" : undefined}
              >
                New Closure
              </PrimaryButton>
            </div>
          ) : undefined
        }
        filters={
          <>
            <FilterInput
              type="search"
              placeholder="Search by name or note…"
              aria-label="Search closures"
              maxLength={MAX_LEN.search}
              value={filters.q}
              onChange={(e) => changeFilters({ q: e.target.value })}
            />
            <FilterSelect
              aria-label="Which closures"
              value={when}
              onChange={(e) => changeFilters({ when: e.target.value })}
            >
              {(Object.keys(CLOSURE_WHEN_LABELS) as ClosureWhen[]).map((w) => (
                <option key={w} value={w}>
                  {CLOSURE_WHEN_LABELS[w]}
                </option>
              ))}
            </FilterSelect>
            <FilterInput
              type="date"
              aria-label="From"
              title="Closures on or after this date"
              className="sm:w-40"
              max={filters.to || undefined}
              value={filters.from}
              onChange={(e) => changeFilters({ from: e.target.value })}
            />
            <FilterInput
              type="date"
              aria-label="To"
              title="Closures on or before this date"
              className="sm:w-40"
              min={filters.from || undefined}
              value={filters.to}
              onChange={(e) => changeFilters({ to: e.target.value })}
            />
          </>
        }
        footer={
          <Pager
            page={filters.page}
            pages={data?.pages ?? 1}
            size={PAGE_SIZE}
            total={data?.total ?? 0}
            busy={isFetching}
            noun={noun}
            onPage={(page) => {
              setSelected(new Set());
              setFilters({ page });
            }}
          />
        }
      >
        {error && (
          <div className="border-b border-destructive/30 bg-destructive/5 px-6 py-3 text-sm text-destructive">
            {formErrorFrom(error, "Couldn't load the closures.")}
          </div>
        )}
        <p className="border-b border-border px-6 py-2.5 text-[13px] text-muted-foreground">
          Days the whole school is shut: holidays and breaks. Both dates count. No lessons are put
          on the calendar and no registers are taken on these days; closures can&apos;t overlap.
        </p>
        <ListTable
          minWidth="min-w-[960px]"
          head={
            <>
              {canConfigure && (
                <Th className="w-0">
                  <input
                    type="checkbox"
                    aria-label="Select every closure on this page"
                    checked={allOnPageSelected}
                    onChange={toggleAll}
                    className="size-3.5"
                  />
                </Th>
              )}
              <SortableTh field="name" state={sortState} onSort={onSort}>Name</SortableTh>
              <SortableTh field="start_date" state={sortState} onSort={onSort}>Start</SortableTh>
              <SortableTh field="end_date" state={sortState} onSort={onSort}>End</SortableTh>
              <Th align="right">Days</Th>
              <Th>Status</Th>
              <Th>Note</Th>
              {canConfigure && <Th className="w-0"><span className="sr-only">Actions</span></Th>}
            </>
          }
        >
          {draft?.id === null && editorRow("new")}
          {rows.map((c) =>
            draft?.id === c.id ? (
              editorRow(c.id)
            ) : (
              <Tr key={c.id} highlight={selected.has(c.id)}>
                {canConfigure && (
                  <Td>
                    <input
                      type="checkbox"
                      aria-label={`Select ${c.name}`}
                      checked={selected.has(c.id)}
                      onChange={() => toggleOne(c.id)}
                      className="size-3.5"
                    />
                  </Td>
                )}
                <Td className="max-w-[18rem] truncate" title={c.name}>{c.name}</Td>
                <Td className="whitespace-nowrap">{formatDate(c.start_date)}</Td>
                <Td className="whitespace-nowrap">{formatDate(c.end_date)}</Td>
                <Td align="right" className="tabular-nums" title={daysLabel(c.days)}>{c.days}</Td>
                <Td>
                  <StatusPill tone={STATE_TONE[c.state]}>{CLOSURE_STATE_LABELS[c.state]}</StatusPill>
                </Td>
                <Td className="max-w-[16rem] truncate text-muted-foreground" title={c.note ?? undefined}>
                  {c.note ?? ""}
                </Td>
                {canConfigure && (
                  <Td>
                    <div className="flex items-center justify-end gap-1">
                      <button
                        type="button"
                        aria-label={`Edit ${c.name}`}
                        title="Edit"
                        onClick={() => startEdit(c)}
                        className="flex size-7 items-center justify-center rounded-md text-muted-foreground hover:bg-muted hover:text-foreground"
                      >
                        <Pencil className="size-3.5" />
                      </button>
                      <button
                        type="button"
                        aria-label={`Delete ${c.name}`}
                        title="Delete"
                        onClick={() => {
                          deleteMutation.reset();
                          setToDelete(c);
                        }}
                        className="flex size-7 items-center justify-center rounded-md text-muted-foreground hover:bg-muted hover:text-destructive"
                      >
                        <Trash2 className="size-3.5" />
                      </button>
                    </div>
                  </Td>
                )}
              </Tr>
            ),
          )}
          {rows.length === 0 && draft?.id !== null && (
            <Tr>
              <Td colSpan={colCount} align="center">
                <span className="text-muted-foreground">
                  {data === undefined && !error
                    ? "Loading closures…"
                    : filtered
                      ? "No closure matches these filters."
                      : when === "past"
                        ? "No past closures."
                        : when === "upcoming"
                          ? "No upcoming closures. Add the school's holidays and breaks."
                          : "No closures yet. Add the school's holidays and breaks."}
                </span>
                {data !== undefined && !filtered && canConfigure && when !== "past" && (
                  <div className="mt-3 flex justify-center">
                    <PrimaryButton onClick={() => setPresetOpen(true)}>
                      <Wand2 className="size-3.5" />
                      Fill in the public holidays for me
                    </PrimaryButton>
                  </div>
                )}
              </Td>
            </Tr>
          )}
        </ListTable>
      </ListPage>

      <ConfirmDialog
        open={toDelete !== null}
        title={`Delete ${toDelete?.name ?? "closure"}?`}
        message="Its days become school days again. A term already on teachers' calendars will need publishing again."
        confirmLabel="Delete"
        destructive
        pending={deleteMutation.isPending}
        error={deleteMutation.error ?? undefined}
        onConfirm={() => toDelete && deleteMutation.mutate(toDelete.id)}
        onCancel={() => setToDelete(null)}
      />
      <ConfirmDialog
        open={bulkOpen}
        title={`Delete ${plural(selected.size)}?`}
        message="Their days become school days again. A term already on teachers' calendars will need publishing again."
        confirmLabel="Delete"
        destructive
        pending={bulkMutation.isPending}
        error={bulkMutation.error ?? undefined}
        onConfirm={() => bulkMutation.mutate()}
        onCancel={() => setBulkOpen(false)}
      />
      <SetupPresetDialog
        open={presetOpen}
        onClose={() => setPresetOpen(false)}
        kind="closures"
        title="Fill in the closures"
        onDone={invalidate}
      />
      {dialog}
    </>
  );
}

export function ClosureList() {
  return (
    <PermissionGate appId="school" action="read" fallback={<AccessDenied />}>
      <ClosureInner />
    </PermissionGate>
  );
}
