"use client";

import { useRef, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { AlertCircle } from "lucide-react";
import { useReactToPrint } from "react-to-print";
import { cn } from "@/lib/utils";
import {
  fetchTrialBalanceReport,
  type TrialBalanceReport,
  type TrialBalanceTotals,
} from "@/lib/accounting";
import { exportTrialBalanceToExcel } from "@/lib/accounting-export";
import { queryKeys } from "@/lib/query-keys";
import { useBrand } from "@/context/brand-context";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { AccessDenied } from "@/components/shared/AccessDenied";
import { AccountingPageHeader, Money, ledger as t } from "../../components/ui";
import { ExportMenu } from "../../components/export-menu";
import {
  ReportPrintWrapper,
  PrintMoney,
  cell,
  cellRight,
  headerCell,
  headerCellRight,
  subtotalRow,
  subtotalCellRight,
} from "../../components/report-print-view";
import { RangeError, rangeError, useCompanyToday, yearStartOf } from "../../components/report-dates";


function AmtCell({ value }: { value: number }) {
  return (
    <td className={cn(t.cell, "text-right")}>
      <Money value={value} dashZero />
    </td>
  );
}

function TotalsRow({
  totals,
  label,
  showAll = true,
}: {
  totals: TrialBalanceTotals;
  label: string;
  showAll?: boolean;
}) {
  return (
    <tr className={t.subtotalRow}>
      <td colSpan={2} className="px-4 py-2.5 text-right text-xs font-semibold uppercase tracking-wider text-muted-foreground">
        {label}
      </td>
      {showAll && (
        <>
          <AmtCell value={Number(totals.opening_debit)} />
          <AmtCell value={Number(totals.opening_credit)} />
          <AmtCell value={Number(totals.period_debit)} />
          <AmtCell value={Number(totals.period_credit)} />
        </>
      )}
      <AmtCell value={Number(totals.closing_debit)} />
      <AmtCell value={Number(totals.closing_credit)} />
    </tr>
  );
}

// ── Print content ─────────────────────────────────────────────────────────────

function TrialBalancePrintContent({ report }: { report: TrialBalanceReport }) {
  const borderLeft = "1px solid #d1d5db";
  return (
    <table style={{ width: "100%", borderCollapse: "collapse", fontSize: 9 }}>
      <thead>
        <tr>
          <th style={{ ...headerCell, width: 70 }}>Code</th>
          <th style={headerCell}>Account</th>
          <th style={{ ...headerCellRight, borderLeft, width: 80 }} colSpan={2}>Opening</th>
          <th style={{ ...headerCellRight, borderLeft, width: 80 }} colSpan={2}>Period</th>
          <th style={{ ...headerCellRight, borderLeft, width: 80 }} colSpan={2}>Closing</th>
        </tr>
        <tr>
          <th style={headerCell} />
          <th style={headerCell} />
          <th style={{ ...headerCellRight, borderLeft }}>Dr</th>
          <th style={headerCellRight}>Cr</th>
          <th style={{ ...headerCellRight, borderLeft }}>Dr</th>
          <th style={headerCellRight}>Cr</th>
          <th style={{ ...headerCellRight, borderLeft }}>Dr</th>
          <th style={headerCellRight}>Cr</th>
        </tr>
      </thead>
      <tbody>
        {report.accounts.map((a) => (
          <tr key={a.account_id}>
            <td style={{ ...cell, fontFamily: "monospace" }}>{a.account_code}</td>
            <td style={cell}>{a.account_name}</td>
            <td style={{ ...cellRight, borderLeft }}><PrintMoney value={Number(a.opening_debit)} /></td>
            <td style={cellRight}><PrintMoney value={Number(a.opening_credit)} /></td>
            <td style={{ ...cellRight, borderLeft }}><PrintMoney value={Number(a.period_debit)} /></td>
            <td style={cellRight}><PrintMoney value={Number(a.period_credit)} /></td>
            <td style={{ ...cellRight, borderLeft }}><PrintMoney value={Number(a.closing_debit)} /></td>
            <td style={cellRight}><PrintMoney value={Number(a.closing_credit)} /></td>
          </tr>
        ))}
      </tbody>
      <tfoot>
        <tr>
          <td colSpan={2} style={{ ...subtotalRow, textAlign: "right", fontSize: 9 }}>Totals</td>
          <td style={{ ...subtotalCellRight, borderLeft }}><PrintMoney value={Number(report.totals.opening_debit)} /></td>
          <td style={subtotalCellRight}><PrintMoney value={Number(report.totals.opening_credit)} /></td>
          <td style={{ ...subtotalCellRight, borderLeft }}><PrintMoney value={Number(report.totals.period_debit)} /></td>
          <td style={subtotalCellRight}><PrintMoney value={Number(report.totals.period_credit)} /></td>
          <td style={{ ...subtotalCellRight, borderLeft }}><PrintMoney value={Number(report.totals.closing_debit)} /></td>
          <td style={subtotalCellRight}><PrintMoney value={Number(report.totals.closing_credit)} /></td>
        </tr>
      </tfoot>
    </table>
  );
}

// ── Page component ────────────────────────────────────────────────────────────

function TrialBalanceContent() {
  const { companyName } = useBrand();
  const companyToday = useCompanyToday();
  const [dateFrom, setDateFrom] = useState(yearStartOf(companyToday));
  const [dateTo, setDateTo] = useState(companyToday);
  const rangeErr = rangeError(dateFrom, dateTo);
  const [showAll, setShowAll] = useState(true);
  const colCount = showAll ? 8 : 4;

  const printRef = useRef<HTMLDivElement>(null);
  const handlePrint = useReactToPrint({ contentRef: printRef });

  const params = { dateFrom, dateTo };
  const { data: report = null, isLoading: loading, error: queryError } = useQuery({
    queryKey: queryKeys.accounting.reports.trialBalance(params),
    queryFn: () => fetchTrialBalanceReport(dateFrom, dateTo),
    enabled: !!dateFrom && !!dateTo && !rangeErr,
  });
  const error = queryError?.message ?? null;

  return (
    <div className="mx-auto flex w-full max-w-370 flex-col gap-5 p-6">
      <AccountingPageHeader
        crumb={[
          { label: "Accounting", href: "/accounting" },
          { label: "Reporting" },
          { label: "Trial Balance" },
        ]}
        title="Trial Balance"
        subtitle="Opening, period, and closing debit/credit per account"
        actions={
          <ExportMenu
            onPrint={() => handlePrint()}
            onExcel={() => report && exportTrialBalanceToExcel(report, companyName ?? "")}
            disabled={loading || !report}
          />
        }
      />

      {error && (
        <div className="flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
          <AlertCircle className="size-4 shrink-0" />
          {error}
        </div>
      )}

      {/* Filters */}
      <div className="flex flex-wrap items-center gap-3">
        <label className="flex items-center gap-2 text-xs font-medium text-muted-foreground">
          From
          <input
            type="date"
            value={dateFrom}
            max={dateTo || undefined}
            onChange={(e) => setDateFrom(e.target.value)}
            className="rounded-lg border border-border bg-card px-2.5 py-1.5 text-xs font-medium text-foreground focus:outline-none focus:ring-1 focus:ring-primary"
          />
        </label>
        <label className="flex items-center gap-2 text-xs font-medium text-muted-foreground">
          To
          <input
            type="date"
            value={dateTo}
            min={dateFrom || undefined}
            onChange={(e) => setDateTo(e.target.value)}
            className="rounded-lg border border-border bg-card px-2.5 py-1.5 text-xs font-medium text-foreground focus:outline-none focus:ring-1 focus:ring-primary"
          />
        </label>
        <RangeError message={rangeErr} />
        <div className="ml-auto inline-flex rounded-lg border border-border bg-card p-0.5 text-xs font-medium">
          {([["all", "All columns"], ["closing", "Closing only"]] as const).map(([mode, lbl]) => (
            <button
              key={mode}
              type="button"
              onClick={() => setShowAll(mode === "all")}
              className={cn(
                "rounded-md px-3 py-1 transition-colors",
                (mode === "all") === showAll
                  ? "bg-primary text-primary-foreground"
                  : "text-muted-foreground hover:text-foreground",
              )}
            >
              {lbl}
            </button>
          ))}
        </div>
      </div>

      {/* Table */}
      <div className={t.card}>
        <div className="overflow-auto">
          <table className={t.table}>
            <thead>
              <tr>
                <th className={t.th} style={{ width: 90 }}>Code</th>
                <th className={t.th}>Account</th>
                {showAll && (
                  <>
                    <th className={cn(t.thRight, "border-l border-border")} colSpan={2}>Opening</th>
                    <th className={cn(t.thRight, "border-l border-border")} colSpan={2}>Period</th>
                  </>
                )}
                <th className={cn(t.thRight, "border-l border-border")} colSpan={2}>Closing</th>
              </tr>
              <tr className="border-b border-border bg-muted/20">
                <th className={t.th} />
                <th className={t.th} />
                {showAll && (
                  <>
                    <th className={cn(t.thRight, "border-l border-border")} style={{ width: 110 }}>Dr</th>
                    <th className={t.thRight} style={{ width: 110 }}>Cr</th>
                    <th className={cn(t.thRight, "border-l border-border")} style={{ width: 110 }}>Dr</th>
                    <th className={t.thRight} style={{ width: 110 }}>Cr</th>
                  </>
                )}
                <th className={cn(t.thRight, "border-l border-border")} style={{ width: 110 }}>Dr</th>
                <th className={t.thRight} style={{ width: 110 }}>Cr</th>
              </tr>
            </thead>
            <tbody>
              {loading ? (
                Array.from({ length: 12 }).map((_, i) => (
                  <tr key={i} className="animate-pulse border-b border-border">
                    {Array.from({ length: colCount }).map((__, j) => (
                      <td key={j} className="px-4 py-3">
                        <div className="h-3 w-full rounded bg-muted" />
                      </td>
                    ))}
                  </tr>
                ))
              ) : !report || report.accounts.length === 0 ? (
                <tr>
                  <td colSpan={colCount} className="px-4 py-14 text-center text-sm text-muted-foreground">
                    No posted activity in this date range.
                  </td>
                </tr>
              ) : (
                report.accounts.map((a) => (
                  <tr key={a.account_id} className={t.row}>
                    <td className={cn(t.cell, "font-mono text-xs text-muted-foreground")}>{a.account_code}</td>
                    <td className={t.cell}>{a.account_name}</td>
                    {showAll && (
                      <>
                        <td className={cn(t.cell, "text-right border-l border-border")}>
                          <Money value={Number(a.opening_debit)} dashZero />
                        </td>
                        <td className={cn(t.cell, "text-right")}>
                          <Money value={Number(a.opening_credit)} dashZero />
                        </td>
                        <td className={cn(t.cell, "text-right border-l border-border")}>
                          <Money value={Number(a.period_debit)} dashZero />
                        </td>
                        <td className={cn(t.cell, "text-right")}>
                          <Money value={Number(a.period_credit)} dashZero />
                        </td>
                      </>
                    )}
                    <td className={cn(t.cell, "text-right border-l border-border")}>
                      <Money value={Number(a.closing_debit)} dashZero />
                    </td>
                    <td className={cn(t.cell, "text-right")}>
                      <Money value={Number(a.closing_credit)} dashZero />
                    </td>
                  </tr>
                ))
              )}
            </tbody>
            {!loading && report && report.accounts.length > 0 && (
              <tfoot>
                <TotalsRow totals={report.totals} label="Totals" showAll={showAll} />
              </tfoot>
            )}
          </table>
        </div>
      </div>

      {/* Hidden print target */}
      {report && report.accounts.length > 0 && (
        <div style={{ display: "none" }}>
          <div ref={printRef}>
            <ReportPrintWrapper
              title="Trial Balance"
              subtitle={`${dateFrom} to ${dateTo}`}
            >
              <TrialBalancePrintContent report={report} />
            </ReportPrintWrapper>
          </div>
        </div>
      )}
    </div>
  );
}

export default function TrialBalancePage() {
  return (
    <PermissionGate appId="accounts" action="read" fallback={<AccessDenied />}>
      <TrialBalanceContent />
    </PermissionGate>
  );
}
