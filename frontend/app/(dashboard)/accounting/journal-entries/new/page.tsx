"use client";

import { useMemo, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { queryKeys } from "@/lib/query-keys";
import { useRouter } from "next/navigation";
import { AlertCircle, Plus, Trash2, Loader2 } from "lucide-react";
import { cn } from "@/lib/utils";
import { Button } from "@/components/ui/button";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { AccessDenied } from "@/components/shared/AccessDenied";
import {
  fetchJournals,
  fetchAccounts,
  fetchAllPages,
  createJournalEntry,
  formatCurrency,
  decimalsIn,
  MAX_AMOUNT,
} from "@/lib/accounting";
import { getPartners } from "@/lib/partners";
import { useSettings } from "@/context/settings-context";
import { todayIsoInZone } from "@/lib/format";
import { clearField, fieldErrorsFrom, formErrorFrom, type FieldErrors } from "@/lib/api-errors";
import { toast } from "@/lib/toast";
import { useUnsavedChanges } from "@/lib/use-unsaved-changes";
import { AccountingPageHeader } from "../../components/ui";

interface LineRow {
  key: string;
  account_id: string;
  partner_id: string;
  name: string;
  debit: string;
  credit: string;
}
type LineField = "account_id" | "partner_id" | "name" | "debit" | "credit" | "row";
type LineErrors = Partial<Record<LineField, string>>;

const newRow = (): LineRow => ({
  key: crypto.randomUUID(),
  account_id: "",
  partner_id: "",
  name: "",
  debit: "",
  credit: "",
});

/** Mirrors JournalEntryLineInput: ≥ 0, ≤ MAX_AMOUNT, at most 2 decimals. */
function amountError(label: "Debit" | "Credit", value: string): string | undefined {
  const raw = value.trim();
  if (raw === "") return undefined;
  const n = parseFloat(raw);
  if (!isFinite(n)) return `${label} must be a number.`;
  if (n < 0) return `${label} can't be negative.`;
  if (n > MAX_AMOUNT) return `${label} must be 9,999,999,999.99 or less.`;
  if (decimalsIn(raw) > 2) return `${label} can have at most 2 decimal places.`;
  return undefined;
}

/** What is wrong with a line as typed — shown live, so every problem is listed at once. */
function checkLine(l: LineRow): LineErrors {
  const e: LineErrors = {};
  const debitErr = amountError("Debit", l.debit);
  const creditErr = amountError("Credit", l.credit);
  if (debitErr) e.debit = debitErr;
  if (creditErr) e.credit = creditErr;
  const hasAmount = parseFloat(l.debit || "0") > 0 || parseFloat(l.credit || "0") > 0;
  if (hasAmount && !l.account_id) e.account_id = "Account is required.";
  if (parseFloat(l.debit || "0") > 0 && parseFloat(l.credit || "0") > 0) {
    e.row = "A line cannot have both a debit and a credit amount.";
  }
  return e;
}

/** A valid, non-negative amount or 0 — totals never count a refused value. */
function amountOf(value: string): number {
  const n = parseFloat(value || "0");
  return isFinite(n) && n > 0 ? n : 0;
}

function LineMsg({ children }: { children?: string }) {
  if (!children) return null;
  return <p className="mt-0.5 text-[11px] leading-tight text-destructive">{children}</p>;
}

function NewJournalEntryContent() {
  const router = useRouter();
  const qc = useQueryClient();
  const { defaultCurrency, settings } = useSettings();
  const currency = defaultCurrency || "USD";
  const { data: journals = [] } = useQuery({
    queryKey: queryKeys.accounting.journals(),
    queryFn: () => fetchJournals(),
    staleTime: 5 * 60 * 1000,
  });
  const { data: allAccounts = [] } = useQuery({
    queryKey: queryKeys.accounting.accounts(),
    queryFn: () => fetchAccounts(),
    staleTime: 5 * 60 * 1000,
  });
  const accounts = useMemo(() => allAccounts.filter((a) => a.is_active), [allAccounts]);
  const { data: partners = [] } = useQuery({
    queryKey: queryKeys.partners.all(),
    queryFn: () => fetchAllPages((page) => getPartners({ page, size: 100 })),
    staleTime: 5 * 60 * 1000,
  });

  const [initialDate] = useState(() => todayIsoInZone(settings.timezone));
  const [journalIdOverride, setJournalIdOverride] = useState("");
  const defaultJournalId = useMemo(() => journals[0]?.id ?? "", [journals]);
  const journalId = journalIdOverride || defaultJournalId;
  const [date, setDate] = useState(initialDate);
  const [ref, setRef] = useState("");
  const [lines, setLines] = useState<LineRow[]>([newRow(), newRow()]);
  const [saving, setSaving] = useState(false);
  const [saved, setSaved] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [fieldErrors, setFieldErrors] = useState<FieldErrors>({});
  /** Server-side line errors, keyed by row key. */
  const [apiLineErrors, setApiLineErrors] = useState<Record<string, LineErrors>>({});

  const isDirty =
    journalIdOverride !== "" ||
    date !== initialDate ||
    ref !== "" ||
    lines.length !== 2 ||
    lines.some((l) => l.account_id || l.partner_id || l.name || l.debit || l.credit);
  const { guard, dialog } = useUnsavedChanges(isDirty && !saving && !saved);

  const updateLine = (key: string, patch: Partial<LineRow>) => {
    setLines((rows) => rows.map((r) => (r.key === key ? { ...r, ...patch } : r)));
    setApiLineErrors((prev) => {
      if (!prev[key]) return prev;
      const next = { ...prev };
      delete next[key];
      return next;
    });
  };

  // Typing in debit clears credit and vice-versa — a line is one or the other.
  const setDebit = (key: string, v: string) => updateLine(key, v ? { debit: v, credit: "" } : { debit: v });
  const setCredit = (key: string, v: string) => updateLine(key, v ? { credit: v, debit: "" } : { credit: v });

  const totals = useMemo(() => {
    let d = 0, c = 0;
    for (const l of lines) {
      d += amountOf(l.debit);
      c += amountOf(l.credit);
    }
    return { debit: d, credit: c, diff: d - c };
  }, [lines]);

  const liveLineErrors = useMemo(() => {
    const out: Record<string, LineErrors> = {};
    for (const l of lines) {
      const e = checkLine(l);
      if (Object.keys(e).length > 0) out[l.key] = e;
    }
    return out;
  }, [lines]);
  const hasLineProblems = Object.keys(liveLineErrors).length > 0;

  const filledLines = lines.filter(
    (l) => l.account_id && (amountOf(l.debit) > 0 || amountOf(l.credit) > 0),
  );
  const balanced = Math.abs(totals.diff) < 0.005 && totals.debit > 0;
  const blockedReason = !journalId
    ? "Choose a journal."
    : !date
      ? "Enter a date."
      : hasLineProblems
        ? "Fix the highlighted lines first."
        : filledLines.length < 2
          ? "Add at least two lines with an account and an amount."
          : !balanced
            ? "Total debits must equal total credits."
            : null;
  const canSubmit = !blockedReason && !saving;

  async function handleSubmit() {
    setError(null);
    setFieldErrors({});
    setApiLineErrors({});
    if (blockedReason) {
      setError(blockedReason);
      return;
    }
    setSaving(true);
    try {
      const move = await createJournalEntry({
        journal_id: journalId,
        date,
        ref: ref.trim() || null,
        lines: filledLines.map((l) => ({
          account_id: l.account_id,
          partner_id: l.partner_id || null,
          name: l.name.trim() || "/",
          debit: l.debit.trim() || "0",
          credit: l.credit.trim() || "0",
        })),
      });
      // Saved: stop guarding before navigating away (CB-22).
      setSaved(true);
      qc.invalidateQueries({ queryKey: queryKeys.accounting.journalEntries.all() });
      toast("Saved");
      router.push(`/accounting/journal-entries?entry=${move.id}`);
    } catch (err) {
      const fields = fieldErrorsFrom(err);
      const header: FieldErrors = {};
      const byLine: Record<string, LineErrors> = {};
      for (const [k, msg] of Object.entries(fields)) {
        const m = /^lines\.(\d+)(?:\.([a-z_]+))?$/.exec(k);
        const row = m ? filledLines[Number(m[1])] : undefined;
        if (m && row) {
          const f = (m[2] ?? "row") as LineField;
          const slot: LineField = ["account_id", "partner_id", "name", "debit", "credit"].includes(f) ? f : "row";
          (byLine[row.key] ??= {})[slot] = msg;
        } else {
          header[k] = msg;
        }
      }
      setFieldErrors(header);
      setApiLineErrors(byLine);
      const unplaced = Object.entries(header)
        .filter(([k]) => !["journal_id", "date", "ref"].includes(k))
        .map(([, v]) => v)
        .join(" ");
      setError(formErrorFrom(err, "Couldn't create the journal entry. Please try again.") ?? (unplaced || null));
      setSaving(false);
    }
  }

  const lineError = (key: string, field: LineField) =>
    liveLineErrors[key]?.[field] ?? apiLineErrors[key]?.[field];

  const inputCls =
    "w-full rounded-md border border-border bg-card px-2.5 py-1.5 text-sm text-foreground focus:outline-none focus:ring-1 focus:ring-primary";
  const errCls = "border-destructive";

  return (
    <div className="mx-auto flex w-full max-w-5xl flex-col gap-5 p-6">
      <AccountingPageHeader
        crumb={[
          { label: "Accounting", href: "/accounting" },
          { label: "Journal Entries", href: "/accounting/journal-entries" },
          { label: "New Entry" },
        ]}
        title="New Journal Entry"
        subtitle="Record a manual (miscellaneous) double-entry adjustment"
      />

      {error && (
        <div className="flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
          <AlertCircle className="size-4 shrink-0" />
          {error}
        </div>
      )}

      {/* Header fields */}
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
        <label className="flex flex-col gap-1 text-xs font-medium text-muted-foreground">
          Journal
          <select
            value={journalId}
            onChange={(e) => {
              setJournalIdOverride(e.target.value);
              setFieldErrors((prev) => clearField(prev, "journal_id"));
            }}
            className={cn(inputCls, fieldErrors.journal_id && errCls)}
          >
            {journals.length === 0 && <option value="">Loading…</option>}
            {journals.map((j) => (
              <option key={j.id} value={j.id}>{j.name} ({j.code})</option>
            ))}
          </select>
          <LineMsg>{fieldErrors.journal_id}</LineMsg>
        </label>
        <label className="flex flex-col gap-1 text-xs font-medium text-muted-foreground">
          Date
          <input
            type="date"
            value={date}
            onChange={(e) => {
              setDate(e.target.value);
              setFieldErrors((prev) => clearField(prev, "date"));
            }}
            className={cn(inputCls, fieldErrors.date && errCls)}
          />
          <LineMsg>{fieldErrors.date}</LineMsg>
        </label>
        <label className="flex flex-col gap-1 text-xs font-medium text-muted-foreground">
          Reference (optional)
          <input
            value={ref}
            onChange={(e) => {
              setRef(e.target.value);
              setFieldErrors((prev) => clearField(prev, "ref"));
            }}
            placeholder="e.g. Year-end accrual"
            maxLength={255}
            className={cn(inputCls, fieldErrors.ref && errCls)}
          />
          <LineMsg>{fieldErrors.ref}</LineMsg>
        </label>
      </div>

      {/* Lines */}
      <div className="overflow-x-auto rounded-xl border border-border bg-card shadow-sm">
        <table className="w-full text-sm">
          <thead>
            <tr className="border-b border-border bg-muted/40 text-xs font-medium uppercase tracking-wide text-muted-foreground">
              <th className="px-3 py-2.5 text-left" style={{ width: "26%" }}>Account</th>
              <th className="px-3 py-2.5 text-left" style={{ width: "20%" }}>Partner</th>
              <th className="px-3 py-2.5 text-left">Description</th>
              <th className="px-3 py-2.5 text-right" style={{ width: 130 }}>Debit</th>
              <th className="px-3 py-2.5 text-right" style={{ width: 130 }}>Credit</th>
              <th className="px-2 py-2.5" style={{ width: 44 }} />
            </tr>
          </thead>
          <tbody>
            {lines.map((line) => (
              <tr key={line.key} className="border-b border-border last:border-0 align-top">
                <td className="px-3 py-2">
                  <select
                    value={line.account_id}
                    onChange={(e) => updateLine(line.key, { account_id: e.target.value })}
                    aria-label="Account"
                    aria-invalid={!!lineError(line.key, "account_id")}
                    className={cn(inputCls, lineError(line.key, "account_id") && errCls)}
                  >
                    <option value="">Select account…</option>
                    {accounts.map((a) => (
                      <option key={a.id} value={a.id}>{a.code} — {a.name}</option>
                    ))}
                  </select>
                  <LineMsg>{lineError(line.key, "account_id")}</LineMsg>
                  <LineMsg>{lineError(line.key, "row")}</LineMsg>
                </td>
                <td className="px-3 py-2">
                  <select
                    value={line.partner_id}
                    onChange={(e) => updateLine(line.key, { partner_id: e.target.value })}
                    className={cn(inputCls, lineError(line.key, "partner_id") && errCls)}
                    aria-label="Partner"
                  >
                    <option value="">—</option>
                    {partners.map((p) => (
                      <option key={p.id} value={p.id}>{p.name}</option>
                    ))}
                  </select>
                  <LineMsg>{lineError(line.key, "partner_id")}</LineMsg>
                </td>
                <td className="px-3 py-2">
                  <input
                    value={line.name}
                    onChange={(e) => updateLine(line.key, { name: e.target.value })}
                    placeholder="Line description"
                    maxLength={255}
                    aria-label="Line description"
                    className={cn(inputCls, lineError(line.key, "name") && errCls)}
                  />
                  <LineMsg>{lineError(line.key, "name")}</LineMsg>
                </td>
                <td className="px-3 py-2">
                  <input
                    type="number"
                    inputMode="decimal"
                    min="0"
                    max={MAX_AMOUNT}
                    step="0.01"
                    value={line.debit}
                    onChange={(e) => setDebit(line.key, e.target.value)}
                    aria-label="Debit"
                    aria-invalid={!!lineError(line.key, "debit")}
                    className={cn(inputCls, "text-right tabular-nums", lineError(line.key, "debit") && errCls)}
                  />
                  <LineMsg>{lineError(line.key, "debit")}</LineMsg>
                </td>
                <td className="px-3 py-2">
                  <input
                    type="number"
                    inputMode="decimal"
                    min="0"
                    max={MAX_AMOUNT}
                    step="0.01"
                    value={line.credit}
                    onChange={(e) => setCredit(line.key, e.target.value)}
                    aria-label="Credit"
                    aria-invalid={!!lineError(line.key, "credit")}
                    className={cn(inputCls, "text-right tabular-nums", lineError(line.key, "credit") && errCls)}
                  />
                  <LineMsg>{lineError(line.key, "credit")}</LineMsg>
                </td>
                <td className="px-2 py-2 text-center">
                  <button
                    type="button"
                    onClick={() => setLines((rows) => (rows.length > 2 ? rows.filter((r) => r.key !== line.key) : rows))}
                    disabled={lines.length <= 2}
                    aria-label="Remove line"
                    title={lines.length <= 2 ? "A journal entry needs at least two lines" : "Remove line"}
                    className="mt-1.5 text-muted-foreground hover:text-destructive disabled:opacity-30"
                  >
                    <Trash2 className="size-4" />
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
          <tfoot>
            <tr className="border-t border-border bg-muted/30 font-semibold tabular-nums">
              <td className="px-3 py-2.5" colSpan={3}>
                <button
                  type="button"
                  onClick={() => setLines((rows) => [...rows, newRow()])}
                  className="inline-flex items-center gap-1 text-xs font-medium text-primary hover:underline"
                >
                  <Plus className="size-3.5" /> Add line
                </button>
              </td>
              <td className="px-3 py-2.5 text-right">{formatCurrency(totals.debit, currency)}</td>
              <td className="px-3 py-2.5 text-right">{formatCurrency(totals.credit, currency)}</td>
              <td />
            </tr>
          </tfoot>
        </table>
      </div>

      {/* Balance indicator + actions */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <span
          className={cn(
            "rounded-md px-3 py-1.5 text-xs font-semibold",
            balanced
              ? "bg-emerald-500/10 text-emerald-600 dark:text-emerald-400"
              : "bg-amber-500/10 text-amber-600 dark:text-amber-400",
          )}
        >
          {balanced
            ? "Balanced"
            : `Out of balance by ${formatCurrency(Math.abs(totals.diff), currency)}`}
        </span>
        <div className="flex items-center gap-2">
          <Button
            variant="ghost"
            onClick={() => guard(() => router.push("/accounting/journal-entries"))}
            disabled={saving}
          >
            Cancel
          </Button>
          <span title={blockedReason ?? undefined}>
            <Button onClick={handleSubmit} disabled={!canSubmit}>
              {saving && <Loader2 className="size-4 animate-spin" />}
              Post Entry
            </Button>
          </span>
        </div>
      </div>
      {blockedReason && !saving && (
        <p className="-mt-3 text-right text-xs text-muted-foreground">{blockedReason}</p>
      )}
      {dialog}
    </div>
  );
}

export default function NewJournalEntryPage() {
  return (
    <PermissionGate appId="accounting" action="create" fallback={<AccessDenied />}>
      <NewJournalEntryContent />
    </PermissionGate>
  );
}
