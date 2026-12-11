"use client";

import { useState, useEffect, useMemo } from "react";
import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { useRouter } from "next/navigation";
import {
  BarChart,
  Bar,
  XAxis,
  CartesianGrid,
  ResponsiveContainer,
  Tooltip,
  PieChart,
  Pie,
  Cell,
} from "recharts";
import {
  Wallet,
  AlertCircle,
  ArrowRight,
  BookOpen,
  Banknote,
  ArrowUpRight,
} from "lucide-react";
import { cn } from "@/lib/utils";
import {
  fetchAccounts,
  fetchJournals,
  fetchAllJournalEntries,
  fetchAccountingDashboard,
  getPartner,
  naturalBalance,
  formatCurrency,
  type AccountResponse,
  type AccountMoveResponse,
} from "@/lib/accounting";
import { queryKeys } from "@/lib/query-keys";
import { useSettings } from "@/context/settings-context";
import { useCompanyToday, yearStartOf } from "./components/report-dates";
import {
  AccountingPageHeader,
  MoveTypeTag,
  Money,
  ledger as t,
} from "./components/ui";

const CASH_BANK_JOURNAL_TYPES = new Set(["bank", "cash"]);

// QBO-style palette: money in (green) vs money out (teal).
const C_IN = "#16a34a";
const C_OUT = "#0d9488";
const EXPENSE_COLORS = ["#0d9488", "#14b8a6", "#2dd4bf", "#5eead4", "#99f6e4"];

const MONTH_LABELS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];



function entryTotal(entry: AccountMoveResponse): number {
  return entry.lines.reduce((acc, l) => acc + parseFloat(l.debit || "0"), 0);
}

/** Ordered year-month buckets ("YYYY-MM") spanning [from, to], with display
 *  labels (month-only when within one year, else "Mon 'YY"). */
function monthBuckets(from: string, to: string): { key: string; label: string }[] {
  const start = new Date(from + "T00:00:00");
  const end = new Date(to + "T00:00:00");
  if (isNaN(start.getTime()) || isNaN(end.getTime()) || start > end) return [];
  const multiYear = start.getFullYear() !== end.getFullYear();
  const buckets: { key: string; label: string }[] = [];
  const d = new Date(start.getFullYear(), start.getMonth(), 1);
  const last = new Date(end.getFullYear(), end.getMonth(), 1);
  // Cap to avoid an unreadable number of bars for very wide ranges.
  while (d <= last && buckets.length < 60) {
    const y = d.getFullYear();
    const m = d.getMonth();
    const label = MONTH_LABELS[m] + (multiYear ? ` '${String(y).slice(2)}` : "");
    buckets.push({ key: `${y}-${String(m + 1).padStart(2, "0")}`, label });
    d.setMonth(d.getMonth() + 1);
  }
  return buckets;
}

/** Accrual income/expense figures for a date range (drives P&L + Expenses). */
function computeRangeFigures(
  entries: AccountMoveResponse[],
  accounts: AccountResponse[],
  from: string,
  to: string,
) {
  const classById = new Map(accounts.map((a) => [a.id, a.type]));
  const nameById = new Map(accounts.map((a) => [a.id, a.name]));
  let income = 0;
  let expense = 0;
  const expByAccount = new Map<string, number>();

  for (const e of entries) {
    if (e.state !== "posted") continue;
    if (e.date < from || e.date > to) continue;
    for (const l of e.lines) {
      const klass = classById.get(l.account_id);
      const debit = parseFloat(l.debit || "0");
      const credit = parseFloat(l.credit || "0");
      if (klass === "income") {
        income += credit - debit;
      } else if (klass === "expense") {
        const v = debit - credit;
        expense += v;
        expByAccount.set(l.account_id, (expByAccount.get(l.account_id) ?? 0) + v);
      }
    }
  }

  const sorted = [...expByAccount.entries()]
    .map(([id, value]) => ({ name: nameById.get(id) ?? "—", value }))
    .filter((e) => e.value > 0)
    .sort((a, b) => b.value - a.value);
  const top = sorted.slice(0, 4);
  const other = sorted.slice(4).reduce((s, e) => s + e.value, 0);
  const expenseBreakdown = other > 0 ? [...top, { name: "Other", value: other }] : top;

  return { income, expense, netIncome: income - expense, expenseBreakdown };
}

/**
 * True cash flow for one calendar year: actual money moving through the given
 * cash/bank accounts. A debit to a cash account is money in; a credit is money
 * out. Returns a 12-month series plus yearly totals and net change.
 */
function computeCashFlow(
  entries: AccountMoveResponse[],
  cashAccountIds: Set<string>,
  from: string,
  to: string,
) {
  const buckets = monthBuckets(from, to);
  const byKey = new Map(buckets.map((b) => [b.key, { label: b.label, in: 0, out: 0 }]));
  let totalIn = 0;
  let totalOut = 0;

  for (const e of entries) {
    if (e.state !== "posted") continue;
    if (e.date < from || e.date > to) continue;
    const bucket = byKey.get(e.date.slice(0, 7));
    for (const l of e.lines) {
      if (!cashAccountIds.has(l.account_id)) continue;
      const debit = parseFloat(l.debit || "0");
      const credit = parseFloat(l.credit || "0");
      if (bucket) {
        bucket.in += debit;
        bucket.out += credit;
      }
      totalIn += debit;
      totalOut += credit;
    }
  }

  return {
    months: buckets.map((b) => byKey.get(b.key)!),
    totalIn,
    totalOut,
    netChange: totalIn - totalOut,
  };
}

export default function AccountingPage() {
  const router = useRouter();
  const { formatDate: fmtDate, decimalAccuracy } = useSettings();
  const [partnerNames, setPartnerNames] = useState<Map<string, string>>(new Map());
  // "Today" in the company's time zone, not UTC's (CB-03/04).
  const todayStr = useCompanyToday();
  const [dateFrom, setDateFrom] = useState(yearStartOf(todayStr));
  const [dateTo, setDateTo] = useState(todayStr);

  const { data: accounts = [], isLoading: accountsLoading, error: accountsError } = useQuery({
    queryKey: queryKeys.accounting.accounts(),
    queryFn: () => fetchAccounts(),
    staleTime: 5 * 60 * 1000,
  });
  const { data: journals = [], isLoading: journalsLoading, error: journalsError } = useQuery({
    queryKey: queryKeys.accounting.journals(),
    queryFn: () => fetchJournals(),
    staleTime: 5 * 60 * 1000,
  });
  const { data: entries = [], isLoading: entriesLoading, error: entriesError } = useQuery({
    queryKey: queryKeys.accounting.journalEntries.all(),
    queryFn: () => fetchAllJournalEntries(),
    staleTime: 60_000,
  });
  const { data: dash, isLoading: dashLoading, error: dashError } = useQuery({
    queryKey: queryKeys.accounting.dashboard(),
    queryFn: () => fetchAccountingDashboard(),
    staleTime: 60_000,
  });

  const loading = accountsLoading || journalsLoading || entriesLoading || dashLoading;
  const error = accountsError?.message ?? journalsError?.message ?? entriesError?.message ?? dashError?.message ?? null;

  // Derived figures
  const derived = useMemo(() => {
    if (!dash || accounts.length === 0) return null;
    const postedInvoices = dash.postedInvoices;
    const accountsById = new Map(accounts.map((a) => [a.id, a]));

    // Cash & bank accounts tied to bank/cash journals (current balances — not
    // year-scoped, since these are running balances).
    const cashAccountIds = new Set<string>();
    for (const j of journals) {
      if (!CASH_BANK_JOURNAL_TYPES.has(j.type)) continue;
      if (j.default_debit_account_id) cashAccountIds.add(j.default_debit_account_id);
      if (j.default_credit_account_id) cashAccountIds.add(j.default_credit_account_id);
    }
    let bankAccounts: { id: string; name: string; balance: number }[] = [];
    if (cashAccountIds.size > 0) {
      for (const id of cashAccountIds) {
        const a = accountsById.get(id);
        if (a) bankAccounts.push({ id: a.id, name: a.name, balance: naturalBalance(a) });
      }
    } else {
      bankAccounts = accounts
        .filter((a) => a.type === "asset" && /cash|bank/i.test(a.name))
        .map((a) => ({ id: a.id, name: a.name, balance: naturalBalance(a) }));
    }
    const cashBank = bankAccounts.reduce((s, a) => s + a.balance, 0);

    // Range-scoped accrual income / expense figures (P&L + Expenses cards).
    const yearFig = computeRangeFigures(entries, accounts, dateFrom, dateTo);

    // Range-scoped true cash flow — money moving through the resolved cash/bank
    // accounts, regardless of which journal the move belongs to.
    const cashFlow = computeCashFlow(
      entries,
      new Set(bankAccounts.map((a) => a.id)),
      dateFrom,
      dateTo,
    );

    // Invoice settlement split, scoped to the selected range.
    let overdue = 0, notDue = 0, paid = 0;
    for (const inv of postedInvoices) {
      if (inv.date < dateFrom || inv.date > dateTo) continue;
      const residual = parseFloat(inv.amount_residual || "0");
      const total = parseFloat(inv.amount_total || "0");
      paid += Math.max(total - residual, 0);
      if (residual > 0) {
        if (inv.due_date && inv.due_date < todayStr) overdue += residual;
        else notDue += residual;
      }
    }
    const unpaid = overdue + notDue;

    const recent = [...entries]
      .sort((a, b) => (a.date < b.date ? 1 : a.date > b.date ? -1 : (a.created_at < b.created_at ? 1 : -1)))
      .slice(0, 7);

    const journalsById = new Map(journals.map((j) => [j.id, j.name]));

    return {
      cashBank, bankAccounts, yearFig, cashFlow,
      invoiceStats: { overdue, notDue, paid, unpaid },
      recent, journalsById,
    };
  }, [accounts, journals, entries, dash, dateFrom, dateTo, todayStr]);

  // Resolve partner names for recent entries
  useEffect(() => {
    if (!dash?.postedInvoices || dash.postedInvoices.length === 0) return;
    if (!derived) return;
    let cancelled = false;
    const ids = new Set(derived.recent.map((e) => e.partner_id).filter((id): id is string => !!id));
    if (ids.size === 0) return;
    Promise.allSettled(
      Array.from(ids).map((id) => getPartner(id).then((p) => [id, p.name] as const)),
    ).then((results) => {
      if (cancelled) return;
      const map = new Map<string, string>();
      for (const r of results) if (r.status === "fulfilled") map.set(r.value[0], r.value[1]);
      setPartnerNames(map);
    });
    return () => { cancelled = true; };
  }, [dash?.postedInvoices]); // eslint-disable-line react-hooks/exhaustive-deps

  const currency = dash?.postedInvoices[0]?.currency ?? dash?.postedBills[0]?.currency ?? "USD";
  const fmt = (n: number) => formatCurrency(n, currency, decimalAccuracy);

  const cashFlowData = derived?.cashFlow.months ?? [];

  const cardSkeleton = (h: string) => (
    <div className={cn("animate-pulse rounded-xl border border-border bg-card", h)} />
  );

  const dateRangeFilter = (
    <div className="flex items-center gap-2 text-xs font-medium text-muted-foreground">
      <span>From</span>
      <input
        type="date"
        value={dateFrom}
        max={dateTo}
        onChange={(e) => setDateFrom(e.target.value)}
        disabled={loading}
        aria-label="From date"
        className="h-9 rounded-md border border-input bg-background px-2.5 text-sm text-foreground focus:outline-none focus:ring-2 focus:ring-ring disabled:opacity-50"
      />
      <span>To</span>
      <input
        type="date"
        value={dateTo}
        min={dateFrom}
        onChange={(e) => setDateTo(e.target.value)}
        disabled={loading}
        aria-label="To date"
        className="h-9 rounded-md border border-input bg-background px-2.5 text-sm text-foreground focus:outline-none focus:ring-2 focus:ring-ring disabled:opacity-50"
      />
    </div>
  );

  return (
    <div className="flex h-full flex-col overflow-auto">
      <div className="mx-auto w-full max-w-370 space-y-6 px-6 py-6">
        <AccountingPageHeader
          crumb={[{ label: "Accounting" }, { label: "Overview" }]}
          title="Financial Overview"
          subtitle={`${fmtDate(dateFrom)} – ${fmtDate(dateTo)}`}
          actions={dateRangeFilter}
        />

        {error && (
          <div className="flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
            <AlertCircle className="size-4 shrink-0" />
            {error}
          </div>
        )}

        {/* Cash Flow — full-width hero */}
        {loading || !derived ? (
          cardSkeleton("h-[320px]")
        ) : (
          <div className="rounded-xl border border-border bg-card p-5 shadow-sm">
            <div className="flex items-center justify-between">
              <h3 className="text-sm font-semibold uppercase tracking-wide text-muted-foreground">Cash Flow</h3>
              <div className="flex items-center gap-4 text-xs font-medium">
                <span className="flex items-center gap-1.5">
                  <span className="size-2.5 rounded-sm" style={{ backgroundColor: C_IN }} />
                  Money in
                </span>
                <span className="flex items-center gap-1.5 text-muted-foreground">
                  <span className="size-2.5 rounded-sm" style={{ backgroundColor: C_OUT }} />
                  Money out
                </span>
              </div>
            </div>
            <div className="mt-1 flex flex-wrap items-baseline gap-x-3 gap-y-1">
              <span className="text-3xl font-semibold tracking-tight">
                <Money value={derived.cashFlow.netChange} currency={currency} sign strong />
              </span>
              <span className="text-sm text-muted-foreground">Net cash flow for the period</span>
              <span className="ml-auto text-sm text-muted-foreground">
                {fmt(derived.cashBank)} <span className="text-xs">current balance</span>
              </span>
            </div>
            <div className="mt-4 h-52.5 w-full">
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={cashFlowData} barGap={4} margin={{ top: 8, right: 8, left: 0, bottom: 0 }}>
                  <CartesianGrid vertical={false} strokeDasharray="3 3" className="stroke-border" />
                  <XAxis dataKey="label" tickLine={false} axisLine={false} tick={{ fontSize: 12 }} className="fill-muted-foreground" />
                  <Tooltip
                    cursor={{ fill: "rgba(0,0,0,0.04)" }}
                    formatter={(v: number, name) => [fmt(v), name === "in" ? "Money in" : "Money out"]}
                    contentStyle={{ fontSize: 12, borderRadius: 8 }}
                  />
                  <Bar dataKey="in" fill={C_IN} radius={[4, 4, 0, 0]} maxBarSize={26} />
                  <Bar dataKey="out" fill={C_OUT} radius={[4, 4, 0, 0]} maxBarSize={26} />
                </BarChart>
              </ResponsiveContainer>
            </div>
          </div>
        )}

        {/* Card grid */}
        <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
          {loading || !derived ? (
            <>
              {cardSkeleton("h-[260px]")}
              {cardSkeleton("h-[260px]")}
              {cardSkeleton("h-[260px]")}
              {cardSkeleton("h-[260px]")}
            </>
          ) : (
            <>
              {/* Expenses */}
              <div className="rounded-xl border border-border bg-card p-5 shadow-sm">
                <h3 className="text-sm font-semibold uppercase tracking-wide text-muted-foreground">Expenses</h3>
                <p className="mt-1 text-2xl font-semibold tracking-tight text-foreground">{fmt(derived.yearFig.expense)}</p>
                <p className="text-xs text-muted-foreground">Total expenses</p>
                {derived.yearFig.expenseBreakdown.length === 0 ? (
                  <p className="mt-8 text-center text-sm text-muted-foreground">No expenses recorded.</p>
                ) : (
                  <div className="mt-2 flex items-center gap-4">
                    <div className="h-35 w-35 shrink-0">
                      <ResponsiveContainer width="100%" height="100%">
                        <PieChart>
                          <Pie
                            data={derived.yearFig.expenseBreakdown}
                            dataKey="value"
                            nameKey="name"
                            innerRadius={42}
                            outerRadius={64}
                            paddingAngle={2}
                            strokeWidth={0}
                          >
                            {derived.yearFig.expenseBreakdown.map((_, i) => (
                              <Cell key={i} fill={EXPENSE_COLORS[i % EXPENSE_COLORS.length]} />
                            ))}
                          </Pie>
                          <Tooltip formatter={(v: number) => fmt(v)} contentStyle={{ fontSize: 12, borderRadius: 8 }} />
                        </PieChart>
                      </ResponsiveContainer>
                    </div>
                    <ul className="min-w-0 flex-1 space-y-1.5">
                      {derived.yearFig.expenseBreakdown.map((e, i) => (
                        <li key={e.name} className="flex items-center gap-2 text-xs">
                          <span className="size-2.5 shrink-0 rounded-sm" style={{ backgroundColor: EXPENSE_COLORS[i % EXPENSE_COLORS.length] }} />
                          <span className="truncate text-muted-foreground">{e.name}</span>
                          <span className="ml-auto shrink-0 font-medium tabular-nums">{fmt(e.value)}</span>
                        </li>
                      ))}
                    </ul>
                  </div>
                )}
              </div>

              {/* Profit & Loss */}
              <div className="rounded-xl border border-border bg-card p-5 shadow-sm">
                <h3 className="text-sm font-semibold uppercase tracking-wide text-muted-foreground">Profit &amp; Loss</h3>
                <p className="mt-1 text-2xl font-semibold tracking-tight">
                  <Money value={derived.yearFig.netIncome} currency={currency} sign strong />
                </p>
                <p className="text-xs text-muted-foreground">Net income</p>
                <div className="mt-5 space-y-4">
                  {([
                    ["Income", derived.yearFig.income, C_IN],
                    ["Expenses", derived.yearFig.expense, C_OUT],
                  ] as const).map(([label, value, color]) => {
                    const max = Math.max(derived.yearFig.income, derived.yearFig.expense, 1);
                    return (
                      <div key={label}>
                        <div className="mb-1 flex items-center justify-between text-xs">
                          <span className="text-muted-foreground">{label}</span>
                          <span className="font-medium tabular-nums">{fmt(value)}</span>
                        </div>
                        <div className="h-2 w-full overflow-hidden rounded-full bg-muted">
                          <div className="h-full rounded-full" style={{ width: `${(value / max) * 100}%`, backgroundColor: color }} />
                        </div>
                      </div>
                    );
                  })}
                </div>
              </div>

              {/* Invoices */}
              <div className="rounded-xl border border-border bg-card p-5 shadow-sm">
                <div className="flex items-center justify-between">
                  <h3 className="text-sm font-semibold uppercase tracking-wide text-muted-foreground">Invoices</h3>
                  <Link href="/accounting/invoices" className="text-xs text-primary hover:underline">View all</Link>
                </div>
                <p className="mt-1 text-2xl font-semibold tracking-tight text-foreground">{fmt(derived.invoiceStats.unpaid)}</p>
                <p className="text-xs text-muted-foreground">Unpaid</p>
                <div className="mt-4">
                  <div className="mb-1 flex items-center justify-between text-xs">
                    <span className="text-muted-foreground">Overdue</span>
                    <span className="text-muted-foreground">Not due yet</span>
                  </div>
                  <div className="flex h-2.5 w-full overflow-hidden rounded-full bg-muted">
                    {derived.invoiceStats.unpaid > 0 && (
                      <>
                        <div className="h-full bg-orange-500" style={{ width: `${(derived.invoiceStats.overdue / derived.invoiceStats.unpaid) * 100}%` }} />
                        <div className="h-full bg-emerald-400" style={{ width: `${(derived.invoiceStats.notDue / derived.invoiceStats.unpaid) * 100}%` }} />
                      </>
                    )}
                  </div>
                  <div className="mt-1.5 flex items-center justify-between text-xs font-medium tabular-nums">
                    <span>{fmt(derived.invoiceStats.overdue)}</span>
                    <span>{fmt(derived.invoiceStats.notDue)}</span>
                  </div>
                </div>
                <div className="mt-5 flex items-center justify-between border-t border-border pt-3 text-sm">
                  <span className="text-muted-foreground">Paid</span>
                  <span className="font-semibold tabular-nums">{fmt(derived.invoiceStats.paid)}</span>
                </div>
              </div>

              {/* Bank Accounts */}
              <div className="rounded-xl border border-border bg-card p-5 shadow-sm">
                <div className="flex items-center justify-between">
                  <h3 className="text-sm font-semibold uppercase tracking-wide text-muted-foreground">Bank Accounts</h3>
                  <Link href="/accounting/chart-of-accounts" className="text-xs text-primary hover:underline">Manage</Link>
                </div>
                {derived.bankAccounts.length === 0 ? (
                  <div className="mt-6 flex flex-col items-center gap-2 text-center text-sm text-muted-foreground">
                    <Banknote className="size-6 text-muted-foreground/50" />
                    No bank or cash accounts configured.
                  </div>
                ) : (
                  <ul className="mt-3 divide-y divide-border">
                    {derived.bankAccounts.map((a) => (
                      <li key={a.id}>
                        <button
                          type="button"
                          onClick={() => router.push(`/accounting/chart-of-accounts/${a.id}`)}
                          className="flex w-full items-center gap-3 py-3 text-left transition-colors hover:bg-muted/40"
                        >
                          <span className="flex size-8 items-center justify-center rounded-lg bg-muted">
                            <Wallet className="size-4 text-muted-foreground" />
                          </span>
                          <span className="min-w-0 flex-1 truncate text-sm font-medium">{a.name}</span>
                          <Money value={a.balance} currency={currency} strong />
                          <ArrowUpRight className="size-3.5 shrink-0 text-muted-foreground" />
                        </button>
                      </li>
                    ))}
                  </ul>
                )}
              </div>
            </>
          )}
        </div>

        {/* Recent journal entries */}
        <div>
          <div className="mb-3 flex items-center justify-between">
            <h3 className="flex items-center gap-2 text-base font-semibold text-foreground">
              <BookOpen className="size-4 text-muted-foreground" />
              Recent Journal Entries
            </h3>
            <Link href="/accounting/journal-entries" className="flex items-center gap-1 text-sm text-primary hover:underline">
              View all <ArrowRight className="size-3.5" />
            </Link>
          </div>
          <div className={t.card}>
            <div className={t.scroll}>
              <table className={t.table}>
                <thead>
                  <tr>
                    <th className={t.th} style={{ width: 150 }}>Entry #</th>
                    <th className={t.th} style={{ width: 120 }}>Date</th>
                    <th className={t.th}>Journal</th>
                    <th className={t.th}>Partner</th>
                    <th className={t.th} style={{ width: 170 }}>Type</th>
                    <th className={t.thRight} style={{ width: 140 }}>Total</th>
                  </tr>
                </thead>
                <tbody>
                  {loading || !derived ? (
                    Array.from({ length: 5 }).map((_, i) => (
                      <tr key={i} className="animate-pulse border-b border-border">
                        {Array.from({ length: 6 }).map((__, j) => (
                          <td key={j} className="px-4 py-3"><div className="h-3 w-full rounded bg-muted" /></td>
                        ))}
                      </tr>
                    ))
                  ) : derived.recent.length === 0 ? (
                    <tr>
                      <td colSpan={6} className="px-4 py-12 text-center text-sm text-muted-foreground">
                        No journal entries yet.
                      </td>
                    </tr>
                  ) : (
                    derived.recent.map((e) => (
                      <tr
                        key={e.id}
                        onClick={() => router.push(`/accounting/journal-entries?entry=${e.id}`)}
                        className={cn(t.row, t.rowClickable)}
                      >
                        <td className={t.cell}>
                          <span className={t.ref}>{e.name === "/" ? "Draft" : e.name}</span>
                        </td>
                        <td className={cn(t.cell, "font-mono text-xs", t.muted)}>{fmtDate(e.date)}</td>
                        <td className={cn(t.cell, "font-medium")}>{derived.journalsById.get(e.journal_id) ?? "—"}</td>
                        <td className={cn(t.cell, t.muted)}>
                          {e.partner_id ? partnerNames.get(e.partner_id) ?? "…" : "—"}
                        </td>
                        <td className={t.cell}><MoveTypeTag type={e.move_type} /></td>
                        <td className={cn(t.cell, "text-right")}>
                          <Money value={entryTotal(e)} currency={currency} strong />
                        </td>
                      </tr>
                    ))
                  )}
                </tbody>
              </table>
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}
