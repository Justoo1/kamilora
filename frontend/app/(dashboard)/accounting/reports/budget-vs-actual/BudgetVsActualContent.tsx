"use client";

/**
 * Budget vs actual: each line of one budget against what was posted to its
 * account from the budget's start to its end (or an earlier "as of" date),
 * grouped into Income and Expense with subtotals and the net. Posted journal
 * entries only. The budget and the date live in the URL, so a view is a
 * shareable link. PDF from the server's report engine; Excel built here.
 */

import { useMemo } from "react";
import Link from "next/link";
import { useQuery } from "@tanstack/react-query";
import { FileSpreadsheet, FileText } from "lucide-react";

import { AccessDenied } from "@/components/shared/AccessDenied";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { SearchableSelect } from "@/components/shared/SearchableSelect";
import { GhostButton, PageHeader } from "@/components/erp";
import { useBrand } from "@/context/brand-context";
import { useSettings } from "@/context/settings-context";
import { formErrorFrom } from "@/lib/api-errors";
import {
  BUDGET_STATE_LABELS,
  exportBudgetVsActualToExcel,
  fetchBudgetOptions,
  fetchBudgetReport,
  fetchBudgetReportPdf,
  formatPctUsed,
  type BudgetVsActualSection,
} from "@/lib/budgets";
import { queryKeys } from "@/lib/query-keys";
import { toast } from "@/lib/toast";
import { useUrlFilters } from "@/lib/use-url-filters";
import { cn } from "@/lib/utils";

import { Money } from "../../components/ui";
import { BudgetStateBadge } from "../../budgets/components/BudgetStateBadge";

const FILTER_DEFAULTS = { budget_id: "", as_of: "" };

/** Open a PDF in a new tab: the tab first (so it is the click's own window,
 *  not a popup), then the bytes; closed again if the request fails. */
async function openPdf(fetchPdf: () => Promise<Blob>): Promise<void> {
  const win = window.open("", "_blank");
  try {
    const blob = await fetchPdf();
    const url = URL.createObjectURL(blob);
    if (win) win.location.href = url;
    else window.open(url, "_blank", "noopener");
    setTimeout(() => URL.revokeObjectURL(url), 60_000);
  } catch (err) {
    win?.close();
    throw err;
  }
}

function UsedBar({ pct, favourable }: { pct: string | null; favourable: boolean }) {
  if (pct === null) return <span className="text-muted-foreground">—</span>;
  const width = Math.max(0, Math.min(100, Number(pct)));
  return (
    <div className="flex items-center justify-end gap-2">
      <div className="hidden h-1.5 w-16 overflow-hidden rounded-full bg-muted sm:block" aria-hidden="true">
        <div
          className={cn("h-full rounded-full", favourable ? "bg-emerald-500" : "bg-destructive")}
          style={{ width: `${width}%` }}
        />
      </div>
      <span className="tabular-nums">{formatPctUsed(pct)}</span>
    </div>
  );
}

function Variance({ value, favourable, currency }: { value: string; favourable: boolean; currency: string }) {
  return (
    <Money
      value={value}
      currency={currency}
      className={favourable ? "text-emerald-600 dark:text-emerald-400" : "text-destructive"}
    />
  );
}

function SectionRows({
  title,
  section,
  currency,
}: {
  title: string;
  section: BudgetVsActualSection;
  currency: string;
}) {
  return (
    <>
      <tr className="bg-muted/30">
        <td colSpan={6} className="px-4 py-2 text-xs font-semibold uppercase tracking-wider text-muted-foreground">
          {title}
        </td>
      </tr>
      {section.lines.length === 0 && (
        <tr>
          <td />
          <td colSpan={5} className="px-4 py-2.5 text-sm text-muted-foreground">
            No {title.toLowerCase()} lines on this budget.
          </td>
        </tr>
      )}
      {section.lines.map((l) => (
        <tr key={l.line_id} className="border-b border-border">
          <td className="px-4 py-2.5 font-mono text-xs text-muted-foreground">{l.account_code}</td>
          <td className="max-w-[18rem] px-4 py-2.5">
            <span className="block truncate" title={l.account_name}>
              {l.account_name}
            </span>
            {l.note && (
              <span className="block truncate text-xs text-muted-foreground" title={l.note}>
                {l.note}
              </span>
            )}
          </td>
          <td className="px-4 py-2.5 text-right">
            <Money value={l.budget} currency={currency} />
          </td>
          <td className="px-4 py-2.5 text-right">
            <Money value={l.actual} currency={currency} />
          </td>
          <td className="px-4 py-2.5 text-right">
            <Variance value={l.variance} favourable={l.favourable} currency={currency} />
          </td>
          <td className="px-4 py-2.5 text-right">
            <UsedBar pct={l.pct_used} favourable={l.favourable} />
          </td>
        </tr>
      ))}
      <tr className="border-b border-border bg-muted/20 font-semibold">
        <td />
        <td className="px-4 py-2.5">Total {title.toLowerCase()}</td>
        <td className="px-4 py-2.5 text-right">
          <Money value={section.budget} currency={currency} strong />
        </td>
        <td className="px-4 py-2.5 text-right">
          <Money value={section.actual} currency={currency} strong />
        </td>
        <td className="px-4 py-2.5 text-right">
          <Variance value={section.variance} favourable={section.favourable} currency={currency} />
        </td>
        <td className="px-4 py-2.5 text-right">
          <UsedBar pct={section.pct_used} favourable={section.favourable} />
        </td>
      </tr>
    </>
  );
}

function BudgetVsActualInner() {
  const { filters, setFilters } = useUrlFilters(FILTER_DEFAULTS);
  const { formatDate, defaultCurrency } = useSettings();
  const { companyName } = useBrand();

  const { data: options, error: optionsError } = useQuery({
    queryKey: queryKeys.accounting.budgets.options(),
    queryFn: fetchBudgetOptions,
  });
  const budgetOptions = useMemo(
    () =>
      (options ?? []).map((b) => ({
        value: b.id,
        label: `${b.name} (${formatDate(b.date_from)} – ${formatDate(b.date_to)}, ${BUDGET_STATE_LABELS[b.state]})`,
      })),
    [options, formatDate],
  );
  const chosen = options?.find((b) => b.id === filters.budget_id) ?? null;

  const asOfError =
    chosen && filters.as_of
      ? filters.as_of < chosen.date_from
        ? `As of date must be on or after the budget's start date (${formatDate(chosen.date_from)}).`
        : filters.as_of > chosen.date_to
          ? `As of date must be on or before the budget's end date (${formatDate(chosen.date_to)}).`
          : null
      : null;

  const asOf = filters.as_of || undefined;
  const { data: report, isFetching, error } = useQuery({
    queryKey: queryKeys.accounting.budgets.report(filters.budget_id, { asOf }),
    queryFn: () => fetchBudgetReport(filters.budget_id, asOf),
    enabled: Boolean(filters.budget_id) && !asOfError,
  });

  const exportPdf = () =>
    openPdf(() => fetchBudgetReportPdf(filters.budget_id, asOf)).catch((err) =>
      toast(formErrorFrom(err, "Couldn't open the PDF.") ?? "Couldn't open the PDF.", "error"),
    );

  const exportExcel = () =>
    report && exportBudgetVsActualToExcel(report, { companyName: companyName ?? "", formatDate });

  return (
    <div className="flex h-full min-h-0 flex-col">
      <PageHeader
        crumbs={[
          { label: "Accounting", href: "/accounting" },
          { label: "Reporting" },
        ]}
        title="Budget vs Actual"
        status={report ? <BudgetStateBadge state={report.state} /> : undefined}
        actions={
          <div className="flex flex-wrap items-center gap-2">
            <GhostButton
              onClick={exportPdf}
              disabled={!report}
              title={report ? "Open the PDF" : "Choose a budget first"}
            >
              <FileText className="size-3.5" aria-hidden="true" /> PDF
            </GhostButton>
            <GhostButton
              onClick={exportExcel}
              disabled={!report}
              title={report ? "Download as Excel" : "Choose a budget first"}
            >
              <FileSpreadsheet className="size-3.5" aria-hidden="true" /> Excel
            </GhostButton>
          </div>
        }
      />

      <div className="flex flex-wrap items-end gap-3 border-b border-border bg-card px-6 py-3">
        <div className="flex w-full flex-col gap-1 sm:w-96">
          <label htmlFor="bva-budget" className="text-xs font-medium text-muted-foreground">
            Budget
          </label>
          <SearchableSelect
            id="bva-budget"
            value={filters.budget_id}
            onChange={(id) => setFilters({ budget_id: id, as_of: "" })}
            options={budgetOptions}
            placeholder={options && options.length === 0 ? "No budgets yet" : "Choose a budget"}
            searchPlaceholder="Search budgets…"
          />
        </div>
        <div className="flex flex-col gap-1">
          <label htmlFor="bva-as-of" className="text-xs font-medium text-muted-foreground">
            Actuals up to
          </label>
          <input
            id="bva-as-of"
            type="date"
            value={filters.as_of || chosen?.date_to || ""}
            min={chosen?.date_from}
            max={chosen?.date_to}
            disabled={!chosen}
            onChange={(e) =>
              setFilters({ as_of: e.target.value === chosen?.date_to ? "" : e.target.value })
            }
            className="h-8 rounded-md border border-border bg-card px-2.5 text-sm text-foreground focus:outline-none focus:ring-1 focus:ring-primary disabled:opacity-50"
          />
        </div>
        {filters.as_of && (
          <button
            type="button"
            onClick={() => setFilters({ as_of: "" })}
            className="h-8 text-xs text-primary hover:underline"
          >
            Whole budget
          </button>
        )}
        {asOfError && (
          <p role="alert" className="basis-full text-xs text-destructive">
            {asOfError}
          </p>
        )}
      </div>

      <div className="min-h-0 flex-1 overflow-auto p-6">
        {(error || optionsError) && (
          <div className="mb-4 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
            {formErrorFrom(error ?? optionsError, "Couldn't load the report.")}
          </div>
        )}

        {!filters.budget_id ? (
          <div className="rounded-lg border border-dashed border-border px-6 py-14 text-center text-sm text-muted-foreground">
            Choose a budget to compare it with what was posted.{" "}
            <Link href="/accounting/budgets" className="text-primary hover:underline">
              Go to Budgets
            </Link>
          </div>
        ) : !report ? (
          <div className="h-40 animate-pulse rounded-lg bg-muted/40" aria-label="Loading report" />
        ) : (
          <div className={cn("space-y-3", isFetching && "opacity-70")}>
            <p className="text-sm text-muted-foreground">
              <Link
                href={`/accounting/budgets/${report.budget_id}`}
                className="font-medium text-foreground hover:underline"
              >
                {report.budget_name}
              </Link>{" "}
              · budget {formatDate(report.date_from)} – {formatDate(report.date_to)} · posted entries to{" "}
              {formatDate(report.as_of_date)}
            </p>
            <div className="overflow-x-auto rounded-lg border border-border bg-card">
              <table className="w-full min-w-[820px] text-sm">
                <thead className="border-b border-border bg-muted/40">
                  <tr className="text-[13px] text-muted-foreground">
                    <th className="w-24 px-4 py-2.5 text-left font-normal">Code</th>
                    <th className="px-4 py-2.5 text-left font-normal">Account</th>
                    <th className="px-4 py-2.5 text-right font-normal">Budget</th>
                    <th className="px-4 py-2.5 text-right font-normal">Actual</th>
                    <th className="px-4 py-2.5 text-right font-normal">Variance</th>
                    <th className="w-40 px-4 py-2.5 text-right font-normal">% used</th>
                  </tr>
                </thead>
                <tbody>
                  <SectionRows title="Income" section={report.income} currency={defaultCurrency} />
                  <SectionRows title="Expense" section={report.expense} currency={defaultCurrency} />
                </tbody>
                <tfoot>
                  <tr className="border-t-2 border-border font-semibold">
                    <td />
                    <td className="px-4 py-3">Net (income less expense)</td>
                    <td className="px-4 py-3 text-right">
                      <Money value={report.net_budget} currency={defaultCurrency} strong />
                    </td>
                    <td className="px-4 py-3 text-right">
                      <Money value={report.net_actual} currency={defaultCurrency} strong />
                    </td>
                    <td className="px-4 py-3 text-right">
                      <Money value={report.net_variance} currency={defaultCurrency} sign strong />
                    </td>
                    <td />
                  </tr>
                </tfoot>
              </table>
            </div>
            <p className="text-xs text-muted-foreground">
              Actuals are posted journal entries only; drafts are left out. Expense actual = debits −
              credits; income actual = credits − debits. Variance = actual − budget, green when
              favourable (spending under budget, income over it).
            </p>
          </div>
        )}
      </div>
    </div>
  );
}

export function BudgetVsActualContent() {
  return (
    <PermissionGate appId="budgets" action="read" fallback={<AccessDenied />}>
      <BudgetVsActualInner />
    </PermissionGate>
  );
}
