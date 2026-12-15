"use client";

/**
 * Pieces the application list and board share: the status badge, the map of
 * which status can follow which, and the list of records a bulk action left
 * alone.
 */

import { X } from "lucide-react";

import {
  APPLICATION_STATUSES,
  STATUS_LABELS,
  STATUS_TONES,
  TOLD_TO_FAMILY,
  type AdmissionsVerb,
  type ApplicationStatus,
  type BulkFailure,
} from "@/lib/admissions";
import { cn } from "@/lib/utils";

/** A status as a coloured badge, by its label (CB-17). */
export function StatusBadge({ status, className }: { status: ApplicationStatus; className?: string }) {
  return (
    <span
      className={cn(
        "inline-flex shrink-0 items-center whitespace-nowrap rounded-md border px-1.5 py-0.5 text-xs font-medium",
        STATUS_TONES[status] ?? "border-border bg-muted text-muted-foreground",
        className,
      )}
    >
      {STATUS_LABELS[status] ?? "Unknown"}
    </span>
  );
}

export interface MoveRule {
  /** The permission the step needs. */
  verb: Extract<AdmissionsVerb, "update" | "decide">;
  /** Whether the server refuses the step without a note. */
  needsNote: boolean;
}

/**
 * Which status an application can move to from each status, the verb the step
 * needs, and whether it needs a note: from, then to.
 *
 * A copy of `TRANSITIONS` in `backend/app/api/v1/admissions/services/applications.py`,
 * kept here so the board can say why a move is refused before sending it. The
 * server is the authority: it checks every move again, and when the two
 * disagree the server's answer is the one shown. `enrolled` is reached only by
 * enrolling, and nothing leaves it.
 */
export const TRANSITIONS: Record<ApplicationStatus, Partial<Record<ApplicationStatus, MoveRule>>> = {
  submitted: {
    under_review: { verb: "update", needsNote: false },
    offered: { verb: "decide", needsNote: false },
    waitlisted: { verb: "decide", needsNote: false },
    declined: { verb: "decide", needsNote: false },
    withdrawn: { verb: "update", needsNote: false },
  },
  under_review: {
    offered: { verb: "decide", needsNote: false },
    waitlisted: { verb: "decide", needsNote: false },
    declined: { verb: "decide", needsNote: false },
    withdrawn: { verb: "update", needsNote: false },
  },
  waitlisted: {
    offered: { verb: "decide", needsNote: false },
    declined: { verb: "decide", needsNote: false },
    withdrawn: { verb: "update", needsNote: false },
  },
  offered: {
    waitlisted: { verb: "decide", needsNote: true },
    declined: { verb: "decide", needsNote: true },
    withdrawn: { verb: "update", needsNote: false },
  },
  declined: { under_review: { verb: "decide", needsNote: true } },
  withdrawn: { under_review: { verb: "update", needsNote: true } },
  enrolled: {},
};

type Can = (verb: AdmissionsVerb) => boolean;

/** How a refusal names the application it is about. */
const FROM_PHRASES: Record<ApplicationStatus, string> = {
  submitted: "A submitted application",
  under_review: "An application under review",
  offered: "An offered application",
  waitlisted: "An application on the waiting list",
  declined: "A declined application",
  withdrawn: "A withdrawn application",
  enrolled: "An enrolled application",
};

/** Why an application can't be moved from `from` to `to` by this user, or null when it can. */
export function moveProblem(from: ApplicationStatus, to: ApplicationStatus, can: Can): string | null {
  if (to === from) return `It is already ${STATUS_LABELS[to].toLowerCase()}.`;
  if (to === "enrolled") return "Open the application and use Enrol.";
  if (from === "enrolled") return "This application has become a student, so its status can no longer change.";
  const rule = TRANSITIONS[from]?.[to];
  if (!rule) {
    if (to === "submitted") return "An application can't be moved back to Submitted.";
    const reopen = from === "declined" || from === "withdrawn" ? " Reopen it first." : "";
    return `${FROM_PHRASES[from]} can't be moved to ${STATUS_LABELS[to]}.${reopen}`;
  }
  if (!can(rule.verb)) {
    return rule.verb === "decide"
      ? "You don't have permission to decide applications."
      : "You don't have permission to change applications.";
  }
  return null;
}

/** The statuses this user can move an application to from `from`, in board order. */
export function allowedMoves(from: ApplicationStatus, can: Can): ApplicationStatus[] {
  const rules = TRANSITIONS[from] ?? {};
  return APPLICATION_STATUSES.filter((to) => {
    const rule = rules[to];
    return rule !== undefined && can(rule.verb);
  });
}

export const toldToFamily = (to: ApplicationStatus) => TOLD_TO_FAMILY.includes(to);

/**
 * What to ask before a move: nothing (null), or a note that is required or
 * optional. A status the family is told about always asks, so the office can
 * add a message.
 */
export function noteBeforeMove(from: ApplicationStatus, to: ApplicationStatus): { required: boolean } | null {
  const rule = TRANSITIONS[from]?.[to];
  if (rule?.needsNote) return { required: true };
  if (toldToFamily(to)) return { required: false };
  return null;
}

/** What the note is called for a move to `to`. */
export const noteLabel = (to: ApplicationStatus) => (toldToFamily(to) ? "Message to the family" : "Reason");

export const FAMILY_EMAIL_HELP =
  "The family is emailed about this if that notification is switched on. Your message is included.";

/** The statuses from which a move to `to` needs a note, by their labels. */
export function statusesNeedingNote(to: ApplicationStatus): string[] {
  return APPLICATION_STATUSES.filter((from) => TRANSITIONS[from]?.[to]?.needsNote).map((from) => STATUS_LABELS[from]);
}

/** The statuses a bulk change can set, in the order they are offered. */
export const BULK_STATUS_TARGETS: ApplicationStatus[] = ["under_review", "offered", "waitlisted", "declined", "withdrawn"];

/** The bulk targets this user could ever apply: decisions need `decide`, the rest `update`. */
export function bulkStatusChoices(canUpdate: boolean, canDecide: boolean): ApplicationStatus[] {
  return BULK_STATUS_TARGETS.filter((status) => (toldToFamily(status) ? canDecide : canUpdate));
}

export const pluralApplications = (n: number) => `${n} application${n === 1 ? "" : "s"}`;

/** The records a bulk action refused, each with the reason. */
export function BulkFailureList({ failures, className }: { failures: BulkFailure[]; className?: string }) {
  if (failures.length === 0) return null;
  return (
    <ul className={cn("space-y-1 text-sm", className)}>
      {failures.map((failure) => (
        <li key={failure.id} className="break-words">
          <span className="font-medium">{failure.label}</span>: {failure.reason}
        </li>
      ))}
    </ul>
  );
}

/** A banner for what a bulk action left alone, with a way to put it away. */
export function BulkFailureBanner({
  summary,
  failures,
  onDismiss,
}: {
  summary: string;
  failures: BulkFailure[];
  onDismiss: () => void;
}) {
  if (failures.length === 0) return null;
  return (
    <div
      role="alert"
      className="mx-4 my-3 rounded-md border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive"
    >
      <div className="flex items-start justify-between gap-3">
        <p className="font-medium">{summary}</p>
        <button
          type="button"
          aria-label="Dismiss"
          title="Dismiss"
          onClick={onDismiss}
          className="flex size-6 shrink-0 items-center justify-center rounded hover:bg-destructive/10"
        >
          <X className="size-3.5" aria-hidden="true" />
        </button>
      </div>
      <BulkFailureList failures={failures} className="mt-1.5" />
    </div>
  );
}
