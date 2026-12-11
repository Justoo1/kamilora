"use client";

import { useMemo, useState, type ReactNode } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { AlertCircle, ChevronLeft, ChevronRight, Loader2, Plus, RotateCcw, Search } from "lucide-react";

import {
  listProcedureLibrary,
  listWorkKinds,
  resetProcedureLibraryEntry,
  saveProcedureLibraryEntry,
  type ProcedureLibraryEntry,
} from "@/lib/facility-planner";
import { queryKeys } from "@/lib/query-keys";

import { ErpSelect } from "@/components/erp";
import { ConfirmDialog } from "@/components/shared/ConfirmDialog";
import { Modal } from "@/components/shared/Modal";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { SearchableSelect } from "@/components/shared/SearchableSelect";
import { SortHeader } from "@/components/shared/SortHeader";

import { fieldErrorsFrom, formErrorFrom } from "@/lib/api-errors";
import { ariaSort, nextSort, sortRows, type SortDir } from "@/lib/list-sort";
import { toast } from "@/lib/toast";
import { useUnsavedChanges } from "@/lib/use-unsaved-changes";
import { useUrlFilters } from "@/lib/use-url-filters";
import { cn } from "@/lib/utils";

import { BUTTON_PRIMARY, BUTTON_SECONDARY, BUTTON_SMALL, Pill, inputCls } from "./parts";

// The procedure library the design reader uses: the headings and words that
// name a procedure in a design, its usual timing when the design gives none,
// its kind of work and room, and its minutes per animal. Built in, with the
// company's own changes laid over it. Ported from Alf Botchway's Study
// Scheduler (V2LibraryContent.tsx) onto Facility's list conventions.

const PAGE_SIZE = 25;

/** The engine's categories (engine/library.py Entry.category). */
const CATEGORY_LABELS: Record<string, string> = {
  observation: "Observation",
  measurement: "Measurement",
  dosing: "Dosing",
  sampling: "Sampling",
  exam: "Exam",
  lab: "Lab",
  terminal: "Terminal",
  necropsy_addon: "Necropsy add-on",
  formulation: "Formulation",
  milestone: "Milestone",
  meta: "Study information",
};
const PER_LABELS: Record<string, string> = {
  animal: "animal",
  group: "group",
  cage: "cage",
  study: "study",
};
/** The engine's species keys (engine/library.py SPECIES). */
const RESTRAIN_SPECIES: [string, string][] = [
  ["dog", "Dog"],
  ["minipig", "Minipig"],
  ["nhp", "Monkey"],
  ["rabbit", "Rabbit"],
  ["guinea_pig", "Guinea pig"],
  ["hamster", "Hamster"],
  ["rat", "Rat"],
  ["mouse", "Mouse"],
];
const MAX = { key: 64, name: 120, skill: 64, room: 64, rule: 200, patterns: 4000, setup: 24 * 60 } as const;

const FILTER_DEFAULTS = { q: "", category: "", sort: "", dir: "asc" as SortDir, page: "1" };

type Draft = Omit<ProcedureLibraryEntry, "customised" | "built_in">;

function blank(): Draft {
  return {
    key: "", name: "", category: "exam", headings: [], body: [], default_rule: "", skill: "", room: "",
    per: "animal", minutes: { default: 1 }, setup: 0, terminal: false, scope: "dosing", prep: {}, twin: "",
    not_if: "", within: "", restrain: [],
  };
}

function minutesText(m: Record<string, number>) {
  return Object.entries(m)
    .map(([k, v]) => (k === "default" ? `${v}` : `${k} ${v}`))
    .join(", ");
}

/** "2, dog 5, minipig 4" -> {default: 2, dog: 5, minipig: 4} */
function parseMinutes(s: string): Record<string, number> | null {
  const out: Record<string, number> = {};
  for (const part of s.split(",").map((x) => x.trim()).filter(Boolean)) {
    const m = part.match(/^(?:([a-z_]+)\s+)?(\d+(?:\.\d+)?)$/i);
    if (!m) return null;
    out[m[1] ? m[1].toLowerCase() : "default"] = Number(m[2]);
  }
  if (!("default" in out)) return null;
  return out;
}

const categoryLabel = (c: string) => CATEGORY_LABELS[c] ?? c;

export function ProcedureLibraryContent() {
  const qc = useQueryClient();
  const { filters, setFilters } = useUrlFilters(FILTER_DEFAULTS);
  const sortState = { sort: filters.sort, dir: filters.dir };
  const page = Math.max(1, Number(filters.page) || 1);
  const [editing, setEditing] = useState<{ draft: Draft; isNew: boolean; entry?: ProcedureLibraryEntry } | null>(null);
  const [selected, setSelected] = useState<string[]>([]);
  const [confirmReset, setConfirmReset] = useState(false);
  const { data, error, isLoading } = useQuery({
    queryKey: queryKeys.facility.procedureLibrary(),
    queryFn: listProcedureLibrary,
  });

  const rows = useMemo(() => {
    const t = filters.q.trim().toLowerCase();
    const filtered = (data ?? []).filter(
      (e) =>
        (!filters.category || e.category === filters.category) &&
        (!t || `${e.name} ${e.key} ${e.skill} ${e.room}`.toLowerCase().includes(t)),
    );
    if (!filters.sort) {
      return [...filtered].sort(
        (a, b) => categoryLabel(a.category).localeCompare(categoryLabel(b.category)) || a.name.localeCompare(b.name),
      );
    }
    return sortRows(filtered, sortState, {
      name: (e) => e.name,
      category: (e) => categoryLabel(e.category),
      default_rule: (e) => e.default_rule,
      skill: (e) => e.skill,
      minutes: (e) => e.minutes.default ?? 0,
    });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [data, filters.q, filters.category, filters.sort, filters.dir]);

  const total = rows.length;
  const pages = Math.max(1, Math.ceil(total / PAGE_SIZE));
  const shown = rows.slice((page - 1) * PAGE_SIZE, page * PAGE_SIZE);
  const resettable = shown.filter((e) => e.customised).map((e) => e.key);

  const reset = useMutation({
    mutationFn: async (keys: string[]) => {
      for (const k of keys) await resetProcedureLibraryEntry(k);
      return keys.length;
    },
    onSuccess: (n) => {
      void qc.invalidateQueries({ queryKey: queryKeys.facility.procedureLibrary() });
      setSelected([]);
      setConfirmReset(false);
      toast(`${n} procedure${n === 1 ? "" : "s"} back to the built-in version.`);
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
          <h1 className="text-base font-semibold text-foreground leading-tight">Procedure library</h1>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <PermissionGate appId="facility" action="manage_config">
            {selected.length > 0 ? (
              <button type="button" className={BUTTON_SECONDARY} onClick={() => setConfirmReset(true)}>
                <RotateCcw className="size-3.5" /> Reset ({selected.length})
              </button>
            ) : null}
            <button type="button" className={BUTTON_PRIMARY} onClick={() => setEditing({ draft: blank(), isNew: true })}>
              <Plus className="size-3.5" /> New procedure
            </button>
          </PermissionGate>
        </div>
      </div>
      {/* Everything under the header scrolls; the header stays put. */}
      <div className="flex-1 min-h-0 overflow-auto">

      <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:flex-wrap px-4 py-3 border-b border-border bg-card/30">
        <div className="relative flex-1 min-w-[180px]">
          <Search className="absolute left-2.5 top-1/2 -translate-y-1/2 size-3.5 text-muted-foreground" />
          <input
            type="text"
            aria-label="Search procedures"
            placeholder="Name, key, kind of work, room"
            maxLength={100}
            value={filters.q}
            onChange={(e) => setFilters({ q: e.target.value, page: "1" })}
            className="w-full rounded-lg border border-border bg-card pl-8 pr-3 py-1.5 text-xs text-foreground placeholder:text-muted-foreground focus:outline-none focus:ring-1 focus:ring-primary"
          />
        </div>
        <div className="w-full sm:w-56">
          <SearchableSelect
            value={filters.category}
            onChange={(v) => setFilters({ category: v, page: "1" })}
            options={[{ value: "", label: "All categories" }, ...Object.entries(CATEGORY_LABELS).map(([value, label]) => ({ value, label }))]}
            placeholder="All categories"
          />
        </div>
      </div>

      <div className="px-4 py-3 text-xs text-muted-foreground">
        Changes apply to this company only, the next time a study design is read.
      </div>

      {error ? (
        <div className="mx-4 flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
          <AlertCircle className="size-4 shrink-0" />
          {formErrorFrom(error, "Couldn't load the procedure library.")}
        </div>
      ) : null}

      <div className="mx-4 mb-4 rounded-xl border border-border bg-card overflow-hidden">
        <div className="overflow-x-auto">
          <table className="w-full min-w-[820px] text-sm">
            <thead>
              <tr className="border-b border-border bg-muted/30">
                <th className="w-8 px-3 py-2.5">
                  <PermissionGate appId="facility" action="manage_config">
                    <input
                      type="checkbox"
                      aria-label="Select the changed procedures on this page"
                      checked={resettable.length > 0 && resettable.every((k) => selected.includes(k))}
                      disabled={resettable.length === 0}
                      title={resettable.length === 0 ? "No changed procedure on this page to reset." : undefined}
                      onChange={(e) =>
                        setSelected(e.target.checked ? [...new Set([...selected, ...resettable])] : selected.filter((k) => !resettable.includes(k)))
                      }
                    />
                  </PermissionGate>
                </th>
                {(
                  [
                    ["name", "Procedure"],
                    ["category", "Category"],
                    ["default_rule", "Usual timing"],
                    ["skill", "Kind of work · room"],
                    ["minutes", "Minutes"],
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
                ? Array.from({ length: 8 }).map((_, i) => (
                    <tr key={i} className="border-b border-border animate-pulse">
                      <td className="px-4 py-3" colSpan={7}>
                        <div className="h-3 bg-muted rounded w-64" />
                      </td>
                    </tr>
                  ))
                : shown.map((e) => (
                    <tr key={e.key} className="border-b border-border align-top last:border-0 hover:bg-muted/20">
                      <td className="px-3 py-3">
                        {e.customised ? (
                          <PermissionGate appId="facility" action="manage_config">
                            <input
                              type="checkbox"
                              aria-label={`Select ${e.name}`}
                              checked={selected.includes(e.key)}
                              onChange={(ev) =>
                                setSelected(ev.target.checked ? [...selected, e.key] : selected.filter((k) => k !== e.key))
                              }
                            />
                          </PermissionGate>
                        ) : null}
                      </td>
                      <td className="px-4 py-3 max-w-[240px]">
                        <div className="font-medium truncate" title={e.name}>
                          {e.name}
                        </div>
                        <div className="text-xs text-muted-foreground truncate" title={e.key}>
                          {e.key}
                        </div>
                      </td>
                      <td className="px-4 py-3">{categoryLabel(e.category)}</td>
                      <td className="px-4 py-3 text-xs max-w-[220px] truncate" title={e.default_rule || undefined}>
                        {e.default_rule}
                      </td>
                      <td className="px-4 py-3 text-xs">
                        {e.skill || "Not set"} · {e.room || "Not set"}
                      </td>
                      <td className="px-4 py-3 text-xs">
                        {minutesText(e.minutes)} per {PER_LABELS[e.per] ?? e.per}
                        {e.setup ? ` + ${e.setup} setup` : ""}
                        {e.restrain?.length ? (
                          <div className="text-muted-foreground">+ restrainer: {e.restrain.join(", ")}</div>
                        ) : null}
                      </td>
                      <td className="px-4 py-3 text-right">
                        <div className="flex items-center justify-end gap-2">
                          {e.customised ? <Pill tone="blue">{e.built_in ? "Changed" : "Added"}</Pill> : null}
                          <PermissionGate appId="facility" action="manage_config">
                            <button
                              type="button"
                              className={BUTTON_SMALL}
                              onClick={() => {
                                const draft: Draft & Partial<ProcedureLibraryEntry> = { ...e };
                                delete draft.customised;
                                delete draft.built_in;
                                setEditing({ draft, isNew: false, entry: e });
                              }}
                            >
                              Edit
                            </button>
                          </PermissionGate>
                        </div>
                      </td>
                    </tr>
                  ))}
              {!isLoading && shown.length === 0 ? (
                <tr>
                  <td className="px-4 py-10 text-center text-sm text-muted-foreground" colSpan={7}>
                    No procedure matches.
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
              {filters.q || filters.category ? " (filtered)" : ""}
            </span>
            {pages > 1 ? (
              <div className="flex items-center gap-1">
                <button
                  type="button"
                  aria-label="Previous page"
                  title="Previous page"
                  disabled={page <= 1}
                  onClick={() => setFilters({ page: String(page - 1) })}
                  className="flex items-center justify-center size-7 rounded-md border border-border hover:bg-muted/50 disabled:opacity-40 disabled:cursor-not-allowed transition-colors"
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
                  className="flex items-center justify-center size-7 rounded-md border border-border hover:bg-muted/50 disabled:opacity-40 disabled:cursor-not-allowed transition-colors"
                >
                  <ChevronRight className="size-3.5" />
                </button>
              </div>
            ) : null}
          </div>
        ) : null}
      </div>

      {editing ? (
        <EntryDialog
          key={editing.entry?.key ?? "new"}
          initial={editing.draft}
          isNew={editing.isNew}
          entry={editing.entry}
          existingKeys={(data ?? []).map((e) => e.key)}
          onClose={() => setEditing(null)}
        />
      ) : null}

      <ConfirmDialog
        open={confirmReset}
        title="Reset to the built-in versions?"
        message={`${selected.length} procedure${selected.length === 1 ? "" : "s"} go back to the built-in version; a procedure the company added is removed. Designs already read keep their study models; the next read uses the library as it then is.`}
        confirmLabel="Reset"
        destructive
        pending={reset.isPending}
        error={reset.error}
        onConfirm={() => reset.mutate(selected)}
        onCancel={() => {
          setConfirmReset(false);
          reset.reset();
        }}
      />
      </div>
    </div>
  );
}

type Errors = Partial<Record<"key" | "name" | "minutes" | "patterns" | "setup", string>>;

function EntryDialog({
  initial,
  isNew,
  entry,
  existingKeys,
  onClose,
}: {
  initial: Draft;
  isNew: boolean;
  entry?: ProcedureLibraryEntry;
  existingKeys: string[];
  onClose: () => void;
}) {
  const qc = useQueryClient();
  const [d, setD] = useState<Draft>(initial);
  const [minutes, setMinutes] = useState(minutesText(initial.minutes));
  const [headings, setHeadings] = useState(initial.headings.join("\n"));
  const [body, setBody] = useState(initial.body.join("\n"));
  const [errors, setErrors] = useState<Errors>({});
  const [formError, setFormError] = useState<string | null>(null);
  // Existing kinds of work, offered as the kind is typed (a new name makes a new kind).
  const { data: kinds = [] } = useQuery({
    queryKey: queryKeys.facility.workKinds(),
    queryFn: listWorkKinds,
    staleTime: 5 * 60 * 1000,
  });
  const dirty =
    JSON.stringify(d) !== JSON.stringify(initial) ||
    minutes !== minutesText(initial.minutes) ||
    headings !== initial.headings.join("\n") ||
    body !== initial.body.join("\n");
  const { guard, dialog } = useUnsavedChanges(dirty);

  const change = (patch: Partial<Draft>, field?: keyof Errors) => {
    setD({ ...d, ...patch });
    if (field) setErrors((e) => ({ ...e, [field]: undefined }));
  };

  /** Checked here first, so the server only sees entries it can use. Lists every problem at once. */
  function build(): Draft | null {
    const next: Errors = {};
    const m = parseMinutes(minutes);
    if (!m) next.minutes = "Give a number, then species and number where they differ, e.g. “2, dog 5”.";
    else if (Object.values(m).some((v) => v < 0 || v > MAX.setup)) next.minutes = `Minutes must be between 0 and ${MAX.setup}.`;
    const key = d.key.trim().toLowerCase().replace(/[^a-z0-9_]+/g, "_").replace(/^_+|_+$/g, "");
    if (!key) next.key = "Key is required.";
    else if (isNew && existingKeys.includes(key)) next.key = "That key is already in the library: edit that one instead.";
    if (!d.name.trim()) next.name = "Name is required.";
    if (d.setup < 0 || d.setup > MAX.setup) next.setup = `Setup minutes must be between 0 and ${MAX.setup}.`;
    const lines = (t: string) => t.split("\n").map((x) => x.trim()).filter(Boolean);
    for (const re of [...lines(headings), ...lines(body)]) {
      try {
        new RegExp(re, "i");
      } catch {
        next.patterns = `“${re}” can't be used as a pattern.`;
        break;
      }
    }
    setErrors(next);
    if (Object.keys(next).length || !m) return null;
    return { ...d, key, name: d.name.trim(), minutes: m, headings: lines(headings), body: lines(body) };
  }

  const done = () => {
    void qc.invalidateQueries({ queryKey: queryKeys.facility.procedureLibrary() });
    onClose();
  };
  const save = useMutation({
    mutationFn: (e: Draft) => saveProcedureLibraryEntry(e.key, e),
    onSuccess: () => {
      toast("Saved");
      done();
    },
    onError: (e) => {
      const fields = fieldErrorsFrom(e);
      if (fields.key) setErrors((x) => ({ ...x, key: fields.key }));
      setFormError(fields.key ? null : formErrorFrom(e, "Couldn't save the procedure."));
    },
  });
  const reset = useMutation({
    mutationFn: () => resetProcedureLibraryEntry(d.key),
    onSuccess: () => {
      toast(`${d.name} is back to the built-in version.`);
      done();
    },
    onError: (e) => setFormError(formErrorFrom(e, "Couldn't reset the procedure.")),
  });

  const field = (label: string, el: ReactNode, error?: string, className = "") => (
    <label className={cn("flex flex-col gap-1 text-xs text-muted-foreground", className)}>
      {label}
      <span className="text-sm text-foreground">{el}</span>
      {error ? <span className="text-xs text-destructive">{error}</span> : null}
    </label>
  );

  return (
    <Modal open onClose={() => guard(onClose)} title={isNew ? "New procedure" : `Edit ${initial.name}`} maxWidth="max-w-3xl">
      <div className="flex flex-col gap-4 max-h-[70vh] overflow-auto pr-1">
        <div className="grid gap-4 sm:grid-cols-2">
          {field(
            "Key",
            <input aria-label="Key" className={cn(inputCls, "w-full")} maxLength={MAX.key} value={d.key} disabled={!isNew}
              onChange={(e) => change({ key: e.target.value }, "key")} placeholder="telemetry_ecg" />,
            errors.key,
          )}
          {field(
            "Name",
            <input aria-label="Name" className={cn(inputCls, "w-full")} maxLength={MAX.name} value={d.name}
              onChange={(e) => change({ name: e.target.value }, "name")} />,
            errors.name,
          )}
          {field(
            "Category",
            <SearchableSelect
              value={d.category}
              onChange={(v) => change({ category: v || "exam" })}
              options={Object.entries(CATEGORY_LABELS).map(([value, label]) => ({ value, label }))}
            />,
          )}
          {field(
            "Kind of work",
            <>
              <input aria-label="Kind of work" className={cn(inputCls, "w-full")} maxLength={MAX.skill} value={d.skill}
                list="planner-work-kinds" placeholder="Choose or type a new one"
                onChange={(e) => change({ skill: e.target.value })} />
              <datalist id="planner-work-kinds">
                {kinds.map((k) => (
                  <option key={k.skill} value={k.skill} />
                ))}
              </datalist>
            </>,
          )}
          {field(
            "Room type",
            <input aria-label="Room type" className={cn(inputCls, "w-full")} maxLength={MAX.room} value={d.room}
              onChange={(e) => change({ room: e.target.value })} />,
          )}
          {field(
            "Minutes (e.g. “2, dog 5”)",
            <input aria-label="Minutes" className={cn(inputCls, "w-full")} maxLength={200} value={minutes}
              onChange={(e) => {
                setMinutes(e.target.value);
                setErrors((x) => ({ ...x, minutes: undefined }));
              }} />,
            errors.minutes,
          )}
          {field(
            "Per",
            <ErpSelect aria-label="Per" value={d.per} onChange={(e) => change({ per: e.target.value })}>
              {Object.entries(PER_LABELS).map(([value, label]) => (
                <option key={value} value={value}>
                  {label}
                </option>
              ))}
            </ErpSelect>,
          )}
          {field(
            "Setup minutes",
            <input aria-label="Setup minutes" type="number" min={0} max={MAX.setup} step={1}
              className={cn(inputCls, "w-full")} value={d.setup}
              onChange={(e) => change({ setup: e.target.value === "" ? 0 : Number(e.target.value) }, "setup")} />,
            errors.setup,
          )}
          {field(
            "Usual timing when the design gives none",
            <input aria-label="Usual timing" className={cn(inputCls, "w-full")} maxLength={MAX.rule} value={d.default_rule}
              onChange={(e) => change({ default_rule: e.target.value })} placeholder="weekly, starting Day 1" />,
            undefined,
            "sm:col-span-2",
          )}
          <label className="flex items-center gap-2 text-sm">
            <input type="checkbox" aria-label="Ends the animal's life" checked={d.terminal}
              onChange={(e) => change({ terminal: e.target.checked })} />
            Ends the animal&apos;s life
          </label>
        </div>
        {field(
          "Restrainer needed for (species)",
          <span className="flex flex-wrap gap-3 text-sm">
            {RESTRAIN_SPECIES.map(([k, label]) => (
              <label key={k} className="inline-flex items-center gap-1">
                <input
                  type="checkbox"
                  aria-label={`Restrainer for ${label}`}
                  checked={(d.restrain ?? []).includes(k)}
                  onChange={(e) =>
                    change({
                      restrain: e.target.checked
                        ? [...(d.restrain ?? []).filter((x) => x !== k), k]
                        : (d.restrain ?? []).filter((x) => x !== k),
                    })
                  }
                />
                {label}
              </label>
            ))}
          </span>,
        )}
        <div className="grid gap-4 md:grid-cols-2">
          {field(
            "Section headings that name it (one pattern per line)",
            <textarea aria-label="Headings" rows={5} className={cn(inputCls, "w-full font-mono text-xs")} maxLength={MAX.patterns}
              value={headings} onChange={(e) => {
                setHeadings(e.target.value);
                setErrors((x) => ({ ...x, patterns: undefined }));
              }} />,
          )}
          {field(
            "Words in the text that name it (one pattern per line)",
            <textarea aria-label="Body patterns" rows={5} className={cn(inputCls, "w-full font-mono text-xs")} maxLength={MAX.patterns}
              value={body} onChange={(e) => {
                setBody(e.target.value);
                setErrors((x) => ({ ...x, patterns: undefined }));
              }} />,
          )}
        </div>
        {errors.patterns ? <p className="text-xs text-destructive">{errors.patterns}</p> : null}
        {formError ? (
          <div className="flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-3 py-2 text-sm text-destructive">
            <AlertCircle className="size-4 shrink-0" />
            {formError}
          </div>
        ) : null}
      </div>
      <div className="mt-5 flex flex-wrap justify-end gap-2">
        {entry?.customised && entry.built_in ? (
          <button type="button" className={cn(BUTTON_SECONDARY, "mr-auto")} disabled={reset.isPending} onClick={() => reset.mutate()}>
            <RotateCcw className="size-3.5" /> Back to built-in
          </button>
        ) : null}
        <button type="button" className={BUTTON_SECONDARY} onClick={() => guard(onClose)}>
          Cancel
        </button>
        <button
          type="button"
          className={BUTTON_PRIMARY}
          disabled={!dirty || save.isPending}
          title={!dirty ? "Nothing has changed yet." : undefined}
          onClick={() => {
            setFormError(null);
            const built = build();
            if (built) save.mutate(built);
          }}
        >
          {save.isPending ? <Loader2 className="size-3.5 animate-spin" /> : null}
          Save
        </button>
      </div>
      {dialog}
    </Modal>
  );
}
