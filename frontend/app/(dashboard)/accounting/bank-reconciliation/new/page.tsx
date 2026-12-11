"use client";

import { useMemo, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { queryKeys } from "@/lib/query-keys";
import { useRouter } from "next/navigation";
import { AlertCircle } from "lucide-react";
import {
  fetchJournals,
  createBankStatement,
  importStatementCsv,
  decimalsIn,
  MAX_AMOUNT,
  type CsvImportResponse,
} from "@/lib/accounting";
import { useSettings } from "@/context/settings-context";
import { todayIsoInZone } from "@/lib/format";
import { clearField, fieldErrorsFrom, formErrorFrom, type FieldErrors } from "@/lib/api-errors";
import { toast } from "@/lib/toast";
import { useUnsavedChanges } from "@/lib/use-unsaved-changes";
import { AccountingPageHeader } from "../../components/ui/AccountingPageHeader";

/** Mirrors the API's signed money fields: |x| ≤ MAX_AMOUNT, at most 2 decimals. */
function signedMoneyError(label: string, value: string): string | undefined {
  const raw = value.trim();
  if (raw === "") return undefined;
  const n = parseFloat(raw);
  if (!isFinite(n)) return `${label} must be a number.`;
  if (Math.abs(n) > MAX_AMOUNT) return `${label} must be between -9,999,999,999.99 and 9,999,999,999.99.`;
  if (decimalsIn(raw) > 2) return `${label} can have at most 2 decimal places.`;
  return undefined;
}

const FORM_FIELDS = new Set(["journal_id", "date", "balance_start", "balance_end_statement", "name"]);

function FieldError({ children }: { children?: string }) {
  if (!children) return null;
  return <p className="text-xs text-destructive">{children}</p>;
}

export default function NewBankStatementPage() {
  const router = useRouter();
  const qc = useQueryClient();
  const { settings } = useSettings();
  const { data: allJournals = [] } = useQuery({
    queryKey: queryKeys.accounting.journals(),
    queryFn: () => fetchJournals(),
    staleTime: 5 * 60 * 1000,
  });
  const journals = useMemo(
    () => allJournals.filter((j) => j.type === "bank" || j.type === "cash"),
    [allJournals],
  );
  const [initial] = useState(() => ({
    journal_id: "",
    date: todayIsoInZone(settings.timezone),
    balance_start: "0",
    balance_end_statement: "0",
    name: "",
  }));
  const [form, setForm] = useState(initial);
  const [csvFile, setCsvFile] = useState<File | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [saved, setSaved] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [fieldErrors, setFieldErrors] = useState<FieldErrors>({});
  const [importResult, setImportResult] = useState<CsvImportResponse | null>(null);

  // With a single bank/cash journal there is nothing to choose — use it.
  const journalId = form.journal_id || (journals.length === 1 ? journals[0].id : "");

  const isDirty =
    form.journal_id !== initial.journal_id ||
    form.date !== initial.date ||
    form.balance_start !== initial.balance_start ||
    form.balance_end_statement !== initial.balance_end_statement ||
    form.name !== initial.name ||
    csvFile !== null;
  const { guard, dialog } = useUnsavedChanges(isDirty && !submitting && !saved);

  function set<K extends keyof typeof form>(field: K, value: (typeof form)[K]) {
    setForm((f) => ({ ...f, [field]: value }));
    setFieldErrors((prev) => clearField(prev, field));
  }

  function validate(): FieldErrors {
    const errs: FieldErrors = {};
    if (!journalId) errs.journal_id = "Journal is required.";
    if (!form.date) errs.date = "Statement date is required.";
    const startErr = signedMoneyError("Opening balance", form.balance_start);
    if (startErr) errs.balance_start = startErr;
    const endErr = signedMoneyError("Closing balance", form.balance_end_statement);
    if (endErr) errs.balance_end_statement = endErr;
    return errs;
  }

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    const errs = validate();
    setFieldErrors(errs);
    setError(null);
    if (Object.keys(errs).length > 0) return;
    setSubmitting(true);
    let stmtId: string;
    try {
      const stmt = await createBankStatement({
        journal_id: journalId,
        date: form.date,
        balance_start: form.balance_start.trim() || "0",
        balance_end_statement: form.balance_end_statement.trim() || "0",
        name: form.name.trim() || undefined,
      });
      stmtId = stmt.id;
    } catch (err) {
      const fields = fieldErrorsFrom(err);
      setFieldErrors(fields);
      const unplaced = Object.entries(fields)
        .filter(([k]) => !FORM_FIELDS.has(k))
        .map(([, v]) => v)
        .join(" ");
      setError(formErrorFrom(err, "Couldn't create the bank statement. Please try again.") ?? (unplaced || null));
      setSubmitting(false);
      return;
    }

    // Saved: stop guarding before navigating away (CB-22).
    setSaved(true);
    qc.invalidateQueries({ queryKey: queryKeys.accounting.bankStatements.all() });
    if (csvFile) {
      try {
        const result = await importStatementCsv(stmtId, csvFile);
        setImportResult(result);
        if (result.errors.length > 0) {
          toast(
            `Statement created. ${result.created} rows imported, ${result.skipped} skipped — check the lines.`,
            "info",
          );
        } else {
          toast("Saved");
        }
      } catch (err) {
        toast(
          `Statement created, but the CSV couldn't be imported: ${err instanceof Error ? err.message : "please try again."}`,
          "error",
        );
      }
    } else {
      toast("Saved");
    }
    router.push(`/accounting/bank-reconciliation/${stmtId}`);
  }

  const inputCls = (err?: string) =>
    `w-full rounded-lg border bg-background px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-primary ${
      err ? "border-destructive" : "border-border"
    }`;

  return (
    <div className="mx-auto max-w-2xl space-y-8 p-6">
      <AccountingPageHeader
        crumb={[
          { label: "Accounting", href: "/accounting" },
          { label: "Bank Reconciliation", href: "/accounting/bank-reconciliation" },
          { label: "New Statement" },
        ]}
        title="New Bank Statement"
        subtitle="Create a statement to begin reconciling your bank account"
      />

      <form onSubmit={handleSubmit} className="space-y-6 rounded-xl border border-border bg-card p-6 shadow-sm">
        {error && (
          <div className="flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 p-3 text-sm text-destructive">
            <AlertCircle className="size-4 shrink-0" />
            {error}
          </div>
        )}

        {/* Journal */}
        <div className="space-y-1.5">
          <label className="text-sm font-medium text-foreground">Bank / Cash Journal *</label>
          <select
            value={journalId}
            onChange={(e) => set("journal_id", e.target.value)}
            className={inputCls(fieldErrors.journal_id)}
          >
            <option value="">Select a journal…</option>
            {journals.map((j) => (
              <option key={j.id} value={j.id}>
                {j.code} — {j.name}
              </option>
            ))}
          </select>
          <FieldError>{fieldErrors.journal_id}</FieldError>
        </div>

        {/* Statement date */}
        <div className="space-y-1.5">
          <label className="text-sm font-medium text-foreground">Statement Date *</label>
          <input
            type="date"
            value={form.date}
            onChange={(e) => set("date", e.target.value)}
            className={inputCls(fieldErrors.date)}
          />
          <FieldError>{fieldErrors.date}</FieldError>
        </div>

        {/* Balances */}
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
          <div className="space-y-1.5">
            <label className="text-sm font-medium text-foreground">Opening Balance</label>
            <input
              type="number"
              inputMode="decimal"
              step="0.01"
              min={-MAX_AMOUNT}
              max={MAX_AMOUNT}
              value={form.balance_start}
              onChange={(e) => set("balance_start", e.target.value)}
              className={inputCls(fieldErrors.balance_start)}
            />
            <FieldError>{fieldErrors.balance_start}</FieldError>
          </div>
          <div className="space-y-1.5">
            <label className="text-sm font-medium text-foreground">Closing Balance (per statement)</label>
            <input
              type="number"
              inputMode="decimal"
              step="0.01"
              min={-MAX_AMOUNT}
              max={MAX_AMOUNT}
              value={form.balance_end_statement}
              onChange={(e) => set("balance_end_statement", e.target.value)}
              className={inputCls(fieldErrors.balance_end_statement)}
            />
            <FieldError>{fieldErrors.balance_end_statement}</FieldError>
          </div>
        </div>

        {/* Reference name */}
        <div className="space-y-1.5">
          <label className="text-sm font-medium text-foreground">
            Reference <span className="text-muted-foreground font-normal">(auto-generated if blank)</span>
          </label>
          <input
            type="text"
            placeholder="e.g. June 2026 Statement"
            value={form.name}
            onChange={(e) => set("name", e.target.value)}
            maxLength={64}
            className={inputCls(fieldErrors.name)}
          />
          <FieldError>{fieldErrors.name}</FieldError>
        </div>

        {/* CSV Upload */}
        <div className="space-y-1.5">
          <label className="text-sm font-medium text-foreground">
            Import CSV{" "}
            <span className="text-muted-foreground font-normal">(optional — you can add lines manually later)</span>
          </label>
          <input
            type="file"
            accept=".csv,text/csv"
            onChange={(e) => setCsvFile(e.target.files?.[0] ?? null)}
            className="w-full rounded-lg border border-border bg-background px-3 py-2 text-sm file:mr-3 file:rounded file:border-0 file:bg-primary/10 file:px-2 file:py-1 file:text-xs file:font-medium file:text-primary"
          />
          <p className="text-xs text-muted-foreground">
            Accepts: Date, Description, Amount (signed) — or — Date, Description, Debit, Credit
          </p>
          {csvFile && (
            <p className="truncate text-xs text-emerald-600" title={csvFile.name}>
              ✓ {csvFile.name} selected
            </p>
          )}
        </div>

        {importResult && importResult.errors.length > 0 && (
          <div className="rounded-lg border border-amber-200 bg-amber-50 p-3 text-sm dark:border-amber-500/30 dark:bg-amber-500/10">
            <p className="font-medium text-amber-800 dark:text-amber-300">Import completed with warnings:</p>
            <p className="text-amber-700 dark:text-amber-300">
              {importResult.created} rows imported, {importResult.skipped} skipped
            </p>
            <ul className="mt-1 list-disc pl-4 text-xs text-amber-700 dark:text-amber-300">
              {importResult.errors.slice(0, 5).map((e, i) => <li key={i}>{e}</li>)}
              {importResult.errors.length > 5 && <li>…and {importResult.errors.length - 5} more</li>}
            </ul>
          </div>
        )}

        <div className="flex items-center justify-end gap-3 pt-2">
          <button
            type="button"
            onClick={() => guard(() => router.back())}
            className="rounded-lg border border-border px-4 py-2 text-sm hover:bg-muted"
          >
            Cancel
          </button>
          <button
            type="submit"
            disabled={submitting}
            className="rounded-lg bg-primary px-4 py-2 text-sm font-semibold text-primary-foreground shadow-sm hover:bg-primary/90 disabled:opacity-50"
          >
            {submitting ? "Creating…" : csvFile ? "Create & Import" : "Create Statement"}
          </button>
        </div>
      </form>
      {dialog}
    </div>
  );
}
