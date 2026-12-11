"use client";

import { useMemo, useRef, useState } from "react";
import { useParams, useRouter } from "next/navigation";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertCircle, ArrowLeft, Loader2, Plus, RefreshCw, Sparkles, Trash2 } from "lucide-react";
import { cn } from "@/lib/utils";
import {
  getBankStatement,
  decimalsIn,
  MAX_AMOUNT,
  getBankMatchSuggestions,
  getOutstandingEntries,
  reconcileStatementLine,
  undoReconciliation,
  autoMatchStatement,
  validateStatement,
  resetStatementToDraft,
  createStatementLine,
  deleteStatementLine,
  deleteBankStatement,
  fetchAccounts,
  fetchJournals,
  BANK_STATEMENT_PAGER_SCOPE,
  fetchBankStatementPagerPage,
  type BankStatementLineResponse,
  type AccountResponse,
  type ReconcileInput,
  type WriteOffInput,
} from "@/lib/accounting";
import { queryKeys } from "@/lib/query-keys";
import { AccountingPageHeader } from "../../components/ui/AccountingPageHeader";
import { StatePill } from "../../components/ui/StatePill";
import { Money } from "../../components/ui/Money";
import { ledger } from "../../components/ui/table-styles";
import { Modal } from "@/components/shared/Modal";
import { ConfirmDialog } from "@/components/shared/ConfirmDialog";
import { RecordNotFound } from "@/components/shared/RecordNotFound";
import { RecordPager } from "@/components/shared/RecordPager";
import { useSettings } from "@/context/settings-context";
import { todayIsoInZone } from "@/lib/format";
import { clearField, fieldErrorsFrom, formErrorFrom, isNotFound, type FieldErrors } from "@/lib/api-errors";
import { toast } from "@/lib/toast";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { AccessDenied } from "@/components/shared/AccessDenied";
import { ReconciliationLineRow } from "./components/ReconciliationLineRow";
import { OutstandingEntriesPanel } from "./components/OutstandingEntriesPanel";
import { SuggestedMatches } from "./components/SuggestedMatches";

/** A bank line amount is signed: |x| ≤ MAX_AMOUNT, at most 2 decimals, not zero. */
function lineAmountError(value: string): string | undefined {
  const raw = value.trim();
  const n = parseFloat(raw);
  if (raw === "" || !isFinite(n)) return "Amount is required.";
  if (n === 0) return "Amount can't be zero.";
  if (Math.abs(n) > MAX_AMOUNT) return "Amount must be between -9,999,999,999.99 and 9,999,999,999.99.";
  if (decimalsIn(raw) > 2) return "Amount can have at most 2 decimal places.";
  return undefined;
}

function errorText(err: unknown, fallback: string): string {
  return formErrorFrom(err, fallback) ?? Object.values(fieldErrorsFrom(err)).join(" ");
}

function ReconciliationWizard() {
  const { id } = useParams<{ id: string }>();
  const router = useRouter();
  const qc = useQueryClient();
  const { settings } = useSettings();

  const { data: statement, isLoading: stmtLoading, error: stmtError } = useQuery({
    queryKey: queryKeys.accounting.bankStatements.detail(id),
    queryFn: () => getBankStatement(id),
    staleTime: 0,
    retry: (n, e) => !isNotFound(e) && n < 2,
  });
  const { data: journals = [] } = useQuery({
    queryKey: queryKeys.accounting.journals(),
    queryFn: () => fetchJournals(),
    staleTime: 5 * 60 * 1000,
  });
  const { data: accounts = [] as AccountResponse[] } = useQuery({
    queryKey: queryKeys.accounting.accounts(),
    queryFn: () => fetchAccounts(),
    staleTime: 5 * 60 * 1000,
  });
  const { data: outstanding = [] } = useQuery({
    queryKey: ["accounting", "bank-outstanding", id],
    queryFn: () => getOutstandingEntries(statement!.journal_id),
    enabled: !!statement,
    staleTime: 0,
  });
  // Under the outstanding key, so every refresh after a match refreshes these.
  const { data: suggestionsByLine = [], isLoading: loadingSuggestions } = useQuery({
    queryKey: ["accounting", "bank-outstanding", id, "suggestions"],
    queryFn: () => getBankMatchSuggestions(id),
    enabled: !!statement,
    staleTime: 0,
  });

  const journalName = useMemo(() => {
    if (!statement) return "";
    const j = journals.find((j) => j.id === statement.journal_id);
    return j ? `${j.code} — ${j.name}` : "";
  }, [statement, journals]);

  const loading = stmtLoading;
  const [error, setError] = useState<string | null>(null);
  const [activeLine, setActiveLine] = useState<BankStatementLineResponse | null>(null);
  const [autoMatching, setAutoMatching] = useState(false);
  const [validating, setValidating] = useState(false);
  const [resetting, setResetting] = useState(false);
  const [deletingStatement, setDeletingStatement] = useState(false);
  const [deleteStatementConfirmOpen, setDeleteStatementConfirmOpen] = useState(false);
  const [deleteStatementError, setDeleteStatementError] = useState<string | null>(null);
  const [deleteLineTarget, setDeleteLineTarget] = useState<BankStatementLineResponse | null>(null);
  const [deletingLine, setDeletingLine] = useState(false);
  const [deleteLineError, setDeleteLineError] = useState<string | null>(null);
  const [undoTarget, setUndoTarget] = useState<BankStatementLineResponse | null>(null);
  const [undoingLine, setUndoingLine] = useState(false);
  const [undoLineError, setUndoLineError] = useState<string | null>(null);
  const [confirmingValidate, setConfirmingValidate] = useState(false);
  const [validateError, setValidateError] = useState<unknown>(null);
  const [confirmingReset, setConfirmingReset] = useState(false);
  const [resetError, setResetError] = useState<unknown>(null);
  const [showAddLine, setShowAddLine] = useState(false);
  const blankLine = () => ({
    date: todayIsoInZone(settings.timezone),
    payment_ref: "",
    amount: "",
    narration: "",
  });
  const [addLineForm, setAddLineForm] = useState(blankLine);
  const [addLineErrors, setAddLineErrors] = useState<FieldErrors>({});
  const [addLineFormError, setAddLineFormError] = useState<string | null>(null);
  const [addingLine, setAddingLine] = useState(false);
  const rightPanelRef = useRef<HTMLDivElement>(null);

  function invalidateStatementAndOutstanding() {
    qc.invalidateQueries({ queryKey: queryKeys.accounting.bankStatements.detail(id) });
    qc.invalidateQueries({ queryKey: ["accounting", "bank-outstanding", id] });
  }

  async function handleAutoMatch() {
    if (!statement) return;
    setAutoMatching(true);
    setError(null);
    try {
      const result = await autoMatchStatement(statement.id);
      invalidateStatementAndOutstanding();
      toast(
        result.matched > 0
          ? `Matched ${result.matched} line${result.matched !== 1 ? "s" : ""}`
          : "No new matches found",
        result.matched > 0 ? "success" : "info",
      );
    } catch (err) {
      setError(errorText(err, "Auto-match failed. Please try again."));
    } finally {
      setAutoMatching(false);
    }
  }

  async function handleValidate() {
    if (!statement) return;
    setValidating(true);
    setValidateError(null);
    try {
      await validateStatement(statement.id);
      invalidateStatementAndOutstanding();
      setActiveLine(null);
      setConfirmingValidate(false);
      toast("Statement validated");
    } catch (err) {
      setValidateError(new Error(errorText(err, "Couldn't validate the statement. Please try again.")));
    } finally {
      setValidating(false);
    }
  }

  async function handleReset() {
    if (!statement) return;
    setResetting(true);
    setResetError(null);
    try {
      await resetStatementToDraft(statement.id);
      invalidateStatementAndOutstanding();
      setConfirmingReset(false);
      toast("Statement reset to draft");
    } catch (err) {
      setResetError(new Error(errorText(err, "Couldn't reset the statement. Please try again.")));
    } finally {
      setResetting(false);
    }
  }

  async function handleReconcile(
    lineId: string,
    moveLineIds: string[],
    writeoff?: WriteOffInput
  ) {
    const input: ReconcileInput = {
      move_line_ids: moveLineIds,
      writeoff,
    };
    await reconcileStatementLine(lineId, input);
    setActiveLine(null);
    invalidateStatementAndOutstanding();
    toast("Saved");
  }

  async function handleConfirmUndo() {
    if (!undoTarget) return;
    setUndoingLine(true);
    setUndoLineError(null);
    try {
      await undoReconciliation(undoTarget.id);
      invalidateStatementAndOutstanding();
      setUndoTarget(null);
      toast("Reconciliation undone");
    } catch (err) {
      setUndoLineError(errorText(err, "Couldn't undo the reconciliation. Please try again."));
    } finally {
      setUndoingLine(false);
    }
  }

  async function handleConfirmDeleteLine() {
    if (!deleteLineTarget) return;
    setDeletingLine(true);
    setDeleteLineError(null);
    try {
      await deleteStatementLine(deleteLineTarget.id);
      if (activeLine?.id === deleteLineTarget.id) setActiveLine(null);
      invalidateStatementAndOutstanding();
      setDeleteLineTarget(null);
      toast("Line deleted");
    } catch (err) {
      setDeleteLineError(errorText(err, "Couldn't delete the line. Please try again."));
    } finally {
      setDeletingLine(false);
    }
  }

  async function handleDeleteStatement() {
    if (!statement) return;
    setDeletingStatement(true);
    setDeleteStatementError(null);
    try {
      await deleteBankStatement(statement.id);
      qc.invalidateQueries({ queryKey: queryKeys.accounting.bankStatements.all() });
      toast("Statement deleted");
      router.push("/accounting/bank-reconciliation");
    } catch (err) {
      setDeleteStatementError(errorText(err, "Couldn't delete the statement. Please try again."));
      setDeletingStatement(false);
    }
  }

  function openAddLine() {
    // A fresh form every time it opens (CB-20).
    setAddLineForm(blankLine());
    setAddLineErrors({});
    setAddLineFormError(null);
    setShowAddLine(true);
  }

  function closeAddLine() {
    setShowAddLine(false);
    setAddLineErrors({});
    setAddLineFormError(null);
  }

  function setAddLineField(field: "date" | "payment_ref" | "amount", value: string) {
    setAddLineForm((f) => ({ ...f, [field]: value }));
    setAddLineErrors((prev) => clearField(prev, field));
  }

  async function handleAddLine(e: React.FormEvent) {
    e.preventDefault();
    if (!statement) return;
    const errs: FieldErrors = {};
    if (!addLineForm.date) errs.date = "Date is required.";
    const amountErr = lineAmountError(addLineForm.amount);
    if (amountErr) errs.amount = amountErr;
    setAddLineErrors(errs);
    setAddLineFormError(null);
    if (Object.keys(errs).length > 0) return;
    setAddingLine(true);
    try {
      await createStatementLine(statement.id, {
        date: addLineForm.date,
        payment_ref: addLineForm.payment_ref.trim() || undefined,
        amount: addLineForm.amount.trim(),
        narration: addLineForm.narration.trim() || undefined,
      });
      closeAddLine();
      invalidateStatementAndOutstanding();
      toast("Saved");
    } catch (err) {
      const fields = fieldErrorsFrom(err);
      setAddLineErrors(fields);
      const unplaced = Object.entries(fields)
        .filter(([k]) => !["date", "payment_ref", "amount"].includes(k))
        .map(([, v]) => v)
        .join(" ");
      setAddLineFormError(formErrorFrom(err, "Couldn't add the line. Please try again.") ?? (unplaced || null));
    } finally {
      setAddingLine(false);
    }
  }

  if (loading) {
    return (
      <div className="flex h-[60vh] items-center justify-center">
        <Loader2 className="size-7 animate-spin text-muted-foreground" />
      </div>
    );
  }

  if (isNotFound(stmtError)) {
    return (
      <RecordNotFound
        listHref="/accounting/bank-reconciliation"
        listLabel="Bank Reconciliation"
        what="bank statement"
      />
    );
  }

  if (stmtError || !statement) {
    return (
      <div className="p-6">
        <div className="flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 p-4 text-sm text-destructive">
          <AlertCircle className="size-4 shrink-0" />
          {stmtError ? errorText(stmtError, "Couldn't load the bank statement.") : "Statement not found"}
        </div>
        <button
          onClick={() => router.push("/accounting/bank-reconciliation")}
          className="mt-4 flex items-center gap-1.5 text-sm text-muted-foreground hover:text-foreground"
        >
          <ArrowLeft className="size-4" />
          Back to statements
        </button>
      </div>
    );
  }

  const reconciled = statement.reconciled_count;
  const total = statement.line_count;
  const pct = total > 0 ? Math.round((reconciled / total) * 100) : 0;
  const allDone = reconciled === total && total > 0;
  const isReadOnly = statement.state === "reconciled" || statement.state === "cancelled";
  const balanceDiff =
    parseFloat(statement.balance_end_real || "0") -
    parseFloat(statement.balance_end_statement || "0");

  // Entries relevant for the active line (filter by rough amount range)
  const activeLineAmount = activeLine ? Math.abs(parseFloat(activeLine.amount || "0")) : null;
  const filteredOutstanding = activeLine
    ? outstanding.filter((e) => {
        const net = Math.abs(parseFloat(e.net_amount || "0"));
        // Show entries with amount within 2x or 0.5x of the line amount
        if (activeLineAmount && activeLineAmount > 0) {
          return net <= activeLineAmount * 2.5 && net >= activeLineAmount * 0.1;
        }
        return true;
      })
    : outstanding;

  return (
    <div className="flex h-[calc(100vh-64px)] flex-col">
      {/* ── Header ── */}
      <div className="shrink-0 border-b border-border bg-background px-6 py-4">
        <AccountingPageHeader
          crumb={[
            { label: "Accounting", href: "/accounting" },
            { label: "Bank Reconciliation", href: "/accounting/bank-reconciliation" },
            { label: statement.name },
          ]}
          title={<span className="block truncate" title={statement.name}>{statement.name}</span>}
          subtitle={journalName}
          actions={
            <div className="flex flex-wrap items-center gap-2">
              <RecordPager
                scope={BANK_STATEMENT_PAGER_SCOPE}
                id={id}
                fetchPage={fetchBankStatementPagerPage}
                hrefFor={(stmtId) => `/accounting/bank-reconciliation/${stmtId}`}
                className="mr-1"
              />
              <StatePill state={statement.state} />
              {!isReadOnly && (
                <>
                  <button
                    onClick={handleAutoMatch}
                    disabled={autoMatching}
                    className="inline-flex items-center gap-1.5 rounded-lg border border-border bg-background px-3 py-1.5 text-sm hover:bg-muted disabled:opacity-50"
                  >
                    {autoMatching ? (
                      <Loader2 className="size-3.5 animate-spin" />
                    ) : (
                      <Sparkles className="size-3.5" />
                    )}
                    Auto-Match
                  </button>
                  {total > 0 && (
                    <span title={allDone ? undefined : `${total - reconciled} line${total - reconciled !== 1 ? "s" : ""} still need to be reconciled before validating.`}>
                      <button
                        onClick={() => { setValidateError(null); setConfirmingValidate(true); }}
                        disabled={validating || !allDone}
                        className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-600 px-3 py-1.5 text-sm font-semibold text-white hover:bg-emerald-700 disabled:opacity-50"
                      >
                        {validating ? <Loader2 className="size-3.5 animate-spin" /> : null}
                        Validate
                      </button>
                    </span>
                  )}
                </>
              )}
              {statement.state === "reconciled" && (
                <button
                  onClick={() => { setResetError(null); setConfirmingReset(true); }}
                  disabled={resetting}
                  className="inline-flex items-center gap-1.5 rounded-lg border border-border bg-background px-3 py-1.5 text-sm hover:bg-muted disabled:opacity-50"
                >
                  <RefreshCw className="size-3.5" />
                  Reset to Draft
                </button>
              )}
              {statement.state === "draft" && (
                <button
                  onClick={() => { setDeleteStatementError(null); setDeleteStatementConfirmOpen(true); }}
                  disabled={deletingStatement}
                  className="inline-flex items-center gap-1.5 rounded-lg border border-destructive/40 bg-background px-3 py-1.5 text-sm text-destructive hover:bg-destructive/10 disabled:opacity-50"
                >
                  {deletingStatement ? (
                    <Loader2 className="size-3.5 animate-spin" />
                  ) : (
                    <Trash2 className="size-3.5" />
                  )}
                  Delete
                </button>
              )}
            </div>
          }
        />

        {/* Stats bar */}
        <div className="mt-3 flex flex-wrap items-center gap-x-6 gap-y-2 text-sm">
          <div className="flex items-center gap-2">
            <div className="w-32 overflow-hidden rounded-full bg-muted h-2">
              <div
                className={cn(
                  "h-full rounded-full transition-all",
                  allDone ? "bg-emerald-500" : "bg-primary"
                )}
                style={{ width: `${pct}%` }}
              />
            </div>
            <span className="tabular-nums text-muted-foreground">
              {reconciled}/{total} reconciled
            </span>
          </div>
          <div className="flex items-center gap-1 text-xs text-muted-foreground">
            <span>Opening:</span>
            <Money value={statement.balance_start} className="text-foreground" />
          </div>
          <div className="flex items-center gap-1 text-xs text-muted-foreground">
            <span>Statement closing:</span>
            <Money value={statement.balance_end_statement} className="text-foreground" />
          </div>
          <div className="flex items-center gap-1 text-xs text-muted-foreground">
            <span>GL closing:</span>
            <Money value={statement.balance_end_real} className="text-foreground" />
          </div>
          {Math.abs(balanceDiff) > 0.005 && (
            <div className="flex items-center gap-1 text-xs font-medium text-amber-600">
              <AlertCircle className="size-3.5" />
              <span>Diff: </span>
              <Money value={balanceDiff} sign className="text-amber-600" />
            </div>
          )}
        </div>

        {isReadOnly && (
          <p className="mt-2 text-xs text-muted-foreground">
            This statement is {statement.state === "reconciled" ? "reconciled" : "cancelled"} and read-only
            {statement.state === "reconciled" ? " — reset it to draft to change its lines." : "."}
          </p>
        )}

        {error && (
          <div className="mt-2 flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-3 py-2 text-xs text-destructive">
            <AlertCircle className="size-3.5 shrink-0" />
            {error}
          </div>
        )}
      </div>

      {/* ── Body: split layout ── */}
      <div className="flex min-h-0 flex-1 overflow-hidden">
        {/* Left: statement lines */}
        <div className={cn(
          "flex flex-col min-h-0 transition-all duration-200",
          activeLine ? "w-3/5" : "w-full"
        )}>
          <div className="flex-1 overflow-auto">
            <table className="w-full text-sm">
              <thead>
                <tr>
                  <th className={cn(ledger.th, "w-8")} />
                  <th className={cn(ledger.th, "w-[100px]")}>Date</th>
                  <th className={ledger.th}>Reference</th>
                  <th className={cn(ledger.th, "hidden lg:table-cell")}>Partner</th>
                  <th className={ledger.thRight}>Amount</th>
                  <th className={cn(ledger.thRight, "hidden xl:table-cell")}>Balance</th>
                  <th className={cn(ledger.thRight, "w-[100px]")}>Status</th>
                </tr>
              </thead>
              <tbody>
                {statement.lines.length === 0 ? (
                  <tr>
                    <td colSpan={7} className="px-4 py-12 text-center text-sm text-muted-foreground">
                      No statement lines yet.
                      {!isReadOnly && (
                        <button
                          onClick={openAddLine}
                          className="ml-2 font-medium text-primary hover:underline"
                        >
                          Add a line
                        </button>
                      )}
                    </td>
                  </tr>
                ) : (
                  statement.lines.map((line) => (
                    <ReconciliationLineRow
                      key={line.id}
                      line={line}
                      isActive={activeLine?.id === line.id}
                      onSelect={() => {
                        if (isReadOnly) return;
                        setActiveLine((prev) =>
                          prev?.id === line.id ? null : line
                        );
                      }}
                      onRequestUndo={() => { setUndoLineError(null); setUndoTarget(line); }}
                      onRequestDelete={() => { setDeleteLineError(null); setDeleteLineTarget(line); }}
                      canEdit={!isReadOnly}
                    />
                  ))
                )}
              </tbody>
            </table>
          </div>

          {/* Add line */}
          {!isReadOnly && (
            <div className="shrink-0 border-t border-border px-4 py-2">
              {showAddLine ? (
                <form onSubmit={handleAddLine} noValidate className="flex flex-wrap items-start gap-3 py-1">
                  {addLineFormError && (
                    <div className="flex w-full items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-3 py-2 text-xs text-destructive">
                      <AlertCircle className="size-3.5 shrink-0" />
                      {addLineFormError}
                    </div>
                  )}
                  <div className="space-y-0.5">
                    <label className="text-[10px] font-medium text-muted-foreground uppercase tracking-wide">Date</label>
                    <input
                      type="date"
                      value={addLineForm.date}
                      onChange={(e) => setAddLineField("date", e.target.value)}
                      className={cn(
                        "block rounded border bg-background px-2 py-1 text-xs",
                        addLineErrors.date ? "border-destructive" : "border-border",
                      )}
                    />
                    {addLineErrors.date && <p className="text-[10px] text-destructive">{addLineErrors.date}</p>}
                  </div>
                  <div className="space-y-0.5 flex-1 min-w-[140px]">
                    <label className="text-[10px] font-medium text-muted-foreground uppercase tracking-wide">Reference</label>
                    <input
                      type="text"
                      placeholder="Bank reference / memo"
                      value={addLineForm.payment_ref}
                      onChange={(e) => setAddLineField("payment_ref", e.target.value)}
                      maxLength={255}
                      className={cn(
                        "w-full rounded border bg-background px-2 py-1 text-xs",
                        addLineErrors.payment_ref ? "border-destructive" : "border-border",
                      )}
                    />
                    {addLineErrors.payment_ref && (
                      <p className="text-[10px] text-destructive">{addLineErrors.payment_ref}</p>
                    )}
                  </div>
                  <div className="space-y-0.5 w-[140px]">
                    <label className="text-[10px] font-medium text-muted-foreground uppercase tracking-wide">Amount</label>
                    <input
                      type="number"
                      inputMode="decimal"
                      step="0.01"
                      min={-MAX_AMOUNT}
                      max={MAX_AMOUNT}
                      placeholder="±0.00"
                      value={addLineForm.amount}
                      onChange={(e) => setAddLineField("amount", e.target.value)}
                      className={cn(
                        "w-full rounded border bg-background px-2 py-1 text-xs",
                        addLineErrors.amount ? "border-destructive" : "border-border",
                      )}
                    />
                    {addLineErrors.amount && <p className="text-[10px] text-destructive">{addLineErrors.amount}</p>}
                  </div>
                  <div className="flex items-center gap-2 pt-4">
                    <button
                      type="submit"
                      disabled={addingLine}
                      className="rounded-md bg-primary px-3 py-1.5 text-xs font-semibold text-primary-foreground hover:bg-primary/90 disabled:opacity-50"
                    >
                      {addingLine ? "Adding…" : "Add"}
                    </button>
                    <button
                      type="button"
                      onClick={closeAddLine}
                      className="rounded-md border border-border px-3 py-1.5 text-xs hover:bg-muted"
                    >
                      Cancel
                    </button>
                  </div>
                </form>
              ) : (
                <button
                  onClick={openAddLine}
                  className="flex items-center gap-1.5 text-xs text-muted-foreground hover:text-foreground"
                >
                  <Plus className="size-3.5" />
                  Add line manually
                </button>
              )}
            </div>
          )}
        </div>

        {/* Right: outstanding entries panel */}
        {activeLine && (
          <div
            ref={rightPanelRef}
            className="w-2/5 border-l border-border bg-card flex flex-col min-h-0 overflow-hidden"
          >
            {!isReadOnly && (
              <SuggestedMatches
                key={activeLine.id}
                loading={loadingSuggestions}
                suggestions={
                  suggestionsByLine.find((s) => s.line_id === activeLine.id)?.suggestions ?? []
                }
                onMatch={(moveLineId) => handleReconcile(activeLine.id, [moveLineId])}
              />
            )}
            <OutstandingEntriesPanel
              entries={filteredOutstanding}
              lineAmount={parseFloat(activeLine.amount || "0")}
              accounts={accounts}
              onConfirm={(moveLineIds, writeoff) =>
                handleReconcile(activeLine.id, moveLineIds, writeoff)
              }
              onClose={() => setActiveLine(null)}
            />
          </div>
        )}
      </div>

      {/* Delete Statement Confirmation Modal */}
      <Modal
        open={deleteStatementConfirmOpen}
        onClose={() => { setDeleteStatementConfirmOpen(false); setDeleteStatementError(null); }}
        title="Delete Statement"
      >
        <p className="text-sm text-muted-foreground">
          Delete statement <strong className="break-all">{statement.name}</strong>? This cannot be undone.
        </p>
        {deleteStatementError && (
          <div className="mt-3 flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-3 py-2 text-sm text-destructive">
            <AlertCircle className="size-4 shrink-0" /> {deleteStatementError}
          </div>
        )}
        <div className="mt-5 flex justify-end gap-2">
          <button
            onClick={() => { setDeleteStatementConfirmOpen(false); setDeleteStatementError(null); }}
            className="rounded-lg border border-border px-3 py-1.5 text-xs font-medium text-foreground hover:bg-muted/50 transition-colors"
          >
            Cancel
          </button>
          <button
            onClick={handleDeleteStatement}
            disabled={deletingStatement}
            className="flex items-center gap-1.5 rounded-lg border border-destructive/40 px-3 py-1.5 text-xs font-medium text-destructive hover:bg-destructive/5 disabled:opacity-60 transition-colors"
          >
            {deletingStatement && <Loader2 className="size-3.5 animate-spin" />}
            Delete
          </button>
        </div>
      </Modal>

      {/* Delete Statement Line Confirmation Modal */}
      <Modal
        open={!!deleteLineTarget}
        onClose={() => { setDeleteLineTarget(null); setDeleteLineError(null); }}
        title="Delete Statement Line"
      >
        <p className="text-sm text-muted-foreground">
          Delete this statement line
          {deleteLineTarget?.payment_ref ? (
            <>
              {" — "}
              <strong>{deleteLineTarget.payment_ref}</strong>
            </>
          ) : null}
          ? This cannot be undone.
        </p>
        {deleteLineError && (
          <div className="mt-3 flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-3 py-2 text-sm text-destructive">
            <AlertCircle className="size-4 shrink-0" /> {deleteLineError}
          </div>
        )}
        <div className="mt-5 flex justify-end gap-2">
          <button
            onClick={() => { setDeleteLineTarget(null); setDeleteLineError(null); }}
            className="rounded-lg border border-border px-3 py-1.5 text-xs font-medium text-foreground hover:bg-muted/50 transition-colors"
          >
            Cancel
          </button>
          <button
            onClick={handleConfirmDeleteLine}
            disabled={deletingLine}
            className="flex items-center gap-1.5 rounded-lg border border-destructive/40 px-3 py-1.5 text-xs font-medium text-destructive hover:bg-destructive/5 disabled:opacity-60 transition-colors"
          >
            {deletingLine && <Loader2 className="size-3.5 animate-spin" />}
            Delete
          </button>
        </div>
      </Modal>

      <ConfirmDialog
        open={!!undoTarget}
        title="Undo reconciliation"
        message="Undo this reconciliation?"
        confirmLabel="Undo"
        destructive={false}
        pending={undoingLine}
        error={undoLineError ? new Error(undoLineError) : undefined}
        onCancel={() => { setUndoTarget(null); setUndoLineError(null); }}
        onConfirm={handleConfirmUndo}
      />

      <ConfirmDialog
        open={confirmingValidate}
        title="Validate statement"
        message="Validate this statement? This will mark it as fully reconciled."
        confirmLabel="Validate"
        destructive={false}
        pending={validating}
        error={validateError}
        onCancel={() => { setConfirmingValidate(false); setValidateError(null); }}
        onConfirm={handleValidate}
      />

      <ConfirmDialog
        open={confirmingReset}
        title="Reset to draft"
        message="Reset this statement to draft? Reconciled state will be preserved."
        confirmLabel="Reset"
        destructive={false}
        pending={resetting}
        error={resetError}
        onCancel={() => { setConfirmingReset(false); setResetError(null); }}
        onConfirm={handleReset}
      />
    </div>
  );
}

export default function BankStatementDetailPage() {
  return (
    <PermissionGate appId="bank_reconciliation" action="read" fallback={<AccessDenied />}>
      <ReconciliationWizard />
    </PermissionGate>
  );
}
