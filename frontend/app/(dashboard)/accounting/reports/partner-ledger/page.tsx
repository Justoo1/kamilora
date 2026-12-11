"use client";

import { useRef, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { AlertCircle, ChevronDown, ChevronRight } from "lucide-react";
import { useReactToPrint } from "react-to-print";
import { cn } from "@/lib/utils";
import {
  fetchPartnerLedgerReport,
  fetchAllPages,
  type PartnerLedgerPartner,
  type PartnerLedgerReport,
} from "@/lib/accounting";
import { getPartners, type PartnerListItem } from "@/lib/partners";
import { exportPartnerLedgerToExcel } from "@/lib/accounting-export";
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
  sectionRow,
  subtotalRow,
  subtotalCellRight,
} from "../../components/report-print-view";
import { useSettings } from "@/context/settings-context";
import { RangeError, rangeError, useCompanyToday, yearStartOf } from "../../components/report-dates";

function PartnerSection({ partner }: { partner: PartnerLedgerPartner }) {
  const { formatDate: fmtDate } = useSettings();
  const [expanded, setExpanded] = useState(true);

  return (
    <>
      {/* Partner header */}
      <tr
        className="cursor-pointer border-b border-border bg-muted/40 hover:bg-muted/60"
        onClick={() => setExpanded((v) => !v)}
      >
        <td colSpan={5} className="px-4 py-2.5">
          <span className="flex items-center gap-1.5 text-sm font-bold">
            {expanded ? (
              <ChevronDown className="size-3.5 text-muted-foreground" />
            ) : (
              <ChevronRight className="size-3.5 text-muted-foreground" />
            )}
            {partner.partner_name}
          </span>
        </td>
        <td className="px-4 py-2.5 text-right text-xs font-semibold text-muted-foreground">
          <Money value={Number(partner.total_debit)} strong />
        </td>
        <td className="px-4 py-2.5 text-right text-xs font-semibold text-muted-foreground">
          <Money value={Number(partner.total_credit)} strong />
        </td>
        <td className="px-4 py-2.5 text-right">
          <Money value={Number(partner.closing_balance)} strong />
        </td>
      </tr>

      {expanded && (
        <>
          {/* Opening balance */}
          {partner.opening_balance !== 0 && (
            <tr className="border-b border-border bg-muted/10">
              <td colSpan={5} className="px-4 py-2 pl-10 text-xs italic text-muted-foreground">
                Opening Balance
              </td>
              <td colSpan={2} />
              <td className="px-4 py-2 text-right text-xs font-medium">
                <Money value={Number(partner.opening_balance)} />
              </td>
            </tr>
          )}

          {/* Transaction lines */}
          {partner.lines.map((line, i) => (
            <tr key={i} className={t.row}>
              <td className={cn(t.cell, "font-mono text-xs", t.muted, "pl-10")}>
                {fmtDate(line.date)}
              </td>
              <td className={t.cell}>
                <span className={t.ref}>{line.move_name}</span>
              </td>
              <td className={cn(t.cell, t.muted)}>{line.journal_name}</td>
              <td className={cn(t.cell, "font-mono text-xs text-muted-foreground")}>
                {line.account_code}
              </td>
              <td className={cn(t.cell, t.muted)}>{line.description ?? "—"}</td>
              <td className={cn(t.cell, "text-right")}>
                <Money value={Number(line.debit)} dashZero />
              </td>
              <td className={cn(t.cell, "text-right")}>
                <Money value={Number(line.credit)} dashZero />
              </td>
              <td className={cn(t.cell, "text-right")}>
                <Money value={Number(line.balance)} />
              </td>
            </tr>
          ))}

          {/* Partner totals */}
          <tr className={t.subtotalRow}>
            <td colSpan={5} className="px-4 py-2.5 pl-10 text-right text-xs font-semibold uppercase tracking-wider text-muted-foreground">
              Total {partner.partner_name}
            </td>
            <td className="px-4 py-2.5 text-right">
              <Money value={Number(partner.total_debit)} strong />
            </td>
            <td className="px-4 py-2.5 text-right">
              <Money value={Number(partner.total_credit)} strong />
            </td>
            <td className="px-4 py-2.5 text-right">
              <Money value={Number(partner.closing_balance)} strong />
            </td>
          </tr>
        </>
      )}
    </>
  );
}

// ── Print content ─────────────────────────────────────────────────────────────

function PartnerLedgerPrintContent({ partners }: { partners: PartnerLedgerPartner[] }) {
  return (
    <>
      {partners.map((partner) => (
        <div key={partner.partner_id} style={{ marginBottom: 16 }}>
          <div style={sectionRow}>{partner.partner_name}</div>
          <table style={{ width: "100%", borderCollapse: "collapse" }}>
            <thead>
              <tr>
                <th style={headerCell}>Date</th>
                <th style={headerCell}>Entry</th>
                <th style={headerCell}>Journal</th>
                <th style={headerCell}>Account</th>
                <th style={headerCell}>Description</th>
                <th style={headerCellRight}>Debit</th>
                <th style={headerCellRight}>Credit</th>
                <th style={headerCellRight}>Balance</th>
              </tr>
            </thead>
            <tbody>
              {partner.opening_balance !== 0 && (
                <tr>
                  <td colSpan={5} style={{ ...cell, fontStyle: "italic", color: "#6b7280" }}>Opening Balance</td>
                  <td colSpan={2} style={cell} />
                  <td style={{ ...cellRight, fontWeight: 600 }}>
                    <PrintMoney value={Number(partner.opening_balance)} />
                  </td>
                </tr>
              )}
              {partner.lines.map((line, i) => (
                <tr key={i}>
                  <td style={{ ...cell, fontFamily: "monospace", fontSize: 9 }}>{line.date}</td>
                  <td style={{ ...cell, fontFamily: "monospace", fontSize: 9 }}>{line.move_name}</td>
                  <td style={cell}>{line.journal_name}</td>
                  <td style={{ ...cell, fontFamily: "monospace", fontSize: 9 }}>{line.account_code}</td>
                  <td style={cell}>{line.description ?? "—"}</td>
                  <td style={cellRight}><PrintMoney value={Number(line.debit)} /></td>
                  <td style={cellRight}><PrintMoney value={Number(line.credit)} /></td>
                  <td style={cellRight}><PrintMoney value={Number(line.balance)} /></td>
                </tr>
              ))}
            </tbody>
            <tfoot>
              <tr>
                <td colSpan={5} style={{ ...subtotalRow, textAlign: "right", fontSize: 9 }}>
                  Total {partner.partner_name}
                </td>
                <td style={subtotalCellRight}><PrintMoney value={Number(partner.total_debit)} /></td>
                <td style={subtotalCellRight}><PrintMoney value={Number(partner.total_credit)} /></td>
                <td style={{ ...subtotalCellRight, fontWeight: 800 }}>
                  <PrintMoney value={Number(partner.closing_balance)} />
                </td>
              </tr>
            </tfoot>
          </table>
        </div>
      ))}
    </>
  );
}

// ── Page component ────────────────────────────────────────────────────────────

function PartnerLedgerContent() {
  const { companyName } = useBrand();

  const companyToday = useCompanyToday();
  const [dateFrom, setDateFrom] = useState(yearStartOf(companyToday));
  const [dateTo, setDateTo] = useState(companyToday);
  const rangeErr = rangeError(dateFrom, dateTo);
  const [partnerFilter, setPartnerFilter] = useState("all");

  const printRef = useRef<HTMLDivElement>(null);
  const handlePrint = useReactToPrint({ contentRef: printRef });

  const { data: partners = [] } = useQuery<PartnerListItem[]>({
    queryKey: queryKeys.partners.all(),
    queryFn: () => fetchAllPages((page) => getPartners({ page, size: 100 })),
    staleTime: 5 * 60 * 1000,
  });

  const params = { dateFrom, dateTo, partnerId: partnerFilter !== "all" ? partnerFilter : undefined };
  const { data: reportData = null, isLoading: loading, error: queryError } = useQuery({
    queryKey: queryKeys.accounting.reports.partnerLedger(params),
    queryFn: () => fetchPartnerLedgerReport(
      dateFrom,
      dateTo,
      partnerFilter !== "all" ? partnerFilter : undefined,
    ),
    enabled: !!dateFrom && !!dateTo && !rangeErr,
  });
  const error = queryError?.message ?? null;

  const report: PartnerLedgerPartner[] = reportData?.partners ?? [];
  const reportMeta = reportData ? { date_from: reportData.date_from, date_to: reportData.date_to } : null;

  const handleExcel = () => {
    if (!reportMeta) return;
    const fullReport: PartnerLedgerReport = {
      date_from: reportMeta.date_from,
      date_to: reportMeta.date_to,
      partners: report,
    };
    exportPartnerLedgerToExcel(fullReport, companyName ?? "");
  };

  return (
    <div className="mx-auto flex w-full max-w-370 flex-col gap-5 p-6">
      <AccountingPageHeader
        crumb={[
          { label: "Accounting", href: "/accounting" },
          { label: "Reporting" },
          { label: "Partner Ledger" },
        ]}
        title="Partner Ledger"
        subtitle="Per-partner transaction history with running balance"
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
        <select
          value={partnerFilter}
          onChange={(e) => setPartnerFilter(e.target.value)}
          className="min-w-48 rounded-lg border border-border bg-card px-3 py-2 text-xs font-medium text-foreground focus:outline-none focus:ring-1 focus:ring-primary"
        >
          <option value="all">All Partners</option>
          {partners.map((p) => (
            <option key={p.id} value={p.id}>
              {p.name}
            </option>
          ))}
        </select>
        {!loading && (
          <span className="rounded-md bg-muted px-2 py-1 text-xs font-medium text-muted-foreground">
            {report.length} partner{report.length !== 1 ? "s" : ""}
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
                <th className={t.th} style={{ width: 140 }}>Entry</th>
                <th className={t.th} style={{ width: 90 }}>Journal</th>
                <th className={t.th} style={{ width: 80 }}>Account</th>
                <th className={t.th}>Description</th>
                <th className={t.thRight} style={{ width: 110 }}>Debit</th>
                <th className={t.thRight} style={{ width: 110 }}>Credit</th>
                <th className={t.thRight} style={{ width: 120 }}>Balance</th>
              </tr>
            </thead>
            <tbody>
              {loading ? (
                Array.from({ length: 10 }).map((_, i) => (
                  <tr key={i} className="animate-pulse border-b border-border">
                    {Array.from({ length: 8 }).map((__, j) => (
                      <td key={j} className="px-4 py-3">
                        <div className="h-3 w-full rounded bg-muted" />
                      </td>
                    ))}
                  </tr>
                ))
              ) : report.length === 0 ? (
                <tr>
                  <td colSpan={8} className="px-4 py-14 text-center text-sm text-muted-foreground">
                    No partner activity in this date range.
                  </td>
                </tr>
              ) : (
                report.map((partner) => (
                  <PartnerSection key={partner.partner_id} partner={partner} />
                ))
              )}
            </tbody>
          </table>
        </div>
      </div>

      {/* Hidden print target */}
      {report.length > 0 && reportMeta && (
        <div style={{ display: "none" }}>
          <div ref={printRef}>
            <ReportPrintWrapper
              title="Partner Ledger"
              subtitle={`${reportMeta.date_from} to ${reportMeta.date_to}`}
            >
              <PartnerLedgerPrintContent partners={report} />
            </ReportPrintWrapper>
          </div>
        </div>
      )}
    </div>
  );
}

export default function PartnerLedgerPage() {
  return (
    <PermissionGate appId="accounts" action="read" fallback={<AccessDenied />}>
      <PartnerLedgerContent />
    </PermissionGate>
  );
}
