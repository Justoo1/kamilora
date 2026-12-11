/**
 * Environmental monitoring data layer.
 *
 * Replaces the legacy Odoo dashboard, which called an unauthenticated FastAPI
 * side-car on `localhost:8000` over plain HTTP. Everything here goes through
 * `apiClient`, so it carries the bearer token, the CSRF header and the silent
 * refresh like every other module.
 *
 * The one shape worth understanding is `ReadingSeriesResponse`. The server
 * picks a time bucket and returns at most `max_points` of them, each carrying
 * `avg`/`min`/`max`. It is never a list of raw rows: a month of 5-minute data
 * is ~8,640 samples per sensor, and a chart is about 1,100 px wide.
 */

import { apiClient } from "@/lib/api-client";
import { formatDateTime, type AppSettings } from "@/lib/format";
import type { FetchRecordPage } from "@/lib/record-pager";

const BASE = "/environmental";

/** Build a query string, dropping empty values so the URL stays readable. */
function qs(params: object): string {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value === undefined || value === null || value === "") continue;
    // `metric` is repeatable — one key, many values.
    if (Array.isArray(value)) {
      for (const item of value) {
        if (item === undefined || item === null || item === "") continue;
        search.append(key, String(item));
      }
      continue;
    }
    search.set(key, String(value));
  }
  const query = search.toString();
  return query ? `?${query}` : "";
}

export interface Page<T> {
  items: T[];
  total: number;
  page: number;
  size: number;
  pages: number;
}

// ── Vocabulary (mirrors backend domain/enums.py) ─────────────────────────────

export type DeviceVendor = "hobolink" | "intemp";

export type DeviceStatus = "active" | "inactive" | "retired" | "returned_to_vendor";

/** Outcome of the last poll. A closed set — the legacy decided this by
 *  comparing the vendor's error text against three English sentences. */
export type PollStatus =
  | "ok"
  | "no_data"
  | "not_configured"
  | "auth_failed"
  | "transport_error"
  | "vendor_error";

export type Metric =
  | "temperature"
  | "relative_humidity"
  | "light_intensity"
  | "air_velocity"
  | "battery_voltage"
  | "dew_point";

export type ReadingSource = "live" | "backfill" | "imported";
export type ThresholdScope = "company" | "room" | "device";
export type AlarmKind = "below_min" | "above_max" | "device_offline";
export type AlarmSeverity = "info" | "warning" | "critical";
export type AlarmState = "open" | "acknowledged" | "resolved";
export type BackfillState =
  | "queued"
  | "running"
  | "succeeded"
  | "failed"
  | "cancelled";

/** Display labels and units. The unit belongs to the metric, not to the row —
 *  the backend converts everything to these at ingest.
 *
 *  One `<ENUM>_LABELS` map per enum, mirroring `domain/enums.py` on the
 *  backend, used everywhere a value reaches a person — never render the code
 *  (QA ENV-BUG-08 / CB-17). */
export const METRIC_LABELS: Record<Metric, string> = {
  temperature: "Temperature",
  relative_humidity: "Relative Humidity",
  light_intensity: "Light Intensity",
  air_velocity: "Air Velocity",
  battery_voltage: "Battery Voltage",
  dew_point: "Dew Point",
};

export const DEVICE_VENDOR_LABELS: Record<DeviceVendor, string> = {
  hobolink: "HOBOlink",
  intemp: "InTemp",
};

export const DEVICE_STATUS_LABELS: Record<DeviceStatus, string> = {
  active: "Active",
  inactive: "Inactive",
  retired: "Retired",
  returned_to_vendor: "Returned to vendor",
};

export const THRESHOLD_SCOPE_LABELS: Record<ThresholdScope, string> = {
  company: "Company-wide",
  room: "One room",
  device: "One logger",
};

export const ALARM_KIND_LABELS: Record<AlarmKind, string> = {
  below_min: "Below minimum",
  above_max: "Above maximum",
  device_offline: "Logger offline",
};

export const ALARM_SEVERITY_LABELS: Record<AlarmSeverity, string> = {
  info: "Info",
  warning: "Warning",
  critical: "Critical",
};

export const ALARM_STATE_LABELS: Record<AlarmState, string> = {
  open: "Open",
  acknowledged: "Acknowledged",
  resolved: "Resolved",
};

export const BACKFILL_STATE_LABELS: Record<BackfillState, string> = {
  queued: "Queued",
  running: "Running",
  succeeded: "Succeeded",
  failed: "Failed",
  cancelled: "Cancelled",
};

/** Is this logger monitoring its room right now? Derived server-side by the
 *  one function the dashboard counts with (`domain/health.py`), so a row's
 *  pill and the dashboard tiles can never disagree (QA ENV-BUG-04/05). */
export type DeviceHealth =
  | "not_monitored"
  | "never_reported"
  | "offline"
  | "failing"
  | "reporting";

export const DEVICE_HEALTH_LABELS: Record<DeviceHealth, string> = {
  not_monitored: "Not monitored",
  never_reported: "Never reported",
  offline: "Offline",
  failing: "Poll failing",
  reporting: "Reporting",
};

export const DEVICE_HEALTH_TONES: Record<
  DeviceHealth,
  "good" | "warn" | "neutral"
> = {
  not_monitored: "neutral",
  never_reported: "warn",
  offline: "warn",
  failing: "warn",
  reporting: "good",
};

/** Column limits, matching the backend columns (CB-10). */
export const MAX_LEN = {
  serial_number: 64,
  label: 255,
  device_model: 128,
  asset_reference: 128,
  threshold_name: 255,
  note: 2000,
} as const;

/** Bounds for a threshold limit — the API refuses past these (CB-07). */
export const MAX_LIMIT = 1_000_000;
export const MAX_INT = 2_147_483_647;

export const METRIC_UNITS: Record<Metric, string> = {
  temperature: "°C",
  relative_humidity: "%",
  light_intensity: "lux",
  air_velocity: "m/s",
  battery_voltage: "V",
  dew_point: "°C",
};

/** Charted by default. Battery and dew point are collected but not plotted
 *  unless asked for — they share no axis with anything and clutter the view. */
export const CHART_METRICS: Metric[] = [
  "temperature",
  "relative_humidity",
  "light_intensity",
  "air_velocity",
];

export const POLL_STATUS_LABELS: Record<PollStatus, string> = {
  ok: "OK",
  no_data: "No new data",
  not_configured: "Not configured",
  auth_failed: "Auth failed",
  transport_error: "Unreachable",
  vendor_error: "Vendor error",
};

// ── Devices ──────────────────────────────────────────────────────────────────

export interface Device {
  id: string;
  serial_number: string;
  label: string | null;
  vendor: DeviceVendor;
  device_model: string | null;
  status: DeviceStatus;
  asset_reference: string | null;
  poll_enabled: boolean;
  poll_interval_seconds: number;
  offline_after_minutes: number;
  /** Newest reading we hold. Null means this logger has never reported. */
  watermark_at: string | null;
  last_poll_at: string | null;
  last_poll_status: PollStatus | null;
  last_poll_error: string | null;
  consecutive_failures: number;
  created_at: string | null;
  updated_at: string | null;
  /** Derived server-side from the current assignment, never stored. */
  room_id: string | null;
  room_name: string | null;
  display_name: string | null;
  /** Derived server-side — the same derivation the dashboard counts with. */
  health: DeviceHealth | null;
}

export interface DeviceCreateInput {
  serial_number: string;
  label?: string | null;
  vendor?: DeviceVendor;
  device_model?: string | null;
  status?: DeviceStatus;
  asset_reference?: string | null;
  poll_enabled?: boolean;
  poll_interval_seconds?: number;
  offline_after_minutes?: number;
  room_id?: string | null;
}

export type DeviceUpdateInput = Partial<Omit<DeviceCreateInput, "room_id">>;

export interface DeviceAssignment {
  id: string;
  device_id: string;
  room_id: string | null;
  room_name: string | null;
  assigned_from: string;
  /** Null means this is the current assignment. */
  assigned_to: string | null;
  moved_by_id: string | null;
  moved_by_name: string | null;
  note: string | null;
}

export interface DeviceListParams {
  q?: string;
  status?: DeviceStatus | "";
  vendor?: DeviceVendor | "";
  room_id?: string;
  poll_enabled?: boolean;
  /** Column key, `-`-prefixed for descending (see `lib/list-sort.ts`). */
  sort?: string;
  page?: number;
  size?: number;
}

export function fetchDevices(params: DeviceListParams = {}) {
  return apiClient.get<Page<Device>>(`${BASE}/devices${qs(params)}`);
}

/** Record-pager scope for the device register → device page (components/shared/RecordPager). */
export const DEVICE_PAGER_SCOPE = "environmental.devices";

/** One page of the device register's ids, in its order — lets the record pager step past the loaded page. */
export const fetchDevicePagerPage: FetchRecordPage = (query, page, size) =>
  fetchDevices({ ...(query as DeviceListParams), page, size }).then((r) => ({
    ids: r.items.map((d) => d.id),
    total: r.total,
  }));

export function fetchDevice(id: string) {
  return apiClient.get<Device>(`${BASE}/devices/${id}`);
}

export function createDevice(data: DeviceCreateInput) {
  return apiClient.post<Device>(`${BASE}/devices`, data);
}

export function updateDevice(id: string, data: DeviceUpdateInput) {
  return apiClient.patch<Device>(`${BASE}/devices/${id}`, data);
}

export function bulkDeleteDevices(ids: string[]) {
  return apiClient.post<{ deleted: number }>(`${BASE}/devices/bulk-delete`, { ids });
}

export function fetchAssignments(deviceId: string) {
  return apiClient.get<DeviceAssignment[]>(`${BASE}/devices/${deviceId}/assignments`);
}

export function assignRoom(
  deviceId: string,
  data: { room_id: string | null; effective_at?: string; note?: string | null },
) {
  return apiClient.post<DeviceAssignment>(
    `${BASE}/devices/${deviceId}/assign-room`,
    data,
  );
}

/** Queues a poll; returns 202. The vendor call happens on a worker — no
 *  endpoint in this module talks to Onset. */
export function pollNow(deviceId: string) {
  return apiClient.post<{ queued: boolean; detail: string }>(
    `${BASE}/devices/${deviceId}/poll-now`,
    {},
  );
}

// ── Backfill ─────────────────────────────────────────────────────────────────

export interface BackfillJob {
  id: string;
  device_id: string;
  requested_by_id: string | null;
  range_start: string;
  range_end: string;
  state: BackfillState;
  chunks_total: number;
  chunks_done: number;
  rows_inserted: number;
  /** Rows the natural-key upsert rejected — i.e. data we already had. Shown
   *  because "overlapped existing data" and "did nothing" are different
   *  answers, and the legacy reported them identically. */
  rows_skipped: number;
  error: string | null;
  started_at: string | null;
  finished_at: string | null;
  created_at: string | null;
}

export function startBackfill(
  deviceId: string,
  data: { range_start: string; range_end: string },
) {
  return apiClient.post<BackfillJob>(`${BASE}/devices/${deviceId}/backfill`, data);
}

export function fetchBackfillJobs(deviceId: string) {
  return apiClient.get<BackfillJob[]>(`${BASE}/devices/${deviceId}/backfill-jobs`);
}

export function isBackfillInFlight(jobs: BackfillJob[] | undefined): boolean {
  return (jobs ?? []).some((j) => j.state === "queued" || j.state === "running");
}

// ── Readings ─────────────────────────────────────────────────────────────────

export interface SeriesPoint {
  /** Bucket start, ISO-8601 with offset. */
  t: string;
  avg: number | null;
  /** min/max per bucket, so an excursion spike survives downsampling. */
  min: number | null;
  max: number | null;
  /** Raw samples in this bucket. */
  n: number;
}

export interface MetricSeries {
  metric: Metric;
  unit: string;
  points: SeriesPoint[];
}

export interface ReadingSeriesResponse {
  device_id: string;
  serial_number: string;
  /** The room as of the window's start, not the device's room today. */
  room_name: string | null;
  bucket_seconds: number;
  source: "raw" | "rollup";
  /** True when even the widest bucket could not get under `max_points`. */
  truncated: boolean;
  series: MetricSeries[];
}

export interface SeriesParams {
  device_id: string;
  date_from: string;
  date_to: string;
  metric?: Metric[];
  max_points?: number;
}

export function fetchSeries(params: SeriesParams) {
  return apiClient.get<ReadingSeriesResponse>(`${BASE}/readings/series${qs(params)}`);
}

export interface LatestReading {
  metric: Metric;
  unit: string;
  reading_at: string;
  value: number;
}

export interface LatestResponse {
  device_id: string;
  serial_number: string;
  room_name: string | null;
  readings: LatestReading[];
}

export function fetchLatest(params: { device_id?: string; room_id?: string }) {
  return apiClient.get<LatestResponse[]>(`${BASE}/readings/latest${qs(params)}`);
}

export interface ReadingTableRow {
  reading_at: string;
  /** Keyed by metric; absent when that sensor had no sample at this instant. */
  measurements: Partial<Record<Metric, { value: number; unit: string }>>;
}

export interface ReadingTableParams {
  device_id: string;
  date_from: string;
  date_to: string;
  metric?: Metric[];
  /** `reading_at` for oldest first; omitted (or `-reading_at`) is newest first. */
  sort?: string;
  page?: number;
  size?: number;
}

export function fetchReadingTable(params: ReadingTableParams) {
  return apiClient.get<Page<ReadingTableRow>>(`${BASE}/readings/table${qs(params)}`);
}

// ── Export ───────────────────────────────────────────────────────────────────

export interface ExportParams {
  device_id: string;
  date_from: string;
  date_to: string;
  metric?: Metric[];
  /** IANA zone. The file carries both the UTC instant and this local time. */
  tz?: string;
}

export interface ReportParams extends ExportParams {
  /** Which report to render — mirrors the tab on screen.
   *
   *  `table` renders every raw reading, so it costs O(rows) (WeasyPrint's
   *  table layout, ~4ms a row). `charts` renders the same downsampled series
   *  the screen draws, capped at a few hundred points, so a year costs about
   *  the same as a day. */
  view?: "table" | "charts";
}

/** CSV of the numerical data. Throws `ApiError` (422) with a row count if the
 *  range is too large — the backend refuses rather than truncating, because a
 *  reader cannot tell a short GLP record from a complete one. */
export function fetchReadingsCsv(params: ExportParams) {
  return apiClient.getBlob(`${BASE}/readings/export${qs(params)}`);
}

/** PDF of the numerical data. Note the path carries no `.pdf` — download
 *  managers hijack any URL that ends in one, aborting the page's fetch(). */
export function fetchReadingsPdf(params: ReportParams) {
  return apiClient.getBlob(`${BASE}/readings/report${qs(params)}`);
}

/** Rough wait, for the "this is going to take a moment" copy.
 *
 *  The table report is the slow one and scales with rows; the chart report is
 *  effectively flat. Measured on the dev box: ~350ms fixed plus ~4ms a row. */
export function estimateReportSeconds(
  view: "table" | "charts",
  approxRows: number,
): number {
  if (view === "charts") return 1;
  return Math.max(1, Math.round((350 + approxRows * 4.3) / 1000));
}

/** The browser's own zone, for labelling an export. */
export function browserTimeZone(): string {
  try {
    return Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC";
  } catch {
    return "UTC";
  }
}

/** Zones offered alongside the reader's own, on the monitoring page.
 *
 *  Odoo had a CST/CDT/UTC dropdown, gated to managers. Keeping the capability
 *  matters — a GLP record is read by whoever audits it, not only by whoever
 *  pulled it — but *naming* a DST variant does not: the legacy's "CST/CDT"
 *  option was one string, so the reader chose a label and got whatever the
 *  server did. An IANA zone resolves its own offset for each timestamp, and
 *  `zoneAbbreviation` derives the label the other way round, from the zone and
 *  the date.
 */
export const REPORT_TIME_ZONES = [
  "UTC",
  "America/New_York",
  "America/Chicago",
  "America/Denver",
  "America/Los_Angeles",
] as const;

/** `America/Chicago` -> `CDT` (or `CST` in winter). Null if the zone is unknown. */
export function zoneAbbreviation(tz: string, at: Date = new Date()): string | null {
  try {
    const parts = new Intl.DateTimeFormat("en-US", {
      timeZone: tz,
      timeZoneName: "short",
    }).formatToParts(at);
    return parts.find((part) => part.type === "timeZoneName")?.value ?? null;
  } catch {
    return null;
  }
}

/** `America/Chicago` -> `Chicago (CDT)`, for a picker that must stay narrow. */
export function zoneLabel(tz: string, at: Date = new Date()): string {
  const city = tz.split("/").pop()?.replace(/_/g, " ") ?? tz;
  const abbr = zoneAbbreviation(tz, at);
  return abbr && abbr !== city ? `${city} (${abbr})` : city;
}

/** Offset of `tz` from UTC, in milliseconds, at the instant `utcMs`.
 *
 *  Derived rather than tabulated: format the instant *in* the zone, read the
 *  wall clock back, and the difference from the same wall clock read as UTC is
 *  the offset. That makes it correct across DST changes and across whatever
 *  rule changes ship with the browser's tz database, without this file knowing
 *  any of them.
 */
function zoneOffsetMs(utcMs: number, tz: string): number {
  const parts = new Intl.DateTimeFormat("en-US", {
    timeZone: tz,
    hour12: false,
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
  }).formatToParts(new Date(utcMs));

  const read = (type: string) =>
    Number(parts.find((part) => part.type === type)?.value ?? "0");

  const asIfUtc = Date.UTC(
    read("year"),
    read("month") - 1,
    read("day"),
    // Some engines render midnight as hour 24 under hour12:false.
    read("hour") % 24,
    read("minute"),
    read("second"),
  );
  return asIfUtc - utcMs;
}

/** A `datetime-local` value (`"2026-10-01T08:00"`) read as wall-clock time in
 *  `tz`, converted to the absolute instant the API wants. Null if unparseable.
 *
 *  Two passes, because the offset depends on the instant and the instant
 *  depends on the offset: guess by treating the wall clock as UTC, look up the
 *  offset near that guess, then correct. The second pass is what makes a range
 *  starting the morning of a DST change land on the right hour.
 *
 *  The two unavoidable ambiguities, both resolved rather than hidden:
 *  a wall-clock time inside the spring-forward gap (02:30 on the day it does
 *  not exist) resolves to the instant the clock jumped to, and one inside the
 *  autumn fall-back hour (01:30, which happens twice) resolves to the first of
 *  the two. A reader who needs to distinguish them should pick UTC in the zone
 *  selector, which has neither.
 */
export function zonedWallClockToUtc(wallClock: string, tz: string): Date | null {
  const match = /^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})(?::(\d{2}))?$/.exec(
    wallClock,
  );
  if (!match) return null;
  const [, year, month, day, hour, minute, second] = match;

  const asIfUtc = Date.UTC(
    Number(year),
    Number(month) - 1,
    Number(day),
    Number(hour),
    Number(minute),
    Number(second ?? 0),
  );
  if (Number.isNaN(asIfUtc)) return null;

  try {
    const corrected = asIfUtc - zoneOffsetMs(asIfUtc, tz);
    return new Date(asIfUtc - zoneOffsetMs(corrected, tz));
  } catch {
    // Unknown zone. The wall clock is still the reader's intent, so fall back
    // to their own zone rather than refusing the range.
    return new Date(
      Number(year),
      Number(month) - 1,
      Number(day),
      Number(hour),
      Number(minute),
      Number(second ?? 0),
    );
  }
}

/** The inverse: an instant, as the `"YYYY-MM-DDTHH:mm"` a `datetime-local`
 *  input wants, in `tz`. Used to seed the custom range from whatever relative
 *  window is already on screen. */
export function utcToZonedWallClock(value: Date | string | number, tz: string): string {
  const date = value instanceof Date ? value : new Date(value);
  if (Number.isNaN(date.getTime())) return "";
  try {
    const parts = new Intl.DateTimeFormat("en-CA", {
      timeZone: tz,
      hour12: false,
      year: "numeric",
      month: "2-digit",
      day: "2-digit",
      hour: "2-digit",
      minute: "2-digit",
    }).formatToParts(date);
    const read = (type: string) =>
      parts.find((part) => part.type === type)?.value ?? "";
    const hour = String(Number(read("hour")) % 24).padStart(2, "0");
    return `${read("year")}-${read("month")}-${read("day")}T${hour}:${read("minute")}`;
  } catch {
    const pad = (n: number) => String(n).padStart(2, "0");
    return (
      `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}` +
      `T${pad(date.getHours())}:${pad(date.getMinutes())}`
    );
  }
}

/** Render an instant in `tz`, falling back to the browser's zone if it is not
 *  a zone this browser knows. Kept for existing callers; screens use
 *  `formatInstant`, which applies the company's date format. */
export function formatInZone(value: string | number | Date, tz: string): string {
  const date = value instanceof Date ? value : new Date(value);
  try {
    return date.toLocaleString(undefined, { timeZone: tz });
  } catch {
    return date.toLocaleString();
  }
}

/** Render an instant in `tz` using the company's date format — the format
 *  `useSettings().formatDateTime` gives every other screen, only in the zone
 *  the reader picked. Passed the company's own zone it is exactly
 *  `formatDateTime` (CB-04/05: one format, company time). Falls back to the
 *  company zone for a zone this browser does not know. */
export function formatInstant(
  value: string | number | Date,
  tz: string,
  settings: AppSettings,
): string {
  const date = value instanceof Date ? value : new Date(value);
  if (Number.isNaN(date.getTime())) return "";
  const iso = date.toISOString();
  try {
    return formatDateTime(iso, { ...settings, timezone: tz });
  } catch {
    return formatDateTime(iso, settings);
  }
}

/** Save a blob to disk under `filename`. */
export function downloadBlob(blob: Blob, filename: string): void {
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = filename;
  document.body.appendChild(anchor);
  anchor.click();
  anchor.remove();
  // Revoked on the next tick — revoking synchronously can beat the download in
  // Safari and produce an empty file.
  setTimeout(() => URL.revokeObjectURL(url), 0);
}

// ── Thresholds ───────────────────────────────────────────────────────────────

export interface Threshold {
  id: string;
  name: string;
  metric: Metric;
  scope: ThresholdScope;
  room_id: string | null;
  device_id: string | null;
  /** Null means unbounded on that side. */
  min_value: number | null;
  max_value: number | null;
  /** How far back inside the band a reading must come before the alarm closes.
   *  Without it a value sitting on the limit opens and closes forever. */
  hysteresis: number;
  /** A breach must persist this long before it becomes an alarm. */
  min_duration_minutes: number;
  /** While open and unacknowledged, repeat at most this often. */
  renotify_after_minutes: number;
  severity: AlarmSeverity;
  is_active: boolean;
  created_at: string | null;
  updated_at: string | null;
  room_name: string | null;
  device_serial: string | null;
}

/** "Room 105", "Logger AS-L-051", "Company-wide" — what a threshold covers. */
export function thresholdTarget(t: Threshold): string {
  if (t.scope === "device") return `Logger ${t.device_serial ?? ""}`.trim();
  if (t.scope === "room") return `Room ${t.room_name ?? ""}`.trim();
  return THRESHOLD_SCOPE_LABELS.company;
}

export interface ThresholdCreateInput {
  name: string;
  metric: Metric;
  scope: ThresholdScope;
  room_id?: string | null;
  device_id?: string | null;
  min_value?: number | null;
  max_value?: number | null;
  hysteresis?: number;
  min_duration_minutes?: number;
  renotify_after_minutes?: number;
  severity?: AlarmSeverity;
  is_active?: boolean;
}

export type ThresholdUpdateInput = Partial<ThresholdCreateInput>;

export interface ThresholdListParams {
  q?: string;
  sort?: string;
  metric?: Metric | "";
  scope?: ThresholdScope | "";
  device_id?: string;
  room_id?: string;
  is_active?: boolean;
  page?: number;
  size?: number;
}

export function fetchThresholds(params: ThresholdListParams = {}) {
  return apiClient.get<Page<Threshold>>(`${BASE}/thresholds${qs(params)}`);
}

/** Record-pager scope for the threshold list → threshold page. */
export const THRESHOLD_PAGER_SCOPE = "environmental.thresholds";

/** One page of the threshold list's ids, in its order. */
export const fetchThresholdPagerPage: FetchRecordPage = (query, page, size) =>
  fetchThresholds({ ...(query as ThresholdListParams), page, size }).then((r) => ({
    ids: r.items.map((t) => t.id),
    total: r.total,
  }));

export function fetchThreshold(id: string) {
  return apiClient.get<Threshold>(`${BASE}/thresholds/${id}`);
}

export function createThreshold(data: ThresholdCreateInput) {
  return apiClient.post<Threshold>(`${BASE}/thresholds`, data);
}

export function updateThreshold(id: string, data: ThresholdUpdateInput) {
  return apiClient.patch<Threshold>(`${BASE}/thresholds/${id}`, data);
}

export function bulkDeleteThresholds(ids: string[]) {
  return apiClient.post<{ deleted: number }>(`${BASE}/thresholds/bulk-delete`, { ids });
}

// ── Alarms ───────────────────────────────────────────────────────────────────

export interface AlarmEvent {
  id: string;
  device_id: string;
  room_id: string | null;
  threshold_id: string | null;
  metric: Metric;
  kind: AlarmKind;
  severity: AlarmSeverity;
  state: AlarmState;
  /** First breaching sample — earlier than `opened_at` by the debounce. */
  first_breach_at: string;
  opened_at: string;
  resolved_at: string | null;
  /** The limits in force when this opened. Snapshotted so editing the
   *  threshold later cannot change what a past alarm meant. */
  threshold_min: number | null;
  threshold_max: number | null;
  trigger_value: number;
  peak_value: number;
  reading_count: number;
  acknowledged_at: string | null;
  acknowledged_by_id: string | null;
  /** The person, by name — never shown as an id. */
  acknowledged_by_name: string | null;
  acknowledgement_note: string | null;
  last_notified_at: string | null;
  /** How many times we actually told somebody. */
  notification_count: number;
  created_at: string | null;
  device_serial: string | null;
  room_name: string | null;
  unit: string | null;
}

export interface AlarmListParams {
  q?: string;
  sort?: string;
  state?: AlarmState | "";
  device_id?: string;
  metric?: Metric | "";
  severity?: AlarmSeverity | "";
  date_from?: string;
  date_to?: string;
  open_only?: boolean;
  page?: number;
  size?: number;
}

export function fetchAlarms(params: AlarmListParams = {}) {
  return apiClient.get<Page<AlarmEvent>>(`${BASE}/alarms${qs(params)}`);
}

/** Record-pager scope for the alarm log → alarm page. */
export const ALARM_PAGER_SCOPE = "environmental.alarms";

/** One page of the alarm log's ids, in its order. */
export const fetchAlarmPagerPage: FetchRecordPage = (query, page, size) =>
  fetchAlarms({ ...(query as AlarmListParams), page, size }).then((r) => ({
    ids: r.items.map((a) => a.id),
    total: r.total,
  }));

export function fetchAlarm(id: string) {
  return apiClient.get<AlarmEvent>(`${BASE}/alarms/${id}`);
}

/** Stops the reminders. Does NOT close the alarm — a threshold alarm resolves
 *  when the reading returns inside its band, which is a fact about the room. */
export function acknowledgeAlarm(id: string, note?: string) {
  return apiClient.post<AlarmEvent>(`${BASE}/alarms/${id}/acknowledge`, { note });
}

/** Only valid for `device_offline`: a logger returned to the vendor will never
 *  report again, so its alarm would otherwise stay open forever. */
export function resolveAlarm(id: string, note?: string) {
  return apiClient.post<AlarmEvent>(`${BASE}/alarms/${id}/resolve`, { note });
}

// ── Dashboard ────────────────────────────────────────────────────────────────

export interface EnvironmentalDashboard {
  devices_total: number;
  devices_active: number;
  /** The four health counts are mutually exclusive and sum to devices_active. */
  devices_reporting: number;
  /** Active loggers that have gone quiet past their own threshold. */
  devices_offline: number;
  devices_never_reported: number;
  devices_failing: number;
  readings_last_24h: number;
  alarms_open: number;
  alarms_unacknowledged: number;
  alarms_last_24h: number;
  last_reading_at: string | null;
  /** The worst-off active logger's watermark — "how healthy is monitoring?" */
  oldest_watermark_at: string | null;
}

export function fetchDashboard() {
  return apiClient.get<EnvironmentalDashboard>(`${BASE}/dashboard`);
}

// ── Helpers ──────────────────────────────────────────────────────────────────

/** Format a reading for display, with its metric's unit. */
export function formatReading(value: number | null, metric: Metric): string {
  if (value === null || Number.isNaN(value)) return "—";
  const decimals = metric === "light_intensity" ? 0 : 2;
  return `${value.toFixed(decimals)} ${METRIC_UNITS[metric]}`;
}

/** Human bucket width, for the chart's "showing N-minute averages" caption. */
export function describeBucket(seconds: number): string {
  if (seconds < 3600) return `${Math.round(seconds / 60)}-minute`;
  if (seconds < 86400) return `${Math.round(seconds / 3600)}-hour`;
  return `${Math.round(seconds / 86400)}-day`;
}

/** Pill text for a device: its health while it is Active, else its status
 *  label ("Retired") — the one place both the list and the detail page read. */
export function deviceStateLabel(device: Device): string {
  if (device.status !== "active") return DEVICE_STATUS_LABELS[device.status];
  return device.health ? DEVICE_HEALTH_LABELS[device.health] : "Reporting";
}

export function deviceStateTone(device: Device): "good" | "warn" | "neutral" {
  if (device.status !== "active") return "neutral";
  return device.health ? DEVICE_HEALTH_TONES[device.health] : "good";
}

/** "5 min ago" — a relative age for a timestamp. Pair it with an absolute
 *  `formatDateTime` value in a `title` so the instant is one hover away. */
export function relativeAge(iso: string | null): string {
  if (!iso) return "Never";
  const minutes = Math.round((Date.now() - new Date(iso).getTime()) / 60_000);
  if (minutes < 1) return "Just now";
  if (minutes < 60) return `${minutes} min ago`;
  const hours = Math.round(minutes / 60);
  if (hours < 48) return `${hours} h ago`;
  return `${Math.round(hours / 24)} d ago`;
}

// ── Paging helpers ───────────────────────────────────────────────────────────

/**
 * The backend caps `size` at 100 (fastapi-pagination's default `Params`), so a
 * picker that asks for `size: 100` and renders `items` is not "fetching
 * everything" — it is silently truncating at the 101st row, and nothing on
 * screen says so.
 *
 * That matters most for thresholds: the monitoring page resolves each chart's
 * limit lines out of this list, so a truncated fetch does not merely hide rows,
 * it draws the *wrong limit* — or none — on a chart somebody is using to decide
 * whether a room is safe. Same shape as `hr.ts`'s helper; duplicated rather
 * than shared because there is no cross-module data-layer package and importing
 * `@/lib/hr` from here would make environmental depend on HR for a loop.
 */
async function fetchAllPages<T>(
  fetcher: (page: number) => Promise<Page<T>>,
): Promise<T[]> {
  const first = await fetcher(1);
  const items = [...first.items];
  if (first.pages > 1) {
    const rest = await Promise.all(
      Array.from({ length: first.pages - 1 }, (_, i) => fetcher(i + 2)),
    );
    for (const page of rest) items.push(...page.items);
  }
  return items;
}

/** Every device matching `params`, paged through rather than capped.
 *
 *  For pickers and for anything that resolves a device by id. Returns a plain
 *  array — callers that want a `Page` shape should keep using `fetchDevices`.
 */
export function fetchAllDevices(
  params: Omit<DeviceListParams, "page" | "size"> = {},
): Promise<Device[]> {
  return fetchAllPages((page) => fetchDevices({ ...params, page, size: 100 }));
}

/** Every threshold matching `params`, paged through rather than capped. */
export function fetchAllThresholds(
  params: Omit<ThresholdListParams, "page" | "size"> = {},
): Promise<Threshold[]> {
  return fetchAllPages((page) => fetchThresholds({ ...params, page, size: 100 }));
}
