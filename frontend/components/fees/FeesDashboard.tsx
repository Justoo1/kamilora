"use client";

/**
 * Fees home for a term (the current one unless another is picked): what was
 * billed, collected and is still owed, the collection rate, each class's
 * figures, the latest receipts, and how much is overdue (any term) with a
 * way into the outstanding report.
 */

import { useMemo } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useQuery } from "@tanstack/react-query";
import { AlertTriangle, Banknote, FileText, Percent, Wallet } from "lucide-react";

import { StatTile } from "@/components/attendance/StatTile";
import { AccessDenied } from "@/components/shared/AccessDenied";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { SearchableSelect } from "@/components/shared/SearchableSelect";
import { ListTable, PageHeader, PrimaryButton, StatusPill, Td, Th, Tr } from "@/components/erp";
import { useSettings } from "@/context/settings-context";
import { formErrorFrom } from "@/lib/api-errors";
import { formatMoney, formatRate, getDashboard, RECEIPT_STATUS_LABELS } from "@/lib/fees";
import { queryKeys } from "@/lib/query-keys";
import { fetchAcademicYears, termOptions } from "@/lib/school";
import { useAppPermissions } from "@/lib/use-app-permissions";
import { useUrlFilters } from "@/lib/use-url-filters";

/** `term`: "" = the current term (the server's default). */
const FILTER_DEFAULTS = { term: "" };

function FeesDashboardInner() {
  const router = useRouter();
  const { formatDate } = useSettings();
  const perms = useAppPermissions("fees");
  const { filters, setFilters } = useUrlFilters(FILTER_DEFAULTS);

  const { data: years } = useQuery({
    queryKey: queryKeys.school.years(),
    queryFn: fetchAcademicYears,
  });
  const termOpts = useMemo(() => termOptions(years ?? []), [years]);

  const termId = filters.term || undefined;
  const { data, isLoading, error } = useQuery({
    queryKey: queryKeys.fees.dashboard(termId),
    queryFn: () => getDashboard(termId),
  });

  const cur = data?.currency;
  const shownTerm = data?.term?.id ?? "";
  const classes = data?.by_class ?? [];
  const receipts = data?.recent_receipts ?? [];

  return (
    <div className="flex h-full min-h-0 flex-col">
      <PageHeader
        title="Fees"
        actions={
          <div className="flex flex-wrap items-center gap-2">
            <label htmlFor="fees-dashboard-term" className="sr-only">
              Term
            </label>
            <SearchableSelect
              id="fees-dashboard-term"
              className="w-64"
              value={filters.term || shownTerm}
              onChange={(id) => setFilters({ term: id })}
              options={termOpts}
              placeholder="Current term"
              searchPlaceholder="Search terms…"
            />
            {perms.canCreate && (
              <PrimaryButton onClick={() => router.push("/fees/payments/new")}>Record payment</PrimaryButton>
            )}
          </div>
        }
      />
      <div className="min-h-0 flex-1 overflow-y-auto">
        {error && (
          <div className="border-b border-destructive/30 bg-destructive/5 px-6 py-3 text-sm text-destructive">
            {formErrorFrom(error, "Couldn't load the fees dashboard.")}
          </div>
        )}
        {data && !data.term && (
          <p className="border-b border-border px-6 py-3 text-sm text-muted-foreground">
            There is no current term. Set one under School → Configuration → Academic Years, or pick a
            term above.
          </p>
        )}
        {data?.term && (
          <p className="px-6 pt-5 text-[13px] text-muted-foreground">
            <span className="font-medium text-foreground">{data.term.name}</span>
            {data.academic_year ? ` · ${data.academic_year.name}` : ""}
            {` · ${data.bills} posted bill${data.bills === 1 ? "" : "s"}`}
            {data.draft_bills > 0 && (
              <>
                {" · "}
                <Link
                  href={`/fees/bills?state=draft&term_id=${data.term.id}`}
                  className="text-primary hover:underline"
                >
                  {data.draft_bills} draft bill{data.draft_bills === 1 ? "" : "s"} not posted yet
                </Link>
              </>
            )}
          </p>
        )}

        <div className="grid gap-4 px-6 pt-4 sm:grid-cols-2 xl:grid-cols-5">
          <StatTile
            label="Billed"
            value={formatMoney(data?.billed ?? 0, cur)}
            icon={FileText}
            loading={isLoading}
            href={shownTerm ? `/fees/bills?term_id=${shownTerm}` : "/fees/bills"}
          />
          <StatTile
            label="Collected"
            value={formatMoney(data?.collected ?? 0, cur)}
            icon={Banknote}
            tone="good"
            loading={isLoading}
          />
          <StatTile
            label="Outstanding"
            value={formatMoney(data?.outstanding ?? 0, cur)}
            icon={Wallet}
            loading={isLoading}
            href={shownTerm ? `/fees/reports/outstanding?term_id=${shownTerm}` : "/fees/reports/outstanding"}
          />
          <StatTile
            label="Collection rate"
            value={formatRate(data?.collection_rate)}
            icon={Percent}
            loading={isLoading}
          />
          <StatTile
            label="Overdue (all terms)"
            value={formatMoney(data?.overdue_amount ?? 0, cur)}
            hint={
              data
                ? `${data.overdue_bills} bill${data.overdue_bills === 1 ? "" : "s"}, ${data.overdue_students} student${data.overdue_students === 1 ? "" : "s"}`
                : undefined
            }
            icon={AlertTriangle}
            tone={data && data.overdue_bills > 0 ? "warn" : "neutral"}
            loading={isLoading}
            href="/fees/reports/outstanding"
          />
        </div>

        <section className="px-6 pt-8">
          <h2 className="mb-3 text-sm font-semibold text-foreground">By class</h2>
          <div className="overflow-x-auto rounded-xl border border-border bg-card">
            <ListTable
              minWidth="min-w-[760px]"
              head={
                <>
                  <Th>Class</Th>
                  <Th align="right">Students</Th>
                  <Th align="right">Billed</Th>
                  <Th align="right">Collected</Th>
                  <Th align="right">Outstanding</Th>
                  <Th align="right">Collection rate</Th>
                </>
              }
            >
              {classes.map((c) => (
                <Tr
                  key={c.school_class?.id ?? "none"}
                  onClick={
                    c.school_class
                      ? () =>
                          router.push(
                            `/fees/bills?class_id=${c.school_class!.id}${shownTerm ? `&term_id=${shownTerm}` : ""}`,
                          )
                      : undefined
                  }
                >
                  <Td className="max-w-[14rem] truncate font-medium" title={c.school_class?.name}>
                    {c.school_class?.name ?? <span className="text-muted-foreground">No class</span>}
                  </Td>
                  <Td align="right" className="tabular-nums">{c.students}</Td>
                  <Td align="right" className="tabular-nums">{formatMoney(c.billed)}</Td>
                  <Td align="right" className="tabular-nums">{formatMoney(c.collected)}</Td>
                  <Td align="right" className="tabular-nums">{formatMoney(c.outstanding)}</Td>
                  <Td align="right" className="tabular-nums">{formatRate(c.collection_rate)}</Td>
                </Tr>
              ))}
              {classes.length === 0 && (
                <Tr>
                  <Td colSpan={6} align="center">
                    <span className="text-muted-foreground">
                      {isLoading ? "Loading…" : "No posted bills for this term yet."}
                    </span>
                  </Td>
                </Tr>
              )}
            </ListTable>
          </div>
        </section>

        <section className="px-6 py-8">
          <div className="mb-3 flex items-center justify-between">
            <h2 className="text-sm font-semibold text-foreground">Recent receipts</h2>
            <Link href="/fees/receipts" className="text-[13px] text-primary hover:underline">
              All receipts
            </Link>
          </div>
          <div className="overflow-x-auto rounded-xl border border-border bg-card">
            <ListTable
              minWidth="min-w-[700px]"
              head={
                <>
                  <Th>Receipt</Th>
                  <Th>Date</Th>
                  <Th>Student</Th>
                  <Th>Paid into</Th>
                  <Th align="right">Amount</Th>
                </>
              }
            >
              {receipts.map((r) => (
                <Tr key={r.id} onClick={() => router.push(`/fees/receipts/${r.id}`)}>
                  <Td className="font-mono text-xs">
                    {r.number}{" "}
                    {r.status === "void" && <StatusPill tone="neutral">{RECEIPT_STATUS_LABELS.void}</StatusPill>}
                  </Td>
                  <Td className="whitespace-nowrap">{formatDate(r.date)}</Td>
                  <Td className="max-w-[14rem] truncate" title={r.student.full_name}>
                    {r.student.full_name}
                  </Td>
                  <Td className="max-w-[10rem] truncate" title={r.journal.name}>
                    {r.journal.name}
                  </Td>
                  <Td align="right" className="tabular-nums">{formatMoney(r.amount, r.currency)}</Td>
                </Tr>
              ))}
              {receipts.length === 0 && (
                <Tr>
                  <Td colSpan={5} align="center">
                    <span className="text-muted-foreground">{isLoading ? "Loading…" : "No receipts yet."}</span>
                  </Td>
                </Tr>
              )}
            </ListTable>
          </div>
        </section>
      </div>
    </div>
  );
}

export function FeesDashboard() {
  return (
    <PermissionGate appId="fees" action="read" fallback={<AccessDenied />}>
      <FeesDashboardInner />
    </PermissionGate>
  );
}
