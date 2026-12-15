"use client";

/**
 * Present / Absent / Late / Excused as one segmented control.
 *
 * A radio group to assistive tech and to the keyboard: Tab lands on the
 * chosen mark, the arrow keys move it (and focus) along the row, so a
 * teacher can go down the register with Tab and arrows alone. P, A, L and E
 * pick a mark directly.
 *
 * `value` may be null: a student nobody has marked yet (a register sent back
 * because the class gained students). Nothing is checked and Tab lands on
 * the first mark.
 */

import { useRef } from "react";

import {
  ATTENDANCE_STATUSES,
  ATTENDANCE_STATUS_LABELS,
  type AttendanceStatus,
} from "@/lib/attendance";
import { cn } from "@/lib/utils";

const ACTIVE: Record<AttendanceStatus, string> = {
  present: "bg-emerald-600 text-white",
  absent: "bg-red-600 text-white",
  late: "bg-amber-500 text-white",
  excused: "bg-blue-600 text-white",
};

const SHORTCUT: Record<string, AttendanceStatus> = {
  p: "present",
  a: "absent",
  l: "late",
  e: "excused",
};

export function StatusToggle({
  value,
  onChange,
  label,
  disabled,
}: {
  value: AttendanceStatus | null;
  onChange: (status: AttendanceStatus) => void;
  /** Names the group: "Status for Ama Owusu". */
  label: string;
  disabled?: boolean;
}) {
  const refs = useRef<(HTMLButtonElement | null)[]>([]);

  const pick = (status: AttendanceStatus) => {
    onChange(status);
    refs.current[ATTENDANCE_STATUSES.indexOf(status)]?.focus();
  };

  const onKeyDown = (e: React.KeyboardEvent<HTMLButtonElement>) => {
    if (disabled) return;
    const i = value === null ? -1 : ATTENDANCE_STATUSES.indexOf(value);
    const n = ATTENDANCE_STATUSES.length;
    if (e.key === "ArrowRight" || e.key === "ArrowDown") {
      e.preventDefault();
      pick(ATTENDANCE_STATUSES[(i + 1) % n]);
    } else if (e.key === "ArrowLeft" || e.key === "ArrowUp") {
      e.preventDefault();
      pick(ATTENDANCE_STATUSES[i < 0 ? n - 1 : (i - 1 + n) % n]);
    } else if (!e.ctrlKey && !e.metaKey && !e.altKey && SHORTCUT[e.key.toLowerCase()]) {
      e.preventDefault();
      pick(SHORTCUT[e.key.toLowerCase()]);
    }
  };

  return (
    <div
      role="radiogroup"
      aria-label={label}
      className={cn(
        "inline-flex shrink-0 rounded-md bg-muted p-0.5",
        disabled && "opacity-60",
      )}
    >
      {ATTENDANCE_STATUSES.map((status, i) => {
        const checked = status === value;
        return (
          <button
            key={status}
            ref={(el) => {
              refs.current[i] = el;
            }}
            type="button"
            role="radio"
            aria-checked={checked}
            tabIndex={checked || (value === null && i === 0) ? 0 : -1}
            disabled={disabled}
            onClick={() => onChange(status)}
            onKeyDown={onKeyDown}
            className={cn(
              "rounded px-2.5 py-1 text-xs font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring",
              checked ? ACTIVE[status] : "text-muted-foreground hover:text-foreground",
              disabled && "cursor-default",
            )}
          >
            {ATTENDANCE_STATUS_LABELS[status]}
          </button>
        );
      })}
    </div>
  );
}
