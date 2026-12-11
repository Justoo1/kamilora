"use client";

import { useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { AlertCircle, Archive, ChevronLeft, ChevronRight, Loader2, Plus, Search } from "lucide-react";

import { getRooms } from "@/lib/facility";
import {
  WEEKDAY_NAMES,
  WORK_CATEGORY_LABELS,
  WORK_NAME_MAX,
  WORK_NOTES_MAX,
  createWorkTask,
  listWorkTasks,
  retireWorkTasks,
  updateWorkTask,
  type WorkCategory,
  type WorkTask,
} from "@/lib/facility-planner";
import { queryKeys } from "@/lib/query-keys";

import { ConfirmDialog } from "@/components/shared/ConfirmDialog";
import { Modal } from "@/components/shared/Modal";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { SearchableSelect } from "@/components/shared/SearchableSelect";
import { SortHeader } from "@/components/shared/SortHeader";
import { ErpSelect } from "@/components/erp";
import { useSettings } from "@/context/settings-context";

import { clearField, fieldErrorsFrom, formErrorFrom, type FieldErrors } from "@/lib/api-errors";
import { ariaSort, nextSort, sortParam, type SortDir } from "@/lib/list-sort";
import { toast } from "@/lib/toast";
import { useUnsavedChanges } from "@/lib/use-unsaved-changes";
import { useUrlFilters } from "@/lib/use-url-filters";
import { cn } from "@/lib/utils";

import { BUTTON_PRIMARY, BUTTON_SECONDARY, BUTTON_SMALL, Pill, inputCls } from "./parts";

const PAGE_SIZE = 25;
const TASK_DEFAULTS = { q: "", state: "active", sort: "", dir: "asc" as SortDir, page: "1" };
const th = "px-4 py-2.5 text-left text-xs font-medium text-muted-foreground uppercase tracking-wide whitespace-nowrap";

export function WorkTasksTab() {
  const qc = useQueryClient();
  const { formatDate } = useSettings();
  const { filters, setFilters } = useUrlFilters(TASK_DEFAULTS);
  const sortState = { sort: filters.sort, dir: filters.dir };
  const page = Math.max(1, Number(filters.page) || 1);
  const [editing, setEditing] = useState<WorkTask | "new" | null>(null);
  const [selected, setSelected] = useState<string[]>([]);
  const [confirm, setConfirm] = useState(false);
  const params = { q: filters.q.trim() || undefined, state: filters.state, sort: sortParam(filters.sort, filters.dir) };
  const { data, isLoading, error } = useQuery({
    queryKey: queryKeys.facility.work.tasks(params),
    queryFn: () => listWorkTasks(params),
  });
  const rows = useMemo(() => data ?? [], [data]);
  const pages = Math.max(1, Math.ceil(rows.length / PAGE_SIZE));
  const shown = rows.slice((page - 1) * PAGE_SIZE, page * PAGE_SIZE);
  const selectable = shown.filter((t) => t.active).map((t) => t.id);
  const onSort = (field: string) => {
    const next = nextSort(sortState, field);
    setFilters({ sort: next.sort, dir: next.dir, page: "1" });
  };
  const retire = useMutation({
    mutationFn: () => retireWorkTasks(selected),
    onSuccess: (r) => {
      void qc.invalidateQueries({ queryKey: queryKeys.facility.work.all() });
      setSelected([]);
      setConfirm(false);
      toast(
        `${r.retired} retired: ${r.assignments_removed} future assignment${r.assignments_removed === 1 ? "" : "s"} removed, ` +
          `${r.entries_cancelled} calendar entr${r.entries_cancelled === 1 ? "y" : "ies"} cancelled.`,
      );
    },
  });

  const whenText = (t: WorkTask) =>
    t.weekdays.length
      ? `${t.weekdays.map((d) => WEEKDAY_NAMES[d].slice(0, 3)).join(", ")} · ${formatDate(t.start_date)}${t.end_date ? ` – ${formatDate(t.end_date)}` : " onwards"}`
      : `Once · ${formatDate(t.start_date)}`;

  return (
    <>
      <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:flex-wrap px-4 py-3 border-b border-border bg-card/30">
        <div className="relative flex-1 min-w-[180px]">
          <Search className="absolute left-2.5 top-1/2 -translate-y-1/2 size-3.5 text-muted-foreground" />
          <input
            type="text"
            aria-label="Search facility work"
            placeholder="Name or notes"
            maxLength={100}
            value={filters.q}
            onChange={(e) => setFilters({ q: e.target.value, page: "1" })}
            className="w-full rounded-lg border border-border bg-card pl-8 pr-3 py-1.5 text-xs text-foreground placeholder:text-muted-foreground focus:outline-none focus:ring-1 focus:ring-primary"
          />
        </div>
        <div className="flex items-center gap-1 rounded-lg border border-border bg-muted/40 p-1 shrink-0">
          {[
            { label: "Active", value: "active" },
            { label: "Retired", value: "retired" },
            { label: "Active and retired", value: "all" },
          ].map((o) => (
            <button
              key={o.value}
              type="button"
              onClick={() => {
                setFilters({ state: o.value, page: "1" });
                setSelected([]);
              }}
              className={cn(
                "rounded-md px-3 py-1 text-xs font-medium transition-colors",
                filters.state === o.value ? "bg-card text-foreground shadow-sm" : "text-muted-foreground hover:text-foreground",
              )}
            >
              {o.label}
            </button>
          ))}
        </div>
        <PermissionGate appId="facility" action="plan">
          <div className="flex flex-wrap items-center gap-2 sm:ml-auto">
            {selected.length ? (
              <button type="button" className={BUTTON_SECONDARY} onClick={() => setConfirm(true)}>
                <Archive className="size-3.5" /> Retire ({selected.length})
              </button>
            ) : null}
            <button type="button" className={BUTTON_PRIMARY} onClick={() => setEditing("new")}>
              <Plus className="size-3.5" /> New task
            </button>
          </div>
        </PermissionGate>
      </div>
      {error ? (
        <div className="mx-4 mt-3 flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
          <AlertCircle className="size-4 shrink-0" />
          {formErrorFrom(error, "Couldn't load the facility work.")}
        </div>
      ) : null}
      <div className="m-4 rounded-xl border border-border bg-card overflow-hidden">
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead>
              <tr className="border-b border-border bg-muted/30">
                <th className="w-8 px-3 py-2.5">
                  <PermissionGate appId="facility" action="plan">
                    <input
                      type="checkbox"
                      aria-label="Select the active tasks on this page"
                      disabled={!selectable.length}
                      checked={selectable.length > 0 && selectable.every((id) => selected.includes(id))}
                      onChange={(e) =>
                        setSelected(
                          e.target.checked
                            ? [...new Set([...selected, ...selectable])]
                            : selected.filter((id) => !selectable.includes(id)),
                        )
                      }
                    />
                  </PermissionGate>
                </th>
                {(
                  [
                    ["name", "Task"],
                    ["category", "Kind"],
                    ["room", "Room"],
                    ["start_date", "When"],
                    ["start_time", "Time"],
                    ["people_needed", "People"],
                  ] as const
                ).map(([field, label]) => (
                  <th key={field} aria-sort={ariaSort(field, sortState)} className={th}>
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
                ? Array.from({ length: 4 }).map((_, i) => (
                    <tr key={i} className="border-b border-border animate-pulse">
                      <td className="px-4 py-3" colSpan={8}>
                        <div className="h-3 bg-muted rounded w-56" />
                      </td>
                    </tr>
                  ))
                : shown.map((t) => (
                    <tr key={t.id} className={cn("border-b border-border last:border-0 hover:bg-muted/20", !t.active && "text-muted-foreground")}>
                      <td className="px-3 py-3">
                        {t.active ? (
                          <PermissionGate appId="facility" action="plan">
                            <input
                              type="checkbox"
                              aria-label={`Select ${t.name}`}
                              checked={selected.includes(t.id)}
                              onChange={(e) =>
                                setSelected(e.target.checked ? [...selected, t.id] : selected.filter((id) => id !== t.id))
                              }
                            />
                          </PermissionGate>
                        ) : null}
                      </td>
                      <td className="px-4 py-3 max-w-[240px]">
                        <div className="truncate" title={t.name}>
                          {t.name}
                        </div>
                        {!t.active ? <Pill tone="slate">Retired</Pill> : null}
                      </td>
                      <td className="px-4 py-3 whitespace-nowrap">{WORK_CATEGORY_LABELS[t.category]}</td>
                      <td className="px-4 py-3 max-w-[180px]">
                        <div className="truncate" title={t.room ?? undefined}>
                          {t.room ?? "—"}
                        </div>
                        {t.room && t.blocks_room ? <div className="text-xs text-muted-foreground">Blocks the room</div> : null}
                      </td>
                      <td className="px-4 py-3 whitespace-nowrap text-xs">{whenText(t)}</td>
                      <td className="px-4 py-3 whitespace-nowrap font-mono tabular-nums text-xs">
                        {t.start_time}–{t.end_time}
                      </td>
                      <td className="px-4 py-3 font-mono tabular-nums">{t.people_needed}</td>
                      <td className="px-4 py-3 text-right">
                        {t.active ? (
                          <PermissionGate appId="facility" action="plan">
                            <button type="button" className={BUTTON_SMALL} onClick={() => setEditing(t)}>
                              Edit
                            </button>
                          </PermissionGate>
                        ) : null}
                      </td>
                    </tr>
                  ))}
              {!isLoading && shown.length === 0 ? (
                <tr>
                  <td className="px-4 py-10 text-center text-sm text-muted-foreground" colSpan={8}>
                    {filters.q ? "No task matches." : filters.state === "retired" ? "No retired tasks." : "No facility work yet."}
                  </td>
                </tr>
              ) : null}
            </tbody>
          </table>
        </div>
        {!isLoading && rows.length ? (
          <div className="flex items-center justify-between px-4 py-3 text-xs text-muted-foreground border-t border-border">
            <span>
              Showing {(page - 1) * PAGE_SIZE + 1}–{Math.min(page * PAGE_SIZE, rows.length)} of {rows.length}
              {filters.q ? " (filtered)" : ""}
            </span>
            {pages > 1 ? (
              <div className="flex items-center gap-1">
                <button type="button" aria-label="Previous page" title="Previous page" disabled={page <= 1} onClick={() => setFilters({ page: String(page - 1) })} className="flex items-center justify-center size-7 rounded-md border border-border hover:bg-muted/50 disabled:opacity-40">
                  <ChevronLeft className="size-3.5" />
                </button>
                <span className="px-2">
                  {page} / {pages}
                </span>
                <button type="button" aria-label="Next page" title="Next page" disabled={page >= pages} onClick={() => setFilters({ page: String(page + 1) })} className="flex items-center justify-center size-7 rounded-md border border-border hover:bg-muted/50 disabled:opacity-40">
                  <ChevronRight className="size-3.5" />
                </button>
              </div>
            ) : null}
          </div>
        ) : null}
      </div>
      {editing ? (
        <WorkTaskDialog key={editing === "new" ? "new" : editing.id} task={editing === "new" ? null : editing} onClose={() => setEditing(null)} />
      ) : null}
      <ConfirmDialog
        open={confirm}
        title="Retire facility work?"
        message={`${selected.length} task${selected.length === 1 ? "" : "s"} will stop. Future assignments are removed and their calendar entries cancelled; past days stay on record. This can't be undone.`}
        confirmLabel="Retire"
        destructive
        pending={retire.isPending}
        error={retire.error}
        onConfirm={() => retire.mutate()}
        onCancel={() => {
          setConfirm(false);
          retire.reset();
        }}
      />
    </>
  );
}

function WorkTaskDialog({ task, onClose }: { task: WorkTask | null; onClose: () => void }) {
  const qc = useQueryClient();
  const initial = {
    name: task?.name ?? "",
    category: (task?.category ?? "cleaning") as WorkCategory,
    room_id: task?.room_id ?? "",
    start_date: task?.start_date ?? "",
    end_date: task?.end_date ?? "",
    weekdays: task?.weekdays ?? [],
    start_time: task?.start_time ?? "08:00",
    duration_minutes: String(task?.duration_minutes ?? 60),
    people_needed: String(task?.people_needed ?? 1),
    blocks_room: task?.blocks_room ?? true,
    notes: task?.notes ?? "",
  };
  const [v, setV] = useState(initial);
  const [errors, setErrors] = useState<FieldErrors>({});
  const [formError, setFormError] = useState<string | null>(null);
  const dirty = JSON.stringify(v) !== JSON.stringify(initial);
  const { guard, dialog } = useUnsavedChanges(dirty);
  const { data: rooms = [] } = useQuery({
    queryKey: queryKeys.facility.rooms.list({}),
    queryFn: () => getRooms(),
    staleTime: 5 * 60 * 1000,
  });
  const set = <K extends keyof typeof v>(key: K, value: (typeof v)[K]) => {
    setV({ ...v, [key]: value });
    setErrors(clearField(errors, key));
  };
  const save = useMutation({
    mutationFn: () => {
      const body = {
        name: v.name.trim(),
        category: v.category,
        room_id: v.room_id || null,
        start_date: v.start_date,
        end_date: v.weekdays.length && v.end_date ? v.end_date : null,
        weekdays: v.weekdays,
        start_time: v.start_time,
        duration_minutes: Number(v.duration_minutes),
        people_needed: Number(v.people_needed),
        blocks_room: v.blocks_room,
        notes: v.notes.trim() || null,
      };
      return task ? updateWorkTask(task.id, body) : createWorkTask(body);
    },
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: queryKeys.facility.work.all() });
      toast("Saved");
      onClose();
    },
    onError: (e) => {
      const f = fieldErrorsFrom(e);
      setErrors(f);
      setFormError(Object.keys(f).length ? null : formErrorFrom(e, "Couldn't save the task."));
    },
  });

  function submit() {
    const next: FieldErrors = {};
    if (!v.name.trim()) next.name = "Name is required.";
    if (!v.start_date) next.start_date = v.weekdays.length ? "Start date is required." : "Date is required.";
    if (v.weekdays.length && v.end_date && v.start_date && v.end_date < v.start_date)
      next.end_date = "End date must be on or after Start date.";
    if (!/^\d{2}:\d{2}$/.test(v.start_time)) next.start_time = "Start time is required.";
    const mins = Number(v.duration_minutes);
    if (!Number.isInteger(mins) || mins < 5 || mins > 1440) next.duration_minutes = "Minutes must be a whole number from 5 to 1440.";
    else if (/^\d{2}:\d{2}$/.test(v.start_time)) {
      const [h, m] = v.start_time.split(":").map(Number);
      if (h * 60 + m + mins > 1440) next.duration_minutes = "The work must end by midnight.";
    }
    const n = Number(v.people_needed);
    if (!Number.isInteger(n) || n < 1 || n > 20) next.people_needed = "People needed must be a whole number from 1 to 20.";
    setErrors(next);
    if (!Object.keys(next).length) save.mutate();
  }
  const err = (k: string) => (errors[k] ? <span className="text-xs text-destructive">{errors[k]}</span> : null);
  const lbl = "flex flex-col gap-1 text-xs font-medium text-muted-foreground";

  return (
    <Modal open onClose={() => guard(onClose)} title={task ? `Edit ${task.name}` : "New facility work"} maxWidth="max-w-2xl">
      <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
        <label className={cn(lbl, "sm:col-span-2")}>
          Name
          <input
            type="text"
            aria-label="Name"
            className={inputCls}
            maxLength={WORK_NAME_MAX}
            value={v.name}
            placeholder="Corridor clean"
            onChange={(e) => set("name", e.target.value)}
          />
          {err("name")}
        </label>
        <label className={lbl}>
          Kind
          <ErpSelect aria-label="Kind" value={v.category} onChange={(e) => set("category", e.target.value as WorkCategory)}>
            {(Object.keys(WORK_CATEGORY_LABELS) as WorkCategory[]).map((k) => (
              <option key={k} value={k}>
                {WORK_CATEGORY_LABELS[k]}
              </option>
            ))}
          </ErpSelect>
          {err("category")}
        </label>
        <label className={lbl}>
          Room
          <SearchableSelect
            value={v.room_id}
            onChange={(x) => set("room_id", x)}
            options={[{ value: "", label: "—" }, ...rooms.map((r) => ({ value: r.id, label: r.name }))]}
            placeholder="No room"
          />
          {err("room_id")}
        </label>
        <fieldset className="sm:col-span-2 flex flex-col gap-1">
          <legend className="text-xs font-medium text-muted-foreground">Repeats on (none ticked = once)</legend>
          <div className="flex flex-wrap gap-3 pt-1">
            {WEEKDAY_NAMES.map((n, i) => (
              <label key={n} className="flex items-center gap-1.5 text-sm">
                <input
                  type="checkbox"
                  checked={v.weekdays.includes(i)}
                  onChange={() =>
                    set("weekdays", v.weekdays.includes(i) ? v.weekdays.filter((x) => x !== i) : [...v.weekdays, i].sort())
                  }
                />
                {n.slice(0, 3)}
              </label>
            ))}
          </div>
          {err("weekdays")}
        </fieldset>
        <label className={lbl}>
          {v.weekdays.length ? "Start date" : "Date"}
          <input type="date" aria-label="Start date" className={inputCls} value={v.start_date} onChange={(e) => set("start_date", e.target.value)} />
          {err("start_date")}
        </label>
        {v.weekdays.length ? (
          <label className={lbl}>
            End date (empty = no end)
            <input
              type="date"
              aria-label="End date"
              className={inputCls}
              min={v.start_date || undefined}
              value={v.end_date}
              onChange={(e) => set("end_date", e.target.value)}
            />
            {err("end_date")}
          </label>
        ) : (
          <div />
        )}
        <label className={lbl}>
          Start time
          <input type="time" aria-label="Start time" className={inputCls} value={v.start_time} onChange={(e) => set("start_time", e.target.value)} />
          {err("start_time")}
        </label>
        <div className="grid grid-cols-2 gap-3">
          <label className={lbl}>
            Minutes
            <input
              type="number"
              min={5}
              max={1440}
              step={5}
              aria-label="Minutes"
              className={inputCls}
              value={v.duration_minutes}
              onChange={(e) => set("duration_minutes", e.target.value)}
            />
            {err("duration_minutes")}
          </label>
          <label className={lbl}>
            People needed
            <input
              type="number"
              min={1}
              max={20}
              step={1}
              aria-label="People needed"
              className={inputCls}
              value={v.people_needed}
              onChange={(e) => set("people_needed", e.target.value)}
            />
            {err("people_needed")}
          </label>
        </div>
        <label className="sm:col-span-2 flex items-start gap-2 text-sm">
          <input
            type="checkbox"
            className="mt-0.5"
            checked={v.blocks_room}
            disabled={!v.room_id}
            onChange={(e) => set("blocks_room", e.target.checked)}
          />
          <span>
            Blocks the room
            <span className="block text-xs text-muted-foreground">
              {v.room_id ? "The study planner keeps study work out of the room while this is on." : "Choose a room first."}
            </span>
          </span>
        </label>
        <label className={cn(lbl, "sm:col-span-2")}>
          Notes
          <textarea
            aria-label="Notes"
            rows={3}
            className={inputCls}
            maxLength={WORK_NOTES_MAX}
            value={v.notes}
            placeholder="What to do (shown in the calendar entry)"
            onChange={(e) => set("notes", e.target.value)}
          />
          {err("notes")}
        </label>
      </div>
      {formError ? <p className="mt-3 text-sm text-destructive">{formError}</p> : null}
      {task ? (
        <p className="mt-3 text-xs text-muted-foreground">
          Changing the time or room reaches calendars at the next publish; people are asked to accept again.
        </p>
      ) : null}
      <div className="mt-5 flex justify-end gap-2">
        <button type="button" className={BUTTON_SECONDARY} onClick={() => guard(onClose)}>
          Cancel
        </button>
        <button
          type="button"
          className={BUTTON_PRIMARY}
          disabled={!dirty || save.isPending}
          title={!dirty ? "Nothing has changed yet." : undefined}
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
