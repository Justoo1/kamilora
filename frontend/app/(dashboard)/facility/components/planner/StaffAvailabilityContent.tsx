"use client";

import { useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { AlertCircle, ChevronLeft, ChevronRight, Loader2, Plus, Search, Trash2 } from "lucide-react";

import {
  PREFERENCE_KIND_LABELS,
  STAFF_NOTE_MAX,
  WEEKDAY_NAMES,
  addStaffPreference,
  deleteStaffPreferences,
  listConsultants,
  listStaffPreferences,
  saveConsultantTerms,
  type ConsultantTerms,
  type PreferenceKind,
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
import { ariaSort, nextSort, sortRows, type SortDir } from "@/lib/list-sort";
import { toast } from "@/lib/toast";
import { useUnsavedChanges } from "@/lib/use-unsaved-changes";
import { useUrlFilters } from "@/lib/use-url-filters";
import { cn } from "@/lib/utils";

import { BUTTON_PRIMARY, BUTTON_SECONDARY, BUTTON_SMALL, Tabs, inputCls } from "./parts";
import { PRODUCT_NAME } from "@/lib/product";

// Staff availability for the study planner (from Alf Botchway's planner
// settings): days people prefer to work or asked to avoid, which the planner
// weighs at the "Staff day preferences" level, and consultants' agreed terms
// (from and until when, which weekdays, and whether only as a last resort).

const PAGE_SIZE = 25;
const FILTER_DEFAULTS = { tab: "preferences", q: "", sort: "name", dir: "asc" as SortDir, page: "1" };
type Tab = "preferences" | "consultants";

const th = "px-4 py-2.5 text-left text-xs font-medium text-muted-foreground uppercase tracking-wide whitespace-nowrap";

function weekdaysText(days: number[]): string {
  return days.length ? days.map((d) => WEEKDAY_NAMES[d].slice(0, 3)).join(", ") : "Any day";
}

export function StaffAvailabilityContent() {
  const { filters, setFilters } = useUrlFilters(FILTER_DEFAULTS);
  const tab: Tab = filters.tab === "consultants" ? "consultants" : "preferences";
  return (
    <div className="flex flex-col h-full">
      <div className="flex flex-wrap items-center justify-between gap-2 px-5 py-3.5 border-b border-border bg-card/50 shrink-0">
        <div className="min-w-0">
          <p className="text-[11px] text-muted-foreground">Facility / Configuration</p>
          <h1 className="text-base font-semibold text-foreground leading-tight">Staff availability</h1>
        </div>
        <Tabs<Tab>
          tabs={[
            { key: "preferences", label: "Day preferences" },
            { key: "consultants", label: "Consultants" },
          ]}
          value={tab}
          onChange={(t) => setFilters({ tab: t, q: "", sort: "name", dir: "asc", page: "1" })}
        />
      </div>
      {/* Everything under the header scrolls; the header stays put. */}
      <div className="flex-1 min-h-0 overflow-auto">
      {tab === "preferences" ? <PreferencesTab /> : <ConsultantsTab />}
      </div>
    </div>
  );
}

function SearchBar({ value, onChange, label }: { value: string; onChange: (v: string) => void; label: string }) {
  return (
    <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:flex-wrap px-4 py-3 border-b border-border bg-card/30">
      <div className="relative flex-1 min-w-[180px]">
        <Search className="absolute left-2.5 top-1/2 -translate-y-1/2 size-3.5 text-muted-foreground" />
        <input
          type="text"
          aria-label={label}
          placeholder={label}
          maxLength={100}
          value={value}
          onChange={(e) => onChange(e.target.value)}
          className="w-full rounded-lg border border-border bg-card pl-8 pr-3 py-1.5 text-xs text-foreground placeholder:text-muted-foreground focus:outline-none focus:ring-1 focus:ring-primary"
        />
      </div>
    </div>
  );
}

function Pager({ page, total, filtered, onPage }: { page: number; total: number; filtered: boolean; onPage: (p: number) => void }) {
  const pages = Math.max(1, Math.ceil(total / PAGE_SIZE));
  if (!total) return null;
  return (
    <div className="flex items-center justify-between px-4 py-3 text-xs text-muted-foreground border-t border-border">
      <span>
        Showing {(page - 1) * PAGE_SIZE + 1}–{Math.min(page * PAGE_SIZE, total)} of {total}
        {filtered ? " (filtered)" : ""}
      </span>
      {pages > 1 ? (
        <div className="flex items-center gap-1">
          <button type="button" aria-label="Previous page" title="Previous page" disabled={page <= 1} onClick={() => onPage(page - 1)} className="flex items-center justify-center size-7 rounded-md border border-border hover:bg-muted/50 disabled:opacity-40">
            <ChevronLeft className="size-3.5" />
          </button>
          <span className="px-2">
            {page} / {pages}
          </span>
          <button type="button" aria-label="Next page" title="Next page" disabled={page >= pages} onClick={() => onPage(page + 1)} className="flex items-center justify-center size-7 rounded-md border border-border hover:bg-muted/50 disabled:opacity-40">
            <ChevronRight className="size-3.5" />
          </button>
        </div>
      ) : null}
    </div>
  );
}

// ── Day preferences ─────────────────────────────────────────────────────────

function PreferencesTab() {
  const qc = useQueryClient();
  const { formatDate } = useSettings();
  const { filters, setFilters } = useUrlFilters(FILTER_DEFAULTS);
  const sortState = { sort: filters.sort, dir: filters.dir };
  const page = Math.max(1, Number(filters.page) || 1);
  const [adding, setAdding] = useState(false);
  const [selected, setSelected] = useState<string[]>([]);
  const [confirm, setConfirm] = useState(false);
  const { data, isLoading, error } = useQuery({
    queryKey: queryKeys.facility.staffPreferences(),
    queryFn: listStaffPreferences,
  });
  const whenText = (weekday: number | null, day: string | null) =>
    weekday != null ? `${WEEKDAY_NAMES[weekday]}s` : day ? formatDate(day) : "";

  const rows = useMemo(() => {
    const t = filters.q.trim().toLowerCase();
    const filtered = (data?.preferences ?? []).filter(
      (p) => !t || p.name.toLowerCase().includes(t) || (p.note ?? "").toLowerCase().includes(t),
    );
    return sortRows(filtered, sortState, {
      name: (p) => p.name,
      kind: (p) => PREFERENCE_KIND_LABELS[p.kind],
      when: (p) => (p.weekday != null ? `0${p.weekday}` : `1${p.day}`),
    });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [data, filters.q, filters.sort, filters.dir]);
  const shown = rows.slice((page - 1) * PAGE_SIZE, page * PAGE_SIZE);
  const shownIds = shown.map((p) => p.id);
  const onSort = (field: string) => {
    const next = nextSort(sortState, field);
    setFilters({ sort: next.sort, dir: next.dir, page: "1" });
  };
  const remove = useMutation({
    mutationFn: () => deleteStaffPreferences(selected),
    onSuccess: (r) => {
      void qc.invalidateQueries({ queryKey: queryKeys.facility.staffPreferences() });
      setSelected([]);
      setConfirm(false);
      toast(`${r.deleted} preference${r.deleted === 1 ? "" : "s"} deleted.`);
    },
  });

  return (
    <>
      <SearchBar value={filters.q} onChange={(q) => setFilters({ q, page: "1" })} label="Search people or notes" />
      <div className="flex flex-wrap items-center justify-between gap-2 px-4 py-3">
        <p className="text-xs text-muted-foreground">
          A preference is weighed, never a rule: training, leave, clashes and hours always come first. How much it counts
          is set by &ldquo;Staff day preferences&rdquo; in Planner Settings.
        </p>
        <PermissionGate appId="facility" action="manage_config">
          <div className="flex flex-wrap items-center gap-2">
            {selected.length ? (
              <button type="button" className={BUTTON_SECONDARY} onClick={() => setConfirm(true)}>
                <Trash2 className="size-3.5" /> Delete ({selected.length})
              </button>
            ) : null}
            <button type="button" className={BUTTON_PRIMARY} onClick={() => setAdding(true)}>
              <Plus className="size-3.5" /> New preference
            </button>
          </div>
        </PermissionGate>
      </div>
      {error ? (
        <div className="mx-4 mb-3 flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
          <AlertCircle className="size-4 shrink-0" />
          {formErrorFrom(error, "Couldn't load the preferences.")}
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
                      aria-label="Select the preferences on this page"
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
                    ["name", "Person"],
                    ["kind", "Preference"],
                    ["when", "Day"],
                  ] as const
                ).map(([field, label]) => (
                  <th key={field} aria-sort={ariaSort(field, sortState)} className={th}>
                    <SortHeader field={field} state={sortState} onSort={onSort}>
                      {label}
                    </SortHeader>
                  </th>
                ))}
                <th className={th}>Note</th>
              </tr>
            </thead>
            <tbody>
              {isLoading
                ? Array.from({ length: 4 }).map((_, i) => (
                    <tr key={i} className="border-b border-border animate-pulse">
                      <td className="px-4 py-3" colSpan={5}>
                        <div className="h-3 bg-muted rounded w-48" />
                      </td>
                    </tr>
                  ))
                : shown.map((p) => (
                    <tr key={p.id} className="border-b border-border last:border-0 hover:bg-muted/20">
                      <td className="px-3 py-3">
                        <PermissionGate appId="facility" action="manage_config">
                          <input
                            type="checkbox"
                            aria-label={`Select ${p.name}'s preference`}
                            checked={selected.includes(p.id)}
                            onChange={(e) =>
                              setSelected(e.target.checked ? [...selected, p.id] : selected.filter((id) => id !== p.id))
                            }
                          />
                        </PermissionGate>
                      </td>
                      <td className="px-4 py-3 max-w-[220px] truncate" title={p.name}>
                        {p.name}
                      </td>
                      <td className={cn("px-4 py-3 whitespace-nowrap", p.kind === "avoid" ? "text-amber-700 dark:text-amber-300" : "text-emerald-700 dark:text-emerald-300")}>
                        {PREFERENCE_KIND_LABELS[p.kind]}
                      </td>
                      <td className="px-4 py-3 whitespace-nowrap">{whenText(p.weekday, p.day)}</td>
                      <td className="px-4 py-3 max-w-[280px] truncate text-muted-foreground" title={p.note ?? undefined}>
                        {p.note ?? ""}
                      </td>
                    </tr>
                  ))}
              {!isLoading && shown.length === 0 ? (
                <tr>
                  <td className="px-4 py-10 text-center text-sm text-muted-foreground" colSpan={5}>
                    {data?.preferences.length ? "No preference matches." : "No day preferences yet."}
                  </td>
                </tr>
              ) : null}
            </tbody>
          </table>
        </div>
        <Pager page={page} total={rows.length} filtered={!!filters.q} onPage={(p) => setFilters({ page: String(p) })} />
      </div>
      {adding ? <PreferenceDialog people={data?.people ?? []} onClose={() => setAdding(false)} /> : null}
      <ConfirmDialog
        open={confirm}
        title="Delete preferences?"
        message={`${selected.length} preference${selected.length === 1 ? "" : "s"} will be deleted. The next preview no longer weighs them; plans already applied are not changed.`}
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
    </>
  );
}

function PreferenceDialog({ people, onClose }: { people: { user_id: string; name: string }[]; onClose: () => void }) {
  const qc = useQueryClient();
  const [person, setPerson] = useState("");
  const [kind, setKind] = useState<PreferenceKind>("prefer");
  const [mode, setMode] = useState<"weekday" | "day">("weekday");
  const [weekday, setWeekday] = useState("");
  const [day, setDay] = useState("");
  const [note, setNote] = useState("");
  const [errors, setErrors] = useState<FieldErrors>({});
  const [formError, setFormError] = useState<string | null>(null);
  const dirty = !!(person || weekday || day || note.trim()) || kind !== "prefer";
  const { guard, dialog } = useUnsavedChanges(dirty);
  const save = useMutation({
    mutationFn: () =>
      addStaffPreference({
        user_id: person,
        kind,
        weekday: mode === "weekday" ? Number(weekday) : null,
        day: mode === "day" ? day : null,
        note: note.trim() || null,
      }),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: queryKeys.facility.staffPreferences() });
      toast("Saved");
      onClose();
    },
    onError: (e) => {
      const f = fieldErrorsFrom(e);
      setErrors(f);
      setFormError(Object.keys(f).length ? null : formErrorFrom(e, "Couldn't save the preference."));
    },
  });
  function submit() {
    const next: FieldErrors = {};
    if (!person) next.user_id = "Person is required.";
    if (mode === "weekday" && weekday === "") next.weekday = "Weekday is required.";
    if (mode === "day" && !day) next.day = "Date is required.";
    setErrors(next);
    if (!Object.keys(next).length) save.mutate();
  }
  const err = (k: string) => (errors[k] ? <span className="text-xs text-destructive">{errors[k]}</span> : null);

  return (
    <Modal open onClose={() => guard(onClose)} title="New day preference">
      <div className="flex flex-col gap-4">
        <label className="flex flex-col gap-1 text-xs font-medium text-muted-foreground">
          Person
          <SearchableSelect
            value={person}
            onChange={(v) => {
              setPerson(v);
              setErrors(clearField(errors, "user_id"));
            }}
            options={people.map((p) => ({ value: p.user_id, label: p.name }))}
            placeholder="Choose a person"
          />
          {err("user_id")}
        </label>
        <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
          <label className="flex flex-col gap-1 text-xs font-medium text-muted-foreground">
            Preference
            <ErpSelect aria-label="Preference" value={kind} onChange={(e) => setKind(e.target.value as PreferenceKind)}>
              {(Object.keys(PREFERENCE_KIND_LABELS) as PreferenceKind[]).map((k) => (
                <option key={k} value={k}>
                  {PREFERENCE_KIND_LABELS[k]}
                </option>
              ))}
            </ErpSelect>
            {err("kind")}
          </label>
          <div className="flex flex-col gap-1 text-xs font-medium text-muted-foreground">
            On
            <Tabs<"weekday" | "day">
              tabs={[
                { key: "weekday", label: "Every week" },
                { key: "day", label: "One date" },
              ]}
              value={mode}
              onChange={(m) => {
                setMode(m);
                setErrors(clearField(clearField(errors, "weekday"), "day"));
              }}
            />
          </div>
        </div>
        {mode === "weekday" ? (
          <label className="flex flex-col gap-1 text-xs font-medium text-muted-foreground">
            Weekday
            <SearchableSelect
              value={weekday}
              onChange={(v) => {
                setWeekday(v);
                setErrors(clearField(errors, "weekday"));
              }}
              options={WEEKDAY_NAMES.map((n, i) => ({ value: String(i), label: n }))}
              placeholder="Choose a weekday"
            />
            {err("weekday")}
          </label>
        ) : (
          <label className="flex flex-col gap-1 text-xs font-medium text-muted-foreground">
            Date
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
            {err("day")}
          </label>
        )}
        <label className="flex flex-col gap-1 text-xs font-medium text-muted-foreground">
          Note
          <input
            type="text"
            aria-label="Note"
            className={inputCls}
            maxLength={STAFF_NOTE_MAX}
            value={note}
            placeholder="Optional"
            onChange={(e) => setNote(e.target.value)}
          />
          {err("note")}
        </label>
        <p className="text-xs text-muted-foreground">A second preference for the same person and day replaces the first.</p>
        {formError ? <p className="text-sm text-destructive">{formError}</p> : null}
      </div>
      <div className="mt-5 flex justify-end gap-2">
        <button type="button" className={BUTTON_SECONDARY} onClick={() => guard(onClose)}>
          Cancel
        </button>
        <button type="button" className={BUTTON_PRIMARY} disabled={save.isPending} onClick={submit}>
          {save.isPending ? <Loader2 className="size-3.5 animate-spin" /> : null}
          Save
        </button>
      </div>
      {dialog}
    </Modal>
  );
}

// ── Consultants ─────────────────────────────────────────────────────────────

function ConsultantsTab() {
  const { formatDate } = useSettings();
  const { filters, setFilters } = useUrlFilters(FILTER_DEFAULTS);
  const sortState = { sort: filters.sort, dir: filters.dir };
  const page = Math.max(1, Number(filters.page) || 1);
  const [editing, setEditing] = useState<ConsultantTerms | null>(null);
  const { data, isLoading, error } = useQuery({ queryKey: queryKeys.facility.consultants(), queryFn: listConsultants });
  const rows = useMemo(() => {
    const t = filters.q.trim().toLowerCase();
    const filtered = (data ?? []).filter((c) => !t || c.name.toLowerCase().includes(t));
    return sortRows(filtered, sortState, {
      name: (c) => c.name,
      from: (c) => c.available_from ?? "",
      to: (c) => c.available_to ?? "9999",
    });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [data, filters.q, filters.sort, filters.dir]);
  const shown = rows.slice((page - 1) * PAGE_SIZE, page * PAGE_SIZE);
  const onSort = (field: string) => {
    const next = nextSort(sortState, field);
    setFilters({ sort: next.sort, dir: next.dir, page: "1" });
  };

  return (
    <>
      <SearchBar value={filters.q} onChange={(q) => setFilters({ q, page: "1" })} label="Search consultants" />
      <p className="px-4 py-3 text-xs text-muted-foreground">
        Consultants are employees with HR employment type Contractor and a {PRODUCT_NAME} login. The planner books them only on
        their agreed dates and weekdays and, as a last resort, only when no trained employee is free. Without terms they
        can be booked any day, as a last resort.
      </p>
      {error ? (
        <div className="mx-4 mb-3 flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
          <AlertCircle className="size-4 shrink-0" />
          {formErrorFrom(error, "Couldn't load the consultants.")}
        </div>
      ) : null}
      <div className="mx-4 mb-4 rounded-xl border border-border bg-card overflow-hidden">
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead>
              <tr className="border-b border-border bg-muted/30">
                {(
                  [
                    ["name", "Consultant"],
                    ["from", "Available from"],
                    ["to", "Available until"],
                  ] as const
                ).map(([field, label]) => (
                  <th key={field} aria-sort={ariaSort(field, sortState)} className={th}>
                    <SortHeader field={field} state={sortState} onSort={onSort}>
                      {label}
                    </SortHeader>
                  </th>
                ))}
                <th className={th}>Weekdays</th>
                <th className={th}>Used</th>
                <th className="px-4 py-2.5" />
              </tr>
            </thead>
            <tbody>
              {isLoading
                ? Array.from({ length: 3 }).map((_, i) => (
                    <tr key={i} className="border-b border-border animate-pulse">
                      <td className="px-4 py-3" colSpan={6}>
                        <div className="h-3 bg-muted rounded w-48" />
                      </td>
                    </tr>
                  ))
                : shown.map((c) => (
                    <tr key={c.user_id} className="border-b border-border last:border-0 hover:bg-muted/20">
                      <td className="px-4 py-3 max-w-[220px]">
                        <div className="truncate" title={c.name}>
                          {c.name}
                        </div>
                        {c.note ? (
                          <div className="truncate text-xs text-muted-foreground" title={c.note}>
                            {c.note}
                          </div>
                        ) : null}
                      </td>
                      <td className="px-4 py-3 whitespace-nowrap">{c.available_from ? formatDate(c.available_from) : "—"}</td>
                      <td className="px-4 py-3 whitespace-nowrap">{c.available_to ? formatDate(c.available_to) : "—"}</td>
                      <td className="px-4 py-3 whitespace-nowrap">{weekdaysText(c.weekdays)}</td>
                      <td className="px-4 py-3 whitespace-nowrap text-muted-foreground">
                        {c.last_resort ? "Last resort" : "Like an employee"}
                      </td>
                      <td className="px-4 py-3 text-right">
                        <PermissionGate appId="facility" action="manage_config">
                          <button type="button" className={BUTTON_SMALL} onClick={() => setEditing(c)}>
                            Edit
                          </button>
                        </PermissionGate>
                      </td>
                    </tr>
                  ))}
              {!isLoading && shown.length === 0 ? (
                <tr>
                  <td className="px-4 py-10 text-center text-sm text-muted-foreground" colSpan={6}>
                    {data?.length ? "No consultant matches." : "No consultants. Set an employee's employment type to Contractor in HR."}
                  </td>
                </tr>
              ) : null}
            </tbody>
          </table>
        </div>
        <Pager page={page} total={rows.length} filtered={!!filters.q} onPage={(p) => setFilters({ page: String(p) })} />
      </div>
      {editing ? <ConsultantDialog key={editing.user_id} consultant={editing} onClose={() => setEditing(null)} /> : null}
    </>
  );
}

function ConsultantDialog({ consultant, onClose }: { consultant: ConsultantTerms; onClose: () => void }) {
  const qc = useQueryClient();
  const initial = {
    from: consultant.available_from ?? "",
    to: consultant.available_to ?? "",
    weekdays: consultant.weekdays,
    lastResort: consultant.last_resort,
    note: consultant.note ?? "",
  };
  const [v, setV] = useState(initial);
  const [errors, setErrors] = useState<FieldErrors>({});
  const [formError, setFormError] = useState<string | null>(null);
  const dirty = JSON.stringify(v) !== JSON.stringify(initial);
  const { guard, dialog } = useUnsavedChanges(dirty);
  const save = useMutation({
    mutationFn: () =>
      saveConsultantTerms(consultant.user_id, {
        available_from: v.from || null,
        available_to: v.to || null,
        weekdays: v.weekdays,
        last_resort: v.lastResort,
        note: v.note.trim() || null,
      }),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: queryKeys.facility.consultants() });
      toast("Saved");
      onClose();
    },
    onError: (e) => {
      const f = fieldErrorsFrom(e);
      setErrors(f);
      setFormError(Object.keys(f).length ? null : formErrorFrom(e, "Couldn't save the terms."));
    },
  });
  function submit() {
    const next: FieldErrors = {};
    if (v.from && v.to && v.to < v.from) next.available_to = "Available until must be on or after Available from.";
    setErrors(next);
    if (!Object.keys(next).length) save.mutate();
  }
  const toggleDay = (d: number) =>
    setV({ ...v, weekdays: v.weekdays.includes(d) ? v.weekdays.filter((x) => x !== d) : [...v.weekdays, d].sort() });

  return (
    <Modal open onClose={() => guard(onClose)} title={`Terms: ${consultant.name}`}>
      <div className="flex flex-col gap-4">
        <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
          <label className="flex flex-col gap-1 text-xs font-medium text-muted-foreground">
            Available from
            <input
              type="date"
              aria-label="Available from"
              className={inputCls}
              value={v.from}
              onChange={(e) => {
                setV({ ...v, from: e.target.value });
                setErrors(clearField(errors, "available_to"));
              }}
            />
            {errors.available_from ? <span className="text-xs text-destructive">{errors.available_from}</span> : null}
          </label>
          <label className="flex flex-col gap-1 text-xs font-medium text-muted-foreground">
            Available until
            <input
              type="date"
              aria-label="Available until"
              className={inputCls}
              value={v.to}
              min={v.from || undefined}
              onChange={(e) => {
                setV({ ...v, to: e.target.value });
                setErrors(clearField(errors, "available_to"));
              }}
            />
            {errors.available_to ? <span className="text-xs text-destructive">{errors.available_to}</span> : null}
          </label>
        </div>
        <fieldset className="flex flex-col gap-1">
          <legend className="text-xs font-medium text-muted-foreground">Weekdays (none ticked = any day)</legend>
          <div className="flex flex-wrap gap-3 pt-1">
            {WEEKDAY_NAMES.map((n, i) => (
              <label key={n} className="flex items-center gap-1.5 text-sm">
                <input type="checkbox" checked={v.weekdays.includes(i)} onChange={() => toggleDay(i)} />
                {n.slice(0, 3)}
              </label>
            ))}
          </div>
          {errors.weekdays ? <span className="text-xs text-destructive">{errors.weekdays}</span> : null}
        </fieldset>
        <label className="flex items-start gap-2 text-sm">
          <input
            type="checkbox"
            className="mt-0.5"
            checked={v.lastResort}
            onChange={(e) => setV({ ...v, lastResort: e.target.checked })}
          />
          <span>
            Only as a last resort
            <span className="block text-xs text-muted-foreground">
              Booked only when no trained employee is free. Work only this consultant is trained for still goes to them.
            </span>
          </span>
        </label>
        <label className="flex flex-col gap-1 text-xs font-medium text-muted-foreground">
          Note
          <input
            type="text"
            aria-label="Note"
            className={inputCls}
            maxLength={STAFF_NOTE_MAX}
            value={v.note}
            placeholder="Optional, e.g. the contract reference"
            onChange={(e) => setV({ ...v, note: e.target.value })}
          />
          {errors.note ? <span className="text-xs text-destructive">{errors.note}</span> : null}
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
