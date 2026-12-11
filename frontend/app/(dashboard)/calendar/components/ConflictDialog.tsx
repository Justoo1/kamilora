"use client";

import { AlertTriangle, Loader2, Wand2 } from "lucide-react";

import { Modal } from "@/components/shared/Modal";
import type { ConflictInfo } from "@/lib/calendar";

export interface SuggestedSlot {
  start_at: string;
  end_at: string;
}

/** `format(parseISO(iso), …)`-equivalent that can pin a zone. Without one it
 * renders in the browser's zone, which is what Calendar's own usage wants. */
function formatAt(iso: string, opts: Intl.DateTimeFormatOptions, timeZone?: string): string {
  return new Intl.DateTimeFormat("en-US", { ...opts, timeZone }).format(new Date(iso));
}

const DAY_TIME: Intl.DateTimeFormatOptions = {
  month: "short",
  day: "numeric",
  hour: "numeric",
  minute: "2-digit",
};
const TIME: Intl.DateTimeFormatOptions = { hour: "numeric", minute: "2-digit" };
const DAY: Intl.DateTimeFormatOptions = { month: "short", day: "numeric", year: "numeric" };

/** Surfaces the backend's hard-block 409 (`calendar_conflict`) with per-attendee
 * overlap detail, and lets the user explicitly override it (`allow_overtime`).
 *
 * Facility reuses this dialog for its own personnel-availability 409s (ERP-526),
 * which is why `message` and the suggested-slot props exist — all optional, so
 * Calendar's own usage in EventFormModal.tsx is unaffected by their addition. */
export function ConflictDialog({
  open,
  conflicts,
  onClose,
  onOverride,
  overriding,
  message,
  onSuggestSlots,
  suggesting,
  suggestedSlots,
  onPickSlot,
  timeZone,
  kind = "calendar",
}: {
  open: boolean;
  conflicts: ConflictInfo[];
  onClose: () => void;
  onOverride: () => void;
  overriding: boolean;
  /** Overrides the default calendar-overlap copy (e.g. Facility's leave wording). */
  message?: string;
  /** When provided, renders a "Suggest alternative times" action (ERP-528). */
  onSuggestSlots?: () => void;
  suggesting?: boolean;
  suggestedSlots?: SuggestedSlot[];
  onPickSlot?: (slot: SuggestedSlot) => void;
  /** IANA zone to show every time in. Facility passes "UTC": its forms take
   * UTC wall-clock times, so a suggestion shown in local time would set a
   * different hour from the one it displays. Omit for the browser's zone. */
  timeZone?: string;
  /** "leave" rows are whole days (no time of day) and read as leave, not as a
   * double booking. */
  kind?: "calendar" | "leave";
}) {
  const zoneSuffix = timeZone === "UTC" ? " UTC" : "";
  return (
    <Modal open={open} onClose={onClose} title="Scheduling Conflict">
      <div className="flex flex-col gap-4">
        <div className="flex items-start gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-3 py-2.5 text-sm text-destructive">
          <AlertTriangle className="size-4 shrink-0 mt-0.5" />
          <span>
            {message ??
              "This time overlaps an existing event for one or more attendees."}
          </span>
        </div>

        <div className="flex flex-col gap-2 max-h-56 overflow-auto">
          {conflicts.map((c, i) => (
            <div
              key={`${c.event_id}-${c.user_id}-${i}`}
              className="rounded-lg border border-border bg-muted/20 px-3 py-2 text-xs"
            >
              <p className="font-medium text-foreground">
                {c.user_name ?? c.user_email ?? "This attendee"}{" "}
                {kind === "leave" ? "is on leave" : "is already booked"}
              </p>
              <p className="text-muted-foreground">
                {kind === "leave" ? "" : "Booking: "}
                {c.event_title}
              </p>
              <p className="text-muted-foreground">
                {kind === "leave" ? (
                  <>
                    {formatAt(`${c.start_at.slice(0, 10)}T00:00:00Z`, DAY, "UTC")} –{" "}
                    {formatAt(`${c.end_at.slice(0, 10)}T00:00:00Z`, DAY, "UTC")}
                  </>
                ) : (
                  <>
                    When: {formatAt(c.start_at, DAY_TIME, timeZone)} –{" "}
                    {formatAt(c.end_at, TIME, timeZone)}
                    {zoneSuffix}
                  </>
                )}
              </p>
            </div>
          ))}
        </div>

        {onSuggestSlots && (
          <div className="flex flex-col gap-2">
            <button
              type="button"
              onClick={onSuggestSlots}
              disabled={suggesting}
              className="flex w-fit items-center cursor-pointer gap-1.5 rounded-lg border border-border px-3 py-1.5 text-xs font-medium text-foreground hover:bg-muted/50 disabled:opacity-60 transition-colors"
            >
              {suggesting ? (
                <Loader2 className="size-3.5 animate-spin" />
              ) : (
                <Wand2 className="size-3.5" />
              )}
              Suggest alternative times
            </button>
            {suggestedSlots && suggestedSlots.length === 0 && (
              <p className="text-xs text-muted-foreground">
                No free time found for everyone assigned in the days scanned. Try a
                different day, or change who is assigned.
              </p>
            )}
            {suggestedSlots && suggestedSlots.length > 0 && (
              <>
                <p className="text-xs text-muted-foreground">
                  Free for everyone assigned{zoneSuffix ? ` (times in${zoneSuffix})` : ""}{" "}
                  — pick one to use it:
                </p>
                <div className="flex flex-wrap gap-1.5">
                  {suggestedSlots.map((slot) => (
                    <button
                      key={`${slot.start_at}-${slot.end_at}`}
                      type="button"
                      onClick={() => onPickSlot?.(slot)}
                      disabled={!onPickSlot}
                      className="rounded-full cursor-pointer border border-border bg-muted/40 px-2.5 py-0.5 text-xs text-foreground hover:bg-muted disabled:cursor-default disabled:opacity-60 transition-colors"
                    >
                      {formatAt(slot.start_at, DAY_TIME, timeZone)} –{" "}
                      {formatAt(slot.end_at, TIME, timeZone)}
                    </button>
                  ))}
                </div>
              </>
            )}
          </div>
        )}

        <div className="flex justify-end gap-2">
          <button
            type="button"
            onClick={onClose}
            className="rounded-lg cursor-pointer border border-border px-3 py-1.5 text-xs font-medium text-foreground hover:bg-muted/50 transition-colors"
          >
            Cancel
          </button>
          <button
            type="button"
            onClick={onOverride}
            disabled={overriding}
            className="flex items-center cursor-pointer gap-1.5 rounded-lg bg-destructive px-3 py-1.5 text-xs font-medium text-destructive-foreground hover:bg-destructive/90 disabled:opacity-60 transition-colors"
          >
            {overriding && <Loader2 className="size-3.5 animate-spin" />}
            Create Anyway
          </button>
        </div>
      </div>
    </Modal>
  );
}
