"use client";

/**
 * The school day's periods ("Period 1, 08:00–08:40", "Break"), edited in
 * place like grade levels. The number orders the rows of every timetable
 * grid; a break is a shaded row nobody can put a lesson in. Active periods
 * may not overlap, and a period with lessons can't be deleted (mark it
 * inactive instead): the API's messages land under the field they name.
 * "Fill in the school day" writes a ready-made Primary, JHS or SHS day,
 * chosen from the school's level (PeriodPresetDialog).
 */

import { useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Pencil, Trash2, Wand2 } from "lucide-react";

import { AccessDenied } from "@/components/shared/AccessDenied";
import { ConfirmDialog } from "@/components/shared/ConfirmDialog";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { PeriodPresetDialog } from "@/components/school/PeriodPresetDialog";
import {
  ErpInput,
  FilterInput,
  GhostButton,
  ListPage,
  ListTable,
  PrimaryButton,
  SortableTh,
  StatusPill,
  Td,
  Th,
  Tr,
} from "@/components/erp";
import {
  clearField,
  fieldErrorsFrom,
  formErrorFrom,
  type FieldErrors,
} from "@/lib/api-errors";
import { nextSort, sortRows, type SortDir } from "@/lib/list-sort";
import { queryKeys } from "@/lib/query-keys";
import {
  MAX_LEN,
  createPeriod,
  deletePeriod,
  fetchPeriods,
  hm,
  updatePeriod,
  type Period,
  type PeriodInput,
} from "@/lib/school";
import { toast } from "@/lib/toast";
import { useAppPermissions } from "@/lib/use-app-permissions";
import { useUnsavedChanges } from "@/lib/use-unsaved-changes";
import { useUrlFilters } from "@/lib/use-url-filters";

const FILTER_DEFAULTS = { q: "", sort: "", dir: "asc" as SortDir };
const MIN_NUMBER = 1;
const MAX_NUMBER = 99;

interface Draft {
  id: string | null; // null = new row
  name: string;
  sequence: string;
  start_time: string; // "HH:MM"
  end_time: string;
  is_break: boolean;
  is_active: boolean;
}

function FieldError({ message }: { message?: string }) {
  return message ? <p className="mt-1 text-xs text-destructive">{message}</p> : null;
}

const lessonsLabel = (n: number) => `${n} lesson${n === 1 ? "" : "s"}`;

/** "HH:MM" + minutes, clamped to the day. */
function addMinutes(t: string, minutes: number): string {
  const [h, m] = t.split(":").map(Number);
  const total = Math.min(h * 60 + m + minutes, 23 * 60 + 59);
  return `${String(Math.floor(total / 60)).padStart(2, "0")}:${String(total % 60).padStart(2, "0")}`;
}

function toInput(d: Draft): PeriodInput {
  return {
    name: d.name.trim(),
    sequence: Number(d.sequence),
    start_time: d.start_time,
    end_time: d.end_time,
    is_break: d.is_break,
    is_active: d.is_active,
  };
}

function PeriodInner() {
  const { filters, setFilters } = useUrlFilters(FILTER_DEFAULTS);
  const queryClient = useQueryClient();
  const canConfigure = useAppPermissions("school").has("configure");

  const [draft, setDraft] = useState<Draft | null>(null);
  const [errors, setErrors] = useState<FieldErrors>({});
  const [rowError, setRowError] = useState<string | null>(null);
  const [toDelete, setToDelete] = useState<Period | null>(null);
  const [presetOpen, setPresetOpen] = useState(false);

  const { data: periods, error } = useQuery({
    queryKey: queryKeys.school.periods(),
    queryFn: fetchPeriods,
  });

  const sortState = { sort: filters.sort, dir: filters.dir };
  const rows = useMemo(() => {
    const q = filters.q.trim().toLowerCase();
    const matched = (periods ?? []).filter((p) => !q || p.name.toLowerCase().includes(q));
    if (!filters.sort) return matched; // the API's order: by number
    return sortRows(matched, { sort: filters.sort, dir: filters.dir }, {
      sequence: (p) => p.sequence,
      name: (p) => p.name,
      start_time: (p) => p.start_time,
      end_time: (p) => p.end_time,
      is_break: (p) => p.is_break,
      is_active: (p) => p.is_active,
      lesson_count: (p) => p.lesson_count,
    });
  }, [periods, filters.q, filters.sort, filters.dir]);

  const original = draft?.id ? periods?.find((p) => p.id === draft.id) : undefined;
  const dirty = draft
    ? draft.id === null
      ? Boolean(draft.name.trim())
      : !!original &&
        (draft.name.trim() !== original.name ||
          draft.sequence !== String(original.sequence) ||
          draft.start_time !== hm(original.start_time) ||
          draft.end_time !== hm(original.end_time) ||
          draft.is_break !== original.is_break ||
          draft.is_active !== original.is_active)
    : false;

  const invalidate = () => {
    queryClient.invalidateQueries({ queryKey: queryKeys.school.periods() });
    queryClient.invalidateQueries({ queryKey: queryKeys.school.timetable.all() });
  };

  const closeEditor = () => {
    setDraft(null);
    setErrors({});
    setRowError(null);
  };

  const saveMutation = useMutation({
    mutationFn: (d: Draft) => (d.id ? updatePeriod(d.id, toInput(d)) : createPeriod(toInput(d))),
    onSuccess: () => {
      closeEditor();
      invalidate();
      toast("Saved");
    },
    onError: (err) => {
      setErrors(fieldErrorsFrom(err));
      setRowError(formErrorFrom(err, "Couldn't save the period."));
    },
  });

  const deleteMutation = useMutation({
    mutationFn: (id: string) => deletePeriod(id),
    onSuccess: () => {
      setToDelete(null);
      invalidate();
      toast("Deleted");
    },
  });

  const { guard, dialog } = useUnsavedChanges(dirty && !saveMutation.isPending);

  const startEdit = (period: Period | null) =>
    guard(() => {
      setErrors({});
      setRowError(null);
      if (period) {
        setDraft({
          id: period.id,
          name: period.name,
          sequence: String(period.sequence),
          start_time: hm(period.start_time),
          end_time: hm(period.end_time),
          is_break: period.is_break,
          is_active: period.is_active,
        });
        return;
      }
      // A new period follows the last one: next number, starting when it ends.
      const list = periods ?? [];
      const highest = Math.max(0, ...list.map((p) => p.sequence));
      const last = [...list].sort((a, b) => a.end_time.localeCompare(b.end_time)).at(-1);
      const start = last ? hm(last.end_time) : "08:00";
      setDraft({
        id: null,
        name: "",
        sequence: String(Math.min(highest + 1, MAX_NUMBER)),
        start_time: start,
        end_time: addMinutes(start, 40),
        is_break: false,
        is_active: true,
      });
    });

  const save = () => {
    if (!draft) return;
    const next: FieldErrors = {};
    if (!draft.name.trim()) next.name = "Name is required.";
    const n = Number(draft.sequence);
    if (!draft.sequence.trim() || !Number.isInteger(n)) next.sequence = "Number must be a whole number.";
    else if (n < MIN_NUMBER || n > MAX_NUMBER)
      next.sequence = `Number must be between ${MIN_NUMBER} and ${MAX_NUMBER}.`;
    if (!draft.start_time) next.start_time = "Start time is required.";
    if (!draft.end_time) next.end_time = "End time is required.";
    else if (draft.start_time && draft.end_time <= draft.start_time)
      next.end_time = "End time must be after Start time.";
    setErrors(next);
    setRowError(null);
    if (Object.keys(next).length) return;
    saveMutation.mutate(draft);
  };

  const onSort = (field: string) => setFilters(nextSort(sortState, field));
  const patch = (p: Partial<Draft>, field: string) => {
    setDraft((d) => (d ? { ...d, ...p } : d));
    setErrors((prev) => clearField(prev, field));
  };

  const onKeyDown = (e: React.KeyboardEvent) => {
    if (e.key === "Enter") {
      e.preventDefault();
      save();
    }
    if (e.key === "Escape") guard(closeEditor);
  };

  const editorRow = (key: string) =>
    draft && (
      <Tr key={key} highlight>
        <Td>
          <ErpInput
            aria-label="Number"
            type="number"
            min={MIN_NUMBER}
            max={MAX_NUMBER}
            step={1}
            className="w-20"
            value={draft.sequence}
            onChange={(e) => patch({ sequence: e.target.value }, "sequence")}
            onKeyDown={onKeyDown}
          />
          <FieldError message={errors.sequence} />
        </Td>
        <Td>
          <ErpInput
            aria-label="Period name"
            value={draft.name}
            maxLength={MAX_LEN.periodName}
            autoFocus
            placeholder="Period 1"
            onChange={(e) => patch({ name: e.target.value }, "name")}
            onKeyDown={onKeyDown}
          />
          <FieldError message={errors.name} />
          {rowError && <p className="mt-1 text-xs text-destructive">{rowError}</p>}
        </Td>
        <Td>
          <ErpInput
            aria-label="Start time"
            type="time"
            className="w-32"
            value={draft.start_time}
            onChange={(e) => patch({ start_time: e.target.value }, "start_time")}
            onKeyDown={onKeyDown}
          />
          <FieldError message={errors.start_time} />
        </Td>
        <Td>
          <ErpInput
            aria-label="End time"
            type="time"
            className="w-32"
            value={draft.end_time}
            onChange={(e) => patch({ end_time: e.target.value }, "end_time")}
            onKeyDown={onKeyDown}
          />
          <FieldError message={errors.end_time} />
        </Td>
        <Td>
          <label className="flex items-center gap-2 pt-2 text-[13px]">
            <input
              type="checkbox"
              checked={draft.is_break}
              onChange={(e) => patch({ is_break: e.target.checked }, "is_break")}
              className="size-3.5"
            />
            Break
          </label>
          <FieldError message={errors.is_break} />
        </Td>
        <Td>
          <label className="flex items-center gap-2 pt-2 text-[13px]">
            <input
              type="checkbox"
              checked={draft.is_active}
              onChange={(e) => patch({ is_active: e.target.checked }, "is_active")}
              className="size-3.5"
            />
            Active
          </label>
          <FieldError message={errors.is_active} />
        </Td>
        <Td align="right" className="tabular-nums pt-4">{original?.lesson_count ?? 0}</Td>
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
        title="Periods"
        crumbs={[{ label: "School", href: "/school" }]}
        actions={
          canConfigure ? (
            <div className="flex flex-wrap items-center gap-2">
              <GhostButton
                onClick={() => guard(() => {
                  closeEditor();
                  setPresetOpen(true);
                })}
                title="Fill in a ready-made Primary, JHS or SHS day, then edit it"
              >
                <Wand2 className="size-3.5" />
                Fill in for me
              </GhostButton>
              <PrimaryButton
                onClick={() => startEdit(null)}
                disabled={draft?.id === null}
                title={draft?.id === null ? "Finish the new period first" : undefined}
              >
                New Period
              </PrimaryButton>
            </div>
          ) : undefined
        }
        filters={
          <FilterInput
            type="search"
            placeholder="Search by name…"
            aria-label="Search periods"
            maxLength={MAX_LEN.search}
            value={filters.q}
            onChange={(e) => setFilters({ q: e.target.value })}
          />
        }
      >
        {error && (
          <div className="border-b border-destructive/30 bg-destructive/5 px-6 py-3 text-sm text-destructive">
            {formErrorFrom(error, "Couldn't load the periods.")}
          </div>
        )}
        <p className="border-b border-border px-6 py-2.5 text-[13px] text-muted-foreground">
          The periods of a school day, in order: they are the rows of every timetable. Active
          periods can&apos;t overlap; a break is shown but takes no lessons.
        </p>
        <ListTable
          minWidth="min-w-[960px]"
          head={
            <>
              <SortableTh field="sequence" state={sortState} onSort={onSort}>No.</SortableTh>
              <SortableTh field="name" state={sortState} onSort={onSort}>Name</SortableTh>
              <SortableTh field="start_time" state={sortState} onSort={onSort}>Start</SortableTh>
              <SortableTh field="end_time" state={sortState} onSort={onSort}>End</SortableTh>
              <SortableTh field="is_break" state={sortState} onSort={onSort}>Break</SortableTh>
              <SortableTh field="is_active" state={sortState} onSort={onSort}>Status</SortableTh>
              <SortableTh field="lesson_count" state={sortState} onSort={onSort} align="right">
                Lessons
              </SortableTh>
              <Th className="w-0"><span className="sr-only">Actions</span></Th>
            </>
          }
        >
          {draft?.id === null && editorRow("new")}
          {rows.map((period) =>
            draft?.id === period.id ? (
              editorRow(period.id)
            ) : (
              <Tr key={period.id} className={period.is_break ? "bg-muted/30" : undefined}>
                <Td className="tabular-nums">{period.sequence}</Td>
                <Td className="max-w-[18rem] truncate" title={period.name}>{period.name}</Td>
                <Td className="tabular-nums">{hm(period.start_time)}</Td>
                <Td className="tabular-nums">{hm(period.end_time)}</Td>
                <Td>
                  {period.is_break ? (
                    <StatusPill tone="info">Break</StatusPill>
                  ) : (
                    <span className="text-muted-foreground">Lesson</span>
                  )}
                </Td>
                <Td>
                  {period.is_active ? (
                    <StatusPill tone="good">Active</StatusPill>
                  ) : (
                    <StatusPill tone="neutral">Inactive</StatusPill>
                  )}
                </Td>
                <Td align="right" className="tabular-nums">{period.lesson_count}</Td>
                <Td>
                  {canConfigure && (
                    <div className="flex items-center justify-end gap-1">
                      <button
                        type="button"
                        aria-label={`Edit ${period.name}`}
                        title="Edit"
                        onClick={() => startEdit(period)}
                        className="flex size-7 items-center justify-center rounded-md text-muted-foreground hover:bg-muted hover:text-foreground"
                      >
                        <Pencil className="size-3.5" />
                      </button>
                      <button
                        type="button"
                        aria-label={`Delete ${period.name}`}
                        title={
                          period.lesson_count > 0
                            ? `Used by ${lessonsLabel(period.lesson_count)} on the timetable. Mark it inactive instead.`
                            : "Delete"
                        }
                        disabled={period.lesson_count > 0}
                        onClick={() => {
                          deleteMutation.reset();
                          setToDelete(period);
                        }}
                        className="flex size-7 items-center justify-center rounded-md text-muted-foreground hover:bg-muted hover:text-destructive disabled:cursor-not-allowed disabled:opacity-40"
                      >
                        <Trash2 className="size-3.5" />
                      </button>
                    </div>
                  )}
                </Td>
              </Tr>
            ),
          )}
          {rows.length === 0 && draft?.id !== null && (
            <Tr>
              <Td colSpan={8} align="center">
                <span className="text-muted-foreground">
                  {periods === undefined && !error
                    ? "Loading periods…"
                    : filters.q
                      ? "No period matches this search."
                      : "No periods yet. Add the school day's periods and breaks, first one first."}
                </span>
                {periods?.length === 0 && !filters.q && canConfigure && (
                  <div className="mt-3 flex justify-center">
                    <PrimaryButton onClick={() => setPresetOpen(true)}>
                      <Wand2 className="size-3.5" />
                      Fill in the school day for me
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
        title={`Delete ${toDelete?.name ?? "period"}?`}
        message="It goes from every timetable grid. A period with lessons can't be deleted; mark it inactive instead."
        confirmLabel="Delete"
        destructive
        pending={deleteMutation.isPending}
        error={deleteMutation.error ?? undefined}
        onConfirm={() => toDelete && deleteMutation.mutate(toDelete.id)}
        onCancel={() => setToDelete(null)}
      />
      <PeriodPresetDialog open={presetOpen} onClose={() => setPresetOpen(false)} />
      {dialog}
    </>
  );
}

export function PeriodList() {
  return (
    <PermissionGate appId="school" action="read" fallback={<AccessDenied />}>
      <PeriodInner />
    </PermissionGate>
  );
}
