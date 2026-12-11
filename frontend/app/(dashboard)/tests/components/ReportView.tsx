"use client";

import { Fragment, useEffect, useMemo, useState } from "react";
import Link from "next/link";
import { useQuery } from "@tanstack/react-query";
import { ArrowLeft, Download, FileSpreadsheet, Printer } from "lucide-react";

import { apiClient } from "@/lib/api-client";
import { getSpeciesList } from "@/lib/hr";
import { queryKeys } from "@/lib/query-keys";
import {
  getReport,
  getReports,
  getSpeciesPolicies,
  reportFilePath,
  type ReportCell,
  type ReportFileFormat,
  type ReportFilters,
  type ReportSheet,
} from "@/lib/test-management";
import { DateText, EmptyState, ErrorState, PageHeader, TableSkeleton } from "./shared";

/**
 * One report: its filters, its rows on screen, and the same rows as CSV,
 * Excel or PDF. Every card on the Reports page opens this, so the ten record
 * reports the users listed (the users' update list, 2026-09-14), the census and Odoo's
 * two group reports read and work alike (Nii, 2026-10-12: cards, not a
 * picker).
 *
 * The report says which filters it takes: a species, a period, or a
 * look-ahead in days for what is coming due. The preview is built from the
 * sheet the download is built from, so the dates somebody checks on screen
 * are the dates they print.
 */

const ISO_DATE = /^\d{4}-\d{2}-\d{2}$/;
/** Rows shown at once. The body-weight report alone can run to thousands of
 *  weighings; the page used to grow with them. */
const PAGE_SIZE = 25;
/** The due list's look-ahead when the page opens, as on the Overview. */
const DEFAULT_WINDOW_DAYS = 14;

/** The period a dated report covers. A preset keeps the body-weight matrix a
 *  screen wide; "Custom" opens the two dates. */
const PERIODS = [
  { key: "30", label: "Last 30 days", days: 30 },
  { key: "90", label: "Last 90 days", days: 90 },
  { key: "180", label: "Last 6 months", days: 180 },
  { key: "365", label: "Last 12 months", days: 365 },
  { key: "all", label: "All time", days: null },
  { key: "custom", label: "Custom dates", days: null },
] as const;
type PeriodKey = (typeof PERIODS)[number]["key"];

function daysAgo(days: number) {
  const d = new Date();
  d.setDate(d.getDate() - days);
  return d.toISOString().slice(0, 10);
}
const numberFormat = new Intl.NumberFormat(undefined, { maximumFractionDigits: 3 });

const inputClass = "rounded-lg border border-border bg-background px-3 py-2 text-sm";
const fileButton =
  "inline-flex items-center gap-1.5 rounded-lg border border-border px-3 py-2 text-sm font-medium hover:bg-muted disabled:opacity-50";

function Cell({ value }: { value: ReportCell }) {
  if (value === null || value === "") return <span className="text-muted-foreground">—</span>;
  if (typeof value === "boolean") return <>{value ? "Yes" : "No"}</>;
  if (typeof value === "number") return <>{numberFormat.format(value)}</>;
  if (ISO_DATE.test(value)) return <DateText value={value} />;
  return <>{value}</>;
}

function Header({ text }: { text: string }) {
  // The body-weight matrix has a weighing day per column.
  return ISO_DATE.test(text) ? <DateText value={text} /> : <>{text}</>;
}

/** A preamble line ("Dates: 2026-07-14 to 2026-10-12") with its dates in the
 *  company's format, as every cell below it already is. The file keeps ISO. */
function PreambleLine({ text }: { text: string }) {
  return (
    <>
      {text.split(/(\d{4}-\d{2}-\d{2})/).map((part, i) =>
        ISO_DATE.test(part) ? <DateText key={i} value={part} /> : <Fragment key={i}>{part}</Fragment>,
      )}
    </>
  );
}

function numericColumns(sheet: ReportSheet): boolean[] {
  return sheet.headers.map((_, i) =>
    sheet.rows.some((row) => typeof row[i] === "number"),
  );
}

function BackToReports() {
  return (
    <Link
      href="/tests/reports"
      className="mb-4 inline-flex items-center gap-1 text-sm text-muted-foreground hover:text-foreground"
    >
      <ArrowLeft className="size-4" />
      Reports
    </Link>
  );
}

export function ReportView({ reportKey }: { reportKey: string }) {
  const [speciesId, setSpeciesId] = useState("");
  const [period, setPeriod] = useState<PeriodKey>("30");
  const [dateFrom, setDateFrom] = useState("");
  const [dateTo, setDateTo] = useState("");
  const [withinDays, setWithinDays] = useState(DEFAULT_WINDOW_DAYS);
  const [sheetIndex, setSheetIndex] = useState(0);
  const [pageIndex, setPageIndex] = useState(0);
  const [busy, setBusy] = useState<ReportFileFormat | null>(null);
  const [fileError, setFileError] = useState<string | null>(null);

  const reports = useQuery({ queryKey: queryKeys.testManagement.reports(), queryFn: getReports });
  // Species is HR's catalogue, shown under this module's own name for it
  // when the species policy sets one ("Marmoset" for Callithrix jacchus).
  const species = useQuery({ queryKey: queryKeys.hr.species(), queryFn: () => getSpeciesList() });
  const policies = useQuery({
    queryKey: queryKeys.testManagement.policies(),
    queryFn: getSpeciesPolicies,
  });

  const current = reports.data?.find((r) => r.key === reportKey);
  const speciesApplies = current?.filters.species ?? false;
  const datesApply = current?.filters.dates ?? false;
  const windowApplies = current?.filters.window ?? false;
  const preset = PERIODS.find((p) => p.key === period);
  const range = !datesApply
    ? { from: undefined, to: undefined }
    : period === "custom"
      ? { from: dateFrom || undefined, to: dateTo || undefined }
      : preset?.days
        ? { from: daysAgo(preset.days), to: daysAgo(0) }
        : { from: undefined, to: undefined };
  const within = windowApplies ? withinDays : undefined;
  const filters = useMemo<ReportFilters>(
    () => ({
      species_id: speciesId || undefined,
      date_from: range.from,
      date_to: range.to,
      within_days: within,
    }),
    [speciesId, range.from, range.to, within],
  );
  const invalidRange = datesApply && period === "custom" && Boolean(dateFrom && dateTo && dateTo < dateFrom);
  const invalidWindow =
    windowApplies && !(Number.isInteger(withinDays) && withinDays >= 0 && withinDays <= 365);
  const blocked = invalidRange || invalidWindow;

  const preview = useQuery({
    queryKey: queryKeys.testManagement.report(reportKey, filters),
    queryFn: () => getReport(reportKey, filters),
    enabled: Boolean(current?.allowed) && !blocked,
  });

  const speciesOptions = useMemo(() => {
    const names = new Map(
      (policies.data ?? [])
        .filter((p) => p.display_name)
        .map((p) => [p.species_id, p.display_name as string]),
    );
    return (species.data ?? [])
      .map((s) => ({ id: s.id, name: names.get(s.id) ?? s.name }))
      .sort((a, b) => a.name.localeCompare(b.name));
  }, [species.data, policies.data]);

  const sheets = preview.data?.sheets ?? [];
  const sheet = sheets[Math.min(sheetIndex, Math.max(sheets.length - 1, 0))];
  const pageCount = sheet ? Math.max(1, Math.ceil(sheet.rows.length / PAGE_SIZE)) : 1;
  const page = Math.min(pageIndex, pageCount - 1);
  const pageRows = sheet ? sheet.rows.slice(page * PAGE_SIZE, (page + 1) * PAGE_SIZE) : [];
  // Back to the first page whenever the rows change under the pager.
  useEffect(() => {
    setPageIndex(0);
  }, [sheetIndex, filters]);

  const takeAway = async (format: ReportFileFormat) => {
    setBusy(format);
    setFileError(null);
    try {
      const blob = await apiClient.getBlob(
        reportFilePath(reportKey, filters, format, { inline: format === "pdf" }),
      );
      const url = URL.createObjectURL(blob);
      if (format === "pdf") {
        window.open(url, "_blank", "noopener");
      } else {
        const link = document.createElement("a");
        link.href = url;
        link.download = `${reportKey}.${format}`;
        link.click();
      }
      // Revoked later so the new tab and the download both have time to take
      // the URL.
      setTimeout(() => URL.revokeObjectURL(url), 60_000);
    } catch (e: unknown) {
      setFileError(e instanceof Error ? e.message : "That file could not be generated.");
    } finally {
      setBusy(null);
    }
  };

  if (reports.isPending) {
    return (
      <div className="p-6">
        <BackToReports />
        <TableSkeleton rows={6} />
      </div>
    );
  }
  if (reports.isError) {
    return (
      <div className="p-6">
        <BackToReports />
        <ErrorState message="The reports could not be loaded." />
      </div>
    );
  }
  if (!current) {
    return (
      <div className="p-6">
        <BackToReports />
        <EmptyState title="There is no such report" detail="Pick one from the Reports page." />
      </div>
    );
  }
  // Opened by its address without the group: name the group, rather than
  // offer buttons the server refuses.
  if (!current.allowed) {
    return (
      <div className="p-6">
        <BackToReports />
        <PageHeader title={current.title} subtitle={current.description} />
        <EmptyState
          title={`${current.title} is for the ${current.group}`}
          detail="Ask an administrator to add you to it in Settings → Assign Groups."
        />
      </div>
    );
  }

  return (
    <div className="p-6">
      <BackToReports />
      <PageHeader title={current.title} subtitle={current.description} />

      <div className="rounded-xl border border-border bg-card p-4">
        <div className="flex flex-wrap items-end gap-4">
          {speciesApplies ? (
            <label className="flex min-w-48 flex-col gap-1 text-sm">
              <span className="text-muted-foreground">Species</span>
              <select
                value={speciesId}
                onChange={(e) => setSpeciesId(e.target.value)}
                className={inputClass}
              >
                <option value="">All species</option>
                {speciesOptions.map((s) => (
                  <option key={s.id} value={s.id}>
                    {s.name}
                  </option>
                ))}
              </select>
            </label>
          ) : null}
          {datesApply ? (
            <label className="flex flex-col gap-1 text-sm">
              <span className="text-muted-foreground">Period</span>
              <select value={period} onChange={(e) => setPeriod(e.target.value as PeriodKey)} className={inputClass}>
                {PERIODS.map((p) => (
                  <option key={p.key} value={p.key}>
                    {p.label}
                  </option>
                ))}
              </select>
            </label>
          ) : null}
          {datesApply && period === "custom" ? (
            <>
              <label className="flex flex-col gap-1 text-sm">
                <span className="text-muted-foreground">From</span>
                <input
                  type="date"
                  value={dateFrom}
                  onChange={(e) => setDateFrom(e.target.value)}
                  className={inputClass}
                />
              </label>
              <label className="flex flex-col gap-1 text-sm">
                <span className="text-muted-foreground">To</span>
                <input
                  type="date"
                  value={dateTo}
                  onChange={(e) => setDateTo(e.target.value)}
                  className={inputClass}
                />
              </label>
            </>
          ) : null}
          {windowApplies ? (
            <label className="flex flex-col gap-1 text-sm">
              <span className="text-muted-foreground">Look ahead (days)</span>
              <input
                type="number"
                min={0}
                max={365}
                value={withinDays}
                onChange={(e) => setWithinDays(Number(e.target.value))}
                className={`${inputClass} w-32`}
              />
            </label>
          ) : null}
          <div className="ml-auto flex items-center gap-2">
            <button
              type="button"
              onClick={() => takeAway("csv")}
              disabled={busy !== null || blocked}
              className={fileButton}
            >
              <Download className="size-4" />
              {busy === "csv" ? "Preparing…" : "CSV"}
            </button>
            <button
              type="button"
              onClick={() => takeAway("xlsx")}
              disabled={busy !== null || blocked}
              className={fileButton}
            >
              <FileSpreadsheet className="size-4" />
              {busy === "xlsx" ? "Preparing…" : "Excel"}
            </button>
            <button
              type="button"
              onClick={() => takeAway("pdf")}
              disabled={busy !== null || blocked}
              className="inline-flex items-center gap-1.5 rounded-lg bg-primary px-3 py-2 text-sm font-medium text-primary-foreground disabled:opacity-50"
            >
              <Printer className="size-4" />
              {busy === "pdf" ? "Generating…" : "PDF"}
            </button>
          </div>
        </div>
        {invalidRange ? (
          <p className="mt-3 text-sm text-destructive">The end date is before the start date.</p>
        ) : null}
        {invalidWindow ? (
          <p className="mt-3 text-sm text-destructive">Look ahead is 0 to 365 days.</p>
        ) : null}
      </div>

      {fileError ? (
        <div className="mt-4">
          <ErrorState message={fileError} />
        </div>
      ) : null}

      <div className="mt-6">
        {preview.isError ? (
          <ErrorState message="That report could not be loaded." />
        ) : preview.isPending ? (
          blocked ? null : <TableSkeleton rows={6} />
        ) : sheet ? (
          <>
            {sheets.length > 1 ? (
              <div role="tablist" aria-label="Sheets" className="mb-3 flex gap-1 border-b border-border">
                {sheets.map((s, i) => (
                  <button
                    key={s.name}
                    type="button"
                    role="tab"
                    aria-selected={i === sheetIndex}
                    onClick={() => setSheetIndex(i)}
                    className={`-mb-px border-b-2 px-3 py-2 text-sm ${
                      i === sheetIndex
                        ? "border-primary font-medium text-foreground"
                        : "border-transparent text-muted-foreground hover:text-foreground"
                    }`}
                  >
                    {s.name}
                  </button>
                ))}
              </div>
            ) : null}
            <div className="mb-3 flex flex-wrap items-center justify-between gap-2 text-sm text-muted-foreground">
              <span>
                {sheet.preamble.map((line, i) => (
                  <Fragment key={line}>
                    {i > 0 ? " · " : null}
                    <PreambleLine text={line} />
                  </Fragment>
                ))}
              </span>
              <span className="flex items-center gap-2">
                {sheet.rows.length > PAGE_SIZE
                  ? `Rows ${page * PAGE_SIZE + 1}–${Math.min((page + 1) * PAGE_SIZE, sheet.rows.length)} of ${sheet.rows.length}`
                  : `${sheet.rows.length} ${sheet.rows.length === 1 ? "row" : "rows"}`}
                {pageCount > 1 ? (
                  <nav aria-label="Report pages" className="flex items-center gap-1">
                    <button
                      type="button"
                      onClick={() => setPageIndex((p) => Math.max(0, p - 1))}
                      disabled={page === 0}
                      className="rounded-lg border border-border px-2 py-1 text-xs hover:bg-muted disabled:opacity-50"
                    >
                      Previous
                    </button>
                    <button
                      type="button"
                      onClick={() => setPageIndex((p) => Math.min(pageCount - 1, p + 1))}
                      disabled={page >= pageCount - 1}
                      className="rounded-lg border border-border px-2 py-1 text-xs hover:bg-muted disabled:opacity-50"
                    >
                      Next
                    </button>
                  </nav>
                ) : null}
              </span>
            </div>
            {sheet.rows.length ? (
              <div className="overflow-x-auto rounded-xl border border-border">
                <table className="w-full text-sm">
                  <thead>
                    <tr className="border-b border-border bg-muted/40 text-left text-xs uppercase tracking-wide text-muted-foreground">
                      {sheet.headers.map((h, i) => (
                        <th
                          key={`${h}-${i}`}
                          className={`px-3 py-2 font-medium ${numericColumns(sheet)[i] ? "text-right" : ""}`}
                        >
                          <Header text={h} />
                        </th>
                      ))}
                    </tr>
                  </thead>
                  <tbody>
                    {pageRows.map((row, r) => (
                      <tr key={page * PAGE_SIZE + r} className="border-b border-border last:border-0">
                        {row.map((cell, c) => (
                          <td
                            key={c}
                            className={`px-3 py-2 ${typeof cell === "number" ? "text-right tabular-nums" : ""}`}
                          >
                            <Cell value={cell} />
                          </td>
                        ))}
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            ) : (
              <EmptyState
                title="Nothing to report"
                detail={
                  windowApplies
                    ? "Nothing falls due in that many days, and nothing is overdue."
                    : "No records match this species and these dates."
                }
              />
            )}
          </>
        ) : null}
      </div>
    </div>
  );
}
