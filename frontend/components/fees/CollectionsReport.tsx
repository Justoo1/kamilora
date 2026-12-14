"use client";

/**
 * Fee collections (`/fees/reports/collections`): the posted receipts between
 * two dates (this month by default), grouped by the journal the money went
 * into (cash, bank, mobile money), with each journal's total and the grand
 * total. Void receipts are left out. Filters live in the URL; print it
 * (PDF) or download it (Excel).
 */

import { Fragment, useMemo, useState } from "react";
import Link from "next/link";
import { useQuery } from "@tanstack/react-query";
import { FileSpreadsheet, FileText } from "lucide-react";

import { AccessDenied } from "@/components/shared/AccessDenied";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { SearchableSelect } from "@/components/shared/SearchableSelect";
import { FilterInput, GhostButton, ListPage, ListTable, Td, Th, Tr } from "@/components/erp";
import { useSettings } from "@/context/settings-context";
import { formErrorFrom } from "@/lib/api-errors";
import {
  collectionsPdfUrl,
  collectionsXlsxUrl,
  fetchJournalOptions,
  formatMoney,
  getCollections,
  type CollectionsParams,
} from "@/lib/fees";
import { todayIsoInZone } from "@/lib/format";
import { queryKeys } from "@/lib/query-keys";

import { useUrlFilters } from "@/lib/use-url-filters";

import { downloadApiFile, openApiPdf } from "./FeesShared";

/** Dates: "" = this month so far (first of the month to today). */
const FILTER_DEFAULTS = { date_from: "", date_to: "", journal_id: "" };

function CollectionsInner() {
  const { settings, formatDate } = useSettings();
  const today = todayIsoInZone(settings.timezone ?? "UTC");
  const monthStart = `${today.slice(0, 8)}01`;
  const { filters, setFilters } = useUrlFilters(FILTER_DEFAULTS);
  const [fileBusy, setFileBusy] = useState<"pdf" | "xlsx" | null>(null);
  const [fileError, setFileError] = useState<string | null>(null);

  const dateFrom = filters.date_from || monthStart;
  const dateTo = filters.date_to || today;
  const backwards = dateTo < dateFrom;

  const { data: journals } = useQuery({
    queryKey: queryKeys.fees.journalOptions("payment"),
    queryFn: () => fetchJournalOptions("payment"),
  });
  const journalOptions = useMemo(
    () => [{ value: "", label: "All journals" }, ...(journals ?? []).map((j) => ({ value: j.id, label: j.name }))],
    [journals],
  );

  const params: CollectionsParams = {
    date_from: dateFrom,
    date_to: dateTo,
    journal_id: filters.journal_id || undefined,
  };
  const { data, isFetching, error } = useQuery({
    queryKey: queryKeys.fees.collections(params),
    queryFn: () => getCollections(params),
    enabled: !backwards,
  });
  const cur = data?.currency;

  const file = async (kind: "pdf" | "xlsx") => {
    setFileBusy(kind);
    setFileError(null);
    try {
      if (kind === "pdf") await openApiPdf(collectionsPdfUrl(params));
      else await downloadApiFile(collectionsXlsxUrl(params), `fee-collections-${dateFrom}-${dateTo}.xlsx`);
    } catch (err) {
      setFileError(formErrorFrom(err, "Couldn't create the file."));
    } finally {
      setFileBusy(null);
    }
  };

  return (
    <ListPage
      title="Fee collections"
      crumbs={[{ label: "Fees", href: "/fees" }]}
      actions={
        <div className="flex items-center gap-2">
          <GhostButton onClick={() => void file("pdf")} disabled={fileBusy !== null || backwards}>
            <FileText className="size-3.5" aria-hidden="true" />
            {fileBusy === "pdf" ? "Preparing…" : "PDF"}
          </GhostButton>
          <GhostButton onClick={() => void file("xlsx")} disabled={fileBusy !== null || backwards}>
            <FileSpreadsheet className="size-3.5" aria-hidden="true" />
            {fileBusy === "xlsx" ? "Preparing…" : "Excel"}
          </GhostButton>
        </div>
      }
      filters={
        <>
          <label className="flex items-center gap-1.5 text-[13px] text-muted-foreground">
            From
            <FilterInput
              type="date"
              aria-label="From date"
              className="sm:w-40"
              value={dateFrom}
              max={dateTo}
              onChange={(e) => setFilters({ date_from: e.target.value === monthStart ? "" : e.target.value })}
            />
          </label>
          <label className="flex items-center gap-1.5 text-[13px] text-muted-foreground">
            To
            <FilterInput
              type="date"
              aria-label="To date"
              className="sm:w-40"
              value={dateTo}
              min={dateFrom}
              onChange={(e) => setFilters({ date_to: e.target.value === today ? "" : e.target.value })}
            />
          </label>
          <SearchableSelect
            className="sm:w-52"
            value={filters.journal_id}
            onChange={(v) => setFilters({ journal_id: v })}
            options={journalOptions}
            placeholder="All journals"
            searchPlaceholder="Search journals…"
          />
          {isFetching && (
            <span
              role="status"
              aria-label="Loading"
              className="size-3 animate-spin rounded-full border-2 border-muted-foreground/30 border-t-muted-foreground"
            />
          )}
        </>
      }
      footer={
        data ? (
          <div className="flex w-full flex-wrap gap-x-6 text-[13px] tabular-nums text-muted-foreground">
            <span>
              {data.count} receipt{data.count === 1 ? "" : "s"}, {formatDate(data.date_from)} to{" "}
              {formatDate(data.date_to)}
            </span>
            <span className="font-medium text-foreground">Collected {formatMoney(data.total, cur)}</span>
          </div>
        ) : undefined
      }
    >
      {backwards && (
        <div className="border-b border-destructive/30 bg-destructive/5 px-6 py-3 text-sm text-destructive">
          The end date is before the start date.
        </div>
      )}
      {(error || fileError) && (
        <div className="border-b border-destructive/30 bg-destructive/5 px-6 py-3 text-sm text-destructive">
          {fileError ?? formErrorFrom(error, "Couldn't load the report.")}
        </div>
      )}
      <ListTable
        minWidth="min-w-[900px]"
        head={
          <>
            <Th>Date</Th>
            <Th>Receipt</Th>
            <Th>Student</Th>
            <Th>Reference</Th>
            <Th>Paid by</Th>
            <Th align="right">Amount</Th>
          </>
        }
      >
        {(data?.journals ?? []).map((j) => (
          <Fragment key={j.journal.id}>
            <tr className="bg-muted/30">
              <td colSpan={6} className="px-4 py-2 text-xs font-semibold uppercase tracking-wide text-muted-foreground">
                {j.journal.name}
              </td>
            </tr>
            {j.rows.map((r) => (
              <Tr key={r.id}>
                <Td className="whitespace-nowrap">{formatDate(r.date)}</Td>
                <Td className="font-mono text-xs">
                  <Link href={`/fees/receipts/${r.id}`} className="text-primary hover:underline">
                    {r.number}
                  </Link>
                </Td>
                <Td className="max-w-[14rem]">
                  <span className="block truncate" title={r.student.full_name}>
                    {r.student.full_name}
                  </span>
                  <span className="text-xs text-muted-foreground">{r.student.student_number}</span>
                </Td>
                <Td className="max-w-[10rem] truncate" title={r.reference ?? undefined}>
                  {r.reference ?? <span className="text-muted-foreground">—</span>}
                </Td>
                <Td className="max-w-[12rem] truncate" title={r.payer_name ?? undefined}>
                  {r.payer_name ?? <span className="text-muted-foreground">—</span>}
                </Td>
                <Td align="right" className="tabular-nums">{formatMoney(r.amount)}</Td>
              </Tr>
            ))}
            <tr className="border-t border-border bg-muted/10 text-[13px] font-medium">
              <td colSpan={5} className="px-4 py-2">
                {j.journal.name}: {j.count} receipt{j.count === 1 ? "" : "s"}
              </td>
              <td className="px-4 py-2 text-right tabular-nums">{formatMoney(j.total)}</td>
            </tr>
          </Fragment>
        ))}
        {data && data.journals.length > 0 && (
          <tr className="border-t-2 border-border text-sm font-semibold">
            <td colSpan={5} className="px-4 py-2.5">
              Total ({cur})
            </td>
            <td className="px-4 py-2.5 text-right tabular-nums">{formatMoney(data.total)}</td>
          </tr>
        )}
        {(!data || data.journals.length === 0) && !backwards && (
          <Tr>
            <Td colSpan={6} align="center">
              <span className="text-muted-foreground">
                {data === undefined ? "Loading…" : "No receipts between these dates."}
              </span>
            </Td>
          </Tr>
        )}
      </ListTable>
    </ListPage>
  );
}

export function CollectionsReport() {
  return (
    <PermissionGate appId="fees" action="read" fallback={<AccessDenied />}>
      <CollectionsInner />
    </PermissionGate>
  );
}
