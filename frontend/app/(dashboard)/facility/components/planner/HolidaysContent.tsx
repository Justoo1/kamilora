"use client";

import { useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { AlertCircle, CalendarPlus, ChevronLeft, ChevronRight, Loader2, Plus, Search, Trash2 } from "lucide-react";

import {
  HOLIDAY_NAME_MAX,
  addPublicHolidays,
  createHoliday,
  deleteHolidays,
  listHolidays,
  listPublicHolidays,
  updateHoliday,
  type Holiday,
} from "@/lib/facility-planner";
import { queryKeys } from "@/lib/query-keys";

import { ConfirmDialog } from "@/components/shared/ConfirmDialog";
import { Modal } from "@/components/shared/Modal";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { SortHeader } from "@/components/shared/SortHeader";
import { useSettings } from "@/context/settings-context";

import { clearField, fieldErrorsFrom, formErrorFrom, type FieldErrors } from "@/lib/api-errors";
import { todayIsoInZone } from "@/lib/format";
import { ariaSort, nextSort, sortRows, type SortDir } from "@/lib/list-sort";
import { toast } from "@/lib/toast";
import { useUnsavedChanges } from "@/lib/use-unsaved-changes";
import { useUrlFilters } from "@/lib/use-url-filters";
import { cn } from "@/lib/utils";

import { BUTTON_PRIMARY, BUTTON_SECONDARY, BUTTON_SMALL, inputCls } from "./parts";

// Holidays and closure days. The study planner keeps necropsies off them (a
// plan with a necropsy on one is applied only with a written reason).

const PAGE_SIZE = 25;
const WEEKDAYS = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"];

/** The weekday of a calendar date (YYYY-MM-DD), whatever the browser's zone. */
function weekdayOf(day: string): string {
  const [y, m, d] = day.split("-").map(Number);
  return WEEKDAYS[new Date(Date.UTC(y, m - 1, d)).getUTCDay()];
}

const FILTER_DEFAULTS = { q: "", year: "", sort: "day", dir: "asc" as SortDir, page: "1" };

export function HolidaysContent() {
  const qc = useQueryClient();
  const { formatDate } = useSettings();
  const { filters, setFilters } = useUrlFilters(FILTER_DEFAULTS);
  const sortState = { sort: filters.sort, dir: filters.dir };
  const page = Math.max(1, Number(filters.page) || 1);
  const [editing, setEditing] = useState<Holiday | "new" | null>(null);
  const [selected, setSelected] = useState<string[]>([]);
  const [confirm, setConfirm] = useState(false);
  const [addingPublic, setAddingPublic] = useState(false);
  const { data, isLoading, error } = useQuery({ queryKey: queryKeys.facility.holidays(), queryFn: listHolidays });

  const years = useMemo(
    () => [...new Set((data ?? []).map((h) => h.day.slice(0, 4)))].sort(),
    [data],
  );
  const rows = useMemo(() => {
    const t = filters.q.trim().toLowerCase();
    const filtered = (data ?? []).filter(
      (h) => (!filters.year || h.day.startsWith(filters.year)) && (!t || h.name.toLowerCase().includes(t) || h.day.includes(t)),
    );
    return sortRows(filtered, sortState, { day: (h) => h.day, name: (h) => h.name });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [data, filters.q, filters.year, filters.sort, filters.dir]);
  const total = rows.length;
  const pages = Math.max(1, Math.ceil(total / PAGE_SIZE));
  const shown = rows.slice((page - 1) * PAGE_SIZE, page * PAGE_SIZE);
  const shownIds = shown.map((h) => h.id);

  const remove = useMutation({
    mutationFn: () => deleteHolidays(selected),
    onSuccess: (r) => {
      void qc.invalidateQueries({ queryKey: queryKeys.facility.holidays() });
      setSelected([]);
      setConfirm(false);
      toast(`${r.deleted} holiday${r.deleted === 1 ? "" : "s"} deleted.`);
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
          <h1 className="text-base font-semibold text-foreground leading-tight">Holidays</h1>
        </div>
        <PermissionGate appId="facility" action="manage_config">
          <div className="flex flex-wrap items-center gap-2">
            {selected.length ? (
              <button type="button" className={BUTTON_SECONDARY} onClick={() => setConfirm(true)}>
                <Trash2 className="size-3.5" /> Delete ({selected.length})
              </button>
            ) : null}
            <button type="button" className={BUTTON_SECONDARY} onClick={() => setAddingPublic(true)}>
              <CalendarPlus className="size-3.5" /> Add public holidays
            </button>
            <button type="button" className={BUTTON_PRIMARY} onClick={() => setEditing("new")}>
              <Plus className="size-3.5" /> New holiday
            </button>
          </div>
        </PermissionGate>
      </div>
      {/* Everything under the header scrolls; the header stays put. */}
      <div className="flex-1 min-h-0 overflow-auto">

      <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:flex-wrap px-4 py-3 border-b border-border bg-card/30">
        <div className="relative flex-1 min-w-[180px]">
          <Search className="absolute left-2.5 top-1/2 -translate-y-1/2 size-3.5 text-muted-foreground" />
          <input
            type="text"
            aria-label="Search holidays"
            placeholder="Name or date"
            maxLength={100}
            value={filters.q}
            onChange={(e) => setFilters({ q: e.target.value, page: "1" })}
            className="w-full rounded-lg border border-border bg-card pl-8 pr-3 py-1.5 text-xs text-foreground placeholder:text-muted-foreground focus:outline-none focus:ring-1 focus:ring-primary"
          />
        </div>
        {years.length > 1 ? (
          <div className="flex flex-wrap items-center gap-1 rounded-lg border border-border bg-muted/40 p-1 shrink-0">
            {["", ...years].map((y) => (
              <button
                key={y || "all"}
                type="button"
                onClick={() => setFilters({ year: y, page: "1" })}
                className={cn(
                  "rounded-md px-3 py-1 text-xs font-medium transition-colors",
                  filters.year === y ? "bg-card text-foreground shadow-sm" : "text-muted-foreground hover:text-foreground",
                )}
              >
                {y || "All years"}
              </button>
            ))}
          </div>
        ) : null}
      </div>

      <p className="px-4 py-3 text-xs text-muted-foreground">
        The study planner keeps necropsies off these days and off weekends.
      </p>

      {error ? (
        <div className="mx-4 flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
          <AlertCircle className="size-4 shrink-0" />
          {formErrorFrom(error, "Couldn't load the holidays.")}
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
                      aria-label="Select the holidays on this page"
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
                    ["day", "Date"],
                    ["name", "Name"],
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
                <th className="px-4 py-2.5 text-left text-xs font-medium text-muted-foreground uppercase tracking-wide">
                  Weekday
                </th>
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
                : shown.map((h) => (
                    <tr key={h.id} className="border-b border-border last:border-0 hover:bg-muted/20">
                      <td className="px-3 py-3">
                        <PermissionGate appId="facility" action="manage_config">
                          <input
                            type="checkbox"
                            aria-label={`Select ${h.name}`}
                            checked={selected.includes(h.id)}
                            onChange={(e) =>
                              setSelected(e.target.checked ? [...selected, h.id] : selected.filter((id) => id !== h.id))
                            }
                          />
                        </PermissionGate>
                      </td>
                      <td className="px-4 py-3 whitespace-nowrap">{formatDate(h.day)}</td>
                      <td className="px-4 py-3 max-w-[320px] truncate" title={h.name}>
                        {h.name}
                      </td>
                      <td className="px-4 py-3 text-muted-foreground">
                        {weekdayOf(h.day)}
                      </td>
                      <td className="px-4 py-3 text-right">
                        <PermissionGate appId="facility" action="manage_config">
                          <button type="button" className={BUTTON_SMALL} onClick={() => setEditing(h)}>
                            Edit
                          </button>
                        </PermissionGate>
                      </td>
                    </tr>
                  ))}
              {!isLoading && shown.length === 0 ? (
                <tr>
                  <td className="px-4 py-10 text-center text-sm text-muted-foreground" colSpan={5}>
                    {data?.length
                      ? "No holiday matches."
                      : "No holidays yet. Necropsies are still kept off weekends. Add public holidays to fill in this year's."}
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
              {filters.q || filters.year ? " (filtered)" : ""}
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

      {addingPublic ? <PublicHolidaysDialog onClose={() => setAddingPublic(false)} /> : null}
      {editing ? (
        <HolidayDialog key={editing === "new" ? "new" : editing.id} holiday={editing === "new" ? null : editing} onClose={() => setEditing(null)} />
      ) : null}
      <ConfirmDialog
        open={confirm}
        title="Delete holidays?"
        message={`${selected.length} holiday${selected.length === 1 ? "" : "s"} will be deleted. Plans already applied keep their dates; the next preview no longer treats these days as holidays.`}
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

/**
 * Fill in the public holidays of the country this deployment serves (US,
 * Kenya, …: the server's region). Shows the year's list first; days already
 * listed are kept as they are, so a closure someone entered is never renamed.
 */
function PublicHolidaysDialog({ onClose }: { onClose: () => void }) {
  const qc = useQueryClient();
  const { formatDate, settings } = useSettings();
  const thisYear = Number(todayIsoInZone(settings.timezone).slice(0, 4));
  const [year, setYear] = useState(thisYear);
  const preview = useQuery({
    queryKey: queryKeys.facility.publicHolidays(year),
    queryFn: () => listPublicHolidays(year),
  });
  const list = preview.data?.holidays ?? [];
  const toAdd = list.filter((h) => h.listed_as === null).length;
  const add = useMutation({
    mutationFn: () => addPublicHolidays(year),
    onSuccess: (r) => {
      void qc.invalidateQueries({ queryKey: queryKeys.facility.holidays() });
      toast(
        `Added ${r.added} ${r.country} holiday${r.added === 1 ? "" : "s"} for ${r.year}` +
          (r.skipped ? ` (${r.skipped} already listed).` : "."),
      );
      onClose();
    },
  });

  return (
    <Modal
      open
      onClose={onClose}
      title={preview.data ? `Add ${preview.data.country} public holidays` : "Add public holidays"}
    >
      <div className="flex flex-col gap-3">
        <div className="flex items-center gap-1 self-start rounded-lg border border-border bg-muted/40 p-1">
          {[thisYear, thisYear + 1].map((y) => (
            <button
              key={y}
              type="button"
              onClick={() => {
                setYear(y);
                add.reset();
              }}
              className={cn(
                "rounded-md px-3 py-1 text-xs font-medium transition-colors",
                year === y ? "bg-card text-foreground shadow-sm" : "text-muted-foreground hover:text-foreground",
              )}
            >
              {y}
            </button>
          ))}
        </div>

        {preview.error ? (
          <p className="text-sm text-destructive">{formErrorFrom(preview.error, "Couldn't load the public holidays.")}</p>
        ) : preview.isLoading ? (
          <div className="flex flex-col gap-2 py-2">
            {Array.from({ length: 6 }).map((_, i) => (
              <div key={i} className="h-3 w-3/4 animate-pulse rounded bg-muted" />
            ))}
          </div>
        ) : (
          <>
            <p className="text-xs text-muted-foreground">
              {toAdd
                ? `${toAdd} of ${list.length} will be added. Days already listed keep their name.`
                : `All ${list.length} are already listed.`}{" "}
              Delete any your facility works on afterwards.
            </p>
            <div className="max-h-72 overflow-y-auto rounded-lg border border-border">
              <table className="w-full text-sm">
                <tbody>
                  {list.map((h) => (
                    <tr key={h.day} className={cn("border-b border-border last:border-0", h.listed_as !== null && "text-muted-foreground")}>
                      <td className="whitespace-nowrap px-3 py-2">{formatDate(h.day)}</td>
                      <td className="px-3 py-2 text-muted-foreground">{weekdayOf(h.day).slice(0, 3)}</td>
                      <td className="max-w-[240px] truncate px-3 py-2" title={h.name}>
                        {h.name}
                      </td>
                      <td className="whitespace-nowrap px-3 py-2 text-right text-xs">
                        {h.listed_as !== null ? (
                          <span title={`Listed as ${h.listed_as}`}>Already listed</span>
                        ) : null}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </>
        )}
        {add.error ? <p className="text-sm text-destructive">{formErrorFrom(add.error, "Couldn't add the holidays.")}</p> : null}
      </div>
      <div className="mt-5 flex justify-end gap-2">
        <button type="button" className={BUTTON_SECONDARY} onClick={onClose}>
          Cancel
        </button>
        <button
          type="button"
          className={BUTTON_PRIMARY}
          disabled={!toAdd || add.isPending}
          title={preview.data && !toAdd ? "Every holiday of this year is already listed." : undefined}
          onClick={() => add.mutate()}
        >
          {add.isPending ? <Loader2 className="size-3.5 animate-spin" /> : null}
          {toAdd ? `Add ${toAdd} holiday${toAdd === 1 ? "" : "s"}` : "Add holidays"}
        </button>
      </div>
    </Modal>
  );
}

function HolidayDialog({ holiday, onClose }: { holiday: Holiday | null; onClose: () => void }) {
  const qc = useQueryClient();
  const [day, setDay] = useState(holiday?.day ?? "");
  const [name, setName] = useState(holiday?.name ?? "");
  const [errors, setErrors] = useState<FieldErrors>({});
  const [formError, setFormError] = useState<string | null>(null);
  const dirty = day !== (holiday?.day ?? "") || name !== (holiday?.name ?? "");
  const { guard, dialog } = useUnsavedChanges(dirty);
  const save = useMutation({
    mutationFn: () =>
      holiday ? updateHoliday(holiday.id, { day, name: name.trim() }) : createHoliday({ day, name: name.trim() }),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: queryKeys.facility.holidays() });
      toast("Saved");
      onClose();
    },
    onError: (e) => {
      const f = fieldErrorsFrom(e);
      setErrors(f);
      setFormError(Object.keys(f).length ? null : formErrorFrom(e, "Couldn't save the holiday."));
    },
  });

  function submit() {
    const next: FieldErrors = {};
    if (!day) next.day = "Date is required.";
    if (!name.trim()) next.name = "Name is required.";
    setErrors(next);
    if (Object.keys(next).length === 0) save.mutate();
  }

  return (
    <Modal open onClose={() => guard(onClose)} title={holiday ? "Edit holiday" : "New holiday"}>
      <div className="flex flex-col gap-4">
        <label className="flex flex-col gap-1 text-xs font-medium text-muted-foreground">
          Date <span className="sr-only">(required)</span>
          <input
            type="date"
            aria-label="Date"
            className={inputCls}
            value={day}
            onChange={(e) => {
              setDay(e.target.value);
              setErrors(clearField(errors, "day"));
            }}
          />
          {errors.day ? <span className="text-xs text-destructive">{errors.day}</span> : null}
        </label>
        <label className="flex flex-col gap-1 text-xs font-medium text-muted-foreground">
          Name
          <input
            type="text"
            aria-label="Name"
            className={inputCls}
            maxLength={HOLIDAY_NAME_MAX}
            value={name}
            placeholder="Thanksgiving"
            onChange={(e) => {
              setName(e.target.value);
              setErrors(clearField(errors, "name"));
            }}
          />
          {errors.name ? <span className="text-xs text-destructive">{errors.name}</span> : null}
        </label>
        {formError ? <p className="text-sm text-destructive">{formError}</p> : null}
      </div>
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
