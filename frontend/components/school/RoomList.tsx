"use client";

/**
 * The room register (School → Configuration → Rooms), edited in place like
 * the closures. Seats are optional: exam sittings warn when a room holds more
 * students than it seats. "Add rooms in use" brings in every room typed on a
 * class or a lesson. A room an exam sitting uses can't be deleted (make it
 * inactive): the API names what uses it, shown in the confirm dialog or, for
 * a bulk delete, under the list.
 */

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { DoorOpen, Pencil, Trash2 } from "lucide-react";

import { AccessDenied } from "@/components/shared/AccessDenied";
import { ConfirmDialog } from "@/components/shared/ConfirmDialog";
import { PermissionGate } from "@/components/shared/PermissionGate";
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
import {
  clearField,
  fieldErrorsFrom,
  formErrorFrom,
  type FieldErrors,
} from "@/lib/api-errors";
import { nextSort, sortParam, type SortDir } from "@/lib/list-sort";
import { queryKeys } from "@/lib/query-keys";
import {
  MAX_LEN,
  MAX_ROOM_SEATS,
  addRoomsInUse,
  bulkDeleteRooms,
  createRoom,
  deleteRoom,
  fetchRooms,
  updateRoom,
  type BulkDeleteFailure,
  type Room,
  type RoomInput,
} from "@/lib/school";
import { toast } from "@/lib/toast";
import { useAppPermissions } from "@/lib/use-app-permissions";
import { useUnsavedChanges } from "@/lib/use-unsaved-changes";
import { useUrlFilters } from "@/lib/use-url-filters";

const PAGE_SIZE = 50;

const FILTER_DEFAULTS = {
  q: "",
  show: "active",
  page: 1,
  sort: "",
  dir: "asc" as SortDir,
};

const SHOW_LABELS = {
  active: "Active rooms",
  inactive: "Inactive rooms",
  all: "Active and inactive",
} as const;
type Show = keyof typeof SHOW_LABELS;

interface Draft {
  id: string | null; // null = new row
  name: string;
  seats: string; // as typed
  is_active: boolean;
  notes: string;
}

function FieldError({ message }: { message?: string }) {
  return message ? <p className="mt-1 text-xs text-destructive">{message}</p> : null;
}

const plural = (n: number) => `${n} room${n === 1 ? "" : "s"}`;

/** The seats as typed: blank, or a whole number in range; anything else is
 *  refused with a message, never rounded or cleared (CB-08). */
export function seatsProblem(text: string): string | null {
  const t = text.trim();
  if (!t) return null;
  if (!/^\d+$/.test(t)) return "Seats must be a whole number.";
  const n = Number(t);
  if (n < 1) return "Seats must be at least 1.";
  if (n > MAX_ROOM_SEATS) return `Seats must be ${MAX_ROOM_SEATS.toLocaleString()} or fewer.`;
  return null;
}

function toInput(d: Draft): RoomInput {
  return {
    name: d.name.trim(),
    seats: d.seats.trim() ? Number(d.seats.trim()) : null,
    is_active: d.is_active,
    notes: d.notes.trim() || null,
  };
}

function RoomInner() {
  const { filters, setFilters } = useUrlFilters(FILTER_DEFAULTS);
  const queryClient = useQueryClient();
  const canConfigure = useAppPermissions("school").has("configure");

  const [draft, setDraft] = useState<Draft | null>(null);
  const [errors, setErrors] = useState<FieldErrors>({});
  const [rowError, setRowError] = useState<string | null>(null);
  const [toDelete, setToDelete] = useState<Room | null>(null);
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [bulkOpen, setBulkOpen] = useState(false);
  const [failures, setFailures] = useState<BulkDeleteFailure[]>([]);

  const show: Show = filters.show in SHOW_LABELS ? (filters.show as Show) : "active";
  const params = {
    q: filters.q.trim() || undefined,
    active: show === "all" ? undefined : show === "active",
    sort: sortParam(filters.sort, filters.dir),
    page: filters.page,
    size: PAGE_SIZE,
  };
  const sortState = { sort: filters.sort, dir: filters.dir };

  const { data, isFetching, error } = useQuery({
    queryKey: queryKeys.school.rooms.list(params),
    queryFn: () => fetchRooms(params),
    placeholderData: (prev) => prev,
  });
  const rows = data?.items ?? [];

  const original = draft?.id ? rows.find((r) => r.id === draft.id) : undefined;
  const dirty = draft
    ? draft.id === null
      ? Boolean(draft.name.trim() || draft.seats.trim() || draft.notes.trim())
      : !!original &&
        (draft.name.trim() !== original.name ||
          draft.seats.trim() !== (original.seats === null ? "" : String(original.seats)) ||
          draft.is_active !== original.is_active ||
          (draft.notes.trim() || null) !== original.notes)
    : false;

  const invalidate = () => {
    queryClient.invalidateQueries({ queryKey: queryKeys.school.rooms.all() });
    queryClient.invalidateQueries({ queryKey: queryKeys.exams.timetables.all() });
  };

  const closeEditor = () => {
    setDraft(null);
    setErrors({});
    setRowError(null);
  };

  const saveMutation = useMutation({
    mutationFn: (d: Draft) => (d.id ? updateRoom(d.id, toInput(d)) : createRoom(toInput(d))),
    onSuccess: () => {
      closeEditor();
      invalidate();
      toast("Saved");
    },
    onError: (err) => {
      setErrors(fieldErrorsFrom(err));
      setRowError(formErrorFrom(err, "Couldn't save the room."));
    },
  });

  const deleteMutation = useMutation({
    mutationFn: (id: string) => deleteRoom(id),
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
    mutationFn: () => bulkDeleteRooms([...selected]),
    onSuccess: (result) => {
      setSelected(new Set());
      setBulkOpen(false);
      setFailures(result.failed);
      if (result.deleted > 0) toast(`Deleted ${plural(result.deleted)}`);
      invalidate();
    },
  });

  const addMutation = useMutation({
    mutationFn: addRoomsInUse,
    onSuccess: (result) => {
      invalidate();
      toast(
        result.added === 0
          ? "Every room in use is already in the register"
          : `Added ${plural(result.added)}`,
      );
    },
  });

  const { guard, dialog } = useUnsavedChanges(dirty && !saveMutation.isPending);

  const startEdit = (r: Room | null) =>
    guard(() => {
      setErrors({});
      setRowError(null);
      setDraft(
        r
          ? {
              id: r.id,
              name: r.name,
              seats: r.seats === null ? "" : String(r.seats),
              is_active: r.is_active,
              notes: r.notes ?? "",
            }
          : { id: null, name: "", seats: "", is_active: true, notes: "" },
      );
    });

  const save = () => {
    if (!draft) return;
    const next: FieldErrors = {};
    if (!draft.name.trim()) next.name = "Name is required.";
    const seats = seatsProblem(draft.seats);
    if (seats) next.seats = seats;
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

  const filtered = Boolean(filters.q);
  const noun = `${filtered ? "matching " : ""}${show === "all" ? "" : `${show} `}rooms`;
  const colCount = canConfigure ? 7 : 5;

  const editorRow = (key: string) =>
    draft && (
      <Tr key={key} highlight>
        {canConfigure && <Td />}
        <Td>
          <ErpInput
            aria-label="Room name"
            value={draft.name}
            maxLength={MAX_LEN.roomName}
            autoFocus
            placeholder="Science lab"
            onChange={(e) => patch({ name: e.target.value }, "name")}
            onKeyDown={onKeyDown}
          />
          <FieldError message={errors.name} />
          {rowError && <p className="mt-1 text-xs text-destructive">{rowError}</p>}
        </Td>
        <Td>
          <ErpInput
            aria-label="Seats"
            type="number"
            inputMode="numeric"
            min={1}
            max={MAX_ROOM_SEATS}
            step={1}
            className="w-28"
            placeholder="Not counted"
            value={draft.seats}
            onChange={(e) => patch({ seats: e.target.value }, "seats")}
            onKeyDown={onKeyDown}
          />
          <FieldError message={errors.seats} />
        </Td>
        <Td>
          <label className="flex items-center gap-2 text-sm">
            <input
              type="checkbox"
              className="size-3.5"
              checked={draft.is_active}
              onChange={(e) => patch({ is_active: e.target.checked }, "is_active")}
            />
            Active
          </label>
        </Td>
        <Td />
        <Td>
          <ErpInput
            aria-label="Notes"
            value={draft.notes}
            maxLength={MAX_LEN.roomNotes}
            placeholder="Optional"
            onChange={(e) => patch({ notes: e.target.value }, "notes")}
            onKeyDown={onKeyDown}
          />
          <FieldError message={errors.notes} />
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
        title="Rooms"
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
                onClick={() => addMutation.mutate()}
                disabled={addMutation.isPending}
                title="Add every room typed on a class or a lesson that isn't in the register yet"
              >
                <DoorOpen className="size-3.5" />
                {addMutation.isPending ? "Adding…" : "Add rooms in use"}
              </GhostButton>
              <PrimaryButton
                onClick={() => startEdit(null)}
                disabled={draft?.id === null}
                title={draft?.id === null ? "Finish the new room first" : undefined}
              >
                New Room
              </PrimaryButton>
            </div>
          ) : undefined
        }
        filters={
          <>
            <FilterInput
              type="search"
              placeholder="Search by name or notes…"
              aria-label="Search rooms"
              maxLength={MAX_LEN.search}
              value={filters.q}
              onChange={(e) => changeFilters({ q: e.target.value })}
            />
            <FilterSelect
              aria-label="Which rooms"
              value={show}
              onChange={(e) => changeFilters({ show: e.target.value })}
            >
              {(Object.keys(SHOW_LABELS) as Show[]).map((s) => (
                <option key={s} value={s}>
                  {SHOW_LABELS[s]}
                </option>
              ))}
            </FilterSelect>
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
            {formErrorFrom(error, "Couldn't load the rooms.")}
          </div>
        )}
        {addMutation.error && (
          <div className="border-b border-destructive/30 bg-destructive/5 px-6 py-3 text-sm text-destructive">
            {formErrorFrom(addMutation.error, "Couldn't add the rooms in use.")}
          </div>
        )}
        {failures.length > 0 && (
          <div
            role="alert"
            className="border-b border-amber-300/60 bg-amber-50 px-6 py-3 text-sm text-amber-900 dark:bg-amber-950/30 dark:text-amber-200"
          >
            <p className="font-medium">
              {plural(failures.length)}{" "}couldn&apos;t be deleted:
            </p>
            <ul className="mt-1 list-disc pl-5">
              {failures.map((f) => (
                <li key={f.id}>{f.reason}</li>
              ))}
            </ul>
            <div className="mt-2">
              <GhostButton onClick={() => setFailures([])}>Dismiss</GhostButton>
            </div>
          </div>
        )}
        <p className="border-b border-border px-6 py-2.5 text-[13px] text-muted-foreground">
          The rooms exam sittings are placed in. Give a room its seats and a sitting warns when
          more students write there than it holds; leave it blank to not count.
        </p>
        <ListTable
          minWidth="min-w-[860px]"
          head={
            <>
              {canConfigure && (
                <Th className="w-0">
                  <input
                    type="checkbox"
                    aria-label="Select every room on this page"
                    checked={allOnPageSelected}
                    onChange={toggleAll}
                    className="size-3.5"
                  />
                </Th>
              )}
              <SortableTh field="name" state={sortState} onSort={onSort}>Name</SortableTh>
              <SortableTh field="seats" state={sortState} onSort={onSort} align="right">Seats</SortableTh>
              <SortableTh field="is_active" state={sortState} onSort={onSort}>Status</SortableTh>
              <Th align="right">Exam sittings</Th>
              <Th>Notes</Th>
              {canConfigure && <Th className="w-0"><span className="sr-only">Actions</span></Th>}
            </>
          }
        >
          {draft?.id === null && editorRow("new")}
          {rows.map((r) =>
            draft?.id === r.id ? (
              editorRow(r.id)
            ) : (
              <Tr key={r.id} highlight={selected.has(r.id)}>
                {canConfigure && (
                  <Td>
                    <input
                      type="checkbox"
                      aria-label={`Select ${r.name}`}
                      checked={selected.has(r.id)}
                      onChange={() => toggleOne(r.id)}
                      className="size-3.5"
                    />
                  </Td>
                )}
                <Td className="max-w-[18rem] truncate" title={r.name}>{r.name}</Td>
                <Td align="right" className="tabular-nums">
                  {r.seats === null ? <span className="text-muted-foreground">Not counted</span> : r.seats}
                </Td>
                <Td>
                  <StatusPill tone={r.is_active ? "good" : "neutral"}>
                    {r.is_active ? "Active" : "Inactive"}
                  </StatusPill>
                </Td>
                <Td align="right" className="tabular-nums">{r.used_by}</Td>
                <Td className="max-w-[16rem] truncate text-muted-foreground" title={r.notes ?? undefined}>
                  {r.notes ?? ""}
                </Td>
                {canConfigure && (
                  <Td>
                    <div className="flex items-center justify-end gap-1">
                      <button
                        type="button"
                        aria-label={`Edit ${r.name}`}
                        title="Edit"
                        onClick={() => startEdit(r)}
                        className="flex size-7 items-center justify-center rounded-md text-muted-foreground hover:bg-muted hover:text-foreground"
                      >
                        <Pencil className="size-3.5" />
                      </button>
                      <button
                        type="button"
                        aria-label={`Delete ${r.name}`}
                        title={r.used_by > 0 ? "Used by exam sittings: make it inactive instead" : "Delete"}
                        disabled={r.used_by > 0}
                        onClick={() => {
                          deleteMutation.reset();
                          setToDelete(r);
                        }}
                        className="flex size-7 items-center justify-center rounded-md text-muted-foreground hover:bg-muted hover:text-destructive disabled:cursor-not-allowed disabled:opacity-40"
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
                    ? "Loading rooms…"
                    : filtered
                      ? "No room matches this search."
                      : show === "inactive"
                        ? "No inactive rooms."
                        : "No rooms yet. Add them one by one, or bring in the rooms already typed on classes and lessons."}
                </span>
              </Td>
            </Tr>
          )}
        </ListTable>
      </ListPage>

      <ConfirmDialog
        open={toDelete !== null}
        title={`Delete ${toDelete?.name ?? "room"}?`}
        message="Classes and lessons that name it keep their text room."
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
        message="A room an exam sitting uses is kept and listed."
        confirmLabel="Delete"
        destructive
        pending={bulkMutation.isPending}
        error={bulkMutation.error ?? undefined}
        onConfirm={() => bulkMutation.mutate()}
        onCancel={() => setBulkOpen(false)}
      />
      {dialog}
    </>
  );
}

export function RoomList() {
  return (
    <PermissionGate appId="school" action="read" fallback={<AccessDenied />}>
      <RoomInner />
    </PermissionGate>
  );
}
