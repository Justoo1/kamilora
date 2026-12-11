"use client";

import { useRef, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { useQuery } from "@tanstack/react-query";
import { AlertCircle } from "lucide-react";
import { useReactToPrint } from "react-to-print";
import { cn } from "@/lib/utils";
import {
  fetchAccounts,
  fetchGeneralLedgerReport,
  type AccountResponse,
  type GLAccount,
  type GeneralLedgerReportResponse,
} from "@/lib/accounting";
import { exportGeneralLedgerToExcel } from "@/lib/accounting-export";
import { queryKeys } from "@/lib/query-keys";
import { useBrand } from "@/context/brand-context";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { AccessDenied } from "@/components/shared/AccessDenied";
import { AccountingPageHeader, Money, ledger as t } from "../components/ui";
import { ExportMenu } from "../components/export-menu";
import {
  ReportPrintWrapper,
  PrintMoney,
  cell,
  cellRight,
  headerCell,
  headerCellRight,
  sectionRow,
  subtotalRow,
} from "../components/report-print-view";
import { useSettings } from "@/context/settings-context";
import { RangeError, rangeError, useCompanyToday, yearStartOf } from "../components/report-dates";

function AccountSection({
  account,
  onEntryClick,
}: {
  account: GLAccount;
  onEntryClick: (moveName: string) => void;
}) {
  const { formatDate: fmtDate } = useSettings();
  const [expanded, setExpanded] = useState(true);

  return (
    <>
      {/* Account header */}
      <tr
        className="cursor-pointer border-b border-border bg-muted/40 hover:bg-muted/60"
        onClick={() => setExpanded((v) => !v)}
      >
        <td colSpan={6} className="px-4 py-2.5">
          <span className="flex items-center gap-2 text-sm font-bold">
            <span className="font-mono text-xs text-muted-foreground">{account.account_code}</span>
            {account.account_name}
            <span className="ml-1 text-xs font-normal text-muted-foreground">
              ({expanded ? "collapse" : `${account.lines.length} lines`})
            </span>
          </span>
        </td>
        <td className="px-4 py-2.5 text-right">
          <Money value={Number(account.closing_balance)} strong />
        </td>
      </tr>

      {expanded && (
        <>
          {/* Opening balance row */}
          <tr className="border-b border-border bg-muted/20">
            <td className="px-4 py-2 pl-10 text-xs text-muted-foreground italic" colSpan={6}>Opening Balance</td>
            <td className="px-4 py-2 text-right text-xs font-medium">
              <Money value={Number(account.opening_balance)} />
            </td>
          </tr>

          {/* Period lines */}
          {account.lines.map((line, i) => (
            <tr
              key={i}
              onClick={() => onEntryClick(line.move_name)}
              className={cn(t.row, t.rowClickable, "pl-10")}
            >
              <td className={cn(t.cell, "font-mono text-xs", t.muted, "pl-10")}>
                {fmtDate(line.date)}
              </td>
              <td className={t.cell}>
                <span className={t.ref}>{line.move_name}</span>
              </td>
              <td className={cn(t.cell, t.muted)}>
                {line.partner_name ?? "—"}
              </td>
              <td className={cn(t.cell, t.muted)}>
                {line.description ?? "—"}
              </td>
              <td className={cn(t.cell, "text-right")}>
                <Money value={Number(line.debit)} dashZero />
              </td>
              <td className={cn(t.cell, "text-right")}>
                <Money value={Number(line.credit)} dashZero />
              </td>
              <td className={cn(t.cell, "text-right", t.muted)}>
                <Money value={Number(line.balance)} />
              </td>
            </tr>
          ))}

          {/* Period totals row */}
          <tr className={t.subtotalRow}>
            <td colSpan={4} className="px-4 py-2 pl-10 text-right text-xs font-semibold uppercase tracking-wider text-muted-foreground">
              Period Total
            </td>
            <td className="px-4 py-2 text-right">
              <Money value={Number(account.total_debit)} strong />
            </td>
            <td className="px-4 py-2 text-right">
              <Money value={Number(account.total_credit)} strong />
            </td>
            <td className="px-4 py-2" />
          </tr>

          {/* Closing balance row */}
          <tr className="border-b border-border bg-muted/20">
            <td className="px-4 py-2 pl-10 text-xs text-muted-foreground italic" colSpan={6}>Closing Balance</td>
            <td className="px-4 py-2 text-right text-xs font-semibold">
              <Money value={Number(account.closing_balance)} />
            </td>
          </tr>
        </>
      )}
    </>
  );
}

// ── Print content ─────────────────────────────────────────────────────────────

function GLPrintContent({ accounts }: { accounts: GLAccount[] }) {
  return (
    <>
      {accounts.map((account) => (
        <div key={account.account_id} style={{ marginBottom: 16 }}>
          <div style={{ ...sectionRow, fontFamily: "monospace" }}>
            {account.account_code} &nbsp; {account.account_name}
          </div>
          <table style={{ width: "100%", borderCollapse: "collapse" }}>
            <thead>
              <tr>
                <th style={headerCell}>Date</th>
                <th style={headerCell}>Entry</th>
                <th style={headerCell}>Partner</th>
                <th style={headerCell}>Description</th>
                <th style={headerCellRight}>Debit</th>
                <th style={headerCellRight}>Credit</th>
                <th style={headerCellRight}>Balance</th>
              </tr>
            </thead>
            <tbody>
              <tr>
                <td colSpan={6} style={{ ...cell, fontStyle: "italic", color: "#6b7280" }}>Opening Balance</td>
                <td style={{ ...cellRight, fontWeight: 600 }}>
                  <PrintMoney value={Number(account.opening_balance)} />
                </td>
              </tr>
              {account.lines.map((line, i) => (
                <tr key={i}>
                  <td style={{ ...cell, fontFamily: "monospace", fontSize: 9 }}>{line.date}</td>
                  <td style={{ ...cell, fontFamily: "monospace", fontSize: 9 }}>{line.move_name}</td>
                  <td style={cell}>{line.partner_name ?? "—"}</td>
                  <td style={cell}>{line.description ?? "—"}</td>
                  <td style={cellRight}><PrintMoney value={Number(line.debit)} /></td>
                  <td style={cellRight}><PrintMoney value={Number(line.credit)} /></td>
                  <td style={cellRight}><PrintMoney value={Number(line.balance)} /></td>
                </tr>
              ))}
              <tr>
                <td colSpan={4} style={{ ...subtotalRow, textAlign: "right", fontSize: 9 }}>Period Total</td>
                <td style={{ ...subtotalRow, textAlign: "right" }}>
                  <PrintMoney value={Number(account.total_debit)} />
                </td>
                <td style={{ ...subtotalRow, textAlign: "right" }}>
                  <PrintMoney value={Number(account.total_credit)} />
                </td>
                <td style={subtotalRow} />
              </tr>
              <tr>
                <td colSpan={6} style={{ ...cell, fontStyle: "italic", color: "#6b7280" }}>Closing Balance</td>
                <td style={{ ...cellRight, fontWeight: 600 }}>
                  <PrintMoney value={Number(account.closing_balance)} />
                </td>
              </tr>
            </tbody>
          </table>
        </div>
      ))}
    </>
  );
}

// ── Page component ────────────────────────────────────────────────────────────

function GeneralLedgerContent() {
  const router = useRouter();
  const { companyName } = useBrand();
  const searchParams = useSearchParams();

  const [accountFilter, setAccountFilter] = useState(
    searchParams.get("account_id") ?? "all",
  );
  const companyToday = useCompanyToday();
  const [dateFrom, setDateFrom] = useState(
    searchParams.get("date_from") ?? yearStartOf(companyToday),
  );
  const [dateTo, setDateTo] = useState(
    searchParams.get("date_to") ?? companyToday,
  );
  const rangeErr = rangeError(dateFrom, dateTo);

  const printRef = useRef<HTMLDivElement>(null);
  const handlePrint = useReactToPrint({ contentRef: printRef });

  const { data: accounts = [] } = useQuery<AccountResponse[]>({
    queryKey: queryKeys.accounting.accounts(),
    queryFn: () => fetchAccounts(),
    staleTime: 5 * 60 * 1000,
  });

  const params = { dateFrom, dateTo, accountId: accountFilter !== "all" ? accountFilter : undefined };
  const { data: reportData = null, isLoading: loading, error: queryError } = useQuery({
    queryKey: queryKeys.accounting.reports.generalLedger(params),
    queryFn: () => fetchGeneralLedgerReport(
      dateFrom,
      dateTo,
      accountFilter !== "all" ? [accountFilter] : undefined,
    ),
    enabled: !!dateFrom && !!dateTo && !rangeErr,
  });
  const error = queryError?.message ?? null;

  const report: GLAccount[] = reportData?.accounts ?? [];
  const reportMeta = reportData ? { date_from: reportData.date_from, date_to: reportData.date_to } : null;

  const handleEntryClick = (moveName: string) => {
    router.push(`/accounting/journal-entries?entry=${encodeURIComponent(moveName)}`);
  };

  const handleExcel = () => {
    if (!reportMeta) return;
    const fullReport: GeneralLedgerReportResponse = {
      date_from: reportMeta.date_from,
      date_to: reportMeta.date_to,
      accounts: report,
    };
    exportGeneralLedgerToExcel(fullReport, companyName ?? "");
  };

  const totalLines = report.reduce((n, a) => n + a.lines.length, 0);

  return (
    <div className="mx-auto flex w-full max-w-370 flex-col gap-5 p-6">
      <AccountingPageHeader
        crumb={[{ label: "Accounting", href: "/accounting" }, { label: "Reporting" }, { label: "General Ledger" }]}
        title="General Ledger"
        subtitle="Per-account transaction listing with running balance"
        actions={
          <ExportMenu
            onPrint={() => handlePrint()}
            onExcel={handleExcel}
            disabled={loading || report.length === 0}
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
      <div className="flex flex-col gap-3 sm:flex-row sm:flex-wrap sm:items-center">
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
        <select
          value={accountFilter}
          onChange={(e) => setAccountFilter(e.target.value)}
          className="min-w-56 rounded-lg border border-border bg-card px-3 py-2 text-xs font-medium text-foreground focus:outline-none focus:ring-1 focus:ring-primary"
        >
          <option value="all">All Accounts</option>
          {accounts.map((a) => (
            <option key={a.id} value={a.id}>
              {a.code} — {a.name}
            </option>
          ))}
        </select>
        {!loading && (
          <span className="rounded-md bg-muted px-2 py-1 text-xs font-medium text-muted-foreground">
            {report.length} accounts · {totalLines.toLocaleString()} lines
          </span>
        )}
      </div>

      {/* Table */}
      <div className={t.card}>
        <div className="max-h-[70vh] overflow-auto">
          <table className={t.table}>
            <thead>
              <tr>
                <th className={t.th} style={{ width: 120 }}>Date</th>
                <th className={t.th} style={{ width: 150 }}>Entry</th>
                <th className={t.th} style={{ width: 160 }}>Partner</th>
                <th className={t.th}>Description</th>
                <th className={t.thRight} style={{ width: 120 }}>Debit</th>
                <th className={t.thRight} style={{ width: 120 }}>Credit</th>
                <th className={t.thRight} style={{ width: 130 }}>Balance</th>
              </tr>
            </thead>
            <tbody>
              {loading ? (
                Array.from({ length: 10 }).map((_, i) => (
                  <tr key={i} className="animate-pulse border-b border-border">
                    {Array.from({ length: 7 }).map((__, j) => (
                      <td key={j} className="px-4 py-3">
                        <div className="h-3 w-full rounded bg-muted" />
                      </td>
                    ))}
                  </tr>
                ))
              ) : report.length === 0 ? (
                <tr>
                  <td colSpan={7} className="px-4 py-14 text-center text-sm text-muted-foreground">
                    No posted activity in this date range.
                  </td>
                </tr>
              ) : (
                report.map((account) => (
                  <AccountSection
                    key={account.account_id}
                    account={account}
                    onEntryClick={handleEntryClick}
                  />
                ))
              )}
            </tbody>
          </table>
        </div>
      </div>

      {/* Hidden print target */}
      <div style={{ display: "none" }}>
        <div ref={printRef}>
          <ReportPrintWrapper
            title="General Ledger"
            subtitle={reportMeta ? `${reportMeta.date_from} to ${reportMeta.date_to}` : `${dateFrom} to ${dateTo}`}
          >
            <GLPrintContent accounts={report} />
          </ReportPrintWrapper>
        </div>
      </div>
    </div>
  );
}

export default function GeneralLedgerPage() {
  return (
    <PermissionGate appId="accounts" action="read" fallback={<AccessDenied />}>
      <GeneralLedgerContent />
    </PermissionGate>
  );
}
