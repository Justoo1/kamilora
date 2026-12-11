"use client";

import { Fragment, useMemo, useState } from "react";
import Link from "next/link";
import { useQuery } from "@tanstack/react-query";
import { ArrowLeft, Download, FileSpreadsheet, Printer } from "lucide-react";

import { apiClient } from "@/lib/api-client";
import { queryKeys } from "@/lib/query-keys";
import { listUserDirectory } from "@/lib/user-directory";
import {
  crmReportFilePath,
  fetchTeams,
  getCrmReport,
  getCrmReports,
  type CrmReportCell,
  type CrmReportFileFormat,
  type CrmReportFilters,
  type CrmReportSheet,
} from "@/lib/crm";
import { DateText, EmptyState, ErrorState, PageHeader, TableSkeleton } from "./shared";

/**
 * One report: its filters, its rows on screen, and the same rows as CSV,
 * Excel or PDF — the Test Management report screen, with CRM's filters
 * (period, salesperson, team) in place of species. The preview is built
 * from the sheet the download is built from, so the figures somebody checks
 * on screen are the figures they print.
 */

const ISO_DATE = /^\d{4}-\d{2}-\d{2}$/;
const PAGE_SIZE = 25;

const PERIODS = [
  { key: "month", label: "This month" },
  { key: "quarter", label: "This quarter" },
  { key: "year", label: "This year" },
  { key: "30", label: "Last 30 days" },
  { key: "90", label: "Last 90 days" },
  { key: "365", label: "Last 12 months" },
  { key: "all", label: "All time" },
  { key: "custom", label: "Custom dates" },
] as const;
type PeriodKey = (typeof PERIODS)[number]["key"];

function iso(d: Date) {
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
}

/** The dates a preset means, on the user's own calendar. */
export function periodRange(period: PeriodKey, custom: { from: string; to: string }): { from?: string; to?: string } {
  const today = new Date();
  const y = today.getFullYear();
  const m = today.getMonth();
  switch (period) {
    case "month":
      return { from: iso(new Date(y, m, 1)), to: iso(today) };
    case "quarter":
      return { from: iso(new Date(y, m - (m % 3), 1)), to: iso(today) };
    case "year":
      return { from: iso(new Date(y, 0, 1)), to: iso(today) };
    case "30":
    case "90":
    case "365": {
      const from = new Date(today);
      from.setDate(from.getDate() - Number(period));
      return { from: iso(from), to: iso(today) };
    }
    case "custom":
      return { from: custom.from || undefined, to: custom.to || undefined };
    default:
      return {};
  }
}

const numberFormat = new Intl.NumberFormat(undefined, { maximumFractionDigits: 2 });
const inputClass = "rounded-lg border border-border bg-background px-3 py-2 text-sm";
const fileButton =
  "inline-flex items-center gap-1.5 rounded-lg border border-border px-3 py-2 text-sm font-medium hover:bg-muted disabled:opacity-50";

function Cell({ value }: { value: CrmReportCell }) {
  if (value === null || value === "") return <span className="text-muted-foreground">—</span>;
  if (typeof value === "boolean") return <>{value ? "Yes" : "No"}</>;
  if (typeof value === "number") return <>{numberFormat.format(value)}</>;
  if (ISO_DATE.test(value)) return <DateText value={value} />;
  return <>{value}</>;
}

function PreambleLine({ text }: { text: string }) {
  return (
    <>
      {text.split(/(\d{4}-\d{2}-\d{2})/).map((part, i) =>
        ISO_DATE.test(part) ? <DateText key={i} value={part} /> : <Fragment key={i}>{part}</Fragment>,
      )}
    </>
  );
}

function numericColumns(sheet: CrmReportSheet): boolean[] {
  return sheet.headers.map((_, i) => sheet.rows.some((row) => typeof row[i] === "number"));
}

function BackToReports() {
  return (
    <Link href="/crm/reports" className="mb-4 inline-flex items-center gap-1 text-sm text-muted-foreground hover:text-foreground">
      <ArrowLeft className="size-4" />
      Reports
    </Link>
  );
}

export function ReportView({ reportKey }: { reportKey: string }) {
  const [period, setPeriod] = useState<PeriodKey>("90");
  const [dateFrom, setDateFrom] = useState("");
  const [dateTo, setDateTo] = useState("");
  const [salespersonId, setSalespersonId] = useState("");
  const [teamId, setTeamId] = useState("");
  const [sheetIndex, setSheetIndex] = useState(0);
  // The pager remembers which rows it was paging; a new sheet or filter set
  // starts it from the first page without an effect.
  const [paging, setPaging] = useState<{ key: string; page: number }>({ key: "", page: 0 });
  const [busy, setBusy] = useState<CrmReportFileFormat | null>(null);
  const [fileError, setFileError] = useState<string | null>(null);

  const reports = useQuery({ queryKey: queryKeys.crm.reports(), queryFn: getCrmReports });
  const users = useQuery({
    queryKey: queryKeys.users.directory(true),
    queryFn: () => listUserDirectory({ activeOnly: true }),
  });
  const teams = useQuery({ queryKey: queryKeys.crm.teams(), queryFn: () => fetchTeams() });

  const current = reports.data?.find((r) => r.key === reportKey);
  const datesApply = current?.filters.dates ?? false;
  const range = datesApply ? periodRange(period, { from: dateFrom, to: dateTo }) : {};
  const filters = useMemo<CrmReportFilters>(
    () => ({
      date_from: range.from,
      date_to: range.to,
      salesperson_id: salespersonId || undefined,
      team_id: teamId || undefined,
    }),
    [range.from, range.to, salespersonId, teamId],
  );
  const invalidRange = datesApply && period === "custom" && Boolean(dateFrom && dateTo && dateTo < dateFrom);

  const preview = useQuery({
    queryKey: queryKeys.crm.report(reportKey, filters),
    queryFn: () => getCrmReport(reportKey, filters),
    enabled: Boolean(current?.allowed) && !invalidRange,
  });

  const sheets = preview.data?.sheets ?? [];
  const sheet = sheets[Math.min(sheetIndex, Math.max(sheets.length - 1, 0))];
  const pagingKey = `${sheetIndex}|${JSON.stringify(filters)}`;
  const pageIndex = paging.key === pagingKey ? paging.page : 0;
  const pageCount = sheet ? Math.max(1, Math.ceil(sheet.rows.length / PAGE_SIZE)) : 1;
  const page = Math.min(pageIndex, pageCount - 1);
  const pageRows = sheet ? sheet.rows.slice(page * PAGE_SIZE, (page + 1) * PAGE_SIZE) : [];
  const setPage = (p: number) => setPaging({ key: pagingKey, page: p });

  const takeAway = async (format: CrmReportFileFormat) => {
    setBusy(format);
    setFileError(null);
    try {
      const blob = await apiClient.getBlob(crmReportFilePath(reportKey, filters, format, { inline: format === "pdf" }));
      const url = URL.createObjectURL(blob);
      if (format === "pdf") {
        window.open(url, "_blank", "noopener");
      } else {
        const link = document.createElement("a");
        link.href = url;
        link.download = `${reportKey}.${format}`;
        link.click();
      }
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

  return (
    <div className="p-6">
      <BackToReports />
      <PageHeader title={current.title} subtitle={current.description} />

      <div className="rounded-xl border border-border bg-card p-4">
        <div className="flex flex-wrap items-end gap-4">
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
                <input type="date" value={dateFrom} onChange={(e) => setDateFrom(e.target.value)} className={inputClass} />
              </label>
              <label className="flex flex-col gap-1 text-sm">
                <span className="text-muted-foreground">To</span>
                <input type="date" value={dateTo} onChange={(e) => setDateTo(e.target.value)} className={inputClass} />
              </label>
            </>
          ) : null}
          {current.filters.salesperson ? (
            <label className="flex min-w-44 flex-col gap-1 text-sm">
              <span className="text-muted-foreground">Salesperson</span>
              <select value={salespersonId} onChange={(e) => setSalespersonId(e.target.value)} className={inputClass}>
                <option value="">All salespeople</option>
                {(users.data ?? []).map((u) => (
                  <option key={u.id} value={u.id}>
                    {u.full_name ?? u.email}
                  </option>
                ))}
              </select>
            </label>
          ) : null}
          {current.filters.team ? (
            <label className="flex min-w-36 flex-col gap-1 text-sm">
              <span className="text-muted-foreground">Team</span>
              <select value={teamId} onChange={(e) => setTeamId(e.target.value)} className={inputClass}>
                <option value="">All teams</option>
                {(teams.data ?? []).map((t) => (
                  <option key={t.id} value={t.id}>
                    {t.name}
                  </option>
                ))}
              </select>
            </label>
          ) : null}
          <div className="ml-auto flex items-center gap-2">
            <button type="button" onClick={() => takeAway("csv")} disabled={busy !== null || invalidRange} className={fileButton}>
              <Download className="size-4" />
              {busy === "csv" ? "Preparing…" : "CSV"}
            </button>
            <button type="button" onClick={() => takeAway("xlsx")} disabled={busy !== null || invalidRange} className={fileButton}>
              <FileSpreadsheet className="size-4" />
              {busy === "xlsx" ? "Preparing…" : "Excel"}
            </button>
            <button
              type="button"
              onClick={() => takeAway("pdf")}
              disabled={busy !== null || invalidRange}
              className="inline-flex items-center gap-1.5 rounded-lg bg-primary px-3 py-2 text-sm font-medium text-primary-foreground disabled:opacity-50"
            >
              <Printer className="size-4" />
              {busy === "pdf" ? "Generating…" : "PDF"}
            </button>
          </div>
        </div>
        {invalidRange ? <p className="mt-3 text-sm text-destructive">The end date is before the start date.</p> : null}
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
          invalidRange ? null : <TableSkeleton rows={6} />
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
                      i === sheetIndex ? "border-primary font-medium text-foreground" : "border-transparent text-muted-foreground hover:text-foreground"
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
                    <button type="button" onClick={() => setPage(Math.max(0, page - 1))} disabled={page === 0} className="rounded-lg border border-border px-2 py-1 text-xs hover:bg-muted disabled:opacity-50">
                      Previous
                    </button>
                    <button type="button" onClick={() => setPage(Math.min(pageCount - 1, page + 1))} disabled={page >= pageCount - 1} className="rounded-lg border border-border px-2 py-1 text-xs hover:bg-muted disabled:opacity-50">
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
                        <th key={`${h}-${i}`} className={`px-3 py-2 font-medium ${numericColumns(sheet)[i] ? "text-right" : ""}`}>
                          {h}
                        </th>
                      ))}
                    </tr>
                  </thead>
                  <tbody>
                    {pageRows.map((row, r) => (
                      <tr key={page * PAGE_SIZE + r} className="border-b border-border last:border-0">
                        {row.map((cell, c) => (
                          <td key={c} className={`px-3 py-2 ${typeof cell === "number" ? "text-right tabular-nums" : ""}`}>
                            <Cell value={cell} />
                          </td>
                        ))}
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            ) : (
              <EmptyState title="Nothing to report" detail="No opportunities match these filters." />
            )}
          </>
        ) : null}
      </div>
    </div>
  );
}
