"use client";

/**
 * Environmental dashboard.
 *
 * Every tile answers a question an operator can act on. There is deliberately
 * no "total readings ever" tile: it only goes up, so it tells nobody anything,
 * and it is the most expensive query on the largest table in the module.
 *
 * The one that matters most is **Loggers offline**. The legacy had no staleness
 * concept at all, so a logger unplugged for a week and a perfectly stable room
 * drew the same flat line — which is the failure mode an environmental
 * monitoring system most needs to not have.
 *
 * Every device status on this page comes from the server's one derivation
 * (`device.health`, `domain/health.py`) — the tiles, the banner and the
 * "needing attention" list used to compute it three ways and disagree
 * (QA ENV-BUG-04/05). Lists show a loading state, then their rows or an
 * honest empty state; never "nothing wrong" before anything has loaded.
 */

import Link from "next/link";
import { useQuery } from "@tanstack/react-query";
import {
  Activity,
  AlertTriangle,
  BellRing,
  CircleSlash,
  Clock,
  Radio,
  Thermometer,
  TriangleAlert,
} from "lucide-react";

import { PermissionGate } from "@/components/shared/PermissionGate";
import { AccessDenied } from "@/components/shared/AccessDenied";
import { useSettings } from "@/context/settings-context";
import { queryKeys } from "@/lib/query-keys";
import {
  ALARM_STATE_LABELS,
  DEVICE_HEALTH_LABELS,
  fetchAlarms,
  fetchDashboard,
  fetchAllDevices,
  METRIC_LABELS,
  relativeAge,
  type AlarmEvent,
  type Device,
} from "@/lib/environmental";

import { SectionCard, StatCard } from "./StatCard";

/** Health states that need somebody to look. */
const NEEDS_ATTENTION = new Set(["offline", "never_reported", "failing"]);

function ListPlaceholder({ text }: { text: string }) {
  return (
    <p className="px-5 py-8 text-center text-sm text-muted-foreground">{text}</p>
  );
}

function SeverityDot({ severity }: { severity: AlarmEvent["severity"] }) {
  const colour =
    severity === "critical"
      ? "bg-rose-500"
      : severity === "warning"
        ? "bg-amber-500"
        : "bg-sky-500";
  return <span className={`inline-block size-2 rounded-full ${colour}`} />;
}

function DashboardInner() {
  const { formatDateTime, formatNumber } = useSettings();
  const {
    data: summary,
    isLoading,
    isError: summaryError,
  } = useQuery({
    queryKey: queryKeys.environmental.dashboard(),
    queryFn: fetchDashboard,
  });

  const {
    data: openAlarms,
    isPending: alarmsPending,
    isError: alarmsError,
  } = useQuery({
    queryKey: queryKeys.environmental.alarms.list({ open_only: true, size: 8 }),
    queryFn: () => fetchAlarms({ open_only: true, size: 8 }),
  });

  const {
    data: devices,
    isPending: devicesPending,
    isError: devicesError,
  } = useQuery({
    queryKey: queryKeys.environmental.devices.list({ status: "active", all: true }),
    queryFn: () => fetchAllDevices({ status: "active" }),
  });

  const attention: Device[] = (devices ?? []).filter(
    (d) => d.health !== null && NEEDS_ATTENTION.has(d.health),
  );
  const activeCount = summary?.devices_active ?? 0;

  return (
    <div className="flex flex-col gap-6 p-6">
      <div>
        <h1 className="text-xl font-semibold text-foreground">Environmental</h1>
        <p className="mt-1 text-sm text-muted-foreground">
          Room conditions across the vivarium, sampled continuously by Onset data
          loggers.
        </p>
      </div>

      {summaryError && (
        <div className="rounded-xl border border-destructive/30 bg-destructive/5 px-5 py-3 text-sm text-destructive">
          Couldn&apos;t load the monitoring summary. The figures below may be
          incomplete — reload the page to try again.
        </div>
      )}

      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <StatCard
          label="Active loggers"
          value={formatNumber(activeCount)}
          icon={Radio}
          loading={isLoading}
          hint={
            summary
              ? `${formatNumber(summary.devices_reporting)} reporting` +
                (summary.devices_total > summary.devices_active
                  ? ` · ${formatNumber(summary.devices_total - summary.devices_active)} not monitored`
                  : "")
              : undefined
          }
          href="/environmental/devices?status=active"
        />
        <StatCard
          label="Loggers offline"
          value={formatNumber(summary?.devices_offline ?? 0)}
          icon={CircleSlash}
          tone={summary?.devices_offline ? "bad" : "good"}
          loading={isLoading}
          hint={
            summary?.devices_failing
              ? `Silent past their tolerance · ${formatNumber(summary.devices_failing)} more failing to poll`
              : "Silent past their own tolerance"
          }
          href="/environmental/devices?status=active"
        />
        <StatCard
          label="Open alarms"
          value={formatNumber(summary?.alarms_open ?? 0)}
          icon={BellRing}
          tone={summary?.alarms_open ? "warn" : "good"}
          loading={isLoading}
          hint={
            !summary || summary.alarms_open === 0
              ? "None open"
              : summary.alarms_unacknowledged
                ? `${formatNumber(summary.alarms_unacknowledged)} unacknowledged`
                : "All acknowledged"
          }
          href="/environmental/alarms?open_only=true"
        />
        <StatCard
          label="Readings (24h)"
          value={formatNumber(summary?.readings_last_24h ?? 0)}
          icon={Activity}
          loading={isLoading}
          hint={
            summary?.last_reading_at
              ? `Last reading ${relativeAge(summary.last_reading_at).toLowerCase()}`
              : "No readings yet"
          }
        />
      </div>

      {(summary?.devices_never_reported ?? 0) > 0 && (
        <div className="flex items-start gap-3 rounded-xl border border-amber-500/30 bg-amber-500/5 px-5 py-4">
          <TriangleAlert className="mt-0.5 size-4 shrink-0 text-amber-600" />
          <div className="text-sm">
            <p className="font-medium text-foreground">
              {summary?.devices_never_reported} logger
              {summary?.devices_never_reported === 1 ? " has" : "s have"} never reported
            </p>
            <p className="mt-0.5 text-muted-foreground">
              Check the serial number matches the vendor&apos;s, and that polling is
              enabled.{" "}
              <Link
                href="/environmental/devices"
                className="text-primary underline-offset-2 hover:underline"
              >
                Review devices
              </Link>
            </p>
          </div>
        </div>
      )}

      <div className="grid gap-6 lg:grid-cols-2">
        <SectionCard
          title="Open alarms"
          action={
            <Link
              href="/environmental/alarms"
              className="text-xs text-primary underline-offset-2 hover:underline"
            >
              View all
            </Link>
          }
        >
          {alarmsPending ? (
            <ListPlaceholder text="Loading alarms…" />
          ) : alarmsError || !openAlarms ? (
            <ListPlaceholder text="Couldn't load alarms." />
          ) : openAlarms.items.length === 0 ? (
            <ListPlaceholder text="No open alarms — nothing out of range." />
          ) : (
            <ul className="divide-y divide-border">
              {openAlarms.items.map((alarm) => (
                <li key={alarm.id}>
                  <Link
                    href={`/environmental/alarms/${alarm.id}`}
                    className="flex items-center justify-between gap-3 px-5 py-3 hover:bg-muted/30"
                  >
                    <div className="min-w-0">
                      <p className="flex items-center gap-2 text-sm font-medium text-foreground">
                        <SeverityDot severity={alarm.severity} />
                        <span className="truncate">
                          {alarm.room_name ?? alarm.device_serial ?? "Unknown logger"}
                        </span>
                      </p>
                      <p className="mt-0.5 truncate text-xs text-muted-foreground">
                        {alarm.kind === "device_offline"
                          ? "Logger offline"
                          : `${METRIC_LABELS[alarm.metric]} ${
                              alarm.kind === "above_max" ? "above" : "below"
                            } limit — worst ${alarm.peak_value.toFixed(1)}${
                              alarm.unit ?? ""
                            }`}
                      </p>
                    </div>
                    <div className="shrink-0 text-right">
                      <p
                        className="text-xs text-muted-foreground"
                        title={formatDateTime(alarm.opened_at)}
                      >
                        {relativeAge(alarm.opened_at)}
                      </p>
                      {alarm.state === "acknowledged" && (
                        <p className="text-[11px] text-emerald-600">
                          {ALARM_STATE_LABELS.acknowledged}
                        </p>
                      )}
                    </div>
                  </Link>
                </li>
              ))}
            </ul>
          )}
        </SectionCard>

        <SectionCard
          title="Loggers needing attention"
          action={
            <Link
              href="/environmental/devices"
              className="text-xs text-primary underline-offset-2 hover:underline"
            >
              View all
            </Link>
          }
        >
          {devicesPending ? (
            <ListPlaceholder text="Loading loggers…" />
          ) : devicesError ? (
            <ListPlaceholder text="Couldn't load loggers." />
          ) : (devices ?? []).length === 0 ? (
            <ListPlaceholder text="No active loggers yet." />
          ) : attention.length === 0 ? (
            <ListPlaceholder text="Every active logger is reporting." />
          ) : (
            <ul className="divide-y divide-border">
              {attention.slice(0, 8).map((device) => (
                <li key={device.id}>
                  <Link
                    href={`/environmental/devices/${device.id}`}
                    className="flex items-center justify-between gap-3 px-5 py-3 hover:bg-muted/30"
                  >
                    <div className="min-w-0">
                      <p className="flex items-center gap-2 text-sm font-medium text-foreground">
                        <AlertTriangle className="size-3.5 shrink-0 text-amber-600" />
                        <span
                          className="truncate"
                          title={device.display_name ?? device.serial_number}
                        >
                          {device.display_name ?? device.serial_number}
                        </span>
                      </p>
                      <p
                        className="mt-0.5 truncate text-xs text-muted-foreground"
                        title={device.last_poll_error ?? undefined}
                      >
                        {device.health ? DEVICE_HEALTH_LABELS[device.health] : ""}
                        {device.last_poll_error ? ` — ${device.last_poll_error}` : ""}
                      </p>
                    </div>
                    <p
                      className="shrink-0 text-xs text-muted-foreground"
                      title={
                        device.watermark_at
                          ? `Last reading ${formatDateTime(device.watermark_at)}`
                          : "No reading has ever been stored"
                      }
                    >
                      <Clock className="mr-1 inline size-3" />
                      {relativeAge(device.watermark_at)}
                    </p>
                  </Link>
                </li>
              ))}
            </ul>
          )}
        </SectionCard>
      </div>

      <div className="flex items-center gap-3 rounded-xl border border-border bg-card px-5 py-4">
        <Thermometer className="size-4 shrink-0 text-primary" />
        <p className="text-sm text-muted-foreground">
          Charts, numerical data and export live under{" "}
          <Link
            href="/environmental/monitoring"
            className="text-primary underline-offset-2 hover:underline"
          >
            Monitoring
          </Link>
          .
        </p>
      </div>
    </div>
  );
}

export function EnvironmentalDashboardContent() {
  return (
    <PermissionGate appId="environmental" action="read" fallback={<AccessDenied />}>
      <DashboardInner />
    </PermissionGate>
  );
}
