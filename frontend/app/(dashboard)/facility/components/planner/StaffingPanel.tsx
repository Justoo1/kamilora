"use client";

import { useState } from "react";
import { useQuery } from "@tanstack/react-query";

import { Loader2, UserRoundCog } from "lucide-react";

import {
  CANDIDATE_STATUS_LABELS,
  SLOT_STATUS_LABELS,
  planCandidates,
  type PlanBody,
  type PlanSlot,
  type PlanStaffing,
  type StaffedEvent,
} from "@/lib/facility-planner";
import { queryKeys } from "@/lib/query-keys";

import { Modal } from "@/components/shared/Modal";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { useSettings } from "@/context/settings-context";

import { formErrorFrom } from "@/lib/api-errors";
import { cn } from "@/lib/utils";

import { BUTTON_SECONDARY, BUTTON_SMALL, Card, Pill, SectionHeader, inputCls } from "./parts";

// Rooms and people for every task of the plan (phase 3): what Alf Botchway's
// rules chose from current rooms, Hands-On Training, leave, calendars and hours.
// A person can be chosen by hand for a slot; the choice is kept with the
// reservation and the rest is worked out again around it.

const SLOT_TONES = {
  ok: "emerald",
  gap: "amber",
  held: "amber",
  invalid: "red",
  over_hours: "amber",
} as const;

function hhmm(m: number) {
  return `${String(Math.floor(m / 60)).padStart(2, "0")}:${String(m % 60).padStart(2, "0")}`;
}

export function StaffingPanel({
  reservationId,
  staffing,
  editable,
  body,
  onPin,
}: {
  reservationId: string;
  staffing: PlanStaffing;
  editable: boolean;
  /** The plan as previewed (first dose or waves, settings, pins). */
  body: PlanBody;
  /** Choose a person for a slot by hand, or clear the choice (null). */
  onPin: (slotKey: string, userId: string | null) => void;
}) {
  const { formatDate } = useSettings();
  const [q, setQ] = useState("");
  const [onlyOpen, setOnlyOpen] = useState(false);
  const [choosing, setChoosing] = useState<{ event: StaffedEvent; slot: PlanSlot } | null>(null);
  const counts = staffing.slot_counts;
  const t = q.trim().toLowerCase();
  const events = staffing.events.filter(
    (e) =>
      (!onlyOpen || e.slots.some((s) => s.status !== "ok")) &&
      (!t || `${e.title} ${e.date} ${e.slots.map((s) => s.name ?? "").join(" ")}`.toLowerCase().includes(t)),
  );

  return (
    <section className="flex flex-col gap-3">
      <SectionHeader
        title="Rooms and staff"
        hint={`People with approved Hands-On Training${staffing.species ? ` for ${staffing.species}` : ""}, free in their calendar, not on leave and within their hours. Workloads are evened out; people already on a task stay on it.`}
      />
      <div className="flex flex-wrap gap-2 text-xs">
        {(Object.keys(SLOT_STATUS_LABELS) as (keyof typeof SLOT_STATUS_LABELS)[]).map((k) =>
          counts[k] ? (
            <Pill key={k} tone={SLOT_TONES[k]}>
              {SLOT_STATUS_LABELS[k]}: {counts[k]}
            </Pill>
          ) : null,
        )}
        {staffing.housing.rooms?.length ? (
          <Pill tone="blue">Housing: {staffing.housing.rooms.map((r) => r.name).join(" + ")}</Pill>
        ) : null}
      </div>
      {staffing.warnings.length ? (
        <details className="rounded-xl border border-border bg-card p-3">
          <summary className="cursor-pointer text-sm font-medium">
            {staffing.warnings.length} thing{staffing.warnings.length === 1 ? "" : "s"} to check
          </summary>
          <ul className="mt-2 flex flex-col gap-1 text-sm">
            {staffing.warnings.map((w, i) => (
              <li key={`${w.key}-${i}`} className={w.severity === "info" ? "text-muted-foreground" : "text-amber-800 dark:text-amber-300"}>
                {w.message}
              </li>
            ))}
          </ul>
        </details>
      ) : null}

      {staffing.workload.length ? (
        <Card className="p-3">
          <p className="mb-2 text-xs font-medium text-muted-foreground uppercase tracking-wide">Hours per person</p>
          <div className="flex flex-wrap gap-2 text-xs">
            {staffing.workload.map((w) => (
              <span key={w.user_id} className="rounded-md border border-border px-2 py-1">
                {w.name}: <span className="font-mono tabular-nums">{w.hours}</span> h, {w.tasks} task{w.tasks === 1 ? "" : "s"}
                {w.consultant ? " (consultant)" : ""}
              </span>
            ))}
          </div>
        </Card>
      ) : null}

      <div className="flex flex-wrap items-center gap-3">
        <input
          type="text"
          aria-label="Search tasks and people"
          placeholder="Search tasks, dates or people"
          maxLength={100}
          value={q}
          onChange={(e) => setQ(e.target.value)}
          className={cn(inputCls, "w-72 max-w-full text-xs")}
        />
        <label className="inline-flex items-center gap-1 text-xs text-muted-foreground">
          <input type="checkbox" checked={onlyOpen} onChange={(e) => setOnlyOpen(e.target.checked)} />
          Only tasks with a slot to sort out
        </label>
      </div>
      <div className="max-h-[520px] overflow-auto rounded-xl border border-border bg-card">
        <table className="w-full min-w-[820px] text-sm">
          <thead className="sticky top-0 bg-card">
            <tr className="border-b border-border bg-muted/30">
              {["Date", "Time", "Task", "Room", "People"].map((h) => (
                <th key={h} className="px-3 py-2 text-left text-xs font-medium text-muted-foreground uppercase tracking-wide">
                  {h}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {events.map((e) => (
              <tr key={e.key} className="border-b border-border last:border-0 align-top">
                <td className="px-3 py-2 whitespace-nowrap">{formatDate(e.date)}</td>
                <td className="px-3 py-2 font-mono tabular-nums whitespace-nowrap">
                  {hhmm(e.start)}–{hhmm(e.end)}
                </td>
                <td className="px-3 py-2 max-w-[280px]">
                  <div className="truncate" title={e.title}>
                    {e.title}
                  </div>
                  {e.details ? (
                    <div className="truncate text-xs text-muted-foreground" title={e.details}>
                      {e.details}
                    </div>
                  ) : null}
                </td>
                <td className="px-3 py-2">
                  {e.rooms.length ? e.rooms.map((r) => r.name).join(" + ") : <Pill tone="red">No room</Pill>}
                </td>
                <td className="px-3 py-2">
                  <div className="flex flex-col gap-1">
                    {e.slots.map((s) => (
                      <div key={s.key} className="flex flex-wrap items-center gap-1.5">
                        <span className="text-xs text-muted-foreground">{s.role}:</span>
                        {s.name ? <span className="truncate max-w-[160px]" title={s.name}>{s.name}</span> : null}
                        {s.status !== "ok" ? (
                          <Pill tone={SLOT_TONES[s.status]} title={s.reason ?? undefined}>
                            {SLOT_STATUS_LABELS[s.status]}
                          </Pill>
                        ) : null}
                        {s.pinned ? <Pill tone="blue">chosen</Pill> : null}
                        {s.consultant ? <Pill tone="slate">consultant</Pill> : null}
                        {s.train_only ? <Pill tone="slate" title="Approved to train, not yet competent to perform">trainer</Pill> : null}
                        <PermissionGate appId="facility" action="plan">
                          <button
                            type="button"
                            className={BUTTON_SMALL}
                            disabled={!editable}
                            title={!editable ? "The reservation is done or cancelled." : "Choose who does this"}
                            aria-label={`Choose who does ${s.role.toLowerCase()} for ${e.title}`}
                            onClick={() => setChoosing({ event: e, slot: s })}
                          >
                            <UserRoundCog className="inline size-3.5" />
                          </button>
                          {s.pinned ? (
                            <button type="button" className={BUTTON_SMALL} disabled={!editable} onClick={() => onPin(s.key, null)}>
                              Undo
                            </button>
                          ) : null}
                        </PermissionGate>
                      </div>
                    ))}
                  </div>
                </td>
              </tr>
            ))}
            {events.length === 0 ? (
              <tr>
                <td className="px-3 py-6 text-center text-sm text-muted-foreground" colSpan={5}>
                  No task matches.
                </td>
              </tr>
            ) : null}
          </tbody>
        </table>
      </div>

      {choosing ? (
        <ChooseDialog
          key={choosing.slot.key}
          reservationId={reservationId}
          body={body}
          event={choosing.event}
          slot={choosing.slot}
          onCancel={() => setChoosing(null)}
          onChoose={(uid) => {
            setChoosing(null);
            onPin(choosing.slot.key, uid);
          }}
        />
      ) : null}
    </section>
  );
}

function ChooseDialog({
  reservationId,
  body,
  event,
  slot,
  onCancel,
  onChoose,
}: {
  reservationId: string;
  body: PlanBody;
  event: StaffedEvent;
  slot: PlanSlot;
  onCancel: () => void;
  onChoose: (userId: string) => void;
}) {
  const { formatDate } = useSettings();
  const [q, setQ] = useState("");
  const { data, isLoading, error } = useQuery({
    queryKey: queryKeys.facility.plan.candidates(reservationId, event.key, slot.role, body),
    queryFn: () => planCandidates(reservationId, { ...body, event_key: event.key, role: slot.role }),
    staleTime: 0,
  });
  const t = q.trim().toLowerCase();
  const rows = (data ?? []).filter((c) => !t || c.name.toLowerCase().includes(t));
  return (
    <Modal open onClose={onCancel} title={`Who does ${slot.role.toLowerCase()}?`} maxWidth="max-w-xl">
      <p className="text-sm">
        {event.title}, {formatDate(event.date)} {hhmm(event.start)}–{hhmm(event.end)}.
      </p>
      <input
        type="text"
        aria-label="Search people"
        placeholder="Search by name"
        maxLength={100}
        value={q}
        onChange={(e) => setQ(e.target.value)}
        className={cn(inputCls, "mt-3 w-full text-xs")}
      />
      <div className="mt-2 max-h-[50vh] overflow-auto rounded-lg border border-border">
        {isLoading ? (
          <p className="flex items-center gap-2 p-3 text-sm text-muted-foreground">
            <Loader2 className="size-4 animate-spin" /> Checking who is free…
          </p>
        ) : null}
        {error ? <p className="p-3 text-sm text-destructive">{formErrorFrom(error, "Couldn't load the people.")}</p> : null}
        <ul className="divide-y divide-border">
          {rows.map((c) => (
            <li key={c.user_id} className="flex items-center justify-between gap-3 px-3 py-2 text-sm">
              <div className="min-w-0">
                <div className="truncate">
                  {c.name}
                  {c.consultant ? <span className="ml-1 text-xs text-muted-foreground">(consultant)</span> : null}
                  {c.train_only ? <span className="ml-1 text-xs text-muted-foreground">(approved to train)</span> : null}
                </div>
                <div className="text-xs text-muted-foreground">
                  {CANDIDATE_STATUS_LABELS[c.status]}
                  {c.reason ? `: ${c.reason}` : ""}
                  {c.preference ? ` · ${c.preference}` : ""}
                </div>
              </div>
              <button
                type="button"
                className={BUTTON_SECONDARY}
                disabled={c.status === "unavailable" || c.user_id === slot.user_id}
                title={
                  c.status === "unavailable"
                    ? c.reason ?? "Can't do this task"
                    : c.user_id === slot.user_id
                      ? "Already on this slot"
                      : undefined
                }
                onClick={() => onChoose(c.user_id)}
              >
                Choose
              </button>
            </li>
          ))}
        </ul>
      </div>
      <p className="mt-2 text-xs text-muted-foreground">
        Someone busy can still be chosen: they stay on the plan but are left off the calendar entry until the clash
        is resolved.
      </p>
      <div className="mt-4 flex justify-end">
        <button type="button" className={BUTTON_SECONDARY} onClick={onCancel}>
          Cancel
        </button>
      </div>
    </Modal>
  );
}
