"use client";

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { AlertTriangle, Loader2, UserRoundPlus } from "lucide-react";

import {
  CANDIDATE_STATUS_LABELS,
  PLAN_TASK_STATE_LABELS,
  getPlanProgress,
  getReplacementCandidates,
  replaceOnPlanTask,
  type PlanProgressRow,
  type PlanTaskState,
} from "@/lib/facility-planner";
import { queryKeys } from "@/lib/query-keys";

import { Modal } from "@/components/shared/Modal";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { useSettings } from "@/context/settings-context";

import { formErrorFrom } from "@/lib/api-errors";
import { toast } from "@/lib/toast";
import { cn } from "@/lib/utils";

import { BUTTON_SECONDARY, BUTTON_SMALL, Pill, inputCls } from "./parts";

// How the applied plan is going (phase 4): every planned task's state and
// people, what needs attention (missed, couldn't do, declined), and replacing
// someone who declined with a person who could take the task. The staff check
// flags people on upcoming tasks who are now on leave, no longer trained, or
// booked elsewhere; Replace fixes those too.

const STATE_TONES = {
  planned: "slate",
  started: "blue",
  done: "emerald",
  not_done: "amber",
  missed: "red",
} as const;
const ANSWER_LABELS: Record<string, string> = {
  needs_action: "not answered",
  accepted: "accepted",
  declined: "declined",
  tentative: "maybe",
};
type Filter = "attention" | "all" | PlanTaskState;

export function ProgressPanel({ reservationId, editable }: { reservationId: string; editable: boolean }) {
  const { formatDateTime } = useSettings();
  const [filter, setFilter] = useState<Filter>("attention");
  const [q, setQ] = useState("");
  const [replacing, setReplacing] = useState<{ row: PlanProgressRow; userId: string; name: string } | null>(null);
  const { data, isLoading, error } = useQuery({
    queryKey: queryKeys.facility.plan.progress(reservationId),
    queryFn: () => getPlanProgress(reservationId),
    staleTime: 0,
  });
  const open = (r: PlanProgressRow) => ["planned", "started", "missed"].includes(r.state);
  const hasProblem = (p: PlanProgressRow["people"][number]) => p.issues.some((i) => i.severity === "problem");
  const needsAttention = (r: PlanProgressRow) =>
    r.state === "missed" ||
    r.state === "not_done" ||
    (open(r) && r.people.some((p) => p.status === "declined" || p.issues.length > 0));
  const t = q.trim().toLowerCase();
  const rows = (data?.tasks ?? []).filter(
    (r) =>
      (filter === "all" ? true : filter === "attention" ? needsAttention(r) : r.state === filter) &&
      (!t || `${r.title} ${r.people.map((p) => p.name).join(" ")}`.toLowerCase().includes(t)),
  );
  const c = data?.counts;

  return (
    <div className="flex flex-col gap-3">
      {error ? <p className="text-sm text-destructive">{formErrorFrom(error, "Couldn't load the progress.")}</p> : null}
      {c ? (
        <div className="flex flex-wrap gap-2 text-xs">
          {(Object.keys(PLAN_TASK_STATE_LABELS) as PlanTaskState[]).map((k) => (
            <Pill key={k} tone={STATE_TONES[k]}>
              {PLAN_TASK_STATE_LABELS[k]}: {c[k] ?? 0}
            </Pill>
          ))}
          <Pill tone={c.declined ? "amber" : "slate"}>Declined, to replace: {c.declined ?? 0}</Pill>
          <Pill tone={c.staff ? "red" : "slate"} title="People on upcoming tasks now on leave, untrained, or booked elsewhere">
            Staff problems: {c.staff ?? 0}
          </Pill>
        </div>
      ) : null}
      <div className="flex flex-wrap items-center gap-3">
        <div className="flex flex-wrap items-center gap-1 rounded-lg border border-border bg-muted/40 p-1">
          {(
            [
              ["attention", "Needs attention"],
              ["all", "All"],
              ...(Object.entries(PLAN_TASK_STATE_LABELS) as [PlanTaskState, string][]),
            ] as [Filter, string][]
          ).map(([value, label]) => (
            <button
              key={value}
              type="button"
              onClick={() => setFilter(value)}
              className={cn(
                "rounded-md px-3 py-1 text-xs font-medium transition-colors",
                filter === value ? "bg-card text-foreground shadow-sm" : "text-muted-foreground hover:text-foreground",
              )}
            >
              {label}
            </button>
          ))}
        </div>
        <input
          type="text"
          aria-label="Search tasks and people"
          placeholder="Search tasks or people"
          maxLength={100}
          value={q}
          onChange={(e) => setQ(e.target.value)}
          className={cn(inputCls, "w-64 max-w-full text-xs")}
        />
      </div>
      <div className="max-h-[560px] overflow-auto rounded-xl border border-border bg-card">
        <table className="w-full min-w-[820px] text-sm">
          <thead className="sticky top-0 bg-card">
            <tr className="border-b border-border bg-muted/30">
              {["When", "Task", "State", "People"].map((h) => (
                <th key={h} className="px-3 py-2 text-left text-xs font-medium text-muted-foreground uppercase tracking-wide">
                  {h}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {isLoading
              ? Array.from({ length: 4 }).map((_, i) => (
                  <tr key={i} className="border-b border-border animate-pulse">
                    <td className="px-3 py-3" colSpan={4}>
                      <div className="h-3 w-64 rounded bg-muted" />
                    </td>
                  </tr>
                ))
              : rows.map((r) => (
                  <tr key={r.task_id} className="border-b border-border last:border-0 align-top">
                    <td className="px-3 py-2 whitespace-nowrap">{formatDateTime(r.start)}</td>
                    <td className="px-3 py-2 max-w-[300px]">
                      <div className="truncate" title={r.title}>
                        {r.title}
                      </div>
                    </td>
                    <td className="px-3 py-2">
                      <Pill tone={STATE_TONES[r.state]}>{r.state_label}</Pill>
                      {r.progress_reason ? (
                        <div className="mt-1 text-xs text-muted-foreground">
                          {r.progress_reason}
                          {r.progress_note ? `: ${r.progress_note}` : ""}
                        </div>
                      ) : null}
                      {r.state === "missed" ? (
                        <div className="mt-1 text-xs text-muted-foreground">Due by {formatDateTime(r.due_by)}</div>
                      ) : null}
                    </td>
                    <td className="px-3 py-2">
                      {r.people.length === 0 ? <span className="text-xs text-muted-foreground">Nobody on it</span> : null}
                      <div className="flex flex-col gap-1">
                        {r.people.map((p) => (
                          <div key={p.user_id} className="flex flex-wrap items-center gap-1.5">
                            <span className="truncate max-w-[180px]" title={p.name}>
                              {p.name}
                            </span>
                            <span
                              className={cn(
                                "text-xs",
                                p.status === "declined" ? "text-destructive" : "text-muted-foreground",
                              )}
                            >
                              {ANSWER_LABELS[p.status] ?? p.status}
                              {p.reason ? `: ${p.reason}` : ""}
                              {p.note ? ` (${p.note})` : ""}
                            </span>
                            {(p.status === "declined" || hasProblem(p)) && open(r) ? (
                              <PermissionGate appId="facility" action="plan">
                                <button
                                  type="button"
                                  className={BUTTON_SMALL}
                                  disabled={!editable}
                                  title={!editable ? "The reservation is done or cancelled." : "Find someone to take this"}
                                  onClick={() => setReplacing({ row: r, userId: p.user_id, name: p.name })}
                                >
                                  <UserRoundPlus className="inline size-3.5" /> Replace
                                </button>
                              </PermissionGate>
                            ) : null}
                            {p.issues.length ? (
                              <ul className="basis-full flex flex-col gap-0.5">
                                {p.issues.map((i) => (
                                  <li
                                    key={`${i.kind}-${i.message}`}
                                    className={cn(
                                      "flex items-start gap-1 text-xs",
                                      i.severity === "problem" ? "text-destructive" : "text-amber-700 dark:text-amber-300",
                                    )}
                                  >
                                    <AlertTriangle className="mt-0.5 size-3 shrink-0" />
                                    {i.message}
                                  </li>
                                ))}
                              </ul>
                            ) : null}
                          </div>
                        ))}
                      </div>
                    </td>
                  </tr>
                ))}
            {!isLoading && rows.length === 0 ? (
              <tr>
                <td className="px-3 py-8 text-center text-sm text-muted-foreground" colSpan={4}>
                  {data?.tasks.length
                    ? filter === "attention"
                      ? "Nothing needs attention."
                      : "No task matches."
                    : "No plan has been applied yet."}
                </td>
              </tr>
            ) : null}
          </tbody>
        </table>
      </div>
      {replacing ? (
        <ReplaceDialog
          reservationId={reservationId}
          row={replacing.row}
          outUserId={replacing.userId}
          outName={replacing.name}
          onClose={() => setReplacing(null)}
        />
      ) : null}
    </div>
  );
}

function ReplaceDialog({
  reservationId,
  row,
  outUserId,
  outName,
  onClose,
}: {
  reservationId: string;
  row: PlanProgressRow;
  outUserId: string;
  outName: string;
  onClose: () => void;
}) {
  const qc = useQueryClient();
  const { formatDateTime } = useSettings();
  const [err, setErr] = useState<string | null>(null);
  const { data, isLoading, error } = useQuery({
    queryKey: queryKeys.facility.plan.replacements(reservationId, row.task_id),
    queryFn: () => getReplacementCandidates(reservationId, row.task_id),
    staleTime: 0,
  });
  const replace = useMutation({
    mutationFn: (inUserId: string) =>
      replaceOnPlanTask(reservationId, { task_id: row.task_id, out_user_id: outUserId, in_user_id: inUserId }),
    onSuccess: (progress) => {
      qc.setQueryData(queryKeys.facility.plan.progress(reservationId), progress);
      void qc.invalidateQueries({ queryKey: queryKeys.facility.plan.detail(reservationId) });
      toast("Replaced: they've been added to the calendar entry.");
      onClose();
    },
    onError: (e) => setErr(formErrorFrom(e, "Couldn't replace.")),
  });
  return (
    <Modal open onClose={onClose} title={`Replace ${outName}`} maxWidth="max-w-xl">
      <p className="text-sm">
        {row.title}, {formatDateTime(row.start)}. People who could take it come first.
      </p>
      <div className="mt-3 max-h-[50vh] overflow-auto rounded-lg border border-border">
        {isLoading ? (
          <p className="flex items-center gap-2 p-3 text-sm text-muted-foreground">
            <Loader2 className="size-4 animate-spin" /> Checking who is free…
          </p>
        ) : null}
        {error ? <p className="p-3 text-sm text-destructive">{formErrorFrom(error, "Couldn't load the people.")}</p> : null}
        <ul className="divide-y divide-border">
          {(data ?? []).map((c) => (
            <li key={c.user_id} className="flex items-center justify-between gap-3 px-3 py-2 text-sm">
              <div className="min-w-0">
                <div className="truncate">
                  {c.name}
                  {c.consultant ? <span className="ml-1 text-xs text-muted-foreground">(consultant)</span> : null}
                </div>
                <div className="text-xs text-muted-foreground">
                  {CANDIDATE_STATUS_LABELS[c.status]}
                  {c.reason ? `: ${c.reason}` : ""}
                </div>
              </div>
              <button
                type="button"
                className={BUTTON_SECONDARY}
                disabled={c.status !== "ok" || replace.isPending}
                title={c.status !== "ok" ? c.reason ?? "Can't take this task" : undefined}
                onClick={() => replace.mutate(c.user_id)}
              >
                Choose
              </button>
            </li>
          ))}
        </ul>
      </div>
      {err ? <p className="mt-2 text-sm text-destructive">{err}</p> : null}
      <div className="mt-4 flex justify-end">
        <button type="button" className={BUTTON_SECONDARY} onClick={onClose}>
          Cancel
        </button>
      </div>
    </Modal>
  );
}
