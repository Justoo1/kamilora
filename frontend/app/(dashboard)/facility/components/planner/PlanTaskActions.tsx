"use client";

import { useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";

import { Check, CircleCheck, CircleSlash, Loader2, Play, X } from "lucide-react";

import {
  PROGRESS_NOTE_MAX,
  RESPONSE_NOTE_MAX,
  recordPlanTaskProgress,
  respondToPlanTask,
  type PlanTaskStatus,
} from "@/lib/facility-planner";
import { queryKeys } from "@/lib/query-keys";

import { Modal } from "@/components/shared/Modal";
import { SearchableSelect } from "@/components/shared/SearchableSelect";
import { useSettings } from "@/context/settings-context";

import { fieldErrorsFrom, formErrorFrom, type FieldErrors } from "@/lib/api-errors";
import { toast } from "@/lib/toast";
import { cn } from "@/lib/utils";

import { BUTTON_PRIMARY, BUTTON_SECONDARY, Pill, inputCls } from "./parts";

// What the person on a planned study task can do with it (phase 4): accept,
// or decline saying why; mark it Started, Done or Couldn't do (with why). Used
// by My Tasks, the calendar pop-up and the study plan's Progress tab. Signed in
// as themselves, so no PIN (the room tablets that used one are left out).

const STATE_TONES = {
  planned: "slate",
  started: "blue",
  done: "emerald",
  not_done: "amber",
  missed: "red",
} as const;

const ANSWER_LABELS: Record<string, string> = {
  needs_action: "Not answered",
  accepted: "Accepted",
  declined: "Declined",
  tentative: "Maybe",
};

export function PlanTaskActions({
  status,
  onChange,
  compact = false,
}: {
  status: PlanTaskStatus;
  /** The task as the server returned it after a change. */
  onChange?: (s: PlanTaskStatus) => void;
  compact?: boolean;
}) {
  const qc = useQueryClient();
  const { formatDateTime } = useSettings();
  const [declining, setDeclining] = useState(false);
  const [notDone, setNotDone] = useState(false);
  const [err, setErr] = useState<string | null>(null);

  function changed(s: PlanTaskStatus, message: string) {
    setErr(null);
    qc.setQueryData(queryKeys.facility.planTask(s.task_id), s);
    if (s.event_id) qc.setQueryData(queryKeys.facility.planTaskForEvent(s.event_id), s);
    void qc.invalidateQueries({ queryKey: queryKeys.facility.myTodayTasksAll() });
    void qc.invalidateQueries({ queryKey: queryKeys.facility.plan.progress(s.reservation_id) });
    onChange?.(s);
    toast(message);
  }

  const accept = useMutation({
    mutationFn: () => respondToPlanTask(status.task_id, { answer: "accepted" }),
    onSuccess: (s) => changed(s, "Accepted"),
    onError: (e) => setErr(formErrorFrom(e, "Couldn't save your answer.")),
  });
  const progress = useMutation({
    mutationFn: (action: "started" | "done") => recordPlanTaskProgress(status.task_id, { action }),
    onSuccess: (s, action) => changed(s, action === "done" ? "Marked done" : "Marked started"),
    onError: (e) => setErr(formErrorFrom(e, "Couldn't record that.")),
  });
  const busy = accept.isPending || progress.isPending;

  return (
    <div className={cn("flex flex-col gap-2", compact ? "text-xs" : "text-sm")}>
      <div className="flex flex-wrap items-center gap-2">
        <Pill tone={STATE_TONES[status.state]}>{status.state_label}</Pill>
        {status.my_status ? (
          <span className="text-xs text-muted-foreground">
            Your answer: {ANSWER_LABELS[status.my_status] ?? status.my_status}
            {status.my_reason ? ` (${status.my_reason.label}${status.my_reason.note ? `: ${status.my_reason.note}` : ""})` : ""}
          </span>
        ) : null}
      </div>

      {status.can_respond && status.my_status !== "declined" ? (
        <div className="flex flex-wrap gap-2">
          {status.my_status !== "accepted" ? (
            <button type="button" className={BUTTON_SECONDARY} disabled={busy} onClick={() => accept.mutate()}>
              <Check className="size-3.5" /> Accept
            </button>
          ) : null}
          <button
            type="button"
            className={cn(BUTTON_SECONDARY, "border-destructive/40 text-destructive hover:bg-destructive/5")}
            disabled={busy}
            onClick={() => setDeclining(true)}
          >
            <X className="size-3.5" /> {status.my_status === "accepted" ? "Can't do this task" : "Decline"}
          </button>
        </div>
      ) : null}

      {status.can_record ? (
        <div className="flex flex-wrap gap-2">
          {status.state !== "started" ? (
            <button type="button" className={BUTTON_SECONDARY} disabled={busy} onClick={() => progress.mutate("started")}>
              <Play className="size-3.5" /> Started
            </button>
          ) : null}
          <button type="button" className={BUTTON_PRIMARY} disabled={busy} onClick={() => progress.mutate("done")}>
            {progress.isPending ? <Loader2 className="size-3.5 animate-spin" /> : <CircleCheck className="size-3.5" />}
            Done
          </button>
          <button type="button" className={BUTTON_SECONDARY} disabled={busy} onClick={() => setNotDone(true)}>
            <CircleSlash className="size-3.5" /> Couldn&apos;t do
          </button>
        </div>
      ) : null}

      {err ? <p className="text-xs text-destructive">{err}</p> : null}

      {status.checkins.length && !compact ? (
        <ul className="flex flex-col gap-0.5 text-xs text-muted-foreground">
          {status.checkins.map((c) => (
            <li key={c.id}>
              {formatDateTime(c.at)}: {c.action_label} by {c.name}
              {c.reason_label ? `: ${c.reason_label}` : ""}
              {c.note ? ` (${c.note})` : ""}
              {c.recorded_by ? `, recorded by ${c.recorded_by}` : ""}
              {!c.assigned ? " (not on this task)" : ""}
            </li>
          ))}
        </ul>
      ) : null}

      {declining ? (
        <ReasonDialog
          title="Why can't you do this task?"
          reasons={status.decline_reasons}
          noteMax={RESPONSE_NOTE_MAX}
          confirm="Decline"
          onCancel={() => setDeclining(false)}
          submit={(reason, note) => respondToPlanTask(status.task_id, { answer: "declined", reason, note })}
          onDone={(s) => {
            setDeclining(false);
            changed(s, "Declined. The planner will find someone else.");
          }}
        />
      ) : null}
      {notDone ? (
        <ReasonDialog
          title="Why couldn't it be done?"
          reasons={status.not_done_reasons}
          noteMax={PROGRESS_NOTE_MAX}
          confirm="Record"
          onCancel={() => setNotDone(false)}
          submit={(reason, note) => recordPlanTaskProgress(status.task_id, { action: "not_done", reason, note })}
          onDone={(s) => {
            setNotDone(false);
            changed(s, "Recorded as couldn't do");
          }}
        />
      ) : null}
    </div>
  );
}

function ReasonDialog({
  title,
  reasons,
  noteMax,
  confirm,
  onCancel,
  submit,
  onDone,
}: {
  title: string;
  reasons: { code: string; label: string }[];
  noteMax: number;
  confirm: string;
  onCancel: () => void;
  submit: (reason: string, note?: string) => Promise<PlanTaskStatus>;
  onDone: (s: PlanTaskStatus) => void;
}) {
  const [reason, setReason] = useState("");
  const [note, setNote] = useState("");
  const [errors, setErrors] = useState<FieldErrors>({});
  const [formError, setFormError] = useState<string | null>(null);
  const send = useMutation({
    mutationFn: () => submit(reason, note.trim() || undefined),
    onSuccess: onDone,
    onError: (e) => {
      const f = fieldErrorsFrom(e);
      setErrors(f);
      setFormError(Object.keys(f).length ? null : formErrorFrom(e, "Couldn't save."));
    },
  });
  function go() {
    const next: FieldErrors = {};
    if (!reason) next.reason = "Choose a reason.";
    if (reason === "other" && !note.trim()) next.note = "Say briefly why.";
    setErrors(next);
    if (!Object.keys(next).length) send.mutate();
  }
  return (
    <Modal open onClose={onCancel} title={title}>
      <div className="flex flex-col gap-3">
        <div className="flex flex-col gap-1 text-xs font-medium text-muted-foreground">
          Reason
          <SearchableSelect
            value={reason}
            onChange={(v) => {
              setReason(v);
              setErrors({ ...errors, reason: "" });
            }}
            options={reasons.map((r) => ({ value: r.code, label: r.label }))}
            placeholder="Choose a reason"
          />
          {errors.reason ? <span className="text-destructive">{errors.reason}</span> : null}
        </div>
        <label className="flex flex-col gap-1 text-xs font-medium text-muted-foreground">
          Note {reason === "other" ? "(required)" : "(optional)"}
          <textarea
            rows={3}
            maxLength={noteMax}
            className={cn(inputCls, "w-full")}
            value={note}
            onChange={(e) => {
              setNote(e.target.value);
              setErrors({ ...errors, note: "" });
            }}
          />
          {errors.note ? <span className="text-destructive">{errors.note}</span> : null}
        </label>
        {formError ? <p className="text-sm text-destructive">{formError}</p> : null}
      </div>
      <div className="mt-5 flex justify-end gap-2">
        <button type="button" className={BUTTON_SECONDARY} onClick={onCancel}>
          Cancel
        </button>
        <button type="button" className={BUTTON_PRIMARY} disabled={send.isPending} onClick={go}>
          {send.isPending ? <Loader2 className="size-3.5 animate-spin" /> : null}
          {confirm}
        </button>
      </div>
    </Modal>
  );
}
