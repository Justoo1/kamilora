"use client";

/**
 * One logger: its sync health, where it has lived, and the backfill queue.
 *
 * The room history tab is the reason readings carry no `room_id`. Moves are
 * dated intervals, so "which room was this logger in on 2024-03-02" is a real
 * query — the legacy stamped a room-name string onto every reading and wrote
 * history rows with no dates at all, which made that question unanswerable.
 *
 * Every timestamp renders in the company's time zone and date format, with the
 * zone named, and the backfill range is *entered* in company time too — it
 * used to read the browser's zone, 4–5 hours off the header clock for a
 * reader elsewhere (QA ENV-BUG-06 / CB-04).
 */

import { useMemo, useState } from "react";
import { useParams, useRouter } from "next/navigation";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { RefreshCw } from "lucide-react";

import { AccessDenied } from "@/components/shared/AccessDenied";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { Chatter } from "@/components/shared/Chatter/Chatter";
import { RecordNotFound } from "@/components/shared/RecordNotFound";
import { RecordPager } from "@/components/shared/RecordPager";
import { SearchableSelect } from "@/components/shared/SearchableSelect";
import {
  ErpInput,
  Field,
  GhostButton,
  ListTable,
  PageHeader,
  PrimaryButton,
  SortableTh,
  StatusPill,
  TabRow,
  Td,
  Tr,
} from "@/components/erp";
import { useSettings } from "@/context/settings-context";
import {
  clearField,
  fieldErrorsFrom,
  formErrorFrom,
  isNotFound,
  type FieldErrors,
} from "@/lib/api-errors";
import { getRooms } from "@/lib/facility";
import { nextSort, sortRows, type SortState } from "@/lib/list-sort";
import { queryKeys } from "@/lib/query-keys";
import { toast } from "@/lib/toast";
import {
  BACKFILL_STATE_LABELS,
  DEVICE_PAGER_SCOPE,
  DEVICE_VENDOR_LABELS,
  POLL_STATUS_LABELS,
  assignRoom,
  deviceStateLabel,
  deviceStateTone,
  fetchAssignments,
  fetchBackfillJobs,
  fetchDevice,
  fetchDevicePagerPage,
  isBackfillInFlight,
  pollNow,
  startBackfill,
  updateDevice,
  utcToZonedWallClock,
  zoneLabel,
  zonedWallClockToUtc,
  type BackfillJob,
  type DeviceAssignment,
} from "@/lib/environmental";

type Tab = "overview" | "history" | "backfill" | "activity";

function DeviceDetailInner() {
  const { id } = useParams<{ id: string }>();
  const router = useRouter();
  const queryClient = useQueryClient();
  const settings = useSettings();
  const companyZone = settings.settings.timezone;
  const [tab, setTab] = useState<Tab>("overview");
  // Bumped after each mutation so the Activity panel reloads (CB-25).
  const [historyVersion, setHistoryVersion] = useState(0);

  /** Company time, company format (CB-04). */
  const when = (iso: string | null, empty = "Never") =>
    iso ? settings.formatDateTime(iso) : empty;

  const { data: device, isLoading, error } = useQuery({
    queryKey: queryKeys.environmental.devices.detail(id),
    queryFn: () => fetchDevice(id),
    staleTime: 0,
    retry: (count, err) => !isNotFound(err) && count < 2,
  });

  const { data: assignments } = useQuery({
    queryKey: queryKeys.environmental.devices.assignments(id),
    queryFn: () => fetchAssignments(id),
    enabled: tab === "history",
  });

  const { data: jobs } = useQuery({
    queryKey: queryKeys.environmental.devices.backfillJobs(id),
    queryFn: () => fetchBackfillJobs(id),
    enabled: tab === "backfill",
    // Poll only while work is actually in flight — the pattern from
    // study-radar/reports. A fixed interval would keep hitting the API long
    // after the queue drained.
    refetchInterval: (query) => (isBackfillInFlight(query.state.data) ? 4000 : false),
  });

  const { data: rooms } = useQuery({
    queryKey: queryKeys.facility.rooms.list(),
    queryFn: () => getRooms(),
  });

  const roomOptions = useMemo(
    () => [
      { value: "", label: "Unassigned (take out of service)" },
      ...(rooms ?? [])
        .filter((r) => r.id !== device?.room_id)
        .map((room) => ({ value: room.id, label: room.name })),
    ],
    [rooms, device?.room_id],
  );

  // Client-side sort for the two whole-list tables (lib/list-sort.ts).
  const [historySort, setHistorySort] = useState<SortState>({ sort: "", dir: "asc" });
  const [jobSort, setJobSort] = useState<SortState>({ sort: "", dir: "asc" });
  const sortedAssignments = useMemo(
    () =>
      sortRows<DeviceAssignment>(assignments ?? [], historySort, {
        room: (a) => a.room_name ?? "",
        assigned_from: (a) => new Date(a.assigned_from),
        assigned_to: (a) => (a.assigned_to ? new Date(a.assigned_to) : null),
        moved_by: (a) => a.moved_by_name ?? "",
        note: (a) => a.note ?? "",
      }),
    [assignments, historySort],
  );
  const sortedJobs = useMemo(
    () =>
      sortRows<BackfillJob>(jobs ?? [], jobSort, {
        range_start: (j) => new Date(j.range_start),
        state: (j) => BACKFILL_STATE_LABELS[j.state],
        progress: (j) => j.chunks_done,
        rows_inserted: (j) => j.rows_inserted,
        rows_skipped: (j) => j.rows_skipped,
      }),
    [jobs, jobSort],
  );

  const invalidateDevice = () => {
    setHistoryVersion((v) => v + 1);
    queryClient.invalidateQueries({
      queryKey: queryKeys.environmental.devices.detail(id),
    });
    queryClient.invalidateQueries({
      queryKey: queryKeys.environmental.devices.all(),
    });
  };

  const pollMutation = useMutation({
    mutationFn: () => pollNow(id),
    onSuccess: () => {
      toast("Poll queued");
      setTimeout(invalidateDevice, 2500);
    },
  });

  const togglePolling = useMutation({
    mutationFn: (enabled: boolean) => updateDevice(id, { poll_enabled: enabled }),
    onSuccess: (_d, enabled) => {
      toast(enabled ? "Polling resumed" : "Polling paused");
      invalidateDevice();
    },
  });

  // ── Room reassignment ───────────────────────────────────────────────────
  const [newRoomId, setNewRoomId] = useState("");
  const [moveNote, setMoveNote] = useState("");
  const moveMutation = useMutation({
    mutationFn: () =>
      assignRoom(id, { room_id: newRoomId || null, note: moveNote.trim() || null }),
    onSuccess: () => {
      setNewRoomId("");
      setMoveNote("");
      toast("Moved");
      invalidateDevice();
      queryClient.invalidateQueries({
        queryKey: queryKeys.environmental.devices.assignments(id),
      });
    },
  });
  const moveErrors = fieldErrorsFrom(moveMutation.error);

  // ── Backfill ────────────────────────────────────────────────────────────
  // Entered as wall-clock time in the COMPANY zone (the header clock's), not
  // the browser's, and labelled with it.
  const [rangeStart, setRangeStart] = useState("");
  const [rangeEnd, setRangeEnd] = useState("");
  const [backfillErrors, setBackfillErrors] = useState<FieldErrors>({});
  const nowWallClock = utcToZonedWallClock(new Date(), companyZone);
  const backfillMutation = useMutation({
    mutationFn: () =>
      startBackfill(id, {
        range_start: zonedWallClockToUtc(rangeStart, companyZone)!.toISOString(),
        range_end: zonedWallClockToUtc(rangeEnd, companyZone)!.toISOString(),
      }),
    onSuccess: () => {
      setRangeStart("");
      setRangeEnd("");
      setBackfillErrors({});
      toast("Backfill queued");
      queryClient.invalidateQueries({
        queryKey: queryKeys.environmental.devices.backfillJobs(id),
      });
    },
    onError: (err) => setBackfillErrors(fieldErrorsFrom(err)),
  });

  const submitBackfill = () => {
    // Both problems at once, under their own fields (CB-01/CB-18).
    const next: FieldErrors = {};
    const start = rangeStart ? zonedWallClockToUtc(rangeStart, companyZone) : null;
    const end = rangeEnd ? zonedWallClockToUtc(rangeEnd, companyZone) : null;
    if (!rangeStart) next.range_start = "From is required.";
    else if (!start) next.range_start = "From must be a valid date and time.";
    if (!rangeEnd) next.range_end = "To is required.";
    else if (!end) next.range_end = "To must be a valid date and time.";
    else if (end.getTime() > Date.now()) next.range_end = "To can't be in the future.";
    else if (start && end <= start) next.range_end = "To must be after From.";
    setBackfillErrors(next);
    if (Object.keys(next).length === 0) backfillMutation.mutate();
  };

  if (isNotFound(error)) {
    return (
      <RecordNotFound listHref="/environmental/devices" listLabel="Devices" what="device" />
    );
  }

  if (error && !device) {
    return (
      <div className="p-6 text-sm text-destructive">
        {formErrorFrom(error, "Couldn't load this device.")}
      </div>
    );
  }

  if (isLoading || !device) {
    return (
      <div className="p-6">
        <div className="h-8 w-64 animate-pulse rounded bg-muted/40" />
      </div>
    );
  }

  return (
    <div className="flex h-full flex-col">
      <PageHeader
        crumbs={[
          { label: "Environmental", href: "/environmental" },
          { label: "Devices", href: "/environmental/devices" },
        ]}
        title={device.display_name ?? device.serial_number}
        status={
          <StatusPill tone={deviceStateTone(device)}>{deviceStateLabel(device)}</StatusPill>
        }
        actions={
          <div className="flex flex-wrap items-center gap-2">
            <GhostButton
              onClick={() =>
                router.push(`/environmental/monitoring?device_id=${device.id}`)
              }
            >
              View charts
            </GhostButton>
            <PermissionGate appId="environmental" action="configure">
              <GhostButton
                onClick={() => router.push(`/environmental/devices/${device.id}/edit`)}
              >
                Edit
              </GhostButton>
            </PermissionGate>
            <PermissionGate appId="environmental" action="configure">
              <GhostButton
                onClick={() => pollMutation.mutate()}
                disabled={pollMutation.isPending}
                title="Queue an immediate poll"
              >
                <RefreshCw className="mr-1 inline size-3.5" />
                {pollMutation.isPending ? "Queued…" : "Poll now"}
              </GhostButton>
            </PermissionGate>
            <RecordPager
              scope={DEVICE_PAGER_SCOPE}
              id={id}
              fetchPage={fetchDevicePagerPage}
              hrefFor={(deviceId) => `/environmental/devices/${deviceId}`}
              className="ml-1"
            />
          </div>
        }
      />

      <div className="shrink-0 border-b border-border bg-card px-4">
        <TabRow
          tabs={[
            { key: "overview", label: "Overview" },
            { key: "history", label: "Room History" },
            { key: "backfill", label: "Backfill" },
            { key: "activity", label: "Activity" },
          ]}
          value={tab}
          onChange={setTab}
        />
      </div>

      <div className="flex-1 overflow-y-auto p-6">
        {pollMutation.isSuccess && (
          <p className="mb-4 rounded-lg border border-border bg-muted/30 px-4 py-2 text-xs text-muted-foreground">
            Poll queued. The vendor call runs on a worker — this page will refresh
            shortly.
          </p>
        )}

        {tab === "overview" && (
          <div className="grid gap-6 lg:grid-cols-2">
            <div className="rounded-xl border border-border bg-card shadow-sm">
              <div className="rounded-t-xl border-b border-border px-5 py-3">
                <h2 className="text-sm font-semibold text-foreground">Sync</h2>
              </div>
              <dl className="divide-y divide-border text-sm">
                {[
                  ["Last reading", when(device.watermark_at)],
                  ["Last poll", when(device.last_poll_at)],
                  [
                    "Last outcome",
                    device.last_poll_status
                      ? POLL_STATUS_LABELS[device.last_poll_status]
                      : "Never polled",
                  ],
                  [
                    "Consecutive failures",
                    String(device.consecutive_failures),
                  ],
                  ["Offline after", `${device.offline_after_minutes} minutes`],
                ].map(([label, value]) => (
                  <div key={label} className="flex justify-between px-5 py-2.5">
                    <dt className="text-muted-foreground">{label}</dt>
                    <dd className="font-mono tabular-nums text-foreground">{value}</dd>
                  </div>
                ))}
              </dl>
              {device.last_poll_error && (
                <p className="border-t border-border px-5 py-3 text-xs text-destructive">
                  {device.last_poll_error}
                </p>
              )}
              <div className="border-t border-border px-5 py-3">
                <PermissionGate appId="environmental" action="configure">
                  <GhostButton
                    onClick={() => togglePolling.mutate(!device.poll_enabled)}
                    disabled={togglePolling.isPending}
                    title={
                      device.poll_enabled
                        ? "Stop polling this logger; nothing monitors the room while paused"
                        : "Start polling this logger again"
                    }
                  >
                    {device.poll_enabled ? "Pause polling" : "Resume polling"}
                  </GhostButton>
                </PermissionGate>
              </div>
            </div>

            <div className="rounded-xl border border-border bg-card shadow-sm">
              <div className="rounded-t-xl border-b border-border px-5 py-3">
                <h2 className="text-sm font-semibold text-foreground">Identity</h2>
              </div>
              <dl className="divide-y divide-border text-sm">
                {[
                  ["Serial", device.serial_number],
                  ["Label", device.label ?? "—"],
                  ["Vendor", DEVICE_VENDOR_LABELS[device.vendor]],
                  ["Model", device.device_model ?? "—"],
                  ["Asset number", device.asset_reference ?? "—"],
                  ["Room", device.room_name ?? "Unassigned"],
                ].map(([label, value]) => (
                  <div key={label} className="flex justify-between gap-4 px-5 py-2.5">
                    <dt className="shrink-0 text-muted-foreground">{label}</dt>
                    <dd className="min-w-0 truncate text-right text-foreground" title={value}>
                      {value}
                    </dd>
                  </div>
                ))}
              </dl>
            </div>
          </div>
        )}

        {tab === "history" && (
          <div className="flex flex-col gap-6">
            <PermissionGate appId="environmental" action="configure">
              <div className="rounded-xl border border-border bg-card p-5 shadow-sm">
                <h2 className="mb-3 text-sm font-semibold text-foreground">
                  Move to another room
                </h2>
                <div className="flex flex-wrap items-end gap-3">
                  <div className="min-w-56 flex-1">
                    <Field
                      label="New room"
                      help="Closes the current assignment and opens a new one. Past readings keep naming the room they were taken in."
                    >
                      <SearchableSelect
                        value={newRoomId}
                        onChange={(v) => {
                          setNewRoomId(v);
                          moveMutation.reset();
                        }}
                        options={roomOptions}
                        placeholder="Unassigned (take out of service)"
                        searchPlaceholder="Search rooms…"
                      />
                      {moveErrors.room_id && (
                        <p className="mt-1 text-xs text-destructive">{moveErrors.room_id}</p>
                      )}
                    </Field>
                  </div>
                  <div className="min-w-56 flex-1">
                    <Field label="Note" help="Why it moved — kept on the device's history.">
                      <ErpInput
                        value={moveNote}
                        maxLength={2000}
                        onChange={(e) => setMoveNote(e.target.value)}
                        placeholder="Rack swap"
                      />
                      {moveErrors.note && (
                        <p className="mt-1 text-xs text-destructive">{moveErrors.note}</p>
                      )}
                    </Field>
                  </div>
                  <PrimaryButton
                    onClick={() => moveMutation.mutate()}
                    disabled={moveMutation.isPending}
                  >
                    {moveMutation.isPending ? "Moving…" : "Move"}
                  </PrimaryButton>
                </div>
                {moveMutation.error && !moveErrors.room_id && !moveErrors.note && (
                  <p className="mt-2 text-xs text-destructive">
                    {formErrorFrom(moveMutation.error, "Could not move the device.") ??
                      Object.values(moveErrors).join(" ")}
                  </p>
                )}
              </div>
            </PermissionGate>

            <ListTable
              minWidth="min-w-[640px]"
              head={
                <>
                  <SortableTh
                    field="room"
                    state={historySort}
                    onSort={(f) => setHistorySort(nextSort(historySort, f))}
                  >
                    Room
                  </SortableTh>
                  <SortableTh
                    field="assigned_from"
                    state={historySort}
                    onSort={(f) => setHistorySort(nextSort(historySort, f))}
                  >
                    From
                  </SortableTh>
                  <SortableTh
                    field="assigned_to"
                    state={historySort}
                    onSort={(f) => setHistorySort(nextSort(historySort, f))}
                  >
                    Until
                  </SortableTh>
                  <SortableTh
                    field="moved_by"
                    state={historySort}
                    onSort={(f) => setHistorySort(nextSort(historySort, f))}
                  >
                    Moved by
                  </SortableTh>
                  <SortableTh
                    field="note"
                    state={historySort}
                    onSort={(f) => setHistorySort(nextSort(historySort, f))}
                  >
                    Note
                  </SortableTh>
                </>
              }
            >
              {sortedAssignments.map((a) => (
                <Tr key={a.id} highlight={a.assigned_to === null}>
                  <Td>{a.room_name ?? <span className="text-muted-foreground">Unassigned</span>}</Td>
                  <Td>{when(a.assigned_from)}</Td>
                  <Td>
                    {a.assigned_to ? (
                      when(a.assigned_to)
                    ) : (
                      <StatusPill tone="good">Current</StatusPill>
                    )}
                  </Td>
                  <Td>{a.moved_by_name ?? <span className="text-muted-foreground">System</span>}</Td>
                  <Td className="max-w-[18rem] truncate" title={a.note ?? undefined}>
                    {a.note ?? <span className="text-muted-foreground">No note</span>}
                  </Td>
                </Tr>
              ))}
              {assignments === undefined && (
                <Tr>
                  <Td colSpan={5} align="center">
                    <span className="text-muted-foreground">Loading room history…</span>
                  </Td>
                </Tr>
              )}
              {assignments?.length === 0 && (
                <Tr>
                  <Td colSpan={5} align="center">
                    <span className="text-muted-foreground">
                      This logger has never been assigned to a room.
                    </span>
                  </Td>
                </Tr>
              )}
            </ListTable>
          </div>
        )}

        {tab === "backfill" && (
          <div className="flex flex-col gap-6">
            <PermissionGate appId="environmental" action="configure">
              <div className="rounded-xl border border-border bg-card p-5 shadow-sm">
                <h2 className="mb-1 text-sm font-semibold text-foreground">
                  Fetch a historical range
                </h2>
                <p className="mb-3 text-xs text-muted-foreground">
                  Runs in day-sized chunks on a worker. Safe to re-run over a range
                  you already hold — anything already stored is skipped rather than
                  duplicated. Times are in company time, {zoneLabel(companyZone)}.
                </p>
                <div className="flex flex-wrap items-start gap-3">
                  <Field label={`From (${zoneLabel(companyZone)})`} required>
                    <ErpInput
                      type="datetime-local"
                      value={rangeStart}
                      max={nowWallClock}
                      onChange={(e) => {
                        setRangeStart(e.target.value);
                        setBackfillErrors((prev) => clearField(prev, "range_start"));
                      }}
                    />
                    {backfillErrors.range_start && (
                      <p className="mt-1 text-xs text-destructive">
                        {backfillErrors.range_start}
                      </p>
                    )}
                  </Field>
                  <Field label={`To (${zoneLabel(companyZone)})`} required>
                    <ErpInput
                      type="datetime-local"
                      value={rangeEnd}
                      min={rangeStart || undefined}
                      max={nowWallClock}
                      onChange={(e) => {
                        setRangeEnd(e.target.value);
                        setBackfillErrors((prev) => clearField(prev, "range_end"));
                      }}
                    />
                    {backfillErrors.range_end && (
                      <p className="mt-1 text-xs text-destructive">
                        {backfillErrors.range_end}
                      </p>
                    )}
                  </Field>
                  <div className="pt-6">
                    <PrimaryButton
                      onClick={submitBackfill}
                      disabled={backfillMutation.isPending}
                    >
                      {backfillMutation.isPending ? "Queueing…" : "Start backfill"}
                    </PrimaryButton>
                  </div>
                </div>
                {backfillMutation.error &&
                  !backfillErrors.range_start &&
                  !backfillErrors.range_end && (
                    <p className="mt-2 text-xs text-destructive">
                      {formErrorFrom(backfillMutation.error, "Could not start the backfill.")}
                    </p>
                  )}
              </div>
            </PermissionGate>

            <ListTable
              minWidth="min-w-[820px]"
              head={
                <>
                  <SortableTh
                    field="range_start"
                    state={jobSort}
                    onSort={(f) => setJobSort(nextSort(jobSort, f))}
                  >
                    Range
                  </SortableTh>
                  <SortableTh
                    field="state"
                    state={jobSort}
                    onSort={(f) => setJobSort(nextSort(jobSort, f))}
                  >
                    State
                  </SortableTh>
                  <SortableTh
                    field="progress"
                    state={jobSort}
                    onSort={(f) => setJobSort(nextSort(jobSort, f))}
                    align="right"
                  >
                    Progress
                  </SortableTh>
                  <SortableTh
                    field="rows_inserted"
                    state={jobSort}
                    onSort={(f) => setJobSort(nextSort(jobSort, f))}
                    align="right"
                  >
                    Inserted
                  </SortableTh>
                  <SortableTh
                    field="rows_skipped"
                    state={jobSort}
                    onSort={(f) => setJobSort(nextSort(jobSort, f))}
                    align="right"
                  >
                    Already held
                  </SortableTh>
                </>
              }
            >
              {sortedJobs.map((job) => (
                <Tr key={job.id}>
                  <Td>
                    {when(job.range_start)} – {when(job.range_end)}
                  </Td>
                  <Td>
                    <StatusPill
                      tone={
                        job.state === "succeeded"
                          ? "good"
                          : job.state === "failed"
                            ? "warn"
                            : job.state === "running"
                              ? "info"
                              : "neutral"
                      }
                    >
                      {BACKFILL_STATE_LABELS[job.state]}
                    </StatusPill>
                    {job.error && (
                      <p className="mt-1 text-xs text-destructive">{job.error}</p>
                    )}
                  </Td>
                  <Td align="right" className="tabular-nums">
                    {job.chunks_total
                      ? `${job.chunks_done}/${job.chunks_total}`
                      : job.state === "queued"
                        ? "Waiting"
                        : job.chunks_done}
                  </Td>
                  <Td align="right" className="tabular-nums">
                    {settings.formatNumber(job.rows_inserted)}
                  </Td>
                  <Td align="right" className="tabular-nums text-muted-foreground">
                    {settings.formatNumber(job.rows_skipped)}
                  </Td>
                </Tr>
              ))}
              {jobs?.length === 0 && (
                <Tr>
                  <Td colSpan={5} align="center">
                    <span className="text-muted-foreground">No backfills yet.</span>
                  </Td>
                </Tr>
              )}
            </ListTable>
          </div>
        )}

        {tab === "activity" && (
          <>
            <Chatter key={historyVersion} resModel="env_device" resId={device.id} />
          </>
        )}
      </div>
    </div>
  );
}

export function DeviceDetailContent() {
  return (
    <PermissionGate appId="environmental" action="read" fallback={<AccessDenied />}>
      <DeviceDetailInner />
    </PermissionGate>
  );
}
