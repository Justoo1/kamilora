"use client";

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { AlertCircle, CalendarCheck, ChevronLeft, ChevronRight, Loader2, Plus, Wand2, X } from "lucide-react";

import {
  WORK_CALENDAR_LABELS,
  WORK_CANDIDATE_LABELS,
  WORK_CATEGORY_LABELS,
  assignWork,
  fillWork,
  getWorkBoard,
  getWorkCandidates,
  publishWork,
  unassignWork,
  type WorkBoardItem,
} from "@/lib/facility-planner";
import { queryKeys } from "@/lib/query-keys";

import { ConfirmDialog } from "@/components/shared/ConfirmDialog";
import { Modal } from "@/components/shared/Modal";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { useSettings } from "@/context/settings-context";

import { formErrorFrom } from "@/lib/api-errors";
import { todayIsoInZone } from "@/lib/format";
import { toast } from "@/lib/toast";
import { useAppPermissions } from "@/lib/use-app-permissions";
import { useUrlFilters } from "@/lib/use-url-filters";
import { cn } from "@/lib/utils";

import { BUTTON_PRIMARY, BUTTON_SECONDARY, BUTTON_SMALL, Pill } from "./parts";

const DAYS = 14;
const BOARD_DEFAULTS = { start: "", mine: false };

function mondayOf(iso: string): string {
  const [y, m, d] = iso.split("-").map(Number);
  const dt = new Date(Date.UTC(y, m - 1, d));
  dt.setUTCDate(dt.getUTCDate() - ((dt.getUTCDay() + 6) % 7));
  return dt.toISOString().slice(0, 10);
}

function addDays(iso: string, n: number): string {
  const [y, m, d] = iso.split("-").map(Number);
  return new Date(Date.UTC(y, m - 1, d + n)).toISOString().slice(0, 10);
}

const WEEKDAY = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"];
function weekdayOf(iso: string): string {
  const [y, m, d] = iso.split("-").map(Number);
  return WEEKDAY[new Date(Date.UTC(y, m - 1, d)).getUTCDay()];
}

const CALENDAR_TONES = { none: "slate", current: "emerald", changed: "amber" } as const;

export function WorkBoardTab() {
  const qc = useQueryClient();
  const { formatDate, settings } = useSettings();
  const canPlan = useAppPermissions("facility").has("plan");
  const { filters, setFilters } = useUrlFilters(BOARD_DEFAULTS);
  const today = todayIsoInZone(settings.timezone);
  const start = filters.start || mondayOf(today);
  const end = addDays(start, DAYS - 1);
  const [adding, setAdding] = useState<WorkBoardItem | null>(null);
  const [removing, setRemoving] = useState<{ item: WorkBoardItem; userId: string; name: string } | null>(null);
  const [confirmPublish, setConfirmPublish] = useState(false);
  const { data, isLoading, error } = useQuery({
    queryKey: queryKeys.facility.work.board({ start, end, mine: filters.mine }),
    queryFn: () => getWorkBoard(start, end, filters.mine),
  });
  const refresh = () => void qc.invalidateQueries({ queryKey: queryKeys.facility.work.all() });

  const fill = useMutation({
    mutationFn: () => fillWork(start, end),
    onSuccess: (r) => {
      refresh();
      toast(
        r.added || r.gaps_left
          ? `${r.added} added${r.gaps_left ? `, ${r.gaps_left} gap${r.gaps_left === 1 ? "" : "s"} left nobody free could fill` : ""}.`
          : "No gaps to fill.",
      );
    },
    onError: (e) => toast(formErrorFrom(e, "Couldn't fill the gaps.") ?? "Couldn't fill the gaps.", "error"),
  });
  const publish = useMutation({
    mutationFn: () => publishWork(start, end),
    onSuccess: (r) => {
      refresh();
      setConfirmPublish(false);
      toast(`Published: ${r.created} new, ${r.updated} updated, ${r.cancelled} cancelled.`);
    },
  });
  const remove = useMutation({
    mutationFn: (x: { item: WorkBoardItem; userId: string }) => unassignWork(x.item.task_id, x.item.day, x.userId),
    onSuccess: () => {
      refresh();
      setRemoving(null);
      toast("Taken off. Publish to update their calendar.");
    },
  });

  const items = data?.items ?? [];
  const byDay = new Map<string, WorkBoardItem[]>();
  for (const i of items) byDay.set(i.day, [...(byDay.get(i.day) ?? []), i]);
  const days = Array.from({ length: DAYS }, (_, i) => addDays(start, i)).filter((d) => byDay.has(d));

  return (
    <>
      <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:flex-wrap px-4 py-3 border-b border-border bg-card/30">
        <div className="flex flex-wrap items-center gap-1">
          <button
            type="button"
            aria-label="Earlier two weeks"
            title="Earlier two weeks"
            onClick={() => setFilters({ start: addDays(start, -DAYS) })}
            className="flex items-center justify-center size-7 rounded-md border border-border hover:bg-muted/50"
          >
            <ChevronLeft className="size-3.5" />
          </button>
          <button
            type="button"
            onClick={() => setFilters({ start: "" })}
            className="rounded-md border border-border px-2.5 py-1 text-xs font-medium hover:bg-muted/50"
          >
            This week
          </button>
          <button
            type="button"
            aria-label="Later two weeks"
            title="Later two weeks"
            onClick={() => setFilters({ start: addDays(start, DAYS) })}
            className="flex items-center justify-center size-7 rounded-md border border-border hover:bg-muted/50"
          >
            <ChevronRight className="size-3.5" />
          </button>
          <span className="ml-2 text-xs text-muted-foreground">
            {formatDate(start)} – {formatDate(end)}
          </span>
        </div>
        <div className="flex items-center gap-1 rounded-lg border border-border bg-muted/40 p-1 shrink-0">
          {[
            { label: "Everyone", value: false },
            { label: "Only mine", value: true },
          ].map((o) => (
            <button
              key={String(o.value)}
              type="button"
              onClick={() => setFilters({ mine: o.value })}
              className={cn(
                "rounded-md px-3 py-1 text-xs font-medium transition-colors",
                filters.mine === o.value ? "bg-card text-foreground shadow-sm" : "text-muted-foreground hover:text-foreground",
              )}
            >
              {o.label}
            </button>
          ))}
        </div>
        <PermissionGate appId="facility" action="plan">
          <div className="flex flex-wrap items-center gap-2 sm:ml-auto">
            <button
              type="button"
              className={BUTTON_SECONDARY}
              disabled={fill.isPending || !data?.gaps || !data?.staff}
              title={
                !data?.staff
                  ? "Nobody is in the Facility Work Staff group yet (Settings → Users)."
                  : !data?.gaps
                    ? "Every day in these two weeks has its people."
                    : "Put free Facility Work Staff on every gap, sharing the work out evenly"
              }
              onClick={() => fill.mutate()}
            >
              {fill.isPending ? <Loader2 className="size-3.5 animate-spin" /> : <Wand2 className="size-3.5" />} Fill gaps
            </button>
            <button
              type="button"
              className={BUTTON_PRIMARY}
              disabled={!data?.to_publish}
              title={!data?.to_publish ? "Calendars already show these two weeks as they are." : undefined}
              onClick={() => setConfirmPublish(true)}
            >
              <CalendarCheck className="size-3.5" /> Publish ({data?.to_publish ?? 0})
            </button>
          </div>
        </PermissionGate>
      </div>

      {data ? (
        <div className="flex flex-wrap gap-2 px-4 pt-3 text-xs">
          <Pill tone={data.gaps ? "amber" : "emerald"}>Gaps: {data.gaps}</Pill>
          <Pill tone="slate">Facility Work Staff: {data.staff}</Pill>
          <Pill tone={data.to_publish ? "amber" : "slate"}>To publish: {data.to_publish}</Pill>
        </div>
      ) : null}
      <p className="px-4 pt-2 text-xs text-muted-foreground">
        Only people in the Facility Work Staff group are put on facility work. Changes reach calendars when you publish.
      </p>
      {error ? (
        <div className="mx-4 mt-3 flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
          <AlertCircle className="size-4 shrink-0" />
          {formErrorFrom(error, "Couldn't load the board.")}
        </div>
      ) : null}

      <div className="flex-1 overflow-auto px-4 py-3 flex flex-col gap-3">
        {isLoading ? <div className="h-40 animate-pulse rounded-xl border border-border bg-card" /> : null}
        {!isLoading && days.length === 0 ? (
          <div className="flex flex-col items-center justify-center py-16 gap-2 text-center">
            <p className="text-sm font-semibold text-foreground">
              {filters.mine ? "You aren't on any facility work these two weeks." : "No facility work these two weeks."}
            </p>
            {!filters.mine ? <p className="text-xs text-muted-foreground">Add a task on the Tasks tab.</p> : null}
          </div>
        ) : null}
        {days.map((d) => (
          <div key={d} className="rounded-xl border border-border bg-card">
            <div className="px-4 py-2.5 border-b border-border bg-muted/20 rounded-t-xl flex items-center justify-between gap-2">
              <h2 className="text-xs font-semibold text-muted-foreground uppercase tracking-wide">
                {weekdayOf(d)} {formatDate(d)}
              </h2>
              {d === today ? <Pill tone="emerald">Today</Pill> : null}
            </div>
            <ul className="divide-y divide-border">
              {(byDay.get(d) ?? []).map((i) => {
                const past = d < today;
                return (
                  <li key={`${i.task_id}-${i.day}`} className="flex flex-col gap-1.5 px-4 py-2.5 sm:flex-row sm:items-start sm:justify-between">
                    <div className="min-w-0">
                      <div className="flex flex-wrap items-center gap-1.5 text-sm">
                        <span className="font-mono tabular-nums text-xs text-muted-foreground">
                          {i.start}–{i.end}
                        </span>
                        <span className="font-medium truncate max-w-[260px]" title={i.name}>
                          {i.name}
                        </span>
                        <Pill tone="slate">{WORK_CATEGORY_LABELS[i.category]}</Pill>
                        {i.room ? (
                          <span className="text-xs text-muted-foreground truncate max-w-[180px]" title={i.room}>
                            {i.room}
                            {i.blocks_room ? " (blocked)" : ""}
                          </span>
                        ) : null}
                      </div>
                      {i.notes ? (
                        <p className="text-xs text-muted-foreground truncate max-w-[520px]" title={i.notes}>
                          {i.notes}
                        </p>
                      ) : null}
                    </div>
                    <div className="flex flex-wrap items-center gap-1.5">
                      {i.people.map((p) => (
                        <span key={p.user_id} className="inline-flex items-center gap-1 rounded-full border border-border px-2 py-0.5 text-xs">
                          <span className="truncate max-w-[140px]" title={p.name}>
                            {p.name}
                          </span>
                          {canPlan && !past ? (
                            <button
                              type="button"
                              aria-label={`Take ${p.name} off`}
                              title={`Take ${p.name} off`}
                              className="text-muted-foreground hover:text-destructive"
                              onClick={() => setRemoving({ item: i, userId: p.user_id, name: p.name })}
                            >
                              <X className="size-3" />
                            </button>
                          ) : null}
                        </span>
                      ))}
                      {i.gap ? <Pill tone="amber">{i.gap} needed</Pill> : null}
                      <Pill tone={CALENDAR_TONES[i.calendar]}>{WORK_CALENDAR_LABELS[i.calendar]}</Pill>
                      {canPlan && i.gap && !past ? (
                        <button type="button" className={BUTTON_SMALL} onClick={() => setAdding(i)}>
                          <Plus className="inline size-3" /> Add
                        </button>
                      ) : null}
                    </div>
                  </li>
                );
              })}
            </ul>
          </div>
        ))}
      </div>

      {adding ? <AddPersonDialog item={adding} onClose={() => setAdding(null)} onDone={refresh} /> : null}
      <ConfirmDialog
        open={!!removing}
        title="Take off this work?"
        message={removing ? `${removing.name} will be taken off ${removing.item.name} on ${formatDate(removing.item.day)}. Publish afterwards to update their calendar.` : ""}
        confirmLabel="Take off"
        destructive
        pending={remove.isPending}
        error={remove.error}
        onConfirm={() => removing && remove.mutate({ item: removing.item, userId: removing.userId })}
        onCancel={() => {
          setRemoving(null);
          remove.reset();
        }}
      />
      <ConfirmDialog
        open={confirmPublish}
        title="Publish to calendars?"
        message={`${data?.to_publish ?? 0} calendar entr${data?.to_publish === 1 ? "y" : "ies"} between ${formatDate(start)} and ${formatDate(end)} will be created, updated or cancelled. People whose time or place changed are asked to accept again.`}
        confirmLabel="Publish"
        pending={publish.isPending}
        error={publish.error}
        onConfirm={() => publish.mutate()}
        onCancel={() => {
          setConfirmPublish(false);
          publish.reset();
        }}
      />
    </>
  );
}

function AddPersonDialog({ item, onClose, onDone }: { item: WorkBoardItem; onClose: () => void; onDone: () => void }) {
  const { formatDate } = useSettings();
  const { data, isLoading, error } = useQuery({
    queryKey: queryKeys.facility.work.candidates(item.task_id, item.day),
    queryFn: () => getWorkCandidates(item.task_id, item.day),
    staleTime: 0,
  });
  const add = useMutation({
    mutationFn: (userId: string) => assignWork(item.task_id, item.day, userId),
    onSuccess: (r) => {
      onDone();
      toast(r.warning ? `${r.assigned} added. Note: ${r.warning}.` : `${r.assigned} added. Publish to update their calendar.`);
      onClose();
    },
  });
  return (
    <Modal open onClose={onClose} title={`${item.name}, ${formatDate(item.day)} ${item.start}`} maxWidth="max-w-xl">
      {isLoading ? (
        <p className="flex items-center gap-2 text-sm text-muted-foreground">
          <Loader2 className="size-4 animate-spin" /> Checking who is free…
        </p>
      ) : null}
      {error ? <p className="text-sm text-destructive">{formErrorFrom(error, "Couldn't load the people.")}</p> : null}
      {add.error ? <p className="mb-2 text-sm text-destructive">{formErrorFrom(add.error, "Couldn't add them.")}</p> : null}
      {data && data.length === 0 ? (
        <p className="text-sm text-muted-foreground">Nobody is in the Facility Work Staff group yet.</p>
      ) : null}
      <ul className="max-h-[50vh] overflow-auto divide-y divide-border rounded-lg border border-border">
        {(data ?? []).map((c) => (
          <li key={c.user_id} className="flex items-center justify-between gap-3 px-3 py-2 text-sm">
            <div className="min-w-0">
              <div className="truncate" title={c.name}>
                {c.name}
                {c.consultant ? <span className="ml-1 text-xs text-muted-foreground">(consultant)</span> : null}
              </div>
              <div className="text-xs text-muted-foreground">
                {WORK_CANDIDATE_LABELS[c.status]}
                {c.reason ? `: ${c.reason}` : ""}
              </div>
            </div>
            <button
              type="button"
              className={BUTTON_SECONDARY}
              disabled={c.status !== "ok" || add.isPending}
              title={c.status !== "ok" ? c.reason ?? WORK_CANDIDATE_LABELS[c.status] : undefined}
              onClick={() => add.mutate(c.user_id)}
            >
              Add
            </button>
          </li>
        ))}
      </ul>
    </Modal>
  );
}
