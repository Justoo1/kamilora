"use client";

import { useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { AlertCircle, ChevronLeft, ChevronRight, Loader2, Plus, Search, Trash2 } from "lucide-react";

import { deleteRoomRules, listRoomRules, setRoomRules } from "@/lib/facility-planner";
import { getRooms, getTaskTypes } from "@/lib/facility";
import { queryKeys } from "@/lib/query-keys";

import { ConfirmDialog } from "@/components/shared/ConfirmDialog";
import { Modal } from "@/components/shared/Modal";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { SearchableSelect } from "@/components/shared/SearchableSelect";
import { SortHeader } from "@/components/shared/SortHeader";

import { clearField, fieldErrorsFrom, formErrorFrom, type FieldErrors } from "@/lib/api-errors";
import { ariaSort, nextSort, sortRows, type SortDir } from "@/lib/list-sort";
import { toast } from "@/lib/toast";
import { useUnsavedChanges } from "@/lib/use-unsaved-changes";
import { useUrlFilters } from "@/lib/use-url-filters";

import { BUTTON_PRIMARY, BUTTON_SECONDARY, BUTTON_SMALL, inputCls } from "./parts";

// Room rules: which Task Types a room may be used for (Alf, 2026-12-01). A room
// with no rules may be used for any work; once it has rules, only for those.
// Animals are housed in rooms that allow the "Animal housing" kind of work's
// Task Type, or have no rules.

const PAGE_SIZE = 25;
const FILTER_DEFAULTS = { q: "", sort: "room", dir: "asc" as SortDir, page: "1" };

export function RoomRulesContent() {
  const qc = useQueryClient();
  const { filters, setFilters } = useUrlFilters(FILTER_DEFAULTS);
  const sortState = { sort: filters.sort, dir: filters.dir };
  const page = Math.max(1, Number(filters.page) || 1);
  const [adding, setAdding] = useState(false);
  const [editing, setEditing] = useState<string | null>(null);
  const [selected, setSelected] = useState<string[]>([]);
  const [confirm, setConfirm] = useState(false);
  const { data, isLoading, error } = useQuery({ queryKey: queryKeys.facility.roomRules(), queryFn: listRoomRules });

  const rows = useMemo(() => {
    const t = filters.q.trim().toLowerCase();
    const filtered = (data ?? []).filter(
      (r) => !t || `${r.room_name} ${r.room_type_name ?? ""} ${r.task_type_name}`.toLowerCase().includes(t),
    );
    return sortRows(filtered, sortState, {
      room: (r) => r.room_name,
      room_type: (r) => r.room_type_name ?? "",
      task_type: (r) => r.task_type_name,
    });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [data, filters.q, filters.sort, filters.dir]);
  const total = rows.length;
  const pages = Math.max(1, Math.ceil(total / PAGE_SIZE));
  const shown = rows.slice((page - 1) * PAGE_SIZE, page * PAGE_SIZE);
  const shownIds = shown.map((r) => r.id);

  const remove = useMutation({
    mutationFn: () => deleteRoomRules(selected),
    onSuccess: (r) => {
      void qc.invalidateQueries({ queryKey: queryKeys.facility.roomRules() });
      setSelected([]);
      setConfirm(false);
      toast(`${r.deleted} room rule${r.deleted === 1 ? "" : "s"} deleted.`);
    },
  });
  const onSort = (field: string) => {
    const next = nextSort(sortState, field);
    setFilters({ sort: next.sort, dir: next.dir, page: "1" });
  };

  return (
    <div className="flex flex-col h-full">
      <div className="flex flex-wrap items-center justify-between gap-2 px-5 py-3.5 border-b border-border bg-card/50 shrink-0">
        <div className="min-w-0">
          <p className="text-[11px] text-muted-foreground">Facility / Configuration</p>
          <h1 className="text-base font-semibold text-foreground leading-tight">Room rules</h1>
        </div>
        <PermissionGate appId="facility" action="manage_config">
          <div className="flex flex-wrap items-center gap-2">
            {selected.length ? (
              <button type="button" className={BUTTON_SECONDARY} onClick={() => setConfirm(true)}>
                <Trash2 className="size-3.5" /> Delete ({selected.length})
              </button>
            ) : null}
            <button type="button" className={BUTTON_PRIMARY} onClick={() => setAdding(true)}>
              <Plus className="size-3.5" /> New room rule
            </button>
          </div>
        </PermissionGate>
      </div>
      {/* Everything under the header scrolls; the header stays put. */}
      <div className="flex-1 min-h-0 overflow-auto">

      <div className="flex flex-col gap-3 sm:flex-row sm:items-center px-4 py-3 border-b border-border bg-card/30">
        <div className="relative flex-1 min-w-[180px]">
          <Search className="absolute left-2.5 top-1/2 -translate-y-1/2 size-3.5 text-muted-foreground" />
          <input
            type="text"
            aria-label="Search room rules"
            placeholder="Room, room type or Task Type"
            maxLength={100}
            value={filters.q}
            onChange={(e) => setFilters({ q: e.target.value, page: "1" })}
            className="w-full rounded-lg border border-border bg-card pl-8 pr-3 py-1.5 text-xs text-foreground placeholder:text-muted-foreground focus:outline-none focus:ring-1 focus:ring-primary"
          />
        </div>
      </div>

      <p className="px-4 py-3 text-xs text-muted-foreground">
        A room with no rules may be used for any work. Give a room rules to limit it: it is then used only for the Task
        Types listed here. The planner prefers a room whose rules allow the work, then the study&apos;s own housing room.
      </p>

      {error ? (
        <div className="mx-4 flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
          <AlertCircle className="size-4 shrink-0" />
          {formErrorFrom(error, "Couldn't load the room rules.")}
        </div>
      ) : null}

      <div className="mx-4 mb-4 rounded-xl border border-border bg-card overflow-hidden">
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead>
              <tr className="border-b border-border bg-muted/30">
                <th className="w-8 px-3 py-2.5">
                  <PermissionGate appId="facility" action="manage_config">
                    <input
                      type="checkbox"
                      aria-label="Select the room rules on this page"
                      checked={shownIds.length > 0 && shownIds.every((id) => selected.includes(id))}
                      onChange={(e) =>
                        setSelected(
                          e.target.checked
                            ? [...new Set([...selected, ...shownIds])]
                            : selected.filter((id) => !shownIds.includes(id)),
                        )
                      }
                    />
                  </PermissionGate>
                </th>
                {(
                  [
                    ["room", "Room"],
                    ["room_type", "Room type"],
                    ["task_type", "May be used for"],
                  ] as const
                ).map(([field, label]) => (
                  <th
                    key={field}
                    aria-sort={ariaSort(field, sortState)}
                    className="px-4 py-2.5 text-left text-xs font-medium text-muted-foreground uppercase tracking-wide whitespace-nowrap"
                  >
                    <SortHeader field={field} state={sortState} onSort={onSort}>
                      {label}
                    </SortHeader>
                  </th>
                ))}
                <th className="px-4 py-2.5" />
              </tr>
            </thead>
            <tbody>
              {isLoading
                ? Array.from({ length: 5 }).map((_, i) => (
                    <tr key={i} className="border-b border-border animate-pulse">
                      <td className="px-4 py-3" colSpan={5}>
                        <div className="h-3 bg-muted rounded w-48" />
                      </td>
                    </tr>
                  ))
                : shown.map((r) => (
                    <tr key={r.id} className="border-b border-border last:border-0 hover:bg-muted/20">
                      <td className="px-3 py-3">
                        <PermissionGate appId="facility" action="manage_config">
                          <input
                            type="checkbox"
                            aria-label={`Select ${r.room_name}: ${r.task_type_name}`}
                            checked={selected.includes(r.id)}
                            onChange={(e) =>
                              setSelected(e.target.checked ? [...selected, r.id] : selected.filter((id) => id !== r.id))
                            }
                          />
                        </PermissionGate>
                      </td>
                      <td className="px-4 py-3 max-w-[220px] truncate" title={r.room_name}>
                        {r.room_name}
                      </td>
                      <td className="px-4 py-3 max-w-[180px] truncate text-muted-foreground" title={r.room_type_name ?? undefined}>
                        {r.room_type_name ?? "—"}
                      </td>
                      <td className="px-4 py-3 max-w-[280px] truncate" title={r.task_type_name}>
                        {r.task_type_name}
                      </td>
                      <td className="px-4 py-3 text-right">
                        <PermissionGate appId="facility" action="manage_config">
                          <button
                            type="button"
                            className={BUTTON_SMALL}
                            title={`Change what ${r.room_name} may be used for`}
                            onClick={() => setEditing(r.room_id)}
                          >
                            Edit
                          </button>
                        </PermissionGate>
                      </td>
                    </tr>
                  ))}
              {!isLoading && shown.length === 0 ? (
                <tr>
                  <td className="px-4 py-10 text-center text-sm text-muted-foreground" colSpan={5}>
                    {data?.length ? "No room rule matches." : "No room rules: every room may be used for any work."}
                  </td>
                </tr>
              ) : null}
            </tbody>
          </table>
        </div>
        {!isLoading && total > 0 ? (
          <div className="flex items-center justify-between px-4 py-3 text-xs text-muted-foreground border-t border-border">
            <span>
              Showing {(page - 1) * PAGE_SIZE + 1}–{Math.min(page * PAGE_SIZE, total)} of {total}
              {filters.q ? " (filtered)" : ""}
            </span>
            {pages > 1 ? (
              <div className="flex items-center gap-1">
                <button
                  type="button"
                  aria-label="Previous page"
                  title="Previous page"
                  disabled={page <= 1}
                  onClick={() => setFilters({ page: String(page - 1) })}
                  className="flex items-center justify-center size-7 rounded-md border border-border hover:bg-muted/50 disabled:opacity-40"
                >
                  <ChevronLeft className="size-3.5" />
                </button>
                <span className="px-2">
                  {page} / {pages}
                </span>
                <button
                  type="button"
                  aria-label="Next page"
                  title="Next page"
                  disabled={page >= pages}
                  onClick={() => setFilters({ page: String(page + 1) })}
                  className="flex items-center justify-center size-7 rounded-md border border-border hover:bg-muted/50 disabled:opacity-40"
                >
                  <ChevronRight className="size-3.5" />
                </button>
              </div>
            ) : null}
          </div>
        ) : null}
      </div>

      {adding || editing ? (
        <RoomRuleDialog
          key={editing ?? "new"}
          roomId={editing}
          onClose={() => {
            setAdding(false);
            setEditing(null);
          }}
        />
      ) : null}
      <ConfirmDialog
        open={confirm}
        title="Delete room rules?"
        message={`${selected.length} room rule${selected.length === 1 ? "" : "s"} will be deleted. A room left with no rules may be used for any work. Plans already applied keep their rooms.`}
        confirmLabel="Delete"
        destructive
        pending={remove.isPending}
        error={remove.error}
        onConfirm={() => remove.mutate()}
        onCancel={() => {
          setConfirm(false);
          remove.reset();
        }}
      />
      </div>
    </div>
  );
}

/** New and Edit alike: choose a room (or open one with Edit) and tick what it
 *  may be used for. Saving makes its rules exactly the ticked Task Types; none
 *  ticked removes them, so the room takes any work again. */
function RoomRuleDialog({ roomId, onClose }: { roomId: string | null; onClose: () => void }) {
  const qc = useQueryClient();
  const [room, setRoom] = useState(roomId ?? "");
  const { data: rules = [], isLoading: rulesLoading } = useQuery({
    queryKey: queryKeys.facility.roomRules(),
    queryFn: listRoomRules,
  });
  const current = useMemo(
    () => rules.filter((r) => r.room_id === room).map((r) => r.task_type_id).sort(),
    [rules, room],
  );
  // The ticks start from the room's current rules; null = not changed yet.
  const [ticked, setTicked] = useState<string[] | null>(null);
  const picked = ticked ?? current;
  const [q, setQ] = useState("");
  const [errors, setErrors] = useState<FieldErrors>({});
  const [formError, setFormError] = useState<string | null>(null);
  const changed = JSON.stringify([...picked].sort()) !== JSON.stringify(current);
  const { guard, dialog } = useUnsavedChanges(changed);
  const { data: rooms = [] } = useQuery({
    queryKey: queryKeys.facility.rooms.list({}),
    queryFn: () => getRooms(),
    staleTime: 5 * 60 * 1000,
  });
  const { data: taskTypes = [] } = useQuery({
    queryKey: queryKeys.facility.taskTypes(false),
    queryFn: () => getTaskTypes(false),
    staleTime: 5 * 60 * 1000,
  });
  const roomName = rooms.find((r) => r.id === room)?.name ?? "";
  const t = q.trim().toLowerCase();
  const listed = taskTypes
    .filter((tt) => !t || tt.skill_name.toLowerCase().includes(t))
    .sort((a, b) => a.skill_name.localeCompare(b.skill_name));
  const save = useMutation({
    mutationFn: () => setRoomRules(room, picked),
    onSuccess: (now) => {
      void qc.invalidateQueries({ queryKey: queryKeys.facility.roomRules() });
      toast(
        now.length
          ? `Saved: ${roomName || "the room"} may be used for ${now.length} Task Type${now.length === 1 ? "" : "s"}.`
          : `Saved: ${roomName || "the room"} has no rules and may be used for any work.`,
      );
      onClose();
    },
    onError: (e) => {
      const f = fieldErrorsFrom(e);
      setErrors(f);
      setFormError(Object.keys(f).length ? null : formErrorFrom(e, "Couldn't save the room rules."));
    },
  });
  function submit() {
    const next: FieldErrors = {};
    if (!room) next.room_id = "Room is required.";
    setErrors(next);
    if (!Object.keys(next).length) save.mutate();
  }
  return (
    <Modal open onClose={() => guard(onClose)} title={roomId ? `Room rules: ${roomName}` : "New room rules"} maxWidth="max-w-xl">
      <div className="flex flex-col gap-4">
        {roomId ? null : (
          <div className="flex flex-col gap-1 text-xs font-medium text-muted-foreground">
            Room
            <SearchableSelect
              value={room}
              onChange={(v) => {
                setRoom(v);
                setTicked(null);
                setErrors(clearField(errors, "room_id"));
              }}
              options={rooms.map((r) => ({ value: r.id, label: r.name }))}
              placeholder="Choose a room"
            />
            {errors.room_id ? <span className="text-destructive">{errors.room_id}</span> : null}
          </div>
        )}
        <div className="flex flex-col gap-1 text-xs font-medium text-muted-foreground">
          May be used for
          <input
            type="text"
            aria-label="Search Task Types"
            placeholder="Search Task Types"
            maxLength={100}
            className={inputCls}
            value={q}
            onChange={(e) => setQ(e.target.value)}
          />
          <ul className="mt-1 max-h-64 overflow-auto rounded-lg border border-border divide-y divide-border">
            {listed.map((tt) => (
              <li key={tt.id}>
                <label className="flex items-center gap-2 px-3 py-1.5 text-sm text-foreground">
                  <input
                    type="checkbox"
                    disabled={!room || rulesLoading}
                    checked={picked.includes(tt.id)}
                    onChange={(e) => {
                      setTicked(e.target.checked ? [...picked, tt.id] : picked.filter((x) => x !== tt.id));
                      setErrors(clearField(errors, "task_type_ids"));
                    }}
                  />
                  <span className="truncate" title={tt.skill_name}>
                    {tt.skill_name}
                  </span>
                </label>
              </li>
            ))}
            {listed.length === 0 ? <li className="px-3 py-3 text-sm text-muted-foreground">No Task Type matches.</li> : null}
          </ul>
          {errors.task_type_ids ? <span className="text-destructive">{errors.task_type_ids}</span> : null}
          <span className="font-normal">
            {!room
              ? "Choose a room first."
              : picked.length
                ? `${picked.length} ticked: the room is used only for these.`
                : "None ticked: the room has no rules and may be used for any work."}
          </span>
        </div>
        {formError ? <p className="text-sm text-destructive">{formError}</p> : null}
      </div>
      <div className="mt-5 flex justify-end gap-2">
        <button type="button" className={BUTTON_SECONDARY} onClick={() => guard(onClose)}>
          Cancel
        </button>
        <button
          type="button"
          className={BUTTON_PRIMARY}
          disabled={!room || !changed || save.isPending}
          title={!room ? "Choose a room first." : !changed ? "Nothing has changed yet." : undefined}
          onClick={submit}
        >
          {save.isPending ? <Loader2 className="size-3.5 animate-spin" /> : null}
          Save
        </button>
      </div>
      {dialog}
    </Modal>
  );
}
