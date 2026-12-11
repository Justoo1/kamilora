"use client";

import { useCallback, useState } from "react";
import { useMutation } from "@tanstack/react-query";

import type { ConflictInfo } from "@/lib/calendar";
import { ApiError } from "@/lib/api-client";
import {
  LEAVE_CONFLICT_MESSAGE,
  normalizeFacilityConflicts,
  suggestAvailableSlots,
  type FacilityConflictCode,
  type HourCapConflictInfo,
  type SkillMismatchConflictInfo,
  type SuggestedSlot,
  type SuggestSlotsParams,
} from "@/lib/facility";

/** A facility 409, narrowed to the one shape the caller has to render.
 *
 * `calendar` and `leave` both carry `ConflictInfo[]` (see
 * `normalizeFacilityConflicts`) and go to `ConflictDialog`; `hour_cap` carries
 * projected-hours rows and goes to `HourCapBanner`; `skill_mismatch` carries
 * uncertified-assignee rows and goes to `SkillMismatchNotice`.
 *
 * The first three are all *overridable* — `force`/`allow_overtime` gets past
 * them, so each of their renderers offers an override affordance.
 * `skill_mismatch` is not: the backend runs its competency gate outside every
 * bypass lever, so the only fixes are assigning someone certified or marking the
 * task as requiring no certification. Anything rendering it must therefore show
 * no override button at all. */
export type AssignmentConflict =
  | {
      kind: "calendar" | "leave";
      code: FacilityConflictCode;
      message: string;
      conflicts: ConflictInfo[];
    }
  | {
      kind: "hour_cap";
      code: "hour_cap_exceeded";
      message: string;
      caps: HourCapConflictInfo[];
    }
  | {
      kind: "skill_mismatch";
      code: "skill_mismatch";
      message: string;
      mismatches: SkillMismatchConflictInfo[];
    };

/** What `suggestSlots` needs to ask the backend for free windows: whose diary
 * to scan, and for how long a block. */
export interface SlotSuggestionRequest extends SuggestSlotsParams {
  userId: string;
}

/** Facility's form times are UTC wall-clock (see `ScheduleDetailFormModal`'s
 * `occurrenceWindow`), so conflicts are described in UTC too — otherwise the
 * clash reads as a different hour from the one the coordinator typed. */
export const utcDateTime = new Intl.DateTimeFormat("en-US", {
  timeZone: "UTC",
  month: "short",
  day: "numeric",
  hour: "numeric",
  minute: "2-digit",
});
const utcTime = new Intl.DateTimeFormat("en-US", {
  timeZone: "UTC",
  hour: "numeric",
  minute: "2-digit",
});
const utcDate = new Intl.DateTimeFormat("en-US", {
  timeZone: "UTC",
  month: "short",
  day: "numeric",
  year: "numeric",
});

function personName(c: ConflictInfo): string {
  return c.user_name ?? c.user_email ?? "An assignee";
}

/** One sentence naming who clashes, with which booking, and when — the
 * backend's own message only says *that* something overlaps. Further rows are
 * counted here and listed individually by `ConflictDialog`. */
export function describeConflicts(kind: "calendar" | "leave", rows: ConflictInfo[]): string {
  const [first, ...rest] = rows;
  if (!first) {
    return kind === "leave"
      ? LEAVE_CONFLICT_MESSAGE
      : "This time overlaps an existing booking for one or more assignees.";
  }
  const more =
    rest.length > 0
      ? ` ${rest.length} more overlapping ${rest.length === 1 ? "booking is" : "bookings are"} listed below.`
      : "";
  if (kind === "leave") {
    // Leave rows carry dates only (normalizeFacilityConflicts pads them to
    // midnight), so no time of day is claimed.
    const from = utcDate.format(new Date(first.start_at.slice(0, 10) + "T00:00:00Z"));
    const to = utcDate.format(new Date(first.end_at.slice(0, 10) + "T00:00:00Z"));
    const range = from === to ? `on ${from}` : `from ${from} to ${to}`;
    return `${personName(first)} is on approved leave ${range}, which covers this time.${more}`;
  }
  const start = utcDateTime.format(new Date(first.start_at));
  const end = utcTime.format(new Date(first.end_at));
  return `${personName(first)} is already booked for "${first.event_title}" on ${start} – ${end} (UTC), which overlaps this time.${more}`;
}

const CONFLICT_CODES = new Set<string>([
  "calendar_conflict",
  "leave_conflict",
  "hour_cap_exceeded",
  "skill_mismatch",
]);

/**
 * Shared handling for the four distinct 409 shapes the facility endpoints that
 * gate personnel can raise (assign, unassign, reschedule,
 * create-schedule-detail, create-child-task, and the dry-run check) — the three
 * from `check_personnel_availability` plus `check_task_competency`'s
 * `skill_mismatch`.
 *
 * Presentation-agnostic on purpose — it only classifies and stores the
 * conflict. The caller decides whether to render `ConflictDialog` (modal, e.g.
 * on submit) or an inline banner (e.g. a debounced pre-submit check), so one
 * screen can hold two independent instances of this hook for those two moments.
 *
 * ```tsx
 * const submitConflict = useAssignmentConflict();
 * const { mutate: save } = useMutation({
 *   mutationFn: (payload) => createScheduleDetail(reservationId, payload),
 *   onError: (err) => { if (!submitConflict.handleError(err)) setError(...); },
 * });
 * ```
 */
export function useAssignmentConflict() {
  const [conflict, setConflict] = useState<AssignmentConflict | null>(null);
  /** `undefined` until a suggestion has been asked for, so the dialog can tell
   * "not requested yet" apart from "asked, nothing free". */
  const [suggestedSlots, setSuggestedSlots] = useState<SuggestedSlot[] | undefined>(
    undefined,
  );

  // Opt-in (ERP-528): nothing runs unless the caller wires `suggestSlots` to
  // `ConflictDialog`'s `onSuggestSlots`, so the hook's two existing consumers
  // are unaffected by its presence.
  const { mutate: runSuggest, isPending: suggesting } = useMutation({
    mutationFn: ({ userId, ...params }: SlotSuggestionRequest) =>
      suggestAvailableSlots(userId, params),
    onSuccess: (slots) => setSuggestedSlots(slots),
    // A failed scan reads the same as an empty one — this is an optional
    // convenience beside an already-rendered conflict, not a primary action.
    onError: () => setSuggestedSlots([]),
  });

  /** Classify `err`. Returns true when it was a facility conflict (and is now
   * held in `conflict`), false when the caller should show it as a plain error. */
  const handleError = useCallback((err: unknown): boolean => {
    if (!(err instanceof ApiError) || !err.code || !CONFLICT_CODES.has(err.code)) {
      return false;
    }
    // Suggestions belong to the conflict that prompted them.
    setSuggestedSlots(undefined);
    const rows = (err.details as { conflicts?: unknown[] } | null)?.conflicts ?? [];

    if (err.code === "skill_mismatch") {
      setConflict({
        kind: "skill_mismatch",
        code: "skill_mismatch",
        message: err.message,
        mismatches: rows as SkillMismatchConflictInfo[],
      });
      return true;
    }

    if (err.code === "hour_cap_exceeded") {
      setConflict({
        kind: "hour_cap",
        code: "hour_cap_exceeded",
        message: err.message,
        caps: rows as HourCapConflictInfo[],
      });
      return true;
    }

    const kind = err.code === "leave_conflict" ? "leave" : "calendar";
    const conflicts = normalizeFacilityConflicts(err.code, rows);
    setConflict({
      kind,
      code: err.code as FacilityConflictCode,
      message: describeConflicts(kind, conflicts),
      conflicts,
    });
    return true;
  }, []);

  const clear = useCallback(() => {
    setConflict(null);
    setSuggestedSlots(undefined);
  }, []);

  const suggestSlots = useCallback(
    (req: SlotSuggestionRequest) => {
      setSuggestedSlots(undefined);
      runSuggest(req);
    },
    [runSuggest],
  );

  return {
    conflict,
    handleError,
    clear,
    /** Ask for free windows for one person — wire to `ConflictDialog`'s
     * `onSuggestSlots`. Only meaningful while `dialogOpen`: an hour-cap breach
     * is not a clash with a specific window, so no other time fixes it. */
    suggestSlots,
    suggesting,
    suggestedSlots,
    /** True while a `ConflictDialog` should be open. */
    dialogOpen: conflict?.kind === "calendar" || conflict?.kind === "leave",
    /** Rows for `ConflictDialog` — empty unless `dialogOpen`. */
    dialogConflicts:
      conflict?.kind === "calendar" || conflict?.kind === "leave"
        ? conflict.conflicts
        : [],
    /** Rows for `HourCapBanner` — empty unless the conflict is an hour-cap breach. */
    hourCaps: conflict?.kind === "hour_cap" ? conflict.caps : [],
    /** Rows for `SkillMismatchNotice` — empty unless the conflict is a
     * competency failure. Never pair these with an override control: the
     * backend rejects the same payload again no matter what `force` says. */
    skillMismatches: conflict?.kind === "skill_mismatch" ? conflict.mismatches : [],
  };
}
