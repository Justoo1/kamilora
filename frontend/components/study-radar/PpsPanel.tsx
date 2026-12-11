"use client";

/**
 * Provantis Program Setup: what in-life work runs, how often, on whom.
 *
 * Three things this screen does that the legacy one could not:
 *
 *  - **It says what a frequency means.** The number's meaning depends on the
 *    mode, and the legacy UI communicated that in a computed help string with
 *    nothing enforcing it. Here the help text changes with the mode and the
 *    server validates against it.
 *  - **It shows the resourcing cost.** `time_required_per_animal` existed in the
 *    legacy model and nothing ever read it; the weekly technician-minutes are
 *    the reason anybody records it.
 *  - **It shows who confirmed, and when.** The legacy confirmation was a bare
 *    boolean — it recorded that somebody agreed without recording who.
 */

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertCircle, CalendarClock, Check, Lock, Plus, Trash2 } from "lucide-react";
import { Modal } from "@/components/shared/Modal";
import { SignatureConfirmDialog } from "@/components/shared/SignatureConfirmDialog";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { ApiError } from "@/lib/api-client";
import { queryKeys } from "@/lib/query-keys";
import {
  FREQUENCY_HELP,
  confirmPps,
  createPpsLine,
  deletePpsLine,
  fetchAnimalGroups,
  fetchPpsLines,
  fetchPpsPrograms,
  fetchPpsWorkload,
  fetchReferenceValues,
  withdrawPpsConfirmation,
  type FrequencyMode,
  type Study,
} from "@/lib/study-radar";
import { useAppPermissions } from "@/lib/use-app-permissions";
import { cn } from "@/lib/utils";

function messageFor(err: unknown): string {
  if (err instanceof ApiError) return err.message;
  if (err instanceof Error) return err.message;
  return "Something went wrong. Please try again.";
}

const MODES: { value: FrequencyMode; label: string }[] = [
  { value: "daily", label: "Daily" },
  { value: "weekly", label: "Weekly" },
  { value: "study_days", label: "Specific study days" },
];

/** Minutes as something a person reads at a glance. */
function asHours(minutes: string): string {
  const value = Number(minutes);
  if (!Number.isFinite(value) || value === 0) return "0h";
  const hours = Math.floor(value / 60);
  const rest = Math.round(value % 60);
  return hours > 0 ? `${hours}h ${rest}m` : `${rest}m`;
}

function ErrorBox({ error }: { error: unknown }) {
  if (error == null) return null;
  return (
    <div className="flex items-start gap-2 rounded-md border border-destructive/40 bg-destructive/10 p-3 text-sm text-destructive">
      <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" />
      <span>{messageFor(error)}</span>
    </div>
  );
}

function LineDialog({
  studyId,
  pending,
  error,
  onCancel,
  onSubmit,
}: {
  studyId: string;
  pending: boolean;
  error: unknown;
  onCancel: () => void;
  onSubmit: (data: {
    program_id: string;
    frequency_mode: FrequencyMode;
    frequencies: number[];
    time_slot_ids: string[];
    animal_group_ids: string[];
  }) => void;
}) {
  const { data: programs = [] } = useQuery({
    queryKey: queryKeys.studyRadar.ppsPrograms({}),
    queryFn: () => fetchPpsPrograms(),
  });
  const { data: slots = [] } = useQuery({
    queryKey: queryKeys.studyRadar.config.referenceValues("pps_time_slot"),
    queryFn: () => fetchReferenceValues({ domain: "pps_time_slot" }),
  });
  const { data: groups = [] } = useQuery({
    queryKey: queryKeys.studyRadar.animalGroups(studyId),
    queryFn: () => fetchAnimalGroups(studyId),
  });

  const [programId, setProgramId] = useState("");
  const [mode, setMode] = useState<FrequencyMode>("daily");
  const [frequencies, setFrequencies] = useState("");
  const [slotIds, setSlotIds] = useState<string[]>([]);
  const [groupIds, setGroupIds] = useState<string[]>([]);

  const parsed = frequencies
    .split(/[\s,]+/)
    .filter(Boolean)
    .map(Number)
    .filter((n) => Number.isInteger(n));

  const ready =
    programId !== "" &&
    parsed.length > 0 &&
    slotIds.length > 0 &&
    groupIds.length > 0;

  function toggle(list: string[], setter: (v: string[]) => void, id: string) {
    setter(list.includes(id) ? list.filter((x) => x !== id) : [...list, id]);
  }

  return (
    <Modal open onClose={onCancel} title="Schedule a programme" maxWidth="max-w-lg">
      <form
        className="space-y-4"
        onSubmit={(e) => {
          e.preventDefault();
          if (!ready || pending) return;
          onSubmit({
            program_id: programId,
            frequency_mode: mode,
            frequencies: parsed,
            time_slot_ids: slotIds,
            animal_group_ids: groupIds,
          });
        }}
      >
        <div className="space-y-1.5">
          <label
            htmlFor="sr-pps-program"
            className="text-xs font-medium text-muted-foreground"
          >
            Programme <span className="text-destructive">*</span>
          </label>
          <select
            id="sr-pps-program"
            value={programId}
            onChange={(e) => setProgramId(e.target.value)}
            className="h-9 w-full rounded-md border border-border bg-background px-2 text-sm"
          >
            <option value="">Choose…</option>
            {programs.map((program) => (
              <option key={program.id} value={program.id}>
                {program.name}
              </option>
            ))}
          </select>
        </div>

        <div className="space-y-1.5">
          <label
            htmlFor="sr-pps-mode"
            className="text-xs font-medium text-muted-foreground"
          >
            Frequency mode <span className="text-destructive">*</span>
          </label>
          <select
            id="sr-pps-mode"
            value={mode}
            onChange={(e) => setMode(e.target.value as FrequencyMode)}
            className="h-9 w-full rounded-md border border-border bg-background px-2 text-sm"
          >
            {MODES.map((option) => (
              <option key={option.value} value={option.value}>
                {option.label}
              </option>
            ))}
          </select>
        </div>

        <div className="space-y-1.5">
          <label
            htmlFor="sr-pps-frequencies"
            className="text-xs font-medium text-muted-foreground"
          >
            Frequency <span className="text-destructive">*</span>
          </label>
          <Input
            id="sr-pps-frequencies"
            value={frequencies}
            onChange={(e) => setFrequencies(e.target.value)}
            placeholder={mode === "daily" ? "2" : "1, 3, 5"}
            className="h-9"
          />
          {/* The rule, shown rather than implied. The legacy UI said the same
              thing in a tooltip and nothing enforced it. */}
          <p className="text-xs text-muted-foreground">{FREQUENCY_HELP[mode]}</p>
        </div>

        <fieldset className="space-y-1.5">
          <legend className="text-xs font-medium text-muted-foreground">
            Time slots <span className="text-destructive">*</span>
          </legend>
          <div className="flex flex-wrap gap-3">
            {slots.map((slot) => (
              <label key={slot.id} className="flex items-center gap-1.5 text-sm">
                <input
                  type="checkbox"
                  checked={slotIds.includes(slot.id)}
                  onChange={() => toggle(slotIds, setSlotIds, slot.id)}
                />
                {slot.label}
              </label>
            ))}
            {slots.length === 0 && (
              <p className="text-xs text-muted-foreground">
                No time slots configured yet.
              </p>
            )}
          </div>
        </fieldset>

        <fieldset className="space-y-1.5">
          <legend className="text-xs font-medium text-muted-foreground">
            Animal groups <span className="text-destructive">*</span>
          </legend>
          <div className="flex flex-wrap gap-3">
            {groups.map((group) => (
              <label key={group.id} className="flex items-center gap-1.5 text-sm">
                <input
                  type="checkbox"
                  checked={groupIds.includes(group.id)}
                  onChange={() => toggle(groupIds, setGroupIds, group.id)}
                />
                {group.name} ({group.male_count + group.female_count})
              </label>
            ))}
            {groups.length === 0 && (
              <p className="text-xs text-muted-foreground">
                This study has no animal groups yet.
              </p>
            )}
          </div>
        </fieldset>

        <ErrorBox error={error} />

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
            {pending ? "Saving…" : "Add to programme"}
          </Button>
        </div>
      </form>
    </Modal>
  );
}

export function PpsPanel({ study }: { study: Study }) {
  const queryClient = useQueryClient();
  const permissions = useAppPermissions("study_radar");
  const [adding, setAdding] = useState(false);
  const [confirming, setConfirming] = useState<"sc" | "sd" | null>(null);
  const [banner, setBanner] = useState<string | null>(null);

  const { data: lines = [], isLoading } = useQuery({
    queryKey: queryKeys.studyRadar.ppsLines(study.id),
    queryFn: () => fetchPpsLines(study.id),
  });
  const { data: workload } = useQuery({
    queryKey: queryKeys.studyRadar.ppsWorkload(study.id),
    queryFn: () => fetchPpsWorkload(study.id),
  });
  const { data: programs = [] } = useQuery({
    queryKey: queryKeys.studyRadar.ppsPrograms({}),
    queryFn: () => fetchPpsPrograms(),
  });

  const programName = (id: string) =>
    programs.find((p) => p.id === id)?.name ?? "Unknown programme";

  function invalidate() {
    for (const key of [
      queryKeys.studyRadar.ppsLines(study.id),
      queryKeys.studyRadar.ppsWorkload(study.id),
      queryKeys.studyRadar.studies.detail(study.id),
    ]) {
      queryClient.invalidateQueries({ queryKey: key });
    }
  }

  const create = useMutation({
    mutationFn: (data: Parameters<typeof createPpsLine>[1]) =>
      createPpsLine(study.id, data),
    onSuccess: () => {
      setAdding(false);
      invalidate();
    },
  });

  const remove = useMutation({
    mutationFn: deletePpsLine,
    onSuccess: invalidate,
    onError: (err) => setBanner(messageFor(err)),
  });

  const confirm = useMutation({
    mutationFn: ({
      role,
      data,
    }: {
      role: "sc" | "sd";
      data: { password: string; reason?: string };
    }) => confirmPps(study.id, role, data),
    onSuccess: () => {
      setConfirming(null);
      invalidate();
    },
  });

  const withdraw = useMutation({
    mutationFn: ({ role, reason }: { role: "sc" | "sd"; reason: string }) =>
      withdrawPpsConfirmation(study.id, role, reason),
    onSuccess: invalidate,
    onError: (err) => setBanner(messageFor(err)),
  });

  const schedule = study.schedule;
  const scConfirmed = Boolean(schedule?.is_pps_sc_confirmed);
  const sdConfirmed = Boolean(schedule?.is_pps_sd_confirmed);
  const locked = scConfirmed || sdConfirmed;

  const canOperate = permissions.has("manage_operations");
  const canSign = permissions.has("sign");

  if (isLoading) {
    return <p className="p-6 text-sm text-muted-foreground">Loading programme…</p>;
  }

  return (
    <div className="space-y-6 p-6">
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

      {/* ── Resourcing ────────────────────────────────────────────────────── */}
      {workload && lines.length > 0 && (
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
          <div className="rounded-md border border-border bg-card p-3">
            <p className="text-xs font-medium text-muted-foreground">
              Technician time per week
            </p>
            <p className="mt-1 text-lg font-semibold tabular-nums text-foreground">
              {asHours(workload.minutes_per_week)}
            </p>
          </div>
          <div className="rounded-md border border-border bg-card p-3">
            <p className="text-xs font-medium text-muted-foreground">
              Programmes scheduled
            </p>
            <p className="mt-1 text-lg font-semibold tabular-nums text-foreground">
              {lines.length}
            </p>
          </div>
          {workload.study_day_lines > 0 && (
            <div className="rounded-md border border-border bg-card p-3">
              <p className="text-xs font-medium text-muted-foreground">
                On specific study days
              </p>
              <p className="mt-1 text-lg font-semibold tabular-nums text-foreground">
                {workload.study_day_lines}
              </p>
              {/* Said explicitly: folding these into the weekly figure would put
                  an invented number into a staffing decision. */}
              <p className="mt-0.5 text-xs text-muted-foreground">
                Not counted in the weekly figure — they do not repeat weekly.
              </p>
            </div>
          )}
        </div>
      )}

      {/* ── Confirmations ─────────────────────────────────────────────────── */}
      <div className="flex flex-wrap items-center gap-3">
        {(["sc", "sd"] as const).map((role) => {
          const confirmed = role === "sc" ? scConfirmed : sdConfirmed;
          const who =
            role === "sc"
              ? schedule?.pps_sc_confirmed_at
              : schedule?.pps_sd_confirmed_at;
          const label =
            role === "sc" ? "Study Coordinator" : "Study Director";
          return (
            <div
              key={role}
              className={cn(
                "flex items-center gap-2 rounded-md border px-3 py-2 text-sm",
                confirmed
                  ? "border-emerald-500/30 bg-emerald-500/10 text-emerald-700 dark:text-emerald-400"
                  : "border-border bg-muted/40 text-muted-foreground",
              )}
            >
              {confirmed ? (
                <Check className="h-4 w-4 shrink-0" />
              ) : (
                <CalendarClock className="h-4 w-4 shrink-0" />
              )}
              <span>
                {label}:{" "}
                {confirmed ? (
                  <>confirmed {who ? new Date(who).toLocaleDateString() : ""}</>
                ) : (
                  "not confirmed"
                )}
              </span>
              {!confirmed && canSign && lines.length > 0 && (
                <Button
                  size="sm"
                  variant="ghost"
                  onClick={() => setConfirming(role)}
                >
                  Confirm
                </Button>
              )}
              {confirmed && canOperate && (
                <Button
                  size="sm"
                  variant="ghost"
                  disabled={withdraw.isPending}
                  onClick={() =>
                    withdraw.mutate({ role, reason: "No reason provided." })
                  }
                >
                  Withdraw
                </Button>
              )}
            </div>
          );
        })}
      </div>

      {locked && (
        <div className="flex items-start gap-2 rounded-md border border-amber-500/40 bg-amber-500/10 px-3 py-2 text-sm text-amber-700 dark:text-amber-300">
          <Lock className="mt-0.5 h-4 w-4 shrink-0" />
          <span>
            This programme has been confirmed, so it cannot be changed. Withdraw
            the confirmation first — editing underneath a signature would leave
            somebody attesting to work they never saw.
          </span>
        </div>
      )}

      {/* ── Lines ─────────────────────────────────────────────────────────── */}
      <div>
        <div className="mb-1 flex items-center justify-between gap-3">
          <h3 className="text-sm font-semibold text-foreground">Programme</h3>
          {canOperate && !locked && (
            <Button size="sm" variant="outline" onClick={() => setAdding(true)}>
              <Plus className="mr-1.5 h-3.5 w-3.5" />
              Schedule a programme
            </Button>
          )}
        </div>
        <div className="mb-4 border-b border-border" />

        {lines.length === 0 ? (
          <p className="text-sm text-muted-foreground">
            Nothing scheduled. A programme records what in-life work runs, how
            often, and on which animal groups.
          </p>
        ) : (
          <div className="overflow-x-auto rounded-md border border-border">
            <table className="w-full">
              <thead className="bg-muted/40">
                <tr className="border-b border-border">
                  {["Programme", "Mode", "Frequency", "Slots", "Groups", "Per week", ""].map(
                    (h, i) => (
                      <th
                        key={h || `spacer-${i}`}
                        scope="col"
                        className="px-3 py-2 text-left text-xs font-semibold text-muted-foreground"
                      >
                        {h}
                      </th>
                    ),
                  )}
                </tr>
              </thead>
              <tbody>
                {lines.map((line) => {
                  const cost = workload?.lines.find((l) => l.line_id === line.id);
                  return (
                    <tr
                      key={line.id}
                      className="border-b border-border last:border-0"
                    >
                      <td className="px-3 py-2 text-sm text-foreground">
                        {programName(line.program_id)}
                      </td>
                      <td className="px-3 py-2 text-sm text-muted-foreground">
                        {MODES.find((m) => m.value === line.frequency_mode)?.label}
                      </td>
                      <td className="px-3 py-2 text-sm tabular-nums text-foreground">
                        {line.frequencies.join(", ")}
                      </td>
                      <td className="px-3 py-2 text-sm tabular-nums text-muted-foreground">
                        {line.time_slot_ids.length}
                      </td>
                      <td className="px-3 py-2 text-sm tabular-nums text-muted-foreground">
                        {cost ? cost.animal_count : line.animal_group_ids.length}
                      </td>
                      <td className="px-3 py-2 text-sm tabular-nums text-foreground">
                        {cost ? asHours(cost.minutes_per_week) : "—"}
                      </td>
                      <td className="px-3 py-2">
                        <div className="flex justify-end">
                          {canOperate && !locked && (
                            <Button
                              size="sm"
                              variant="ghost"
                              disabled={remove.isPending}
                              onClick={() => remove.mutate(line.id)}
                            >
                              <Trash2 className="h-3 w-3 text-destructive" />
                              <span className="sr-only">Remove line</span>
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
      </div>

      {adding && (
        <LineDialog
          studyId={study.id}
          pending={create.isPending}
          error={create.error}
          onCancel={() => {
            create.reset();
            setAdding(false);
          }}
          onSubmit={(data) => create.mutate(data)}
        />
      )}

      {confirming && (
        <SignatureConfirmDialog
          key={confirming}
          title={
            confirming === "sc"
              ? "Confirm as Study Coordinator"
              : "Confirm as Study Director"
          }
          attestationText="You are attesting that this programme is what will be performed. Your name and the time are recorded with the signature — the programme cannot be edited underneath it afterwards."
          pending={confirm.isPending}
          error={confirm.error}
          onCancel={() => {
            confirm.reset();
            setConfirming(null);
          }}
          onSubmit={(data: { password: string; reason?: string }) =>
            confirm.mutate({ role: confirming, data })
          }
        />
      )}
    </div>
  );
}
