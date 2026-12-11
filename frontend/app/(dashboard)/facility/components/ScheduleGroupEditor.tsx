"use client";

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertCircle, Loader2, Plus, Trash2 } from "lucide-react";

import { ApiError } from "@/lib/api-client";
import { queryKeys } from "@/lib/query-keys";
import {
  createScheduleGroup,
  listScheduleGroups,
  FACILITY_LIMITS,
  numberFieldError,
  type ScheduleGroupCreate,
  type SchedulePattern,
} from "@/lib/facility";

const inputClass =
  "rounded-lg border border-border bg-background px-2.5 py-1.5 text-xs text-foreground placeholder:text-muted-foreground focus:outline-none focus:ring-1 focus:ring-primary";

export type GroupDraftRowData = {
  group_label: string;
  group_size: string;
};

export const emptyGroupDraftRow = (): GroupDraftRowData => ({
  group_label: "",
  group_size: "",
});

/** One draft dosing group's inputs — label, a live `dosingIntervalMinutes ×
 * size` duration readout beside the size input (so the effect of every
 * keystroke is visible immediately), and a remove button. Shared between
 * `ScheduleGroupEditor` (adding groups to an already-saved schedule detail)
 * and `ScheduleDetailFormModal` (drafting groups inline while creating the
 * schedule detail itself) so the two stay visually and behaviorally
 * identical. Groups no longer get their own calendar event — every group's
 * duration sums into the schedule detail's own shared event instead
 * (matching legacy Odoo, where every dosing group points at one shared
 * `calendar.event`), so there is no "spawn a calendar event" toggle here. */
export function GroupDraftRow({
  row,
  dosingIntervalMinutes,
  onChange,
  onRemove,
}: {
  row: GroupDraftRowData;
  dosingIntervalMinutes: number;
  onChange: (patch: Partial<GroupDraftRowData>) => void;
  onRemove: () => void;
}) {
  const size = Number(row.group_size);
  const sizeError = numberFieldError(row.group_size, { min: 1, max: FACILITY_LIMITS.count });
  const duration =
    !sizeError && Number.isFinite(size) && size > 0 ? dosingIntervalMinutes * size : null;
  return (
    <div className="flex flex-wrap items-center gap-2">
      <input
        type="text"
        value={row.group_label}
        onChange={(e) => onChange({ group_label: e.target.value })}
        placeholder="Group label"
        className={`${inputClass} flex-1 min-w-[120px]`}
      />
      <input
        type="number"
        min={1}
        max={FACILITY_LIMITS.count}
        value={row.group_size}
        onChange={(e) => onChange({ group_size: e.target.value })}
        placeholder="Size"
        aria-invalid={!!sizeError}
        className={`${inputClass} w-20 ${sizeError ? "border-destructive" : ""}`}
      />
      {sizeError && <span className="text-xs text-destructive">{sizeError}</span>}
      {duration != null && (
        <span className="text-xs text-muted-foreground">{duration} min duration</span>
      )}
      <button
        type="button"
        onClick={onRemove}
        className="flex items-center justify-center size-7 rounded-md text-muted-foreground hover:text-destructive hover:bg-destructive/5 transition-colors"
      >
        <Trash2 className="size-3.5" />
      </button>
    </div>
  );
}

/** ERP-519 — dosing-interval groups for an existing schedule detail. Each
 * group's start offset is cumulative — it begins once every prior group's
 * own duration has elapsed, so groups run back-to-back inside the schedule
 * detail's one shared calendar event, whose end time is the running total.
 * Only meaningful once a dosing interval is set, and — matching legacy,
 * which never combined dosing groups with a multi-date recurring schedule —
 * only for a `single`-occurrence schedule detail, the only pattern with
 * exactly one concrete event to extend. Group sizes are capped server-side
 * by the detail's `no_of_test_systems`. */
export function ScheduleGroupEditor({
  scheduleDetailId,
  dosingIntervalMinutes,
  noOfTestSystems,
  schedulePattern,
}: {
  scheduleDetailId: string;
  dosingIntervalMinutes: number | null;
  noOfTestSystems: number;
  schedulePattern: SchedulePattern;
}) {
  const qc = useQueryClient();
  const [drafts, setDrafts] = useState<GroupDraftRowData[]>([]);
  const [formError, setFormError] = useState<string | null>(null);

  const { data: groups = [], isLoading: loading } = useQuery({
    queryKey: queryKeys.facility.scheduleDetails.groups(scheduleDetailId),
    queryFn: () => listScheduleGroups(scheduleDetailId),
    enabled: dosingIntervalMinutes != null,
  });

  const { mutate: saveGroups, isPending: saving, error: saveError } = useMutation({
    mutationFn: async (payloads: ScheduleGroupCreate[]) => {
      // Sequential on purpose: the backend derives each group's start offset
      // from the groups already stored, so creation order is significant.
      for (const payload of payloads) {
        await createScheduleGroup(scheduleDetailId, payload);
      }
    },
    onSuccess: () => {
      qc.invalidateQueries({
        queryKey: queryKeys.facility.scheduleDetails.groups(scheduleDetailId),
      });
      setDrafts([]);
    },
  });

  if (dosingIntervalMinutes == null) {
    return (
      <p className="text-xs text-muted-foreground">
        Set a dosing interval on this schedule to split its test systems into
        staggered dosing groups.
      </p>
    );
  }

  if (schedulePattern !== "single") {
    return (
      <p className="text-xs text-muted-foreground">
        Dosing groups are only available for a single-occurrence schedule.
      </p>
    );
  }

  const assigned = groups.reduce((sum, g) => sum + g.group_size, 0);
  const remaining = noOfTestSystems - assigned;
  const totalMinutes = dosingIntervalMinutes * assigned;

  function updateDraft(index: number, patch: Partial<GroupDraftRowData>) {
    setDrafts((rows) => rows.map((r, i) => (i === index ? { ...r, ...patch } : r)));
  }

  function handleSave() {
    const payloads: ScheduleGroupCreate[] = [];
    for (const row of drafts) {
      if (!row.group_label.trim()) {
        setFormError("Every group needs a label.");
        return;
      }
      const size = Number(row.group_size);
      if (!Number.isFinite(size) || size <= 0) {
        setFormError("Group size must be a positive number.");
        return;
      }
      payloads.push({
        group_label: row.group_label.trim(),
        group_size: size,
      });
    }
    if (payloads.length === 0) return;
    const total = payloads.reduce((sum, p) => sum + p.group_size, 0);
    if (total > remaining) {
      setFormError(
        `Only ${remaining} of ${noOfTestSystems} test systems are still ungrouped.`,
      );
      return;
    }
    setFormError(null);
    saveGroups(payloads);
  }

  const errorMessage =
    formError ??
    (saveError instanceof ApiError
      ? saveError.message
      : saveError
        ? "Failed to save dosing groups."
        : null);

  return (
    <div className="flex flex-col gap-3">
      {errorMessage && (
        <div className="flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-3 py-2 text-xs text-destructive">
          <AlertCircle className="size-3.5 shrink-0" />
          {errorMessage}
        </div>
      )}

      {loading ? (
        <div className="h-3 w-40 animate-pulse rounded bg-muted" />
      ) : groups.length > 0 ? (
        <div className="flex flex-col gap-1.5">
          {groups.map((g) => (
            <div
              key={g.id}
              className="flex items-center justify-between rounded-lg border border-border px-3 py-1.5 text-xs"
            >
              <span className="text-foreground">{g.group_label}</span>
              <span className="text-muted-foreground">
                {g.group_size} system{g.group_size === 1 ? "" : "s"} ·{" "}
                {dosingIntervalMinutes * g.group_size} min duration · +
                {g.computed_start_offset_minutes} min
              </span>
            </div>
          ))}
        </div>
      ) : (
        <p className="text-xs text-muted-foreground">No dosing groups yet.</p>
      )}

      {drafts.map((row, i) => (
        <GroupDraftRow
          key={i}
          row={row}
          dosingIntervalMinutes={dosingIntervalMinutes}
          onChange={(patch) => updateDraft(i, patch)}
          onRemove={() => setDrafts((rows) => rows.filter((_, idx) => idx !== i))}
        />
      ))}

      <div className="flex items-center gap-2">
        <button
          type="button"
          onClick={() => setDrafts((rows) => [...rows, emptyGroupDraftRow()])}
          className="flex items-center gap-1.5 rounded-lg border border-border px-2.5 py-1 text-xs font-medium text-foreground hover:bg-muted/50 transition-colors"
        >
          <Plus className="size-3.5" />
          Add Group
        </button>
        {drafts.length > 0 && (
          <button
            type="button"
            onClick={handleSave}
            disabled={saving}
            className="flex items-center gap-1.5 rounded-lg bg-primary px-2.5 py-1 text-xs font-medium text-primary-foreground hover:bg-primary/90 disabled:opacity-60 transition-colors"
          >
            {saving && <Loader2 className="size-3.5 animate-spin" />}
            Save Groups
          </button>
        )}
        <span className="text-xs text-muted-foreground">
          {remaining} of {noOfTestSystems} ungrouped · {totalMinutes} min total
        </span>
      </div>
    </div>
  );
}
