"use client";

/**
 * One excursion, and what was done about it.
 *
 * Acknowledging and resolving are deliberately different actions:
 *
 * - **Acknowledge** says "we know", which stops the reminders. That is the
 *   only part a person can honestly claim.
 * - **Resolve** is a fact about the room, and a threshold alarm closes itself
 *   when the reading returns inside its band. Only an offline alarm can be
 *   closed by hand — a logger returned to the vendor will never report again,
 *   so its alarm would otherwise stay open forever.
 */

import { useState } from "react";
import Link from "next/link";
import { useParams } from "next/navigation";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { AccessDenied } from "@/components/shared/AccessDenied";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { Chatter } from "@/components/shared/Chatter/Chatter";
import { RecordNotFound } from "@/components/shared/RecordNotFound";
import { RecordPager } from "@/components/shared/RecordPager";
import { useSettings } from "@/context/settings-context";
import { fieldErrorsFrom, formErrorFrom, isNotFound } from "@/lib/api-errors";
import { toast } from "@/lib/toast";
import {
  ErpTextarea,
  Field,
  GhostButton,
  PageHeader,
  PrimaryButton,
  StatusPill,
} from "@/components/erp";
import { queryKeys } from "@/lib/query-keys";
import {
  ALARM_PAGER_SCOPE,
  ALARM_SEVERITY_LABELS,
  ALARM_STATE_LABELS,
  MAX_LEN,
  fetchAlarmPagerPage,
  METRIC_LABELS,
  acknowledgeAlarm,
  fetchAlarm,
  resolveAlarm,
} from "@/lib/environmental";

function AlarmDetailInner() {
  const { id } = useParams<{ id: string }>();
  const queryClient = useQueryClient();
  const settings = useSettings();
  const [note, setNote] = useState("");
  // Bumped after every mutation so the History panel remounts and reloads
  // without a page refresh (CB-25).
  const [historyVersion, setHistoryVersion] = useState(0);

  /** Company time, company format (CB-04). "Not yet" rather than a dash. */
  const when = (iso: string | null, empty = "Not yet") =>
    iso ? settings.formatDateTime(iso) : empty;

  const {
    data: alarm,
    isLoading,
    error,
  } = useQuery({
    queryKey: queryKeys.environmental.alarms.detail(id),
    queryFn: () => fetchAlarm(id),
    staleTime: 0,
    // A 404 will not fix itself — show "not found" at once (CB-23).
    retry: (count, err) => !isNotFound(err) && count < 2,
  });

  const invalidate = () => {
    setHistoryVersion((v) => v + 1);
    queryClient.invalidateQueries({
      queryKey: queryKeys.environmental.alarms.detail(id),
    });
    queryClient.invalidateQueries({ queryKey: queryKeys.environmental.alarms.all() });
    queryClient.invalidateQueries({ queryKey: queryKeys.environmental.dashboard() });
  };

  const ackMutation = useMutation({
    mutationFn: () => acknowledgeAlarm(id, note.trim() || undefined),
    onSuccess: () => {
      setNote("");
      toast("Alarm acknowledged");
      invalidate();
    },
  });

  const resolveMutation = useMutation({
    mutationFn: () => resolveAlarm(id, note.trim() || undefined),
    onSuccess: () => {
      setNote("");
      toast("Alarm closed");
      invalidate();
    },
  });

  if (isNotFound(error)) {
    return (
      <RecordNotFound
        listHref="/environmental/alarms"
        listLabel="Alarms"
        what="alarm"
      />
    );
  }

  if (error && !alarm) {
    return (
      <div className="p-6 text-sm text-destructive">
        {formErrorFrom(error, "Couldn't load this alarm.")}
      </div>
    );
  }

  if (isLoading || !alarm) {
    return (
      <div className="p-6">
        <div className="h-8 w-64 animate-pulse rounded bg-muted/40" />
      </div>
    );
  }

  const isOffline = alarm.kind === "device_offline";
  const unit = alarm.unit ?? "";
  const mutationError = ackMutation.error ?? resolveMutation.error;

  const title = isOffline
    ? `Logger offline — ${alarm.room_name ?? alarm.device_serial ?? "Unknown"}`
    : `${METRIC_LABELS[alarm.metric]} ${
        alarm.kind === "above_max" ? "high" : "low"
      } — ${alarm.room_name ?? alarm.device_serial ?? "Unknown"}`;

  return (
    <div className="flex h-full flex-col">
      <PageHeader
        crumbs={[
          { label: "Environmental", href: "/environmental" },
          { label: "Alarms", href: "/environmental/alarms" },
        ]}
        title={title}
        status={
          <StatusPill
            tone={
              alarm.state === "resolved"
                ? "good"
                : alarm.state === "acknowledged"
                  ? "info"
                  : "warn"
            }
          >
            {ALARM_STATE_LABELS[alarm.state]}
          </StatusPill>
        }
        actions={
          <div className="flex flex-wrap items-center gap-2">
            <Link href={`/environmental/devices/${alarm.device_id}`}>
              <GhostButton>View logger</GhostButton>
            </Link>
            <RecordPager
              scope={ALARM_PAGER_SCOPE}
              id={id}
              fetchPage={fetchAlarmPagerPage}
              hrefFor={(alarmId) => `/environmental/alarms/${alarmId}`}
              className="ml-1"
            />
          </div>
        }
      />

      <div className="flex-1 overflow-y-auto p-6">
        <div className="grid gap-6 lg:grid-cols-2">
          <div className="rounded-xl border border-border bg-card shadow-sm">
            <div className="rounded-t-xl border-b border-border px-5 py-3">
              <h2 className="text-sm font-semibold text-foreground">What happened</h2>
            </div>
            <dl className="divide-y divide-border text-sm">
              {[
                // first_breach_at is earlier than opened_at by the debounce:
                // a breach has to persist before it counts as an excursion.
                [
                  isOffline ? "Last reading before silence" : "First breaching reading",
                  when(alarm.first_breach_at),
                ],
                ["Alarm opened", when(alarm.opened_at)],
                ["Resolved", when(alarm.resolved_at, "Still open")],
                ["Severity", ALARM_SEVERITY_LABELS[alarm.severity]],
                ...(isOffline
                  ? []
                  : ([
                      [
                        "Limits in force",
                        alarm.threshold_min !== null && alarm.threshold_max !== null
                          ? `${alarm.threshold_min} to ${alarm.threshold_max} ${unit}`
                          : alarm.threshold_max !== null
                            ? `At most ${alarm.threshold_max} ${unit}`
                            : `At least ${alarm.threshold_min ?? 0} ${unit}`,
                      ],
                      ["Reading that opened it", `${alarm.trigger_value.toFixed(2)} ${unit}`],
                      ["Worst reading", `${alarm.peak_value.toFixed(2)} ${unit}`],
                      ["Readings in breach", String(alarm.reading_count)],
                    ] as [string, string][])),
              ].map(([label, value]) => (
                <div key={label} className="flex justify-between gap-4 px-5 py-2.5">
                  <dt className="text-muted-foreground">{label}</dt>
                  <dd className="text-right font-mono tabular-nums text-foreground">
                    {value}
                  </dd>
                </div>
              ))}
            </dl>
            {!isOffline && (
              <p className="border-t border-border px-5 py-3 text-xs text-muted-foreground">
                The limits above are a snapshot taken when this alarm opened.
                Editing the threshold now will not change what this record means.
              </p>
            )}
          </div>

          <div className="rounded-xl border border-border bg-card shadow-sm">
            <div className="rounded-t-xl border-b border-border px-5 py-3">
              <h2 className="text-sm font-semibold text-foreground">Response</h2>
            </div>
            <dl className="divide-y divide-border text-sm">
              {[
                ["Acknowledged", when(alarm.acknowledged_at)],
                ["Acknowledged by", alarm.acknowledged_by_name ?? "Nobody yet"],
                ["People notified", String(alarm.notification_count)],
                ["Last reminder", when(alarm.last_notified_at, "None sent")],
              ].map(([label, value]) => (
                <div key={label} className="flex justify-between px-5 py-2.5">
                  <dt className="text-muted-foreground">{label}</dt>
                  <dd className="font-mono tabular-nums text-foreground">{value}</dd>
                </div>
              ))}
            </dl>

            {alarm.acknowledgement_note && (
              <div className="border-t border-border px-5 py-3">
                <p className="text-xs text-muted-foreground">Note</p>
                <p className="mt-1 text-sm text-foreground">
                  {alarm.acknowledgement_note}
                </p>
              </div>
            )}

            {alarm.state !== "resolved" && (
              <PermissionGate appId="environmental" action="alarm_acknowledge">
                <div className="border-t border-border px-5 py-4">
                  <Field
                    label="Note"
                    help={
                      alarm.state === "open"
                        ? "Acknowledging stops the reminders. The alarm stays open until the reading comes back inside its band."
                        : "Already acknowledged."
                    }
                  >
                    <ErpTextarea
                      rows={2}
                      maxLength={MAX_LEN.note}
                      value={note}
                      onChange={(e) => setNote(e.target.value)}
                      placeholder="What was done, or who was told"
                    />
                  </Field>

                  <div className="mt-3 flex items-center gap-2">
                    {alarm.state === "open" && (
                      <PrimaryButton
                        onClick={() => ackMutation.mutate()}
                        disabled={ackMutation.isPending}
                      >
                        {ackMutation.isPending ? "Saving…" : "Acknowledge"}
                      </PrimaryButton>
                    )}
                    {isOffline && (
                      <GhostButton
                        onClick={() => resolveMutation.mutate()}
                        disabled={resolveMutation.isPending}
                        title="Close this alarm by hand"
                      >
                        {resolveMutation.isPending ? "Closing…" : "Close alarm"}
                      </GhostButton>
                    )}
                  </div>

                  {!isOffline && (
                    <p className="mt-3 text-xs text-muted-foreground">
                      This alarm cannot be closed by hand. It resolves on its own
                      once the reading returns inside the band.
                    </p>
                  )}

                  {mutationError && (
                    <p className="mt-2 text-xs text-destructive">
                      {formErrorFrom(mutationError, "Could not update the alarm.") ??
                        Object.values(fieldErrorsFrom(mutationError)).join(" ")}
                    </p>
                  )}
                </div>
              </PermissionGate>
            )}
          </div>
        </div>

        <div className="mt-6 rounded-xl border border-border bg-card shadow-sm">
          <div className="rounded-t-xl border-b border-border px-5 py-3">
            <h2 className="text-sm font-semibold text-foreground">History</h2>
          </div>
          <div className="p-5">
            <Chatter
              key={historyVersion}
              resModel="env_alarm_event"
              resId={alarm.id}
            />
          </div>
        </div>
      </div>
    </div>
  );
}

export function AlarmDetailContent() {
  return (
    <PermissionGate appId="environmental" action="read" fallback={<AccessDenied />}>
      <AlarmDetailInner />
    </PermissionGate>
  );
}
