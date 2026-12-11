"use client";

import { ShieldAlert } from "lucide-react";

import type { SkillMismatchConflictInfo } from "@/lib/facility";

/** Inline, read-only, **blocking** notice for the `skill_mismatch` 409 shape.
 *
 * Deliberately a separate component from `HourCapBanner` rather than another
 * mode of it, for two reasons:
 *
 * 1. It is not overridable. `HourCapBanner` and `ConflictDialog` both exist to
 *    present an override — `force`/`allow_overtime` gets past a double-booking
 *    or an hours cap. Nothing gets past the competency gate: the backend runs
 *    `check_task_competency` outside every bypass lever, so an override button
 *    here would submit the identical payload and fail identically. There is
 *    intentionally no action of any kind on this notice.
 * 2. It carries different data — a skill × species certification gap, with no
 *    dates, no event and no projected hours to compare.
 *
 * Hence the destructive palette rather than the amber both overridable warnings
 * use: amber means "you may proceed anyway", this means "you may not".
 */
export function SkillMismatchNotice({
  mismatches,
  message,
}: {
  mismatches: SkillMismatchConflictInfo[];
  message?: string;
}) {
  if (mismatches.length === 0) return null;

  return (
    <div className="flex flex-col gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-3 py-2.5">
      <div className="flex items-start gap-2 text-sm text-destructive">
        <ShieldAlert className="size-4 shrink-0 mt-0.5" />
        <span>
          {message ??
            "One or more assignees have no approved competency for this task."}
        </span>
      </div>

      <ul className="flex flex-col gap-1 pl-6">
        {mismatches.map((m, i) => (
          <li key={`${m.user_id}-${m.skill_id}-${i}`} className="text-xs text-destructive/90">
            {m.user_name ?? m.user_email ?? "This assignee"} is not certified for{" "}
            <span className="font-medium">{m.skill_name}</span> with{" "}
            <span className="font-medium">{m.species_name}</span>
          </li>
        ))}
      </ul>

      <p className="pl-6 text-xs text-muted-foreground">
        Assign someone certified, or tick &ldquo;No certification required&rdquo; if
        this work genuinely needs none — this check cannot be overridden.
      </p>
    </div>
  );
}
