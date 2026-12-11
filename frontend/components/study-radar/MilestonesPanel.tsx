"use client";

/**
 * The Milestones tab.
 *
 * Milestones are what actually move a study: completing one re-derives the
 * study's status, and through it the recognised revenue. So the panel is built
 * around that rather than around editing rows — the plan and the record sit
 * side by side, and the derived status is shown next to the stored one so a
 * disagreement is visible rather than something QA has to go looking for.
 *
 * Three things the legacy screen could not express, and this one does:
 *
 *  - **Actual dates are not editable.** They go through Start/Complete, which
 *    enforce the ordering rule and re-derive the status. Editing them in place
 *    is how the legacy sequencing guard came to achieve nothing.
 *  - **Out-of-order work is possible, not silent.** The refusal is shown with
 *    a way past it, because the work genuinely happens; the legacy guard threw
 *    with no override, so people edited dates instead.
 *  - **A date change is a request with a decision.** Pending, approved and
 *    rejected are all visible states. The legacy fields were blanked on
 *    approval, so a refusal looked identical to a request never made.
 */

import { useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  AlertCircle,
  CalendarClock,
  Check,
  CircleDashed,
  GanttChartSquare,
  List,
  Play,
  RotateCcw,
  Sparkles,
  Trash2,
} from "lucide-react";
import { Modal } from "@/components/shared/Modal";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { StudyGantt } from "@/components/study-radar/StudyGantt";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { ApiError } from "@/lib/api-client";
import { queryKeys } from "@/lib/query-keys";
import {
  decideDateChangeRequest,
  deleteMilestone,
  fetchActivities,
  fetchDerivedStatus,
  fetchMilestoneDependencies,
  fetchMilestoneTemplates,
  fetchMilestones,
  fetchStatuses,
  generateMilestones,
  markMilestone,
  recalculateMilestoneDates,
  reopenMilestone,
  submitDateChangeRequest,
  updateMilestone,
  type Milestone,
  type MilestoneDateChangeRequest,
  type Study,
} from "@/lib/study-radar";
import { useAppPermissions } from "@/lib/use-app-permissions";
import { cn } from "@/lib/utils";

function messageFor(err: unknown): string {
  if (err instanceof ApiError) return err.message;
  if (err instanceof Error) return err.message;
  return "Something went wrong. Please try again.";
}

/** The 409 a caller can legitimately push past, as opposed to one they cannot. */
function isSequencingRefusal(err: unknown): boolean {
  return (
    err instanceof ApiError &&
    (err.details as { code?: string } | null)?.code ===
      "milestone.previous_statuses_incomplete"
  );
}

function today(): string {
  return new Date().toISOString().slice(0, 10);
}

type Progress = "complete" | "in_progress" | "not_started";

function progressOf(milestone: Milestone): Progress {
  if (milestone.date_actual_completion) return "complete";
  if (milestone.date_actual_start) return "in_progress";
  return "not_started";
}

const PROGRESS_STYLES: Record<Progress, { label: string; className: string }> = {
  complete: {
    label: "Complete",
    className:
      "bg-emerald-500/10 text-emerald-700 dark:text-emerald-400 border-emerald-500/30",
  },
  in_progress: {
    label: "In progress",
    className:
      "bg-sky-500/10 text-sky-700 dark:text-sky-400 border-sky-500/30",
  },
  not_started: {
    label: "Not started",
    className: "bg-muted text-muted-foreground border-border",
  },
};

function ProgressChip({ milestone }: { milestone: Milestone }) {
  const { label, className } = PROGRESS_STYLES[progressOf(milestone)];
  return (
    <span
      className={cn(
        "inline-flex items-center rounded-full border px-2 py-0.5 text-xs font-medium whitespace-nowrap",
        className,
      )}
    >
      {label}
    </span>
  );
}

/**
 * An estimated date next to the actual one.
 *
 * Shown together because the interesting question on a schedule is almost
 * always the gap between them, and a column of each puts that gap two
 * eye-movements apart.
 */
function DatePair({
  estimated,
  actual,
}: {
  estimated: string | null;
  actual: string | null;
}) {
  if (!estimated && !actual) {
    return <span className="text-muted-foreground">—</span>;
  }
  const late = estimated && actual && actual > estimated;
  return (
    <span className="flex flex-col leading-tight">
      <span
        className={cn(
          "text-sm",
          actual ? "text-foreground" : "text-muted-foreground",
        )}
      >
        {actual ?? estimated}
      </span>
      {actual && estimated && (
        <span
          className={cn(
            "text-xs",
            late ? "text-amber-600 dark:text-amber-400" : "text-muted-foreground",
          )}
        >
          planned {estimated}
        </span>
      )}
    </span>
  );
}

// ── Recording work ───────────────────────────────────────────────────────────

type MarkAction = "start" | "complete" | "reopen";

const MARK_COPY: Record<
  MarkAction,
  { title: string; verb: string; blurb: string; dated: boolean; reasonRequired: boolean }
> = {
  start: {
    title: "Record start",
    verb: "Record start",
    blurb: "When did work on this activity begin?",
    dated: true,
    // Not a regulated field on the backend — recording when work started
    // carries no reason requirement there, so the dialog doesn't impose one.
    reasonRequired: false,
  },
  complete: {
    title: "Record completion",
    verb: "Record completion",
    blurb:
      "Completing this re-derives the study's status, and with it the recognised revenue.",
    dated: true,
    reasonRequired: false,
  },
  reopen: {
    title: "Reopen milestone",
    verb: "Reopen",
    blurb:
      "Clears the completion date and moves the study's status back. An actual date that appears and then disappears is exactly what an inspector asks about, so say why.",
    dated: false,
    // Still enforced server-side (`MilestoneReopen.reason`) — a completion
    // date that vanishes needs a stated reason regardless of what this
    // dialog does.
    reasonRequired: true,
  },
};

function MarkDialog({
  action,
  milestone,
  activityName,
  pending,
  error,
  onCancel,
  onSubmit,
}: {
  action: MarkAction;
  milestone: Milestone;
  activityName: string;
  pending: boolean;
  error: unknown;
  onCancel: () => void;
  onSubmit: (data: { on?: string; reason: string; force?: boolean }) => void;
}) {
  const copy = MARK_COPY[action];
  const [on, setOn] = useState(
    action === "complete"
      ? (milestone.date_estimated_completion ?? today())
      : (milestone.date_estimated_start ?? today()),
  );
  const [reason, setReason] = useState("");
  const [force, setForce] = useState(false);

  const blocked = isSequencingRefusal(error);
  const ready =
    (!copy.reasonRequired || reason.trim().length > 0) && (!copy.dated || on.length > 0);

  return (
    <Modal open onClose={onCancel} title={copy.title} maxWidth="max-w-lg">
      <form
        className="space-y-4"
        onSubmit={(e) => {
          e.preventDefault();
          if (!ready || pending) return;
          onSubmit({
            on: copy.dated ? on : undefined,
            reason: reason.trim(),
            force: blocked ? force : undefined,
          });
        }}
      >
        <p className="text-sm text-muted-foreground">
          <span className="font-medium text-foreground">{activityName}</span> —{" "}
          {copy.blurb}
        </p>

        {copy.dated && (
          <div className="space-y-1.5">
            <label
              htmlFor="sr-mark-date"
              className="text-xs font-medium text-muted-foreground"
            >
              Date <span className="text-destructive">*</span>
            </label>
            <Input
              id="sr-mark-date"
              type="date"
              value={on}
              onChange={(e) => setOn(e.target.value)}
              className="h-9"
            />
          </div>
        )}

        <div className="space-y-1.5">
          <label
            htmlFor="sr-mark-reason"
            className="text-xs font-medium text-muted-foreground"
          >
            Reason for change{" "}
            {copy.reasonRequired && <span className="text-destructive">*</span>}
            {!copy.reasonRequired && (
              <span className="font-normal text-muted-foreground">(optional)</span>
            )}
          </label>
          <textarea
            id="sr-mark-reason"
            value={reason}
            onChange={(e) => setReason(e.target.value)}
            rows={3}
            autoFocus
            className="w-full rounded-md border border-border bg-background px-3 py-2 text-sm"
            placeholder="What happened?"
          />
          <p className="text-xs text-muted-foreground">
            {copy.reasonRequired
              ? "Actual dates are regulated. This is recorded permanently alongside your name and the time."
              : "Recorded alongside your name and the time, if you add one."}
          </p>
        </div>

        {error != null && (
          <div className="flex items-start gap-2 rounded-md border border-destructive/40 bg-destructive/10 p-3 text-sm text-destructive">
            <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" />
            <span>{messageFor(error)}</span>
          </div>
        )}

        {/* Offered only once the server has actually refused, so the override is
            a considered answer to a specific objection rather than a checkbox
            people tick by habit. */}
        {blocked && (
          <label className="flex items-start gap-2 rounded-md border border-amber-500/40 bg-amber-500/10 p-3 text-sm">
            <input
              type="checkbox"
              checked={force}
              onChange={(e) => setForce(e.target.checked)}
              className="mt-0.5"
            />
            <span className="text-amber-700 dark:text-amber-300">
              Record this anyway. Work done out of order is ordinary — a sample
              ships early, an instrument frees up — and the override is logged
              with your reason.
            </span>
          </label>
        )}

        <div className="flex justify-end gap-2 pt-2">
          <Button
            type="button"
            variant="outline"
            onClick={onCancel}
            disabled={pending}
          >
            Cancel
          </Button>
          <Button type="submit" disabled={!ready || pending}>
            {pending ? "Working…" : blocked && force ? "Record anyway" : copy.verb}
          </Button>
        </div>
      </form>
    </Modal>
  );
}

// ── Asking for the plan to move ──────────────────────────────────────────────

function DateChangeDialog({
  milestone,
  activityName,
  pending,
  error,
  onCancel,
  onSubmit,
}: {
  milestone: Milestone;
  activityName: string;
  pending: boolean;
  error: unknown;
  onCancel: () => void;
  onSubmit: (data: {
    requested_estimated_start: string | null;
    requested_estimated_completion: string | null;
    reason: string;
  }) => void;
}) {
  const [start, setStart] = useState(milestone.date_estimated_start ?? "");
  const [completion, setCompletion] = useState(
    milestone.date_estimated_completion ?? "",
  );

  const asked =
    (start !== "" && start !== milestone.date_estimated_start) ||
    (completion !== "" && completion !== milestone.date_estimated_completion);
  const inverted = start !== "" && completion !== "" && start > completion;
  const ready = asked && !inverted;

  return (
    <Modal open onClose={onCancel} title="Request a date change" maxWidth="max-w-lg">
      <form
        className="space-y-4"
        onSubmit={(e) => {
          e.preventDefault();
          if (!ready || pending) return;
          onSubmit({
            requested_estimated_start: start === "" ? null : start,
            requested_estimated_completion: completion === "" ? null : completion,
            reason: "No reason provided.",
          });
        }}
      >
        <p className="text-sm text-muted-foreground">
          <span className="font-medium text-foreground">{activityName}</span> —
          the new dates take effect only once someone approves them.
        </p>

        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          <div className="space-y-1.5">
            <label
              htmlFor="sr-dcr-start"
              className="text-xs font-medium text-muted-foreground"
            >
              Estimated start
            </label>
            <Input
              id="sr-dcr-start"
              type="date"
              value={start}
              onChange={(e) => setStart(e.target.value)}
              className="h-9"
            />
          </div>
          <div className="space-y-1.5">
            <label
              htmlFor="sr-dcr-completion"
              className="text-xs font-medium text-muted-foreground"
            >
              Estimated completion
            </label>
            <Input
              id="sr-dcr-completion"
              type="date"
              value={completion}
              onChange={(e) => setCompletion(e.target.value)}
              className="h-9"
            />
          </div>
        </div>

        {inverted && (
          <p className="text-xs text-destructive">
            The start cannot be after the completion.
          </p>
        )}

        {error != null && (
          <div className="flex items-start gap-2 rounded-md border border-destructive/40 bg-destructive/10 p-3 text-sm text-destructive">
            <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" />
            <span>{messageFor(error)}</span>
          </div>
        )}

        <div className="flex justify-end gap-2 pt-2">
          <Button
            type="button"
            variant="outline"
            onClick={onCancel}
            disabled={pending}
          >
            Cancel
          </Button>
          <Button type="submit" disabled={!ready || pending}>
            {pending ? "Sending…" : "Send request"}
          </Button>
        </div>
      </form>
    </Modal>
  );
}

/** The open request, shown inline on the row it concerns. */
function OpenRequestRow({
  request,
  canDecide,
  onDecide,
  deciding,
}: {
  request: MilestoneDateChangeRequest;
  canDecide: boolean;
  onDecide: (decision: "approve" | "reject") => void;
  deciding: boolean;
}) {
  return (
    <div className="flex flex-wrap items-start gap-x-3 gap-y-2 rounded-md border border-amber-500/40 bg-amber-500/10 px-3 py-2">
      <CalendarClock className="mt-0.5 h-4 w-4 shrink-0 text-amber-600 dark:text-amber-400" />
      <div className="min-w-0 flex-1">
        <p className="text-sm text-foreground">
          Date change requested:{" "}
          <span className="font-medium">
            {request.requested_estimated_start ?? "—"} →{" "}
            {request.requested_estimated_completion ?? "—"}
          </span>
        </p>
        <p className="mt-0.5 text-xs text-muted-foreground">{request.reason}</p>
      </div>
      {canDecide && (
        <div className="flex gap-2">
          <Button
            size="sm"
            variant="outline"
            disabled={deciding}
            onClick={() => onDecide("reject")}
          >
            Reject
          </Button>
          <Button size="sm" disabled={deciding} onClick={() => onDecide("approve")}>
            Approve
          </Button>
        </div>
      )}
    </div>
  );
}

function RejectDialog({
  pending,
  error,
  onCancel,
  onSubmit,
}: {
  pending: boolean;
  error: unknown;
  onCancel: () => void;
  onSubmit: (note: string) => void;
}) {
  const [note, setNote] = useState("");
  return (
    <Modal open onClose={onCancel} title="Reject the request" maxWidth="max-w-md">
      <form
        className="space-y-4"
        onSubmit={(e) => {
          e.preventDefault();
          if (note.trim().length === 0 || pending) return;
          onSubmit(note.trim());
        }}
      >
        <div className="space-y-1.5">
          <label
            htmlFor="sr-reject-note"
            className="text-xs font-medium text-muted-foreground"
          >
            Why is this being refused? <span className="text-destructive">*</span>
          </label>
          <textarea
            id="sr-reject-note"
            value={note}
            onChange={(e) => setNote(e.target.value)}
            rows={3}
            autoFocus
            className="w-full rounded-md border border-border bg-background px-3 py-2 text-sm"
          />
          <p className="text-xs text-muted-foreground">
            A refusal with no stated reason tells the requester nothing, and an
            inspector less. The record is kept either way.
          </p>
        </div>

        {error != null && (
          <div className="flex items-start gap-2 rounded-md border border-destructive/40 bg-destructive/10 p-3 text-sm text-destructive">
            <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" />
            <span>{messageFor(error)}</span>
          </div>
        )}

        <div className="flex justify-end gap-2 pt-2">
          <Button
            type="button"
            variant="outline"
            onClick={onCancel}
            disabled={pending}
          >
            Cancel
          </Button>
          <Button type="submit" disabled={note.trim().length === 0 || pending}>
            {pending ? "Working…" : "Reject"}
          </Button>
        </div>
      </form>
    </Modal>
  );
}

// ── The panel ────────────────────────────────────────────────────────────────

type Dialog =
  | { kind: "mark"; action: MarkAction; milestone: Milestone }
  | { kind: "request"; milestone: Milestone }
  | { kind: "reject"; request: MilestoneDateChangeRequest }
  | null;

export function MilestonesPanel({ study }: { study: Study }) {
  const queryClient = useQueryClient();
  const permissions = useAppPermissions("study_radar");
  const [dialog, setDialog] = useState<Dialog>(null);
  const [banner, setBanner] = useState<string | null>(null);
  //  Local, not routed: the same choice the rest of the detail page makes about
  //  its tabs, and a timeline is a way of looking rather than a place to link to.
  const [view, setView] = useState<"list" | "timeline">("list");

  const { data: milestones = [], isLoading } = useQuery({
    queryKey: queryKeys.studyRadar.milestones(study.id),
    queryFn: () => fetchMilestones(study.id),
  });
  const { data: derived } = useQuery({
    queryKey: queryKeys.studyRadar.derivedStatus(study.id),
    queryFn: () => fetchDerivedStatus(study.id),
  });
  const { data: activities = [] } = useQuery({
    queryKey: queryKeys.studyRadar.config.activities({ include_inactive: true }),
    queryFn: () => fetchActivities({ include_inactive: true }),
  });
  const { data: statuses = [] } = useQuery({
    queryKey: queryKeys.studyRadar.config.statuses(),
    queryFn: () => fetchStatuses(),
  });
  const { data: templates = [] } = useQuery({
    queryKey: queryKeys.studyRadar.config.milestoneTemplates({}),
    queryFn: () => fetchMilestoneTemplates(),
  });
  const { data: dependencies = [] } = useQuery({
    queryKey: queryKeys.studyRadar.milestoneDependencies(study.id),
    queryFn: () => fetchMilestoneDependencies(study.id),
    // Only the timeline draws them, and it is not the default view.
    enabled: view === "timeline",
  });

  const activityName = useMemo(() => {
    const byId = new Map(activities.map((a) => [a.id, a.name]));
    return (id: string) => byId.get(id) ?? "Unknown activity";
  }, [activities]);

  const statusName = useMemo(() => {
    const byId = new Map(statuses.map((s) => [s.id, s.name]));
    return (id: string) => byId.get(id) ?? "—";
  }, [statuses]);

  /** Everything a milestone write can move: the rows, the derived status, and
   *  the study itself, whose `status_id` a completion rewrites. */
  function invalidateAll() {
    queryClient.invalidateQueries({
      queryKey: queryKeys.studyRadar.milestones(study.id),
    });
    queryClient.invalidateQueries({
      queryKey: queryKeys.studyRadar.derivedStatus(study.id),
    });
    queryClient.invalidateQueries({
      queryKey: queryKeys.studyRadar.studies.detail(study.id),
    });
    queryClient.invalidateQueries({
      queryKey: queryKeys.studyRadar.studies.all(),
    });
  }

  const generate = useMutation({
    mutationFn: (templateId?: string) => generateMilestones(study.id, templateId),
    onSuccess: (created) => {
      setBanner(`${created.length} milestone(s) on this study.`);
      invalidateAll();
    },
    onError: (err) => setBanner(messageFor(err)),
  });

  const recalculate = useMutation({
    mutationFn: () => recalculateMilestoneDates(study.id),
    onSuccess: () => {
      setBanner("Estimated dates cascaded from the template.");
      invalidateAll();
    },
    onError: (err) => setBanner(messageFor(err)),
  });

  const mark = useMutation({
    mutationFn: ({
      action,
      milestone,
      data,
    }: {
      action: MarkAction;
      milestone: Milestone;
      data: { on?: string; reason: string; force?: boolean };
    }) =>
      action === "reopen"
        ? reopenMilestone(study.id, milestone.id, data.reason)
        : markMilestone(study.id, milestone.id, action, data),
    onSuccess: () => {
      setDialog(null);
      invalidateAll();
    },
  });

  const requestChange = useMutation({
    mutationFn: ({
      milestone,
      data,
    }: {
      milestone: Milestone;
      data: {
        requested_estimated_start: string | null;
        requested_estimated_completion: string | null;
        reason: string;
      };
    }) => submitDateChangeRequest(study.id, milestone.id, data),
    onSuccess: () => {
      setDialog(null);
      invalidateAll();
    },
  });

  const decide = useMutation({
    mutationFn: ({
      requestId,
      decision,
      note,
    }: {
      requestId: string;
      decision: "approve" | "reject";
      note?: string;
    }) => decideDateChangeRequest(requestId, decision, note),
    onSuccess: () => {
      setDialog(null);
      invalidateAll();
    },
    onError: (err) => setBanner(messageFor(err)),
  });

  const remove = useMutation({
    mutationFn: ({ milestone, reason }: { milestone: Milestone; reason: string }) =>
      deleteMilestone(study.id, milestone.id, reason),
    onSuccess: invalidateAll,
    onError: (err) => setBanner(messageFor(err)),
  });

  const toggleBilling = useMutation({
    mutationFn: (milestone: Milestone) =>
      updateMilestone(study.id, milestone.id, {
        bill_milestone: !milestone.bill_milestone,
        expected_version: milestone.version,
      }),
    onSuccess: invalidateAll,
    onError: (err) => setBanner(messageFor(err)),
  });

  const canRecord = permissions.has("record_milestone_actuals");
  const canManage = permissions.has("manage_milestones");
  const canRequest = permissions.has("request_date_change");
  const canDecide = permissions.has("approve_date_change");
  const canDelete = permissions.has("delete_milestone");

  const busy =
    generate.isPending ||
    recalculate.isPending ||
    mark.isPending ||
    decide.isPending ||
    remove.isPending;

  if (isLoading) {
    return (
      <p className="p-6 text-sm text-muted-foreground">Loading milestones…</p>
    );
  }

  return (
    <div className="space-y-4 p-6">
      {/* The derivation rule's answer, next to the stored one. The legacy
          version of this function was commented-out dead code, so nobody could
          see when the two had drifted apart. */}
      {derived && (
        <div
          className={cn(
            "flex items-start gap-2 rounded-md border px-3 py-2 text-sm",
            derived.in_step
              ? "border-border bg-muted/40 text-muted-foreground"
              : "border-amber-500/40 bg-amber-500/10 text-amber-700 dark:text-amber-300",
          )}
        >
          {derived.in_step ? (
            <Check className="mt-0.5 h-4 w-4 shrink-0" />
          ) : (
            <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" />
          )}
          <span>
            {derived.in_step ? (
              <>
                Status follows the milestones:{" "}
                <span className="font-medium text-foreground">
                  {derived.derived_status_id
                    ? statusName(derived.derived_status_id)
                    : "none yet"}
                </span>
                .
              </>
            ) : (
              <>
                The milestones say{" "}
                <span className="font-medium">
                  {derived.derived_status_id
                    ? statusName(derived.derived_status_id)
                    : "no status"}
                </span>
                , but the study is stored as{" "}
                <span className="font-medium">
                  {derived.stored_status_id
                    ? statusName(derived.stored_status_id)
                    : "no status"}
                </span>
                . Completing or reopening a milestone puts them back in step.
              </>
            )}
          </span>
        </div>
      )}

      {banner && (
        <div className="flex items-start justify-between gap-3 rounded-md border border-border bg-muted/40 px-3 py-2 text-sm text-muted-foreground">
          <span>{banner}</span>
          <button
            type="button"
            onClick={() => setBanner(null)}
            className="text-xs underline"
          >
            Dismiss
          </button>
        </div>
      )}

      <div className="flex flex-wrap items-center gap-2">
        <div className="inline-flex overflow-hidden rounded-md border border-border">
          {(["list", "timeline"] as const).map((option) => (
            <button
              key={option}
              type="button"
              onClick={() => setView(option)}
              aria-pressed={view === option}
              className={cn(
                "flex items-center gap-1.5 px-3 py-1.5 text-xs font-medium transition-colors",
                view === option
                  ? "bg-primary text-primary-foreground"
                  : "text-muted-foreground hover:bg-muted",
              )}
            >
              {option === "list" ? (
                <List className="h-3.5 w-3.5" />
              ) : (
                <GanttChartSquare className="h-3.5 w-3.5" />
              )}
              {option === "list" ? "List" : "Timeline"}
            </button>
          ))}
        </div>
      </div>

      <PermissionGate appId="study_radar" action="manage_milestones">
        <div className="flex flex-wrap items-center gap-2">
          <Button
            size="sm"
            variant="outline"
            disabled={busy}
            onClick={() =>
              generate.mutate(
                study.schedule?.milestone_template_id ?? templates[0]?.id,
              )
            }
          >
            <Sparkles className="mr-1.5 h-3.5 w-3.5" />
            {milestones.length === 0 ? "Generate from template" : "Top up from template"}
          </Button>
          <Button
            size="sm"
            variant="outline"
            disabled={busy || milestones.length === 0}
            onClick={() => recalculate.mutate()}
          >
            <CalendarClock className="mr-1.5 h-3.5 w-3.5" />
            Recalculate dates
          </Button>
          {milestones.length > 0 && (
            <span className="text-xs text-muted-foreground">
              Generating is idempotent — activities already on the study are left
              alone.
            </span>
          )}
        </div>
      </PermissionGate>

      {milestones.length === 0 ? (
        <div className="flex flex-col items-center justify-center gap-1 py-16 text-center">
          <CircleDashed className="mb-1 h-6 w-6 text-muted-foreground" />
          <p className="text-sm text-foreground">No milestones yet</p>
          <p className="text-xs text-muted-foreground">
            Generate them from a template to give this study a schedule.
          </p>
        </div>
      ) : view === "timeline" ? (
        <StudyGantt
          milestones={milestones}
          dependencies={dependencies}
          labelFor={(milestone) => activityName(milestone.activity_id)}
        />
      ) : (
        /* `[contain:layout]`: without it, Chromium sometimes attributes this
         * table's own overflow to the *document's* scrollHeight as well as
         * this pane's — a real, reproducible bug (confirmed by toggling this
         * one property in a live page), not a rendering artifact — so the
         * page grows a second, outer scrollbar on top of the pane's own,
         * both dragging the same content. Containment tells the browser this
         * box's layout is self-contained, which is already true (it's inside
         * the pane's own `overflow-auto`); it does not change anything about
         * how the table paints or scrolls. */
        <div className="overflow-x-auto rounded-md border border-border [contain:layout]">
          <table className="w-full">
            <thead className="bg-muted/40">
              <tr className="border-b border-border">
                {[
                  "Activity",
                  "Status",
                  "Start",
                  "Completion",
                  "Progress",
                  "Bill",
                  "",
                ].map((heading, index) => (
                  <th
                    key={heading || `spacer-${index}`}
                    scope="col"
                    className="px-3 py-2 text-left text-xs font-semibold text-muted-foreground"
                  >
                    {heading}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {milestones.map((milestone) => {
                const progress = progressOf(milestone);
                return (
                  <tr
                    key={milestone.id}
                    className="border-b border-border last:border-0 align-top"
                  >
                    <td className="px-3 py-2">
                      <span className="flex items-center gap-1.5 text-sm text-foreground">
                        {activityName(milestone.activity_id)}
                        {milestone.is_core_milestone && (
                          <span
                            title="Core milestone — the state machine's preconditions read these."
                            className="rounded bg-primary/10 px-1.5 py-0.5 text-[10px] font-medium text-primary"
                          >
                            core
                          </span>
                        )}
                      </span>
                      {milestone.open_change_request && (
                        <div className="mt-2 max-w-xl">
                          <OpenRequestRow
                            request={milestone.open_change_request}
                            canDecide={canDecide}
                            deciding={decide.isPending}
                            onDecide={(decision) => {
                              const request = milestone.open_change_request;
                              if (!request) return;
                              if (decision === "reject") {
                                setDialog({ kind: "reject", request });
                                return;
                              }
                              decide.mutate({
                                requestId: request.id,
                                decision: "approve",
                              });
                            }}
                          />
                        </div>
                      )}
                    </td>
                    <td className="px-3 py-2 text-sm text-muted-foreground whitespace-nowrap">
                      {statusName(milestone.status_id)}
                    </td>
                    <td className="px-3 py-2">
                      <DatePair
                        estimated={milestone.date_estimated_start}
                        actual={milestone.date_actual_start}
                      />
                    </td>
                    <td className="px-3 py-2">
                      <DatePair
                        estimated={milestone.date_estimated_completion}
                        actual={milestone.date_actual_completion}
                      />
                    </td>
                    <td className="px-3 py-2">
                      <ProgressChip milestone={milestone} />
                    </td>
                    <td className="px-3 py-2">
                      <input
                        type="checkbox"
                        checked={milestone.bill_milestone}
                        disabled={!canManage || toggleBilling.isPending}
                        onChange={() => toggleBilling.mutate(milestone)}
                        aria-label={`Bill on ${activityName(milestone.activity_id)}`}
                      />
                    </td>
                    <td className="px-3 py-2">
                      <div className="flex flex-wrap justify-end gap-1.5">
                        {canRecord && progress === "not_started" && (
                          <Button
                            size="sm"
                            variant="ghost"
                            disabled={busy}
                            onClick={() =>
                              setDialog({ kind: "mark", action: "start", milestone })
                            }
                          >
                            <Play className="mr-1 h-3 w-3" />
                            Start
                          </Button>
                        )}
                        {canRecord && progress !== "complete" && (
                          <Button
                            size="sm"
                            variant="ghost"
                            disabled={busy}
                            onClick={() =>
                              setDialog({
                                kind: "mark",
                                action: "complete",
                                milestone,
                              })
                            }
                          >
                            <Check className="mr-1 h-3 w-3" />
                            Complete
                          </Button>
                        )}
                        {canManage && progress === "complete" && (
                          <Button
                            size="sm"
                            variant="ghost"
                            disabled={busy}
                            onClick={() =>
                              setDialog({ kind: "mark", action: "reopen", milestone })
                            }
                          >
                            <RotateCcw className="mr-1 h-3 w-3" />
                            Reopen
                          </Button>
                        )}
                        {canRequest &&
                          progress !== "complete" &&
                          !milestone.open_change_request && (
                            <Button
                              size="sm"
                              variant="ghost"
                              disabled={busy}
                              onClick={() =>
                                setDialog({ kind: "request", milestone })
                              }
                            >
                              <CalendarClock className="mr-1 h-3 w-3" />
                              Move dates
                            </Button>
                          )}
                        {canDelete && progress === "not_started" && (
                          <Button
                            size="sm"
                            variant="ghost"
                            disabled={busy}
                            onClick={() =>
                              remove.mutate({ milestone, reason: "No reason provided." })
                            }
                          >
                            <Trash2 className="h-3 w-3 text-destructive" />
                            <span className="sr-only">Delete milestone</span>
                          </Button>
                        )}
                      </div>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}

      {dialog?.kind === "mark" && (
        <MarkDialog
          // Keyed so opening a different milestone starts from a clean form
          // rather than inheriting the previous one's date and reason.
          key={`${dialog.milestone.id}-${dialog.action}`}
          action={dialog.action}
          milestone={dialog.milestone}
          activityName={activityName(dialog.milestone.activity_id)}
          pending={mark.isPending}
          error={mark.error}
          onCancel={() => {
            mark.reset();
            setDialog(null);
          }}
          onSubmit={(data) =>
            mark.mutate({
              action: dialog.action,
              milestone: dialog.milestone,
              data,
            })
          }
        />
      )}

      {dialog?.kind === "request" && (
        <DateChangeDialog
          key={dialog.milestone.id}
          milestone={dialog.milestone}
          activityName={activityName(dialog.milestone.activity_id)}
          pending={requestChange.isPending}
          error={requestChange.error}
          onCancel={() => {
            requestChange.reset();
            setDialog(null);
          }}
          onSubmit={(data) =>
            requestChange.mutate({ milestone: dialog.milestone, data })
          }
        />
      )}

      {dialog?.kind === "reject" && (
        <RejectDialog
          key={dialog.request.id}
          pending={decide.isPending}
          error={decide.error}
          onCancel={() => {
            decide.reset();
            setDialog(null);
          }}
          onSubmit={(note) =>
            decide.mutate({
              requestId: dialog.request.id,
              decision: "reject",
              note,
            })
          }
        />
      )}
    </div>
  );
}
