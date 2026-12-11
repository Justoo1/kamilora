"use client";

import { useRef, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { AlertCircle } from "lucide-react";
import { useReactToPrint } from "react-to-print";
import { cn } from "@/lib/utils";
import {
  fetchPartnerAgeingReport,
  fetchAllPages,
  type PartnerAgeingReport,
  type PartnerAgeingRow,
} from "@/lib/accounting";
import { exportPartnerAgeingToExcel } from "@/lib/accounting-export";
import { getPartners, type PartnerListItem } from "@/lib/partners";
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
import { RangeError, rangeError, useCompanyToday } from "../../components/report-dates";
import { SearchableSelect } from "@/components/shared/SearchableSelect";


function AgeCell({ value }: { value: number }) {
  return (
    <td className={cn(t.cell, "text-right")}>
      <Money value={Number(value)} dashZero />
    </td>
  );
}

function PartnerRow({ row }: { row: PartnerAgeingRow }) {
  return (
    <tr className={t.row}>
      <td className={t.cell}>{row.partner_name}</td>
      <AgeCell value={row.current} />
      <AgeCell value={row.bucket_1_30} />
      <AgeCell value={row.bucket_31_60} />
      <AgeCell value={row.bucket_61_90} />
      <AgeCell value={row.bucket_91_plus} />
      <td className={cn(t.cell, "text-right font-semibold")}>
        <Money value={Number(row.total)} strong />
      </td>
    </tr>
  );
}

function TotalsRow({ totals }: { totals: PartnerAgeingRow }) {
  return (
    <tr className={t.subtotalRow}>
      <td className="px-4 py-2.5 text-xs font-semibold uppercase tracking-wider text-muted-foreground">
        Total
      </td>
      <AgeCell value={totals.current} />
      <AgeCell value={totals.bucket_1_30} />
      <AgeCell value={totals.bucket_31_60} />
      <AgeCell value={totals.bucket_61_90} />
      <AgeCell value={totals.bucket_91_plus} />
      <td className={cn(t.cell, "text-right font-semibold")}>
        <Money value={Number(totals.total)} strong />
      </td>
    </tr>
  );
}

// ── Print content ─────────────────────────────────────────────────────────────

function AgedReceivablePrintContent({ report }: { report: PartnerAgeingReport }) {
  return (
    <table style={{ width: "100%", borderCollapse: "collapse" }}>
      <thead>
        <tr>
          <th style={headerCell}>Partner</th>
          <th style={{ ...headerCellRight, width: 80 }}>Current</th>
          <th style={{ ...headerCellRight, width: 80 }}>1–30 days</th>
          <th style={{ ...headerCellRight, width: 80 }}>31–60 days</th>
          <th style={{ ...headerCellRight, width: 80 }}>61–90 days</th>
          <th style={{ ...headerCellRight, width: 80 }}>91+ days</th>
          <th style={{ ...headerCellRight, width: 90 }}>Total</th>
        </tr>
      </thead>
      <tbody>
        {report.partners.map((row) => (
          <tr key={row.partner_id}>
            <td style={cell}>{row.partner_name}</td>
            <td style={cellRight}><PrintMoney value={Number(row.current)} /></td>
            <td style={cellRight}><PrintMoney value={Number(row.bucket_1_30)} /></td>
            <td style={cellRight}><PrintMoney value={Number(row.bucket_31_60)} /></td>
            <td style={cellRight}><PrintMoney value={Number(row.bucket_61_90)} /></td>
            <td style={cellRight}><PrintMoney value={Number(row.bucket_91_plus)} /></td>
            <td style={{ ...cellRight, fontWeight: 700 }}><PrintMoney value={Number(row.total)} /></td>
          </tr>
        ))}
      </tbody>
      <tfoot>
        <tr>
          <td style={subtotalRow}>Total</td>
          <td style={subtotalCellRight}><PrintMoney value={Number(report.totals.current)} /></td>
          <td style={subtotalCellRight}><PrintMoney value={Number(report.totals.bucket_1_30)} /></td>
          <td style={subtotalCellRight}><PrintMoney value={Number(report.totals.bucket_31_60)} /></td>
          <td style={subtotalCellRight}><PrintMoney value={Number(report.totals.bucket_61_90)} /></td>
          <td style={subtotalCellRight}><PrintMoney value={Number(report.totals.bucket_91_plus)} /></td>
          <td style={{ ...subtotalCellRight, fontWeight: 800 }}><PrintMoney value={Number(report.totals.total)} /></td>
        </tr>
      </tfoot>
    </table>
  );
}

// ── Page component ────────────────────────────────────────────────────────────

function AgedReceivableContent() {
  const { companyName } = useBrand();
  const companyToday = useCompanyToday();
  const [asOfDate, setAsOfDate] = useState(companyToday);
  const [dateFrom, setDateFrom] = useState("");
  const rangeErr = rangeError(dateFrom, asOfDate, { toLabel: "As of date" });
  const [partnerFilter, setPartnerFilter] = useState("");

  const printRef = useRef<HTMLDivElement>(null);
  const handlePrint = useReactToPrint({ contentRef: printRef });

  const { data: partners = [] } = useQuery<PartnerListItem[]>({
    queryKey: queryKeys.partners.all(),
    queryFn: () => fetchAllPages((page) => getPartners({ page, size: 100 })),
    staleTime: 5 * 60 * 1000,
  });

  const params = { asOfDate, dateFrom: dateFrom || undefined, partnerId: partnerFilter || undefined };
  const { data: report = null, isLoading: loading, error: queryError } = useQuery({
    queryKey: queryKeys.accounting.reports.agedReceivable(params),
    queryFn: () => fetchPartnerAgeingReport(asOfDate, "receivable", {
      partnerId: partnerFilter || undefined,
      dateFrom: dateFrom || undefined,
    }),
    enabled: !!asOfDate && !rangeErr,
  });
  const error = queryError?.message ?? null;

  return (
    <div className="mx-auto flex w-full max-w-370 flex-col gap-5 p-6">
      <AccountingPageHeader
        crumb={[
          { label: "Accounting", href: "/accounting" },
          { label: "Reporting" },
          { label: "Aged Receivable" },
        ]}
        title="Aged Receivable"
        subtitle="Outstanding customer invoices bucketed by days overdue"
        actions={
          <ExportMenu
            onPrint={() => handlePrint()}
            onExcel={() => report && exportPartnerAgeingToExcel(report, companyName ?? "")}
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
            max={asOfDate}
            onChange={(e) => setDateFrom(e.target.value)}
            className="rounded-lg border border-border bg-card px-2.5 py-1.5 text-xs font-medium text-foreground focus:outline-none focus:ring-1 focus:ring-primary"
          />
        </label>
        <label className="flex items-center gap-2 text-xs font-medium text-muted-foreground">
          As of
          <input
            type="date"
            value={asOfDate}
            min={dateFrom || undefined}
            onChange={(e) => setAsOfDate(e.target.value)}
            className="rounded-lg border border-border bg-card px-2.5 py-1.5 text-xs font-medium text-foreground focus:outline-none focus:ring-1 focus:ring-primary"
          />
        </label>
        <RangeError message={rangeErr} />
        <div className="w-56 shrink-0" aria-label="Filter by customer">
          <SearchableSelect
            value={partnerFilter}
            onChange={setPartnerFilter}
            options={[
              { value: "", label: "All customers" },
              ...partners.map((p) => ({ value: p.id, label: p.name })),
            ]}
            placeholder="All customers"
          />
        </div>
      </div>

      {/* Table */}
      <div className={t.card}>
        <div className="overflow-auto">
          <table className={t.table}>
            <thead>
              <tr>
                <th className={t.th}>Partner</th>
                <th className={t.thRight} style={{ width: 110 }}>Current</th>
                <th className={t.thRight} style={{ width: 110 }}>1–30 days</th>
                <th className={t.thRight} style={{ width: 110 }}>31–60 days</th>
                <th className={t.thRight} style={{ width: 110 }}>61–90 days</th>
                <th className={t.thRight} style={{ width: 110 }}>91+ days</th>
                <th className={t.thRight} style={{ width: 120 }}>Total</th>
              </tr>
            </thead>
            <tbody>
              {loading ? (
                Array.from({ length: 8 }).map((_, i) => (
                  <tr key={i} className="animate-pulse border-b border-border">
                    {Array.from({ length: 7 }).map((__, j) => (
                      <td key={j} className="px-4 py-3">
                        <div className="h-3 w-full rounded bg-muted" />
                      </td>
                    ))}
                  </tr>
                ))
              ) : !report || report.partners.length === 0 ? (
                <tr>
                  <td colSpan={7} className="px-4 py-14 text-center text-sm text-muted-foreground">
                    No outstanding receivables as of this date.
                  </td>
                </tr>
              ) : (
                report.partners.map((row) => (
                  <PartnerRow key={row.partner_id} row={row} />
                ))
              )}
            </tbody>
            {!loading && report && report.partners.length > 0 && (
              <tfoot>
                <TotalsRow totals={report.totals} />
              </tfoot>
            )}
          </table>
        </div>
      </div>

      {/* Hidden print target */}
      {report && report.partners.length > 0 && (
        <div style={{ display: "none" }}>
          <div ref={printRef}>
            <ReportPrintWrapper title="Aged Receivable" subtitle={`As of ${asOfDate}`}>
              <AgedReceivablePrintContent report={report} />
            </ReportPrintWrapper>
          </div>
        </div>
      )}
    </div>
  );
}

export default function AgedReceivablePage() {
  return (
    <PermissionGate appId="accounts" action="read" fallback={<AccessDenied />}>
      <AgedReceivableContent />
    </PermissionGate>
  );
}
