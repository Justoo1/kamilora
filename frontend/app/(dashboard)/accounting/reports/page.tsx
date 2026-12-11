"use client";

import { useRef, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { queryKeys } from "@/lib/query-keys";
import { useRouter, useSearchParams } from "next/navigation";
import { AlertCircle } from "lucide-react";
import { useReactToPrint } from "react-to-print";
import { cn } from "@/lib/utils";
import {
  fetchBalanceSheetReport,
  fetchProfitAndLossReport,
  type BalanceSheetReport,
  type ProfitAndLossReport,
  type PLSection,
} from "@/lib/accounting";
import {
  exportBalanceSheetToExcel,
  exportProfitAndLossToExcel,
} from "@/lib/accounting-export";
import { useBrand } from "@/context/brand-context";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { AccessDenied } from "@/components/shared/AccessDenied";
import { AccountingPageHeader, Money } from "../components/ui";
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
  subtotalCellRight,
} from "../components/report-print-view";
import { RangeError, rangeError, useCompanyToday, yearStartOf } from "../components/report-dates";

type Tab = "bs" | "pl";

const CURRENCY = "USD";

function DateInput({
  label,
  value,
  onChange,
  min,
  max,
}: {
  label: string;
  value: string;
  onChange: (v: string) => void;
  min?: string;
  max?: string;
}) {
  return (
    <label className="flex items-center gap-2 text-xs font-medium text-muted-foreground">
      {label}
      <input
        type="date"
        value={value}
        min={min || undefined}
        max={max || undefined}
        onChange={(e) => onChange(e.target.value)}
        className="rounded-lg border border-border bg-card px-2.5 py-1.5 text-xs font-medium text-foreground focus:outline-none focus:ring-1 focus:ring-primary"
      />
    </label>
  );
}

function StatementRow({
  label,
  code,
  value,
  indent = 0,
  bold = false,
  sign = false,
  onClick,
}: {
  label: string;
  code?: string;
  value: number;
  indent?: number;
  bold?: boolean;
  sign?: boolean;
  onClick?: () => void;
}) {
  return (
    <div
      onClick={onClick}
      className={cn(
        "flex items-center justify-between border-b border-border px-5",
        bold ? "bg-muted/40 py-3" : "py-2",
        onClick && "cursor-pointer hover:bg-muted/30",
      )}
      style={{ paddingLeft: 20 + indent }}
    >
      <span className={cn("flex items-center gap-2", bold ? "text-sm font-bold" : "text-sm font-medium")}>
        {code && <span className="font-mono text-xs text-muted-foreground">{code}</span>}
        {label}
      </span>
      <Money value={value} currency={CURRENCY} strong={bold} sign={sign} />
    </div>
  );
}

// ── Balance Sheet ─────────────────────────────────────────────────────────────

function BSPrintContent({ report }: { report: BalanceSheetReport }) {
  const subSection = (title: string, section: BalanceSheetReport["current_assets"]) => {
    if (section.accounts.length === 0) return null;
    return (
      <>
        <tr><td colSpan={3} style={{ ...cell, fontWeight: 700, paddingTop: 4 }}>{title}</td></tr>
        {section.accounts.map((a) => (
          <tr key={a.account_id}>
            <td style={{ ...cell, fontFamily: "monospace", fontSize: 9 }}>{a.account_code}</td>
            <td style={cell}>{a.account_name}</td>
            <td style={cellRight}><PrintMoney value={Number(a.balance)} /></td>
          </tr>
        ))}
        <tr>
          <td colSpan={2} style={cell}>Total {title}</td>
          <td style={cellRight}><PrintMoney value={Number(section.total)} /></td>
        </tr>
      </>
    );
  };
  const subtotal = (label: string, value: number, bold = false) => (
    <tr>
      <td colSpan={2} style={bold ? { ...subtotalRow, fontWeight: 800 } : subtotalRow}>{label}</td>
      <td style={bold ? { ...subtotalCellRight, fontWeight: 800 } : subtotalCellRight}>
        <PrintMoney value={Number(value)} />
      </td>
    </tr>
  );
  const spacer = <tr><td colSpan={3} style={{ height: 8 }} /></tr>;

  return (
    <table style={{ width: "100%", borderCollapse: "collapse" }}>
      <thead>
        <tr>
          <th style={headerCell}>Code</th>
          <th style={headerCell}>Account</th>
          <th style={headerCellRight}>Balance</th>
        </tr>
      </thead>
      <tbody>
        <tr><td colSpan={3} style={sectionRow}>ASSETS</td></tr>
        {subSection("Current Assets", report.current_assets)}
        {subSection("Non-Current Assets", report.non_current_assets)}
        {subtotal("Total Assets", report.total_assets)}
        {spacer}
        <tr><td colSpan={3} style={sectionRow}>LIABILITIES</td></tr>
        {subSection("Current Liabilities", report.current_liabilities)}
        {subSection("Non-Current Liabilities", report.non_current_liabilities)}
        {subtotal("Total Liabilities", report.total_liabilities)}
        {spacer}
        <tr><td colSpan={3} style={sectionRow}>EQUITY</td></tr>
        {report.equity.accounts.map((a) => (
          <tr key={a.account_id}>
            <td style={{ ...cell, fontFamily: "monospace", fontSize: 9 }}>{a.account_code}</td>
            <td style={cell}>{a.account_name}</td>
            <td style={cellRight}><PrintMoney value={Number(a.balance)} /></td>
          </tr>
        ))}
        <tr>
          <td colSpan={2} style={cell}>Current Year Earnings</td>
          <td style={cellRight}><PrintMoney value={Number(report.current_year_earnings)} /></td>
        </tr>
        {subtotal("Total Equity", report.total_equity)}
        {spacer}
        {subtotal("Total Liabilities + Equity", report.total_liabilities_and_equity, true)}
      </tbody>
    </table>
  );
}

function BSContent({ asOfDate }: { asOfDate: string }) {
  const router = useRouter();
  const { companyName } = useBrand();
  const printRef = useRef<HTMLDivElement>(null);
  const handlePrint = useReactToPrint({ contentRef: printRef });

  const { data: report, isLoading: loading, error: queryError } = useQuery({
    queryKey: queryKeys.accounting.reports.balanceSheet({ asOfDate }),
    queryFn: () => fetchBalanceSheetReport(asOfDate),
    enabled: !!asOfDate,
  });
  const error = queryError?.message ?? null;

  const goAccount = (id: string) => router.push(`/accounting/chart-of-accounts/${id}`);

  const majorHeader = (title: string) => (
    <div className="bg-muted/60 px-5 py-2.5 text-sm font-bold tracking-tight">{title}</div>
  );
  const renderSub = (title: string, section: BalanceSheetReport["current_assets"]) => {
    if (section.accounts.length === 0) return null;
    return (
      <>
        <div className="px-5 py-1.5 text-xs font-semibold uppercase tracking-wide text-muted-foreground">
          {title}
        </div>
        {section.accounts.map((a) => (
          <StatementRow
            key={a.account_id}
            code={a.account_code}
            label={a.account_name}
            value={Number(a.balance)}
            indent={22}
            onClick={() => goAccount(a.account_id)}
          />
        ))}
        <StatementRow label={`Total ${title}`} value={Number(section.total)} indent={14} />
      </>
    );
  };

  if (loading) return <div className="h-96 max-w-3xl animate-pulse rounded-xl border border-border bg-card" />;
  if (error) return (
    <div className="flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive max-w-3xl">
      <AlertCircle className="size-4 shrink-0" />{error}
    </div>
  );
  if (!report) return null;

  const balances = Math.abs(report.total_assets - report.total_liabilities_and_equity) < 0.005;

  return (
    <>
      <div className="flex justify-end max-w-full">
        <ExportMenu
          onPrint={() => handlePrint()}
          onExcel={() => exportBalanceSheetToExcel(report, companyName ?? "")}
          disabled={!report}
        />
      </div>

      <div className="max-w-full overflow-hidden rounded-xl border border-border bg-card shadow-sm">
        {majorHeader("Assets")}
        {renderSub("Current Assets", report.current_assets)}
        {renderSub("Non-Current Assets", report.non_current_assets)}
        <StatementRow label="Total Assets" value={Number(report.total_assets)} bold />

        <div className="h-2 bg-muted/20" />
        {majorHeader("Liabilities")}
        {renderSub("Current Liabilities", report.current_liabilities)}
        {renderSub("Non-Current Liabilities", report.non_current_liabilities)}
        <StatementRow label="Total Liabilities" value={Number(report.total_liabilities)} bold />

        {majorHeader("Equity")}
        {report.equity.accounts.map((a) => (
          <StatementRow
            key={a.account_id}
            code={a.account_code}
            label={a.account_name}
            value={Number(a.balance)}
            indent={14}
            onClick={() => goAccount(a.account_id)}
          />
        ))}
        <StatementRow
          label="Current Year Earnings"
          value={Number(report.current_year_earnings)}
          indent={14}
          sign
        />
        <StatementRow label="Total Equity" value={Number(report.total_equity)} bold />

        <div className="h-2 bg-muted/20" />
        <StatementRow
          label="Total Liabilities + Equity"
          value={Number(report.total_liabilities_and_equity)}
          bold
        />
      </div>
      {!balances && (
        <div className="mt-2 flex items-center gap-2 rounded-lg border border-amber-500/30 bg-amber-500/5 px-4 py-2 text-xs text-amber-600 dark:text-amber-400 max-w-3xl">
          <AlertCircle className="size-3.5 shrink-0" />
          Assets and Liabilities + Equity differ by{" "}
          {(report.total_assets - report.total_liabilities_and_equity).toFixed(2)} — the ledger may
          have an unbalanced entry.
        </div>
      )}

      {/* Hidden print target */}
      <div style={{ display: "none" }}>
        <div ref={printRef}>
          <ReportPrintWrapper title="Balance Sheet" subtitle={`As of ${asOfDate}`}>
            <BSPrintContent report={report} />
          </ReportPrintWrapper>
        </div>
      </div>
    </>
  );
}

// ── Profit & Loss ─────────────────────────────────────────────────────────────

function PLPrintContent({ report }: { report: ProfitAndLossReport }) {
  const sectionRows = (title: string, section: PLSection, totalLabel: string) => {
    if (section.accounts.length === 0) return null;
    return (
      <>
        <tr><td colSpan={3} style={sectionRow}>{title}</td></tr>
        {section.accounts.map((a) => (
          <tr key={a.account_id}>
            <td style={{ ...cell, fontFamily: "monospace", fontSize: 9 }}>{a.account_code}</td>
            <td style={cell}>{a.account_name}</td>
            <td style={cellRight}><PrintMoney value={Number(a.balance)} /></td>
          </tr>
        ))}
        <tr>
          <td colSpan={2} style={subtotalRow}>{totalLabel}</td>
          <td style={subtotalCellRight}><PrintMoney value={Number(section.total)} /></td>
        </tr>
      </>
    );
  };
  const subtotalRowEl = (label: string, value: number) => (
    <tr>
      <td colSpan={2} style={subtotalRow}>{label}</td>
      <td style={subtotalCellRight}><PrintMoney value={Number(value)} /></td>
    </tr>
  );
  const spacer = <tr><td colSpan={3} style={{ height: 8 }} /></tr>;

  const hasOther =
    report.other_income.accounts.length > 0 || report.other_expenses.accounts.length > 0;
  const hasTax = report.income_tax.accounts.length > 0;

  return (
    <table style={{ width: "100%", borderCollapse: "collapse" }}>
      <thead>
        <tr>
          <th style={headerCell}>Code</th>
          <th style={headerCell}>Account</th>
          <th style={headerCellRight}>Amount</th>
        </tr>
      </thead>
      <tbody>
        {sectionRows("OPERATING REVENUE", report.operating_revenue, "Total Operating Revenue")}
        {sectionRows("COST OF GOODS SOLD", report.cost_of_sales, "Total Cost of Goods Sold")}
        {subtotalRowEl("Gross Profit", report.gross_profit)}
        {spacer}
        {sectionRows("OPERATING EXPENSES", report.operating_expenses, "Total Operating Expenses")}
        {subtotalRowEl("Operating Income", report.operating_income)}
        {hasOther && spacer}
        {hasOther && sectionRows("OTHER INCOME", report.other_income, "Total Other Income")}
        {hasOther && sectionRows("OTHER EXPENSES", report.other_expenses, "Total Other Expenses")}
        {(hasOther || hasTax) && subtotalRowEl("Income Before Tax", report.income_before_tax)}
        {hasTax && spacer}
        {hasTax && sectionRows("INCOME TAX", report.income_tax, "Total Income Tax")}
        {spacer}
        {subtotalRowEl("Net Profit", report.net_profit)}
      </tbody>
    </table>
  );
}

function PLContent({ dateFrom, dateTo }: { dateFrom: string; dateTo: string }) {
  const router = useRouter();
  const { companyName } = useBrand();
  const printRef = useRef<HTMLDivElement>(null);
  const handlePrint = useReactToPrint({ contentRef: printRef });

  const { data: report, isLoading: loading, error: queryError } = useQuery({
    queryKey: queryKeys.accounting.reports.profitAndLoss({ dateFrom, dateTo }),
    queryFn: () => fetchProfitAndLossReport(dateFrom, dateTo),
    // A backwards range is refused under the "To" field, not requested (CB-01).
    enabled: !!(dateFrom && dateTo) && dateFrom <= dateTo,
  });
  const error = queryError?.message ?? null;

  const goAccount = (id: string) => router.push(`/accounting/chart-of-accounts/${id}`);

  const renderSection = (title: string, section: PLSection) => {
    if (section.accounts.length === 0) return null;
    return (
      <>
        <div className="bg-muted/60 px-5 py-2.5 text-sm font-bold tracking-tight">{title}</div>
        {section.accounts.map((a) => (
          <StatementRow
            key={a.account_id}
            code={a.account_code}
            label={a.account_name}
            value={Number(a.balance)}
            indent={14}
            onClick={() => goAccount(a.account_id)}
          />
        ))}
        <StatementRow label={`Total ${title}`} value={Number(section.total)} bold />
      </>
    );
  };

  if (loading) return <div className="h-64 max-w-3xl animate-pulse rounded-xl border border-border bg-card" />;
  if (error) return (
    <div className="flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive max-w-3xl">
      <AlertCircle className="size-4 shrink-0" />{error}
    </div>
  );
  if (!report) return null;

  const hasOther =
    report.other_income.accounts.length > 0 || report.other_expenses.accounts.length > 0;
  const hasTax = report.income_tax.accounts.length > 0;

  return (
    <>
      <div className="flex justify-end max-w-full">
        <ExportMenu
          onPrint={() => handlePrint()}
          onExcel={() => exportProfitAndLossToExcel(report, companyName ?? "")}
          disabled={!report}
        />
      </div>

      <div className="max-w-full overflow-hidden rounded-xl border border-border bg-card shadow-sm">
        {renderSection("Operating Revenue", report.operating_revenue)}
        {renderSection("Cost of Goods Sold", report.cost_of_sales)}
        <StatementRow label="Gross Profit" value={Number(report.gross_profit)} bold sign />
        <div className="h-2 bg-muted/20" />
        {renderSection("Operating Expenses", report.operating_expenses)}
        <StatementRow label="Operating Income" value={Number(report.operating_income)} bold sign />
        {hasOther && (
          <>
            <div className="h-2 bg-muted/20" />
            {renderSection("Other Income", report.other_income)}
            {renderSection("Other Expenses", report.other_expenses)}
          </>
        )}
        {(hasOther || hasTax) && (
          <StatementRow label="Income Before Tax" value={Number(report.income_before_tax)} bold sign />
        )}
        {hasTax && (
          <>
            <div className="h-2 bg-muted/20" />
            {renderSection("Income Tax", report.income_tax)}
          </>
        )}
        <StatementRow label="Net Profit" value={Number(report.net_profit)} bold sign />
      </div>

      {/* Hidden print target */}
      <div style={{ display: "none" }}>
        <div ref={printRef}>
          <ReportPrintWrapper
            title="Profit & Loss"
            subtitle={`${dateFrom} to ${dateTo}`}
          >
            <PLPrintContent report={report} />
          </ReportPrintWrapper>
        </div>
      </div>
    </>
  );
}

// ── Page ──────────────────────────────────────────────────────────────────────

function ReportsContent() {
  const searchParams = useSearchParams();
  const initialTab = (searchParams.get("tab") as Tab | null) ?? "bs";
  const [tab, setTab] = useState<Tab>(initialTab);

  const companyToday = useCompanyToday();
  const [asOfDate, setAsOfDate] = useState(companyToday);
  const [plFrom, setPlFrom] = useState(yearStartOf(companyToday));
  const [plTo, setPlTo] = useState(companyToday);
  const plRangeErr = rangeError(plFrom, plTo);

  const tabLabel = tab === "bs" ? "Balance Sheet" : "Profit & Loss";

  return (
    <div className="mx-auto flex w-full max-w-370 flex-col gap-5 p-6">
      <AccountingPageHeader
        crumb={[
          { label: "Accounting", href: "/accounting" },
          { label: "Reporting" },
          { label: tabLabel },
        ]}
        title="Financial Reports"
        subtitle="Computed from posted ledger balances"
      />

      {/* Tabs + date filters */}
      <div className="flex flex-wrap items-center gap-3">
        <div className="flex items-center gap-1 rounded-lg border border-border bg-card p-1">
          {([["bs", "Balance Sheet"], ["pl", "Profit & Loss"]] as const).map(([value, label]) => (
            <button
              key={value}
              onClick={() => setTab(value)}
              className={cn(
                "rounded-md px-3.5 py-1.5 text-xs font-semibold transition-colors",
                tab === value ? "bg-accent text-accent-foreground" : "text-muted-foreground hover:text-foreground",
              )}
            >
              {label}
            </button>
          ))}
        </div>

        {tab === "bs" ? (
          <DateInput label="As of" value={asOfDate} onChange={setAsOfDate} />
        ) : (
          <>
            <DateInput label="From" value={plFrom} onChange={setPlFrom} max={plTo} />
            <DateInput label="To" value={plTo} onChange={setPlTo} min={plFrom} />
            <RangeError message={plRangeErr} />
          </>
        )}
      </div>

      {tab === "bs" ? (
        <BSContent asOfDate={asOfDate} />
      ) : (
        <PLContent dateFrom={plFrom} dateTo={plTo} />
      )}
    </div>
  );
}

export default function ReportsPage() {
  return (
    <PermissionGate appId="accounts" action="read" fallback={<AccessDenied />}>
      <ReportsContent />
    </PermissionGate>
  );
}
