"use client";

/**
 * Fill in the school day from a ready-made Ghanaian timetable: Primary (30-minute
 * periods), JHS (50-minute) or SHS (40-minute). The level is read from the
 * school type and grade level names and offered first; the person can pick
 * another and move the whole day to a different start time. What is written
 * are ordinary periods, edited on the Periods page like any other.
 *
 * Periods are one set for the whole school, so a school with Primary and JHS
 * picks one day. Existing periods are replaced (after a warning), and the API
 * refuses when any of them has lessons on the timetable.
 */

import { useState } from "react";
import Link from "next/link";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { Modal } from "@/components/shared/Modal";
import { ErpInput, GhostButton, PrimaryButton, StatusPill } from "@/components/erp";
import { fieldErrorsFrom, formErrorFrom } from "@/lib/api-errors";
import { queryKeys } from "@/lib/query-keys";
import {
  PERIOD_PRESET_LABELS,
  fetchPeriodPresets,
  hm,
  populatePeriods,
  type PeriodPreset,
  type PeriodPresetKey,
  type PeriodPresets,
} from "@/lib/school";
import { toast } from "@/lib/toast";

const LAST_MINUTE = 23 * 60 + 59;

const toMinutes = (t: string) => {
  const [h, m] = t.split(":").map(Number);
  return h * 60 + m;
};
const fromMinutes = (n: number) =>
  `${String(Math.floor(n / 60)).padStart(2, "0")}:${String(n % 60).padStart(2, "0")}`;

interface Row {
  sequence: number;
  name: string;
  start: string;
  end: string;
  is_break: boolean;
}

/** The preset's day moved to start at ``start``; null if it runs past midnight. */
function shiftDay(preset: PeriodPreset, start: string): Row[] | null {
  const offset = start ? toMinutes(start) - toMinutes(hm(preset.periods[0].start_time)) : 0;
  const rows: Row[] = [];
  for (const p of preset.periods) {
    const a = toMinutes(hm(p.start_time)) + offset;
    const b = toMinutes(hm(p.end_time)) + offset;
    if (a < 0 || b > LAST_MINUTE) return null;
    rows.push({ sequence: p.sequence, name: p.name, start: fromMinutes(a), end: fromMinutes(b), is_break: p.is_break });
  }
  return rows;
}

const listLevels = (keys: PeriodPresetKey[]) => {
  const labels = keys.map((k) => PERIOD_PRESET_LABELS[k]);
  return labels.length > 1 ? `${labels.slice(0, -1).join(", ")} and ${labels.at(-1)}` : labels[0];
};

function DialogBody({ data, onClose }: { data: PeriodPresets; onClose: () => void }) {
  const queryClient = useQueryClient();
  const [key, setKey] = useState<PeriodPresetKey>(data.recommended ?? "primary");
  const preset = data.presets.find((p) => p.key === key) ?? data.presets[0];
  const [start, setStart] = useState(hm(preset.periods[0].start_time));
  const [startError, setStartError] = useState<string | null>(null);

  const rows = shiftDay(preset, start);
  const count = rows?.length ?? 0;
  const replacing = data.existing > 0;
  const blocked = data.in_use > 0;

  const mutation = useMutation({
    mutationFn: () => populatePeriods({ preset: key, start_time: start, replace: replacing }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: queryKeys.school.periods() });
      queryClient.invalidateQueries({ queryKey: queryKeys.school.timetable.all() });
      toast("Saved");
      onClose();
    },
    onError: (err) => setStartError(fieldErrorsFrom(err).start_time ?? null),
  });
  const formError =
    mutation.error && !fieldErrorsFrom(mutation.error).start_time
      ? formErrorFrom(mutation.error, "Couldn't fill in the periods.")
      : null;

  const pick = (next: PeriodPresetKey) => {
    const p = data.presets.find((x) => x.key === next);
    setKey(next);
    if (p) setStart(hm(p.periods[0].start_time));
    setStartError(null);
    mutation.reset();
  };

  const timeError = !start
    ? "Start time is required."
    : rows === null
      ? `Starting at ${start}, the day would run past midnight. Choose an earlier start.`
      : startError;

  const disabledReason = blocked
    ? `${data.in_use} of your periods ${data.in_use === 1 ? "has" : "have"} lessons on the timetable, so they can't be replaced. Edit them instead.`
    : timeError
      ? "Fix the start time first."
      : undefined;

  return (
    <div className="space-y-4 text-sm">
      {/* What the school is, as far as we can tell. */}
      {data.recommended ? (
        <div className="rounded-md border border-border bg-muted/30 px-3 py-2 text-[13px]">
          <p>
            Your school looks like <strong>{listLevels(data.detected_levels)}</strong>.{" "}
            <span className="text-muted-foreground">{data.reason}</span>
          </p>
          {data.detected_levels.length > 1 && (
            <p className="mt-1 text-muted-foreground">
              Periods are shared by the whole school, so pick the day most classes follow. The{" "}
              {PERIOD_PRESET_LABELS[data.recommended]} day is chosen to start with.
            </p>
          )}
        </div>
      ) : (
        <div className="rounded-md border border-border bg-muted/30 px-3 py-2 text-[13px] text-muted-foreground">
          We couldn&apos;t tell the school&apos;s level from its school type or grade levels. Pick
          one below, or set the school type on the{" "}
          <Link href="/school/config/profile" className="text-primary hover:underline">
            School Profile
          </Link>
          .
        </div>
      )}

      <fieldset>
        <legend className="mb-2 text-[13px] font-medium">School day</legend>
        <div className="grid gap-2 sm:grid-cols-3">
          {data.presets.map((p) => (
            <label
              key={p.key}
              className={`flex cursor-pointer flex-col gap-1 rounded-md border px-3 py-2 ${
                p.key === key ? "border-primary bg-primary/5" : "border-border hover:bg-muted/40"
              }`}
            >
              <span className="flex items-center gap-2">
                <input
                  type="radio"
                  name="period-preset"
                  value={p.key}
                  checked={p.key === key}
                  onChange={() => pick(p.key)}
                  className="size-3.5"
                />
                <span className="font-medium">{p.label}</span>
                {p.key === data.recommended && <StatusPill tone="good">Suggested</StatusPill>}
              </span>
              <span className="text-xs text-muted-foreground">{p.description}</span>
            </label>
          ))}
        </div>
      </fieldset>

      <div>
        <label className="text-[13px] font-medium" htmlFor="preset-start">
          First period starts at
        </label>
        <ErpInput
          id="preset-start"
          type="time"
          className="mt-1 w-32"
          value={start}
          onChange={(e) => {
            setStart(e.target.value);
            setStartError(null);
          }}
        />
        <p className="mt-1 text-xs text-muted-foreground">
          The whole day moves with it. Opening and closing times are set by each school and its
          district.
        </p>
        {timeError && <p className="mt-1 text-xs text-destructive">{timeError}</p>}
      </div>

      {rows && (
        <div className="max-h-64 overflow-y-auto rounded-md border border-border">
          <table className="w-full text-[13px]">
            <thead className="sticky top-0 bg-card text-left text-muted-foreground">
              <tr className="border-b border-border">
                <th className="px-3 py-1.5 font-medium">No.</th>
                <th className="px-3 py-1.5 font-medium">Name</th>
                <th className="px-3 py-1.5 font-medium">Start</th>
                <th className="px-3 py-1.5 font-medium">End</th>
                <th className="px-3 py-1.5 font-medium">Type</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((r) => (
                <tr key={r.sequence} className={`border-b border-border last:border-0 ${r.is_break ? "bg-muted/30" : ""}`}>
                  <td className="px-3 py-1.5 tabular-nums">{r.sequence}</td>
                  <td className="px-3 py-1.5">{r.name}</td>
                  <td className="px-3 py-1.5 tabular-nums">{r.start}</td>
                  <td className="px-3 py-1.5 tabular-nums">{r.end}</td>
                  <td className="px-3 py-1.5">
                    {r.is_break ? <StatusPill tone="info">Break</StatusPill> : <span className="text-muted-foreground">Lesson</span>}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {replacing && !blocked && (
        <p className="rounded-md border border-amber-500/30 bg-amber-500/10 px-3 py-2 text-[13px] text-amber-800 dark:text-amber-300">
          This replaces the school&apos;s {data.existing} current period{data.existing === 1 ? "" : "s"}.
        </p>
      )}
      {blocked && <p className="text-[13px] text-destructive">{disabledReason}</p>}
      {formError && <p className="text-[13px] text-destructive">{formError}</p>}

      <div className="flex flex-wrap items-center justify-end gap-2 pt-1">
        <GhostButton onClick={onClose}>Cancel</GhostButton>
        <PrimaryButton
          onClick={() => mutation.mutate()}
          disabled={mutation.isPending || !!disabledReason}
          title={disabledReason}
        >
          {mutation.isPending
            ? "Saving…"
            : replacing
              ? `Replace with ${count} periods`
              : `Add ${count} periods`}
        </PrimaryButton>
      </div>
    </div>
  );
}

export function PeriodPresetDialog({ open, onClose }: { open: boolean; onClose: () => void }) {
  const { data, error } = useQuery({
    queryKey: queryKeys.school.periodPresets(),
    queryFn: fetchPeriodPresets,
    enabled: open,
    // Always read the school's current type, levels and periods on opening.
    staleTime: 0,
  });

  return (
    <Modal open={open} onClose={onClose} title="Fill in the school day" maxWidth="max-w-3xl">
      {error ? (
        <p className="text-sm text-destructive">{formErrorFrom(error, "Couldn't load the school days.")}</p>
      ) : !data ? (
        <p className="text-sm text-muted-foreground">Loading…</p>
      ) : (
        // Keyed by the data's update, so each opening starts fresh (CB-20).
        <DialogBody key={`${data.recommended}-${data.existing}-${data.in_use}`} data={data} onClose={onClose} />
      )}
    </Modal>
  );
}
