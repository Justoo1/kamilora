"use client";

/**
 * The replacement for the legacy Odoo dashboard.
 *
 * Differences that matter to whoever uses it:
 *
 * - **The view is URL-addressable.** "Room 105, last 48 hours" is a link you
 *   can paste into a ticket. The legacy dashboard held every control in local
 *   JS state, so there was no way to send somebody what you were looking at.
 * - **The range can be absolute.** The relative windows answer "what is it
 *   doing now"; an investigation asks "what happened between 22:00 on the 3rd
 *   and 06:00 on the 4th", which no list of durations can express. Picking
 *   Custom reveals two `datetime-local` boxes, seeded from the window already
 *   on screen. They are wall-clock values with no offset of their own, so the
 *   zone selector is what gives them an absolute meaning — which is why they
 *   are labelled with it.
 * - **Timezones are real — and default to the company's.** Every timestamp on
 *   screen, on the chart axis, in the tooltip and in an export reads in the
 *   company time zone (the header clock's) unless the reader picks another,
 *   and the zone is always named. It used to default to the browser's zone,
 *   unlabelled, which put a reader elsewhere 4–5 hours off the header clock
 *   (QA ENV-BUG-06 / CB-04). The window is sent as an absolute instant with
 *   an offset. The legacy offered a CST/CDT
 *   dropdown and then compared the choice with `tz is not 'UTC'` — string
 *   *identity* — so whether the conversion ran depended on string interning.
 *   The dropdown itself is kept, because a GLP record is read by whoever
 *   audits it and not only by whoever pulled it; it carries IANA zones, it
 *   defaults to the reader's own, and it drives the on-screen timestamps and
 *   the exported ones together so the screen and the file cannot disagree.
 * - **Air velocity is charted.** It was always collected and the legacy's
 *   chart endpoint branched on three metrics and dropped the rest.
 */

import { useMemo, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Download, Printer, RefreshCw } from "lucide-react";

import { AccessDenied } from "@/components/shared/AccessDenied";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { SearchableSelect } from "@/components/shared/SearchableSelect";
import {
  FilterInput,
  FilterSelect,
  GhostButton,
  ListPage,
  ListTable,
  Pager,
  SortableTh,
  TabRow,
  Td,
  Th,
  Tr,
} from "@/components/erp";
import { useSettings } from "@/context/settings-context";
import { ApiError } from "@/lib/api-client";
import { nextSort, sortParam, type SortDir } from "@/lib/list-sort";
import { queryKeys } from "@/lib/query-keys";
import { useUrlFilters } from "@/lib/use-url-filters";
import {
  CHART_METRICS,
  METRIC_LABELS,
  METRIC_UNITS,
  REPORT_TIME_ZONES,
  browserTimeZone,
  describeBucket,
  estimateReportSeconds,
  downloadBlob,
  fetchAllDevices,
  fetchReadingTable,
  fetchReadingsCsv,
  fetchReadingsPdf,
  fetchSeries,
  fetchAllThresholds,
  formatInstant,
  utcToZonedWallClock,
  zoneLabel,
  zonedWallClockToUtc,
  type Metric,
} from "@/lib/environmental";

import { ReadingsChart } from "./ReadingsChart";

/** Must be a module constant — `useUrlFilters` reads it on every render. */
const FILTER_DEFAULTS = {
  device_id: "",
  /** Hours back from now, or `"custom"`. A relative range keeps the common case
   *  ("last 24 hours") to one click and still produces a shareable URL; the
   *  custom pair below covers "the night of the 3rd", which a fixed list of
   *  durations cannot express at all.
   *
   *  A string rather than a number so `"custom"` survives the round trip
   *  through the query string — `useUrlFilters` coerces to the default's type,
   *  and a numeric default would read `window=custom` as NaN and silently fall
   *  back to 24 hours. */
  window: "24",
  /** Wall-clock bounds for `window: "custom"`, in the zone selected below —
   *  `datetime-local` has no offset of its own, so the zone picker is what
   *  gives these an absolute meaning. Empty until the reader picks Custom. */
  from: "",
  to: "",
  view: "chart" as "chart" | "table",
  /** IANA zone for every timestamp on screen and in an export. Empty means
   *  "company time" — the zone the header clock shows, which is what a GLP
   *  record at this site is read in — and keeps it out of a shared URL. */
  tz: "",
  page: 1,
  /** Numerical tab: click the Timestamp heading to read oldest first. */
  sort: "",
  dir: "asc" as SortDir,
};

/** Sentinel for the window select. Not a duration, so everything that reads a
 *  duration branches on it rather than coercing it. */
const CUSTOM_WINDOW = "custom";

const WINDOW_OPTIONS = [
  { value: "6", label: "Last 6 hours" },
  { value: "24", label: "Last 24 hours" },
  { value: "72", label: "Last 3 days" },
  { value: "168", label: "Last 7 days" },
  { value: "720", label: "Last 30 days" },
  { value: "2160", label: "Last 90 days" },
  { value: CUSTOM_WINDOW, label: "Custom range…" },
];

/** The window is a URL parameter, so it is whatever somebody typed. Anything
 *  off this list falls back to the default rather than reaching
 *  `Number("banana") * 3_600_000` and `new Date(NaN).toISOString()`, which
 *  throws and takes the page with it. */
const WINDOW_VALUES = new Set(WINDOW_OPTIONS.map((option) => option.value));

const PAGE_SIZE = 50;

function MonitoringInner() {
  const { filters, setFilters } = useUrlFilters(FILTER_DEFAULTS);
  const [refreshToken, setRefreshToken] = useState(0);
  const qc = useQueryClient();
  const { settings } = useSettings();
  const companyZone = settings.timezone;

  const { data: devices, isPending: devicesPending } = useQuery({
    queryKey: queryKeys.environmental.devices.list({ status: "active", all: true }),
    // Paged through, not capped at 100 — past that the picker would silently
    // omit loggers, and a logger you cannot select is a room you cannot check.
    queryFn: () => fetchAllDevices({ status: "active" }),
  });

  // Fall back to the first device so the page is never an empty frame asking
  // the reader to make a choice before it shows them anything.
  const deviceId = filters.device_id || devices?.[0]?.id || "";
  const device = devices?.find((d) => d.id === deviceId);

  const timeZone = filters.tz || companyZone;
  /** One format everywhere on this page: the company's date format, in the
   *  zone being read (company time unless the reader picked another). */
  const fmt = (value: string | number | Date) => formatInstant(value, timeZone, settings);
  const browserZone = browserTimeZone();
  const zoneChoices = [
    ...(browserZone !== companyZone ? [browserZone] : []),
    ...REPORT_TIME_ZONES.filter((z) => z !== companyZone && z !== browserZone),
  ];
  const deviceOptions = (devices ?? []).map((d) => ({
    // The value is the UUID. The legacy built "serial-roomname" and split on
    // "-", which corrupted any serial whose room name contained a hyphen —
    // and the tags here look like AS-L-021.
    value: d.id,
    label: d.display_name ?? d.serial_number,
  }));

  const windowChoice = WINDOW_VALUES.has(filters.window)
    ? filters.window
    : FILTER_DEFAULTS.window;
  const isCustom = windowChoice === CUSTOM_WINDOW;

  // Recomputed when the window or the refresh button changes, NOT on every
  // render — otherwise `date_to` would move every tick and the query key would
  // never be stable enough to cache.
  //
  // `dateFrom`/`dateTo` are null when a custom range is incomplete or
  // backwards. Null means "there is nothing to ask for yet", which every query
  // and every export below checks — rather than sending a half-built range and
  // letting the backend answer 422 for something the page already knows.
  const { dateFrom, dateTo, rangeError } = useMemo(() => {
    if (isCustom) {
      if (!filters.from || !filters.to) {
        return { dateFrom: null, dateTo: null, rangeError: null };
      }
      const from = zonedWallClockToUtc(filters.from, timeZone);
      const to = zonedWallClockToUtc(filters.to, timeZone);
      if (!from || !to) {
        return {
          dateFrom: null,
          dateTo: null,
          rangeError: "Enter a full date and time for both ends.",
        };
      }
      if (from >= to) {
        return {
          dateFrom: null,
          dateTo: null,
          rangeError: "The start must be before the end.",
        };
      }
      return {
        dateFrom: from.toISOString(),
        dateTo: to.toISOString(),
        rangeError: null,
      };
    }
    const to = new Date();
    const from = new Date(to.getTime() - Number(windowChoice) * 3_600_000);
    return {
      dateFrom: from.toISOString(),
      dateTo: to.toISOString(),
      rangeError: null,
    };
    // `timeZone` is a dependency on purpose: the custom boxes hold a wall clock
    // with no offset of its own, so changing the zone changes which instants
    // they name. Keeping the same numbers and re-reading them in the new zone
    // is the behaviour the labelled inputs promise; silently rewriting what
    // somebody typed is not.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [isCustom, windowChoice, filters.from, filters.to, timeZone, refreshToken]);

  const hasRange = dateFrom !== null && dateTo !== null;

  const seriesParams = {
    device_id: deviceId,
    date_from: dateFrom ?? "",
    date_to: dateTo ?? "",
    metric: CHART_METRICS,
    max_points: 500,
  };

  const { data: series, isLoading: seriesLoading } = useQuery({
    queryKey: queryKeys.environmental.readings.series(seriesParams),
    queryFn: () => fetchSeries(seriesParams),
    enabled: Boolean(deviceId) && hasRange && filters.view === "chart",
  });

  const tableSortState = { sort: filters.sort, dir: filters.dir };
  const tableParams = {
    device_id: deviceId,
    date_from: dateFrom ?? "",
    date_to: dateTo ?? "",
    sort: sortParam(filters.sort, filters.dir),
    page: filters.page,
    size: PAGE_SIZE,
  };

  const { data: table, isFetching: tableFetching } = useQuery({
    queryKey: queryKeys.environmental.readings.table(tableParams),
    queryFn: () => fetchReadingTable(tableParams),
    enabled: Boolean(deviceId) && hasRange && filters.view === "table",
  });

  // Thresholds drive the dashed limit lines on each chart. Fetched once for
  // the whole company rather than per metric.
  const { data: thresholds } = useQuery({
    queryKey: queryKeys.environmental.thresholds.list({ is_active: true, all: true }),
    // Must be ALL of them: `limitsFor` picks the most specific match out of
    // this list, so a truncated fetch does not hide a row, it draws the wrong
    // limit line — or none — on a chart used to judge whether a room is safe.
    queryFn: () => fetchAllThresholds({ is_active: true }),
  });

  /** Most specific active limit for this metric: device > room > company —
   *  mirroring the backend's own resolution order. */
  const limitsFor = (metric: Metric) => {
    const candidates = (thresholds ?? []).filter((t) => t.metric === metric);
    const match =
      candidates.find((t) => t.scope === "device" && t.device_id === deviceId) ??
      candidates.find((t) => t.scope === "room" && t.room_id === device?.room_id) ??
      candidates.find((t) => t.scope === "company");
    return match ? { min: match.min_value, max: match.max_value } : undefined;
  };

  // ── Export ──────────────────────────────────────────────────────────────
  const [busy, setBusy] = useState<"csv" | "pdf" | null>(null);
  const [exportError, setExportError] = useState<string | null>(null);

  const exportParams = {
    device_id: deviceId,
    date_from: dateFrom ?? "",
    date_to: dateTo ?? "",
    metric: CHART_METRICS,
    tz: timeZone,
  };

  /** The backend answers 422 with a row count and a suggested narrower range
   *  rather than truncating, so that message is worth showing verbatim. */
  const describeExportFailure = (err: unknown): string => {
    if (err instanceof ApiError) return err.message;
    return "Could not build the export.";
  };

  async function handleExportCsv() {
    if (busy || !hasRange) return;
    setBusy("csv");
    setExportError(null);
    try {
      const blob = await fetchReadingsCsv(exportParams);
      const stamp = (dateFrom ?? "").slice(0, 10).replace(/-/g, "");
      downloadBlob(blob, `environmental-${device?.serial_number ?? deviceId}-${stamp}.csv`);
    } catch (err) {
      setExportError(describeExportFailure(err));
    } finally {
      setBusy(null);
    }
  }

  /** Written into the new tab the instant it opens, so the reader sees progress
   *  instead of a blank page while WeasyPrint works. Self-contained — the tab is
   *  about:blank and has none of the app's CSS. */
  function loadingPage(what: string, seconds: number): string {
    return `<!doctype html><html><head><meta charset="utf-8">
<title>Preparing ${what}…</title><style>
  :root { color-scheme: light dark; }
  body { margin:0; height:100vh; display:flex; align-items:center;
         justify-content:center; font:14px system-ui,-apple-system,sans-serif;
         background:#f8fafc; color:#334155; }
  @media (prefers-color-scheme: dark) { body { background:#0f172a; color:#cbd5e1; } }
  .box { text-align:center; }
  .spinner { width:28px; height:28px; margin:0 auto 14px; border-radius:50%;
             border:3px solid currentColor; border-top-color:transparent;
             animation:spin .8s linear infinite; opacity:.6; }
  @keyframes spin { to { transform:rotate(360deg); } }
  .hint { margin-top:6px; font-size:12px; opacity:.65; }
</style></head><body><div class="box">
  <div class="spinner"></div>
  <div>Preparing the ${what}…</div>
  <div class="hint">${seconds > 3 ? `This one is large — around ${seconds} seconds.` : "Just a moment."}</div>
</div></body></html>`;
  }

  async function handlePrintPdf() {
    if (busy || !hasRange) return;

    // Print what is on screen. The two reports differ sharply in cost: the
    // table renders every raw reading (O(rows)), the charts render the same
    // downsampled series the screen draws (flat, a year ≈ a day).
    const view = filters.view === "table" ? "table" : "charts";
    const approxRows = table?.total ?? 0;
    const seconds = estimateReportSeconds(view, approxRows);

    // Opened SYNCHRONOUSLY inside the click handler, then navigated once the
    // blob arrives. Opening it after the await means the call is no longer
    // attributable to a user gesture and pop-up blockers swallow it.
    //
    // NO "noopener" HERE. Passing it makes window.open return null by spec —
    // severing the opener relationship is the whole point, and the return
    // value goes with it. With noopener you get a tab stuck on about:blank
    // and no handle to navigate it, which is exactly how this shipped broken.
    // The usual reason for noopener (the new page reaching back through
    // window.opener) does not apply: we navigate it straight to a blob: URL
    // whose content we generated ourselves, and null the opener below anyway.
    const tab = window.open("", "_blank");
    if (tab) {
      tab.document.write(
        loadingPage(view === "charts" ? "charts" : "numerical data", seconds),
      );
      tab.document.close();
    }

    setBusy("pdf");
    setExportError(null);
    try {
      const blob = await fetchReadingsPdf({ ...exportParams, view });
      const url = URL.createObjectURL(blob);
      if (tab) {
        tab.opener = null;
        tab.location.href = url;
      } else {
        // Pop-up blocked outright. Fall back to a download so the click still
        // produces something rather than failing silently.
        downloadBlob(blob, `environmental-${device?.serial_number ?? deviceId}-${view}.pdf`);
      }
      // Revoked on a delay: revoking before the new tab has finished loading
      // the blob leaves it on a blank page.
      setTimeout(() => URL.revokeObjectURL(url), 60_000);
    } catch (err) {
      tab?.close();
      setExportError(describeExportFailure(err));
    } finally {
      setBusy(null);
    }
  }

  const presentMetrics = series?.series ?? [];

  return (
    <ListPage
      title="Monitoring"
      crumbs={[{ label: "Environmental", href: "/environmental" }]}
      actions={
        <div className="flex items-center gap-2">
          {exportError && (
            <span className="max-w-md text-xs text-destructive">{exportError}</span>
          )}
          <GhostButton
            onClick={() => {
              setRefreshToken((n) => n + 1);
              // A relative window refetches because the token moves `date_to`
              // and so the query key. A custom range is fixed by definition —
              // its key cannot change, so this is what actually reloads it.
              qc.invalidateQueries({
                queryKey: queryKeys.environmental.readings.all(),
              });
            }}
            title="Reload the current range"
          >
            <RefreshCw className="size-3.5" aria-hidden="true" />
            {/* GhostButton takes no aria-label; this names the icon-only button. */}
            <span className="sr-only">Reload the current range</span>
          </GhostButton>
          <PermissionGate appId="environmental" action="export">
            <>
              <GhostButton
                onClick={handleExportCsv}
                disabled={busy !== null || !deviceId || !hasRange}
                title="Download the numerical data as CSV"
              >
                <Download className="mr-1 inline size-3.5" />
                {busy === "csv" ? "Preparing…" : "CSV"}
              </GhostButton>
              <GhostButton
                onClick={handlePrintPdf}
                disabled={busy !== null || !deviceId || !hasRange}
                title="Open a printable PDF of whichever tab you are on"
              >
                <Printer className="mr-1 inline size-3.5" />
                {busy === "pdf"
                  ? "Preparing…"
                  : filters.view === "table"
                    ? "Print data"
                    : "Print charts"}
              </GhostButton>
            </>
          </PermissionGate>
        </div>
      }
      filters={
        <>
          <div className="w-full sm:w-64">
            <SearchableSelect
              value={deviceId}
              onChange={(v) => setFilters({ device_id: v, page: 1 })}
              options={deviceOptions}
              placeholder={devicesPending ? "Loading loggers…" : "Choose a logger"}
              searchPlaceholder="Search loggers…"
            />
          </div>
          <FilterSelect
            value={windowChoice}
            onChange={(e) => {
              const next = e.target.value;
              if (next !== CUSTOM_WINDOW) {
                // Clear the custom bounds on the way out. Leaving them behind
                // would put a `from=`/`to=` pair in a shared link that nothing
                // on the receiving page reads — and the select re-seeds them
                // from whatever window is on screen if Custom is picked again,
                // so nothing useful is lost.
                setFilters({ window: next, from: "", to: "", page: 1 });
                return;
              }
              // Seed the boxes with the window already on screen, so Custom
              // opens showing the range the reader is looking at rather than
              // two empty fields and a blank chart.
              setFilters({
                window: CUSTOM_WINDOW,
                from:
                  filters.from ||
                  utcToZonedWallClock(dateFrom ?? new Date(), timeZone),
                to:
                  filters.to || utcToZonedWallClock(dateTo ?? new Date(), timeZone),
                page: 1,
              });
            }}
            aria-label="Time range"
          >
            {WINDOW_OPTIONS.map((o) => (
              <option key={o.value} value={o.value}>
                {o.label}
              </option>
            ))}
          </FilterSelect>
          {isCustom && (
            <>
              <FilterInput
                type="datetime-local"
                value={filters.from}
                onChange={(e) => setFilters({ from: e.target.value, page: 1 })}
                aria-label={`Range start (${zoneLabel(timeZone)})`}
                title={`Range start, in ${timeZone}`}
                className="sm:w-52"
              />
              <span className="text-xs text-muted-foreground">to</span>
              <FilterInput
                type="datetime-local"
                value={filters.to}
                onChange={(e) => setFilters({ to: e.target.value, page: 1 })}
                aria-label={`Range end (${zoneLabel(timeZone)})`}
                title={`Range end, in ${timeZone}`}
                className="sm:w-52"
              />
              <span className="text-xs text-muted-foreground">
                {zoneLabel(timeZone)}
              </span>
            </>
          )}
          <FilterSelect
            value={filters.tz}
            onChange={(e) => setFilters({ tz: e.target.value })}
            aria-label="Time zone"
            title="Zone for the timestamps on screen and in exports"
          >
            {/* Empty value = company time, the header clock's zone. */}
            <option value="">Company time ({zoneLabel(companyZone)})</option>
            {zoneChoices.map((zone) => (
              <option key={zone} value={zone}>
                {zone === browserZone ? `Your time (${zoneLabel(zone)})` : zoneLabel(zone)}
              </option>
            ))}
          </FilterSelect>
          <TabRow
            tabs={[
              { key: "chart", label: "Charts" },
              { key: "table", label: "Numerical" },
            ]}
            value={filters.view}
            onChange={(v) => setFilters({ view: v, page: 1 })}
          />
        </>
      }
      footer={
        filters.view === "table" && table ? (
          <Pager
            page={table.page}
            pages={table.pages}
            size={table.size}
            total={table.total}
            onPage={(page) => setFilters({ page })}
            busy={tableFetching}
            // "rows", not "readings": the server paginates distinct
            // timestamps, and one row carries every metric sampled at that
            // instant — so `total` is a count of instants, not of readings.
            noun="rows"
          />
        ) : undefined
      }
      scrollKey={`${deviceId}-${windowChoice}-${dateFrom}-${dateTo}-${filters.view}-${filters.page}-${timeZone}`}
    >
      {devicesPending ? (
        <div className="px-6 py-16 text-center">
          <p className="text-sm text-muted-foreground">Loading loggers…</p>
        </div>
      ) : !deviceId ? (
        <div className="px-6 py-16 text-center">
          <p className="text-sm font-semibold text-foreground">No active loggers</p>
          <p className="mt-1 text-xs text-muted-foreground">
            Add a device and assign it to a room to start collecting readings.
          </p>
        </div>
      ) : !hasRange ? (
        // Deliberately not the "no readings in this range" state below: there
        // is no range yet, and telling somebody their room has no data when
        // nothing was asked for is the kind of wrong answer this module exists
        // to stop giving.
        <div className="px-6 py-16 text-center">
          <p className="text-sm font-semibold text-foreground">
            {rangeError ?? "Choose a start and an end"}
          </p>
          <p className="mt-1 text-xs text-muted-foreground">
            Both ends are read in {zoneLabel(timeZone)}.
          </p>
        </div>
      ) : filters.view === "chart" ? (
        <div className="flex flex-col gap-6 p-6">
          {series && (
            <p className="text-xs text-muted-foreground">
              {device?.room_name ? `${device.room_name} · ` : ""}
              {series.serial_number} ·{" "}
              {series.bucket_seconds > 60 ? (
                <>
                  showing {describeBucket(series.bucket_seconds)} averages, with the
                  high/low range shaded
                </>
              ) : (
                <>showing every reading</>
              )}
              {series.truncated && " · range too wide to show in full detail"}
              {` · times in ${zoneLabel(timeZone)}`}
            </p>
          )}

          {seriesLoading || presentMetrics.length > 0 ? (
            // One chart per metric: °C, %RH, lux and m/s share no axis, and
            // this also matches the legacy's three stacked canvases.
            (seriesLoading ? CHART_METRICS : presentMetrics.map((s) => s.metric)).map(
              (metric) => {
                const metricSeries =
                  presentMetrics.find((s) => s.metric === metric) ?? {
                    metric,
                    unit: METRIC_UNITS[metric],
                    points: [],
                  };
                return (
                  <div
                    key={metric}
                    className="rounded-xl border border-border bg-card shadow-sm"
                  >
                    <div className="flex items-center justify-between rounded-t-xl border-b border-border px-5 py-3">
                      <h2 className="text-sm font-semibold text-foreground">
                        {METRIC_LABELS[metric]}
                      </h2>
                      <span className="text-xs text-muted-foreground">
                        {METRIC_UNITS[metric]}
                      </span>
                    </div>
                    <ReadingsChart
                      series={metricSeries}
                      bucketSeconds={series?.bucket_seconds ?? 300}
                      loading={seriesLoading}
                      limits={limitsFor(metric)}
                      timeZone={timeZone}
                      formatInstant={fmt}
                    />
                  </div>
                );
              },
            )
          ) : (
            <div className="rounded-xl border border-border bg-card px-6 py-16 text-center shadow-sm">
              <p className="text-sm font-semibold text-foreground">
                No readings in this range
              </p>
              <p className="mt-1 text-xs text-muted-foreground">
                Widen the range, or check whether this logger is still reporting.
              </p>
            </div>
          )}
        </div>
      ) : (
        <ListTable
          minWidth="min-w-[700px]"
          head={
            <>
              <SortableTh
                field="reading_at"
                state={tableSortState}
                onSort={(field) =>
                  setFilters({ ...nextSort(tableSortState, field), page: 1 })
                }
              >
                {`Timestamp (${zoneLabel(timeZone)})`}
              </SortableTh>
              {CHART_METRICS.map((m) => (
                <Th key={m} align="right">
                  {METRIC_LABELS[m]} ({METRIC_UNITS[m]})
                </Th>
              ))}
            </>
          }
        >
          {(table?.items ?? []).map((row) => (
            <Tr key={row.reading_at}>
              <Td className="whitespace-nowrap">{fmt(row.reading_at)}</Td>
              {CHART_METRICS.map((m) => {
                const measurement = row.measurements[m];
                return (
                  <Td key={m} align="right" className="font-mono tabular-nums">
                    {measurement ? (
                      measurement.value.toFixed(m === "light_intensity" ? 0 : 2)
                    ) : (
                      <span
                        className="text-muted-foreground"
                        title="No sample for this sensor at this instant"
                      >
                        –
                      </span>
                    )}
                  </Td>
                );
              })}
            </Tr>
          ))}
          {!table && (
            <Tr>
              <Td colSpan={CHART_METRICS.length + 1} align="center">
                <span className="text-muted-foreground">Loading readings…</span>
              </Td>
            </Tr>
          )}
          {table && table.items.length === 0 && (
            <Tr>
              <Td colSpan={CHART_METRICS.length + 1} align="center">
                <span className="text-muted-foreground">
                  No readings in this range.
                </span>
              </Td>
            </Tr>
          )}
        </ListTable>
      )}
    </ListPage>
  );
}

export function MonitoringContent() {
  return (
    <PermissionGate appId="environmental" action="read" fallback={<AccessDenied />}>
      <MonitoringInner />
    </PermissionGate>
  );
}
