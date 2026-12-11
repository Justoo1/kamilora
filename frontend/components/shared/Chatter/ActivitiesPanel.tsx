"use client";

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  AlertCircle,
  CalendarClock,
  Check,
  ClipboardCheck,
  Loader2,
  Mail,
  Phone,
  Plus,
  Users,
  X,
  type LucideIcon,
} from "lucide-react";

import { SearchableSelect } from "@/components/shared/SearchableSelect";
import { useAuth } from "@/context/auth-context";
import { queryKeys } from "@/lib/query-keys";
import { listUserDirectory } from "@/lib/user-directory";
import {
  ACTIVITY_STATE_LABELS,
  ACTIVITY_STATE_TONES,
  cancelActivity,
  createActivity,
  fetchActivityTypes,
  fetchRecordActivities,
  markActivityDone,
  type Activity,
} from "@/lib/activities";
import { cn } from "@/lib/utils";

const ICONS: Record<string, LucideIcon> = {
  phone: Phone,
  mail: Mail,
  calendar: Users,
  check: ClipboardCheck,
};

function messageFor(err: unknown): string {
  return err instanceof Error ? err.message : "Something went wrong.";
}

function todayISO(): string {
  const now = new Date();
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${now.getFullYear()}-${pad(now.getMonth() + 1)}-${pad(now.getDate())}`;
}

function dueText(iso: string): string {
  const d = new Date(`${iso}T00:00:00`);
  return d.toLocaleDateString("en-US", { month: "short", day: "numeric", year: "numeric" });
}

const input =
  "w-full rounded-lg border border-border bg-background px-3 py-1.5 text-sm text-foreground placeholder:text-muted-foreground focus:outline-none focus:ring-1 focus:ring-primary";

function ScheduleForm({
  resModel,
  resId,
  onDone,
  onCancel,
}: {
  resModel: string;
  resId: string;
  onDone: () => void;
  onCancel: () => void;
}) {
  const qc = useQueryClient();
  const { state: auth } = useAuth();
  const me = auth.status === "authenticated" ? auth.user : null;
  const [typeId, setTypeId] = useState("");
  const [summary, setSummary] = useState("");
  const [dueOn, setDueOn] = useState(todayISO());
  // Yours unless you hand it over — shown by name, not as "Me" (QA round 1, Q2).
  const [assigneeId, setAssigneeId] = useState(me?.id ?? "");
  const [note, setNote] = useState("");

  const { data: types = [] } = useQuery({ queryKey: queryKeys.activities.types(), queryFn: fetchActivityTypes });
  const { data: users = [] } = useQuery({
    queryKey: queryKeys.users.directory(true),
    queryFn: () => listUserDirectory({ activeOnly: true }),
  });
  const effectiveType = typeId || types[0]?.id || "";

  const create = useMutation({
    mutationFn: () =>
      createActivity(resModel, resId, {
        activity_type_id: effectiveType,
        summary: summary.trim() || null,
        note: note.trim() || null,
        due_on: dueOn || null,
        assignee_id: assigneeId || null,
      }),
    onSuccess: async () => {
      // Refetched before the form closes: the card stays only while there is
      // something on it, and closing first would blink it away and back.
      await qc.invalidateQueries({ queryKey: ["activities"] });
      onDone();
    },
  });

  return (
    <div className="flex flex-col gap-2 rounded-lg border border-border bg-muted/30 p-3" data-testid="schedule-activity-form">
      <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
        <label className="flex flex-col gap-1 text-xs text-muted-foreground">
          Type
          <select value={effectiveType} onChange={(e) => setTypeId(e.target.value)} className={cn(input, "cursor-pointer")}>
            {types.map((t) => (
              <option key={t.id} value={t.id}>{t.name}</option>
            ))}
          </select>
        </label>
        <label className="flex flex-col gap-1 text-xs text-muted-foreground">
          Due
          <input type="date" value={dueOn} onChange={(e) => setDueOn(e.target.value)} className={input} />
        </label>
        <label className="flex flex-col gap-1 text-xs text-muted-foreground sm:col-span-2">
          Summary
          <input value={summary} onChange={(e) => setSummary(e.target.value)} maxLength={255} placeholder="e.g. Call back about the proposal" className={input} />
        </label>
        <div className="flex flex-col gap-1 text-xs text-muted-foreground">
          <label htmlFor="activity-assignee">Assigned to</label>
          <SearchableSelect
            id="activity-assignee"
            value={assigneeId}
            onChange={setAssigneeId}
            options={[
              ...(me && !users.some((u) => u.id === me.id) ? [{ value: me.id, label: me.full_name ?? me.email }] : []),
              ...users.map((u) => ({ value: u.id, label: u.full_name ?? u.email })),
            ]}
            placeholder="Unassigned"
            searchPlaceholder="Search people…"
          />
        </div>
        <label className="flex flex-col gap-1 text-xs text-muted-foreground">
          Note
          <input value={note} onChange={(e) => setNote(e.target.value)} placeholder="Optional" className={input} />
        </label>
      </div>
      {create.error ? (
        <p className="flex items-center gap-1.5 text-xs text-destructive">
          <AlertCircle className="size-3.5" />
          {messageFor(create.error)}
        </p>
      ) : null}
      <div className="flex justify-end gap-2">
        <button type="button" onClick={onCancel} className="rounded-lg border border-border px-3 py-1.5 text-xs font-medium text-foreground hover:bg-muted/50">
          Cancel
        </button>
        <button
          type="button"
          disabled={!effectiveType || !dueOn || create.isPending}
          onClick={() => create.mutate()}
          className="flex items-center gap-1.5 rounded-lg bg-primary px-3 py-1.5 text-xs font-medium text-primary-foreground hover:bg-primary/90 disabled:opacity-50"
        >
          {create.isPending && <Loader2 className="size-3.5 animate-spin" />}
          Schedule
        </button>
      </div>
    </div>
  );
}

function ActivityRow({ activity, onChanged }: { activity: Activity; onChanged: () => void }) {
  const qc = useQueryClient();
  const [finishing, setFinishing] = useState(false);
  const [feedback, setFeedback] = useState("");
  const Icon = ICONS[activity.activity_type.icon ?? ""] ?? CalendarClock;

  const invalidate = () => {
    qc.invalidateQueries({ queryKey: ["activities"] });
    onChanged();
  };
  const done = useMutation({
    mutationFn: () => markActivityDone(activity.id, feedback.trim() || null),
    onSuccess: invalidate,
  });
  const cancel = useMutation({ mutationFn: () => cancelActivity(activity.id), onSuccess: invalidate });
  const busy = done.isPending || cancel.isPending;

  return (
    <li className="flex flex-col gap-2 py-2" data-testid={`activity-${activity.id}`}>
      <div className="flex items-start gap-3">
        <span className={cn("mt-0.5 flex size-7 shrink-0 items-center justify-center rounded-full bg-muted", ACTIVITY_STATE_TONES[activity.state])}>
          <Icon className="size-3.5" />
        </span>
        <div className="min-w-0 flex-1">
          <p className="text-sm text-foreground">
            <span className="font-medium">{activity.activity_type.name}</span>
            {activity.summary ? <span> — {activity.summary}</span> : null}
          </p>
          <p className="text-xs text-muted-foreground">
            <span className={cn("font-medium", ACTIVITY_STATE_TONES[activity.state])}>
              {ACTIVITY_STATE_LABELS[activity.state]}
            </span>
            {" · due "}
            {dueText(activity.due_on)}
            {activity.assignee ? ` · ${activity.assignee.full_name || activity.assignee.email}` : " · unassigned"}
          </p>
          {activity.note ? <p className="mt-0.5 text-xs text-muted-foreground">{activity.note}</p> : null}
        </div>
        <div className="flex shrink-0 items-center gap-1">
          <button
            type="button"
            disabled={busy}
            onClick={() => setFinishing((v) => !v)}
            className="flex h-7 items-center gap-1 rounded-md border border-border px-2 text-xs font-medium text-foreground hover:bg-muted/50 disabled:opacity-50"
          >
            <Check className="size-3.5" />
            Done
          </button>
          <button
            type="button"
            disabled={busy}
            title="Cancel this activity"
            aria-label={`Cancel ${activity.activity_type.name}`}
            onClick={() => cancel.mutate()}
            className="flex size-7 items-center justify-center rounded-md text-muted-foreground hover:bg-muted hover:text-foreground disabled:opacity-50"
          >
            <X className="size-3.5" />
          </button>
        </div>
      </div>
      {finishing ? (
        <div className="ml-10 flex items-center gap-2">
          <input
            autoFocus
            value={feedback}
            onChange={(e) => setFeedback(e.target.value)}
            placeholder="What came of it? (optional)"
            aria-label="Feedback"
            className={input}
            onKeyDown={(e) => {
              if (e.key === "Enter") done.mutate();
            }}
          />
          <button
            type="button"
            disabled={done.isPending}
            onClick={() => done.mutate()}
            className="flex h-8 shrink-0 items-center gap-1 rounded-lg bg-primary px-3 text-xs font-medium text-primary-foreground hover:bg-primary/90 disabled:opacity-50"
          >
            {done.isPending && <Loader2 className="size-3.5 animate-spin" />}
            Mark done
          </button>
        </div>
      ) : null}
      {(done.error || cancel.error) && (
        <p className="ml-10 text-xs text-destructive">{messageFor(done.error ?? cancel.error)}</p>
      )}
    </li>
  );
}

/** The open activities on a record. <Chatter> reads them to decide between the
 *  header button and the card, so the two never disagree about whether there
 *  is anything to show. */
export function useRecordActivities(resModel: string, resId: string, enabled = true) {
  return useQuery({
    queryKey: queryKeys.activities.record(resModel, resId),
    queryFn: () => fetchRecordActivities(resModel, resId),
    enabled,
  });
}

/** The one control a record with nothing scheduled keeps: it sits in the
 *  Chatter header until there is a next step to list (CRM QA round 2). */
export function ScheduleActivityButton({ onClick, className }: { onClick: () => void; className?: string }) {
  return (
    <button
      type="button"
      onClick={onClick}
      className={cn(
        "flex h-7 items-center gap-1 rounded-md border border-border px-2 text-xs font-medium text-foreground hover:bg-muted/50",
        className,
      )}
    >
      <Plus className="size-3.5" />
      Schedule activity
    </button>
  );
}

/**
 * The open activities on a record, with Schedule / Done / Cancel. Rendered
 * inside <Chatter> only where the page opts in (decision N6), and only once
 * there is a next step to list or one being written: with nothing scheduled
 * the card read "No next step scheduled." and took a block of the page to say
 * so (CRM QA round 2), so that state is the header's Schedule button instead.
 * Done and cancelled ones drop off here and show on the thread as notes, so
 * `onChanged` lets the thread reload.
 */
export function ActivitiesPanel({
  resModel,
  resId,
  activities,
  error,
  scheduling,
  onSchedulingChange,
  onChanged,
}: {
  resModel: string;
  resId: string;
  activities: Activity[];
  error: unknown;
  /** The schedule form is open. Owned by <Chatter>, whose header button opens
   *  it before the card exists. */
  scheduling: boolean;
  onSchedulingChange: (open: boolean) => void;
  onChanged: () => void;
}) {
  return (
    <section className="rounded-xl border border-border bg-card px-4 py-3" aria-label="Activities">
      <div className="flex items-center justify-between">
        <h4 className="flex items-center gap-2 text-sm font-semibold text-foreground">
          <CalendarClock className="size-4 text-muted-foreground" />
          Activities
          {activities.length > 0 && (
            <span className="rounded-full bg-muted px-1.5 py-0.5 text-[11px] font-medium text-muted-foreground">{activities.length}</span>
          )}
        </h4>
        {!scheduling && <ScheduleActivityButton onClick={() => onSchedulingChange(true)} />}
      </div>
      {scheduling && (
        <div className="mt-3">
          <ScheduleForm
            resModel={resModel}
            resId={resId}
            onDone={() => {
              onSchedulingChange(false);
              onChanged();
            }}
            onCancel={() => onSchedulingChange(false)}
          />
        </div>
      )}
      {error ? <p className="mt-2 text-xs text-destructive">{messageFor(error)}</p> : null}
      {activities.length > 0 ? (
        <ul className="mt-1 divide-y divide-border">
          {activities.map((a) => (
            <ActivityRow key={a.id} activity={a} onChanged={onChanged} />
          ))}
        </ul>
      ) : null}
    </section>
  );
}
