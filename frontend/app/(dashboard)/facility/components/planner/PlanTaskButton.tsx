"use client";

import { useState } from "react";
import { useQuery } from "@tanstack/react-query";

import { ClipboardCheck, Loader2 } from "lucide-react";

import type { TodayTaskItem } from "@/lib/facility";
import { PLAN_TASK_STATE_LABELS, getPlanTaskStatus } from "@/lib/facility-planner";
import { queryKeys } from "@/lib/query-keys";

import { Modal } from "@/components/shared/Modal";

import { formErrorFrom } from "@/lib/api-errors";

import { BUTTON_SECONDARY, Pill } from "./parts";
import { PlanTaskActions } from "./PlanTaskActions";

// My Tasks' control for a study-planner task (phase 4): its state and your
// answer at a glance, and a dialog to accept / decline and record the work.

const ANSWER_LABELS: Record<string, string> = {
  needs_action: "Please answer",
  accepted: "Accepted",
  declined: "Declined",
  tentative: "Maybe",
};

export function PlanTaskButton({ task }: { task: TodayTaskItem }) {
  const [open, setOpen] = useState(false);
  const state = task.plan_state ?? "planned";
  return (
    <span className="inline-flex flex-wrap items-center gap-1.5">
      <Pill tone={state === "done" ? "emerald" : state === "missed" ? "red" : state === "not_done" ? "amber" : "slate"}>
        {PLAN_TASK_STATE_LABELS[state]}
      </Pill>
      {task.my_response ? (
        <Pill tone={task.my_response === "needs_action" ? "amber" : "slate"}>
          {ANSWER_LABELS[task.my_response] ?? task.my_response}
        </Pill>
      ) : null}
      <button type="button" className={BUTTON_SECONDARY} onClick={() => setOpen(true)}>
        <ClipboardCheck className="size-3.5" /> Answer / record
      </button>
      {open ? <PlanTaskDialog taskId={task.id} title={task.task_type_name} onClose={() => setOpen(false)} /> : null}
    </span>
  );
}

function PlanTaskDialog({ taskId, title, onClose }: { taskId: string; title: string; onClose: () => void }) {
  const { data, isLoading, error } = useQuery({
    queryKey: queryKeys.facility.planTask(taskId),
    queryFn: () => getPlanTaskStatus(taskId),
    staleTime: 0,
  });
  return (
    <Modal open onClose={onClose} title={title || "Study task"}>
      {isLoading ? (
        <p className="flex items-center gap-2 text-sm text-muted-foreground">
          <Loader2 className="size-4 animate-spin" /> Loading…
        </p>
      ) : null}
      {error ? <p className="text-sm text-destructive">{formErrorFrom(error, "Couldn't load the task.")}</p> : null}
      {data ? <PlanTaskActions status={data} /> : null}
    </Modal>
  );
}
