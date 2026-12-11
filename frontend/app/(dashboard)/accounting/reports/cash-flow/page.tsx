"use client";

import React, { useRef, useState } from "react";
import { useRouter } from "next/navigation";
import { useQuery } from "@tanstack/react-query";
import { AlertCircle, ChevronDown, ChevronRight, MoreVertical } from "lucide-react";
import { useReactToPrint } from "react-to-print";
import { cn } from "@/lib/utils";
import {
  fetchCashFlowReport,
  type CashFlowReport,
  type CashFlowSectionResult,
  type CashFlowAccountLine,
} from "@/lib/accounting";
import { queryKeys } from "@/lib/query-keys";
import { useBrand } from "@/context/brand-context";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { AccessDenied } from "@/components/shared/AccessDenied";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { AccountingPageHeader, Money } from "../../components/ui";
import { ExportMenu } from "../../components/export-menu";
import {
  ReportPrintWrapper,
  PrintMoney,
  cell,
  cellRight,
  sectionRow,
  subtotalRow,
  subtotalCellRight,
} from "../../components/report-print-view";
import { RangeError, monthStartOf, rangeError, useCompanyToday } from "../../components/report-dates";

// ── Account line row with 3-dot menu ──────────────────────────────────────────

function AccountLineRow({
  line,
  dateFrom,
  dateTo,
}: {
  line: CashFlowAccountLine;
  dateFrom: string;
  dateTo: string;
}) {
  const router = useRouter();

  return (
    <div className="flex items-center justify-between border-b border-border px-5 py-2.5 hover:bg-muted/20">
      <div className="flex items-center gap-2 min-w-0">
        <span className="font-mono text-xs text-muted-foreground shrink-0">{line.account_code}</span>
        <span className="text-sm font-medium truncate">{line.account_name}</span>
      </div>
      <div className="flex items-center gap-2 shrink-0">
        <Money value={Number(line.amount)} sign />
        <DropdownMenu>
          <DropdownMenuTrigger asChild>
            <button
              type="button"
              className="rounded p-1 text-muted-foreground hover:bg-muted hover:text-foreground"
            >
              <MoreVertical className="size-3.5" />
            </button>
          </DropdownMenuTrigger>
          <DropdownMenuContent align="end">
            <DropdownMenuItem
              onClick={() =>
                router.push(
                  `/accounting/general-ledger?account_id=${line.account_id}&date_from=${dateFrom}&date_to=${dateTo}`,
                )
              }
            >
              View in General Ledger
            </DropdownMenuItem>
          </DropdownMenuContent>
        </DropdownMenu>
      </div>
    </div>
  );
}

// ── Collapsible section block ─────────────────────────────────────────────────

function SectionBlock({
  section,
  expanded,
  onToggle,
  dateFrom,
  dateTo,
}: {
  section: CashFlowSectionResult;
  expanded: boolean;
  onToggle: () => void;
  dateFrom: string;
  dateTo: string;
}) {
  const isEmpty = section.lines.length === 0;

  return (
    <div className="overflow-hidden rounded-xl border border-border bg-card shadow-sm">
      {/* Section header — always clickable */}
      <button
        type="button"
        onClick={onToggle}
        className="flex w-full items-center justify-between bg-muted/50 px-5 py-3 hover:bg-muted/70 transition-colors"
      >
        <div className="flex items-center gap-2">
          {expanded ? (
            <ChevronDown className="size-4 text-muted-foreground" />
          ) : (
            <ChevronRight className="size-4 text-muted-foreground" />
          )}
          <span className="text-sm font-bold">{section.label}</span>
          {isEmpty && (
            <span className="text-xs text-muted-foreground font-normal">(no activity)</span>
          )}
        </div>
        <Money value={Number(section.total)} strong sign />
      </button>

      {/* Account lines */}
      {expanded && !isEmpty && (
        <div>
          {section.lines.map((line) => (
            <AccountLineRow
              key={line.account_id}
              line={line}
              dateFrom={dateFrom}
              dateTo={dateTo}
            />
          ))}
        </div>
      )}
    </div>
  );
}

// ── Print content ─────────────────────────────────────────────────────────────

function CashFlowPrintContent({ report }: { report: CashFlowReport }) {
  return (
    <table style={{ width: "100%", borderCollapse: "collapse" }}>
      <tbody>
        <tr>
          <td style={{ ...sectionRow, width: "70%" }}>Opening Cash Balance</td>
          <td style={{ ...subtotalCellRight, width: "30%" }}>
            <PrintMoney value={Number(report.opening_cash_balance)} />
          </td>
        </tr>

        {report.sections.map((section) => (
          <React.Fragment key={section.key}>
            <tr>
              <td colSpan={2} style={{ height: 8 }} />
            </tr>
            <tr>
              <td colSpan={2} style={sectionRow}>{section.label.toUpperCase()}</td>
            </tr>
            {section.lines.length === 0 ? (
              <tr>
                <td colSpan={2} style={{ ...cell, color: "#9ca3af", fontStyle: "italic" }}>
                  No activity.
                </td>
              </tr>
            ) : (
              section.lines.map((line) => (
                <tr key={line.account_id}>
                  <td style={{ ...cell, paddingLeft: 20 }}>
                    {line.account_code} — {line.account_name}
                  </td>
                  <td style={cellRight}><PrintMoney value={Number(line.amount)} /></td>
                </tr>
              ))
            )}
            <tr>
              <td style={subtotalRow}>Total {section.label}</td>
              <td style={subtotalCellRight}><PrintMoney value={Number(section.total)} /></td>
            </tr>
          </React.Fragment>
        ))}

        <tr><td colSpan={2} style={{ height: 8 }} /></tr>
        <tr>
          <td style={subtotalRow}>Net Cash Change</td>
          <td style={subtotalCellRight}><PrintMoney value={Number(report.net_cash_change)} /></td>
        </tr>
        <tr>
          <td style={{ ...subtotalRow, fontWeight: 800 }}>Closing Cash Balance</td>
          <td style={{ ...subtotalCellRight, fontWeight: 800 }}>
            <PrintMoney value={Number(report.closing_cash_balance)} />
          </td>
        </tr>
      </tbody>
    </table>
  );
}

// ── Page component ────────────────────────────────────────────────────────────

function CashFlowContent() {
  const { companyName } = useBrand();
  const companyToday = useCompanyToday();
  const [dateFrom, setDateFrom] = useState(monthStartOf(companyToday));
  const [dateTo, setDateTo] = useState(companyToday);
  const rangeErr = rangeError(dateFrom, dateTo);

  const [expandedSections, setExpandedSections] = useState<Set<string>>(
    new Set(["operating", "investing", "financing", "unclassified"]),
  );

  const printRef = useRef<HTMLDivElement>(null);
  const handlePrint = useReactToPrint({ contentRef: printRef });

  const params = { dateFrom, dateTo };
  const { data: report = null, isLoading: loading, error: queryError } = useQuery({
    queryKey: queryKeys.accounting.reports.cashFlow(params),
    queryFn: () => fetchCashFlowReport(dateFrom, dateTo),
    enabled: !!dateFrom && !!dateTo && !rangeErr,
  });
  const error = queryError?.message ?? null;

  const toggleSection = (key: string) => {
    setExpandedSections((prev) => {
      const next = new Set(prev);
      if (next.has(key)) next.delete(key);
      else next.add(key);
      return next;
    });
  };

  const handleExcel = () => {
    if (!report) return;
    // Build a simple CSV-style export
    const rows: string[][] = [
      ["Cash Flow Statement"],
      [`From: ${dateFrom}`, `To: ${dateTo}`],
      [],
      ["Opening Cash Balance", "", String(report.opening_cash_balance)],
      [],
    ];
    for (const section of report.sections) {
      rows.push([section.label.toUpperCase()]);
      for (const line of section.lines) {
        rows.push(["", `${line.account_code} — ${line.account_name}`, String(line.amount)]);
      }
      rows.push(["", `Total ${section.label}`, String(section.total)]);
      rows.push([]);
    }
    rows.push(["Net Cash Change", "", String(report.net_cash_change)]);
    rows.push(["Closing Cash Balance", "", String(report.closing_cash_balance)]);

    const csv = rows.map((r) => r.map((c) => `"${c}"`).join(",")).join("\n");
    const blob = new Blob([csv], { type: "text/csv" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `cash-flow-${dateFrom}-to-${dateTo}.csv`;
    a.click();
    URL.revokeObjectURL(url);
  };

  return (
    <div className="mx-auto flex w-full max-w-370 flex-col gap-5 p-6">
      <AccountingPageHeader
        crumb={[
          { label: "Accounting", href: "/accounting" },
          { label: "Reporting" },
          { label: "Cash Flow Statement" },
        ]}
        title="Cash Flow Statement"
        subtitle="Cash movements categorised by operating, investing, and financing activities"
        actions={
          <ExportMenu
            onPrint={() => handlePrint()}
            onExcel={handleExcel}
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
      </div>

      {loading ? (
        <div className="flex flex-col gap-3">
          {[1, 2, 3, 4].map((i) => (
            <div key={i} className="h-14 animate-pulse rounded-xl border border-border bg-card" />
          ))}
        </div>
      ) : report ? (
        <div className="flex flex-col gap-3">
          {/* Opening cash balance */}
          <div className="flex items-center justify-between rounded-xl border border-border bg-card px-5 py-3 shadow-sm">
            <span className="text-sm font-semibold text-muted-foreground">
              Opening Cash Balance
            </span>
            <Money value={Number(report.opening_cash_balance)} strong />
          </div>

          {/* 4 activity sections */}
          {report.sections.map((section) => (
            <SectionBlock
              key={section.key}
              section={section}
              expanded={expandedSections.has(section.key)}
              onToggle={() => toggleSection(section.key)}
              dateFrom={dateFrom}
              dateTo={dateTo}
            />
          ))}

          {/* Net change + closing balance */}
          <div className="overflow-hidden rounded-xl border border-border bg-card shadow-sm">
            <div
              className={cn(
                "flex items-center justify-between border-b border-border px-5 py-3",
                Number(report.net_cash_change) < 0 && "bg-destructive/5",
              )}
            >
              <span className="text-sm font-semibold">Net Cash Change</span>
              <Money value={Number(report.net_cash_change)} strong sign />
            </div>
            <div className="flex items-center justify-between bg-muted/40 px-5 py-3">
              <span className="text-sm font-bold">Closing Cash Balance</span>
              <Money value={Number(report.closing_cash_balance)} strong />
            </div>
          </div>
        </div>
      ) : null}

      {/* Hidden print target */}
      {report && (
        <div style={{ display: "none" }}>
          <div ref={printRef}>
            <ReportPrintWrapper
              title="Cash Flow Statement"
              subtitle={`${dateFrom} to ${dateTo} · ${companyName ?? ""}`}
            >
              <CashFlowPrintContent report={report} />
            </ReportPrintWrapper>
          </div>
        </div>
      )}
    </div>
  );
}

export default function CashFlowPage() {
  return (
    <PermissionGate appId="accounts" action="read" fallback={<AccessDenied />}>
      <CashFlowContent />
    </PermissionGate>
  );
}
