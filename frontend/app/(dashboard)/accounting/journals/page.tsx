"use client";

import { useState, useEffect, useMemo } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertCircle, Plus, Pencil, Trash2, Loader2 } from "lucide-react";
import {
  fetchJournals,
  fetchAccountsFiltered,
  createJournal,
  updateJournal,
  deleteJournal,
  formatCurrency,
  JOURNAL_TYPE_LABELS,
  type JournalResponse,
  type AccountResponse,
} from "@/lib/accounting";
import { queryKeys } from "@/lib/query-keys";
import { useUrlFilters } from "@/lib/use-url-filters";
import { ariaSort, nextSort, sortRows, type SortDir, type SortState } from "@/lib/list-sort";
import { clearField, fieldErrorsFrom, formErrorFrom, type FieldErrors } from "@/lib/api-errors";
import { toast } from "@/lib/toast";
import { Modal } from "@/components/shared/Modal";
import { ConfirmDialog } from "@/components/shared/ConfirmDialog";
import { SearchableSelect } from "@/components/shared/SearchableSelect";
import { SortHeader } from "@/components/shared/SortHeader";
import { ListSearch } from "../components/ListSearch";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { AccessDenied } from "@/components/shared/AccessDenied";
import { useAppPermissions } from "@/lib/use-app-permissions";

const JOURNAL_TYPES = ["sales", "purchase", "cash", "bank"].map((value) => ({
  value,
  label: JOURNAL_TYPE_LABELS[value] ?? value,
}));

/** Mirror JournalCreate (backend): name String(255), code String(10). */
const NAME_MAX = 255;
const CODE_MAX = 10;
/** Letters, digits, underscores and hyphens (backend clean_code). */
const CODE_RE = /^[A-Za-z0-9_-]+$/;

const FILTER_DEFAULTS = { q: "", sort: "", dir: "asc" as SortDir };

/** Account picker options — searchable, with "—" to clear. */
function accountOptions(accounts: AccountResponse[]) {
  return [
    { value: "", label: "—" },
    ...accounts.map((a) => ({ value: a.id, label: `${a.code} — ${a.name}` })),
  ];
}

const fieldErrorClass = "text-[11px] text-destructive";

const TYPE_BADGE: Record<string, string> = {
  sales:    "bg-blue-50 text-blue-700 dark:bg-blue-950 dark:text-blue-300",
  purchase: "bg-orange-50 text-orange-700 dark:bg-orange-950 dark:text-orange-300",
  cash:     "bg-green-50 text-green-700 dark:bg-green-950 dark:text-green-300",
  bank:     "bg-purple-50 text-purple-700 dark:bg-purple-950 dark:text-purple-300",
};

// ── Add Journal Modal ─────────────────────────────────────────────────────────

function AddJournalModal({
  open,
  accounts,
  onClose,
  onSuccess,
}: {
  open: boolean;
  accounts: AccountResponse[];
  onClose: () => void;
  onSuccess: (journal: JournalResponse) => void;
}) {
  const [name, setName] = useState("");
  const [code, setCode] = useState("");
  const [type, setType] = useState("sales");
  const [debitAccountId, setDebitAccountId] = useState("");
  const [creditAccountId, setCreditAccountId] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [fieldErrors, setFieldErrors] = useState<FieldErrors>({});

  // Reset every time the dialog opens (CB-20).
  useEffect(() => {
    if (open) {
      setName(""); setCode(""); setType("sales");
      setDebitAccountId(""); setCreditAccountId(""); setError(null);
      setFieldErrors({});
    }
  }, [open]);

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    const trimmedCode = code.trim();
    const errs: FieldErrors = {};
    if (!name.trim()) errs.name = "Name is required.";
    if (!trimmedCode) errs.code = "Code is required.";
    else if (!CODE_RE.test(trimmedCode))
      errs.code = "Code can only contain letters, digits, underscores and hyphens.";
    setFieldErrors(errs);
    setError(null);
    if (Object.keys(errs).length > 0) return;

    setSubmitting(true);
    try {
      const journal = await createJournal({
        name: name.trim(),
        code: trimmedCode.toUpperCase(),
        type,
        default_debit_account_id: debitAccountId || null,
        default_credit_account_id: creditAccountId || null,
      });
      toast("Saved");
      onSuccess(journal);
    } catch (err) {
      setFieldErrors(fieldErrorsFrom(err));
      setError(formErrorFrom(err, "Couldn't create the journal. Please try again."));
    } finally {
      setSubmitting(false);
    }
  }

  const inputClass = "w-full rounded-lg border border-border bg-card px-3 py-2 text-sm focus:outline-none focus:ring-1 focus:ring-primary";

  return (
    <Modal open={open} onClose={() => { if (!submitting) onClose(); }} title="Add Journal" maxWidth="max-w-md">
      <form onSubmit={handleSubmit} className="space-y-4">
        {error && (
          <div className="flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-3 py-2 text-xs text-destructive">
            <AlertCircle className="size-3.5 shrink-0" />
            {error}
          </div>
        )}
        <div className="space-y-1">
          <label htmlFor="journal-name" className="text-xs font-medium text-muted-foreground">Name *</label>
          <input
            id="journal-name"
            type="text"
            value={name}
            onChange={(e) => { setName(e.target.value); setFieldErrors((f) => clearField(f, "name")); }}
            maxLength={NAME_MAX}
            className={inputClass}
            placeholder="e.g. Sales Journal"
            aria-invalid={!!fieldErrors.name}
            disabled={submitting}
          />
          {fieldErrors.name && <p className={fieldErrorClass}>{fieldErrors.name}</p>}
        </div>
        <div className="grid grid-cols-2 gap-3">
          <div className="space-y-1">
            <label htmlFor="journal-code" className="text-xs font-medium text-muted-foreground">Code * (max {CODE_MAX})</label>
            <input
              id="journal-code"
              type="text"
              value={code}
              onChange={(e) => { setCode(e.target.value.toUpperCase()); setFieldErrors((f) => clearField(f, "code")); }}
              maxLength={CODE_MAX}
              className={inputClass}
              placeholder="e.g. SAJ"
              aria-invalid={!!fieldErrors.code}
              disabled={submitting}
            />
            {fieldErrors.code && <p className={fieldErrorClass}>{fieldErrors.code}</p>}
          </div>
          <div className="space-y-1">
            <label htmlFor="journal-type" className="text-xs font-medium text-muted-foreground">Type *</label>
            <select
              id="journal-type"
              value={type}
              onChange={(e) => { setType(e.target.value); setFieldErrors((f) => clearField(f, "type")); }}
              className={inputClass}
              disabled={submitting}
            >
              {JOURNAL_TYPES.map((t) => (
                <option key={t.value} value={t.value}>{t.label}</option>
              ))}
            </select>
            {fieldErrors.type && <p className={fieldErrorClass}>{fieldErrors.type}</p>}
          </div>
        </div>
        <div className="space-y-1">
          <label htmlFor="journal-debit" className="text-xs font-medium text-muted-foreground">Default Debit Account</label>
          <SearchableSelect
            id="journal-debit"
            value={debitAccountId}
            onChange={(v) => { setDebitAccountId(v); setFieldErrors((f) => clearField(f, "default_debit_account_id")); }}
            options={accountOptions(accounts)}
            placeholder="— None —"
            searchPlaceholder="Search accounts…"
            disabled={submitting}
          />
          {fieldErrors.default_debit_account_id && <p className={fieldErrorClass}>{fieldErrors.default_debit_account_id}</p>}
        </div>
        <div className="space-y-1">
          <label htmlFor="journal-credit" className="text-xs font-medium text-muted-foreground">Default Credit Account</label>
          <SearchableSelect
            id="journal-credit"
            value={creditAccountId}
            onChange={(v) => { setCreditAccountId(v); setFieldErrors((f) => clearField(f, "default_credit_account_id")); }}
            options={accountOptions(accounts)}
            placeholder="— None —"
            searchPlaceholder="Search accounts…"
            disabled={submitting}
          />
          {fieldErrors.default_credit_account_id && <p className={fieldErrorClass}>{fieldErrors.default_credit_account_id}</p>}
        </div>
        <div className="flex gap-2 pt-1">
          <button type="button" onClick={onClose} disabled={submitting} className="flex-1 rounded-lg border border-border px-4 py-2 text-sm font-medium hover:bg-muted/50 disabled:opacity-60 transition-colors">Cancel</button>
          <button type="submit" disabled={submitting} className="flex-1 flex items-center justify-center gap-2 rounded-lg bg-primary px-4 py-2 text-sm font-medium text-primary-foreground hover:bg-primary/90 disabled:opacity-60 transition-colors">
            {submitting && <Loader2 className="size-3.5 animate-spin" />}
            {submitting ? "Creating…" : "Create Journal"}
          </button>
        </div>
      </form>
    </Modal>
  );
}

// ── Edit Journal Modal ────────────────────────────────────────────────────────

function EditJournalModal({
  open,
  journal,
  accounts,
  onClose,
  onSuccess,
}: {
  open: boolean;
  journal: JournalResponse | null;
  accounts: AccountResponse[];
  onClose: () => void;
  onSuccess: (updated: JournalResponse) => void;
}) {
  const [name, setName] = useState("");
  const [debitAccountId, setDebitAccountId] = useState("");
  const [creditAccountId, setCreditAccountId] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [fieldErrors, setFieldErrors] = useState<FieldErrors>({});

  // Reload from the record and clear old errors every time it opens (CB-20).
  useEffect(() => {
    if (open && journal) {
      setName(journal.name);
      setDebitAccountId(journal.default_debit_account_id ?? "");
      setCreditAccountId(journal.default_credit_account_id ?? "");
      setError(null);
      setFieldErrors({});
    }
  }, [open, journal]);

  const dirty =
    !!journal &&
    (name.trim() !== journal.name ||
      (debitAccountId || null) !== (journal.default_debit_account_id ?? null) ||
      (creditAccountId || null) !== (journal.default_credit_account_id ?? null));

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    if (!journal) return;
    if (!name.trim()) {
      setFieldErrors({ name: "Name is required." });
      return;
    }
    setSubmitting(true);
    setError(null);
    setFieldErrors({});
    try {
      const updated = await updateJournal(journal.id, {
        name: name.trim(),
        default_debit_account_id: debitAccountId || null,
        default_credit_account_id: creditAccountId || null,
      });
      toast("Saved");
      onSuccess(updated);
    } catch (err) {
      setFieldErrors(fieldErrorsFrom(err));
      setError(formErrorFrom(err, "Couldn't update the journal. Please try again."));
    } finally {
      setSubmitting(false);
    }
  }

  const inputClass = "w-full rounded-lg border border-border bg-card px-3 py-2 text-sm focus:outline-none focus:ring-1 focus:ring-primary";

  return (
    <Modal open={open} onClose={() => { if (!submitting) onClose(); }} title="Edit Journal" maxWidth="max-w-md">
      <form onSubmit={handleSubmit} className="space-y-4">
        {error && (
          <div className="flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-3 py-2 text-xs text-destructive">
            <AlertCircle className="size-3.5 shrink-0" />
            {error}
          </div>
        )}
        <div className="space-y-1">
          <label htmlFor="edit-journal-name" className="text-xs font-medium text-muted-foreground">Name *</label>
          <input
            id="edit-journal-name"
            type="text"
            value={name}
            onChange={(e) => { setName(e.target.value); setFieldErrors((f) => clearField(f, "name")); }}
            maxLength={NAME_MAX}
            className={inputClass}
            aria-invalid={!!fieldErrors.name}
            disabled={submitting}
          />
          {fieldErrors.name && <p className={fieldErrorClass}>{fieldErrors.name}</p>}
        </div>
        <div className="space-y-1">
          <label htmlFor="edit-journal-debit" className="text-xs font-medium text-muted-foreground">Default Debit Account</label>
          <SearchableSelect
            id="edit-journal-debit"
            value={debitAccountId}
            onChange={(v) => { setDebitAccountId(v); setFieldErrors((f) => clearField(f, "default_debit_account_id")); }}
            options={accountOptions(accounts)}
            placeholder="— None —"
            searchPlaceholder="Search accounts…"
            disabled={submitting}
          />
          {fieldErrors.default_debit_account_id && <p className={fieldErrorClass}>{fieldErrors.default_debit_account_id}</p>}
        </div>
        <div className="space-y-1">
          <label htmlFor="edit-journal-credit" className="text-xs font-medium text-muted-foreground">Default Credit Account</label>
          <SearchableSelect
            id="edit-journal-credit"
            value={creditAccountId}
            onChange={(v) => { setCreditAccountId(v); setFieldErrors((f) => clearField(f, "default_credit_account_id")); }}
            options={accountOptions(accounts)}
            placeholder="— None —"
            searchPlaceholder="Search accounts…"
            disabled={submitting}
          />
          {fieldErrors.default_credit_account_id && <p className={fieldErrorClass}>{fieldErrors.default_credit_account_id}</p>}
        </div>
        <div className="flex gap-2 pt-1">
          <button type="button" onClick={onClose} disabled={submitting} className="flex-1 rounded-lg border border-border px-4 py-2 text-sm font-medium hover:bg-muted/50 disabled:opacity-60 transition-colors">Cancel</button>
          <button
            type="submit"
            disabled={submitting || !dirty}
            title={!dirty && !submitting ? "No changes to save" : undefined}
            className="flex-1 flex items-center justify-center gap-2 rounded-lg bg-primary px-4 py-2 text-sm font-medium text-primary-foreground hover:bg-primary/90 disabled:opacity-60 transition-colors">
            {submitting && <Loader2 className="size-3.5 animate-spin" />}
            {submitting ? "Saving…" : "Save Changes"}
          </button>
        </div>
      </form>
    </Modal>
  );
}

// ── Page ──────────────────────────────────────────────────────────────────────

function JournalsPageContent() {
  const perms = useAppPermissions("journals");
  const qc = useQueryClient();

  const [addOpen, setAddOpen] = useState(false);
  const [editJournal, setEditJournal] = useState<JournalResponse | null>(null);
  const [deleteTarget, setDeleteTarget] = useState<JournalResponse | null>(null);
  const [deleting, setDeleting] = useState(false);
  const [deleteError, setDeleteError] = useState<unknown>(null);

  const { filters, setFilters } = useUrlFilters(FILTER_DEFAULTS);
  const sortState: SortState = { sort: filters.sort, dir: filters.dir };
  const onSort = (field: string) => setFilters(nextSort(sortState, field));

  const { data: journals = [], isLoading: loading, error: queryError } = useQuery({
    queryKey: queryKeys.accounting.journals(),
    queryFn: () => fetchJournals(),
  });

  const { data: accounts = [] } = useQuery({
    queryKey: queryKeys.accounting.accounts(),
    queryFn: () => fetchAccountsFiltered(true),
    staleTime: 5 * 60 * 1000,
  });

  const error = queryError?.message ?? null;

  function openDelete(journal: JournalResponse) {
    setDeleteError(null);
    setDeleteTarget(journal);
  }

  async function handleDeleteConfirm() {
    if (!deleteTarget) return;
    setDeleting(true);
    setDeleteError(null);
    try {
      await deleteJournal(deleteTarget.id);
      setDeleteTarget(null);
      toast("Journal deleted");
      qc.invalidateQueries({ queryKey: queryKeys.accounting.journals() });
    } catch (err) {
      // A 409 names what still uses the journal — shown inside the dialog.
      setDeleteError(err);
    } finally {
      setDeleting(false);
    }
  }

  const accountMap = useMemo(
    () => new Map(accounts.map((a) => [a.id, `${a.code} — ${a.name}`])),
    [accounts],
  );

  const query = filters.q.trim().toLowerCase();
  const rows = useMemo(() => {
    const accountLabel = (id: string | null) => (id ? accountMap.get(id) ?? null : null);
    const matched = query
      ? journals.filter(
          (j) =>
            j.name.toLowerCase().includes(query) ||
            j.code.toLowerCase().includes(query) ||
            (JOURNAL_TYPE_LABELS[j.type] ?? j.type).toLowerCase().includes(query),
        )
      : journals;
    return sortRows(matched, { sort: filters.sort, dir: filters.dir }, {
      name: (j) => j.name,
      code: (j) => j.code,
      type: (j) => JOURNAL_TYPE_LABELS[j.type] ?? j.type,
      debit: (j) => accountLabel(j.default_debit_account_id),
      credit: (j) => accountLabel(j.default_credit_account_id),
      balance: (j) => parseFloat(j.balance ?? "0"),
    });
  }, [journals, query, filters.sort, filters.dir, accountMap]);

  const thClass = "px-4 py-2.5 text-left text-xs font-medium text-muted-foreground uppercase tracking-wide whitespace-nowrap";
  const sortTh = (field: string, label: string, align: "left" | "right" = "left") => (
    <th aria-sort={ariaSort(field, sortState)} className={align === "right" ? `${thClass} text-right` : thClass}>
      <SortHeader field={field} state={sortState} onSort={onSort} align={align}>{label}</SortHeader>
    </th>
  );

  return (
    <div className="flex flex-col h-full">
      {/* Header */}
      <div className="flex flex-wrap items-center justify-between gap-2 px-5 py-3.5 border-b border-border bg-card/50 shrink-0">
        <div>
          <p className="text-[11px] text-muted-foreground">
            Accounting <span className="mx-1 opacity-40">/</span> Configuration
          </p>
          <h1 className="text-base font-semibold text-foreground leading-tight">Journals</h1>
        </div>
        {perms.canCreate && (
          <button
            onClick={() => setAddOpen(true)}
            className="flex items-center gap-1.5 rounded-lg bg-primary px-3 py-1.5 text-xs font-medium text-primary-foreground hover:bg-primary/90 transition-colors"
          >
            <Plus className="size-3.5" />
            New Journal
          </button>
        )}
      </div>

      <div className="flex-1 overflow-auto px-4 py-4">
        {error && (
          <div className="mb-4 flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
            <AlertCircle className="size-4 shrink-0" />
            {error}
          </div>
        )}

        <div className="mb-3 flex flex-wrap items-center gap-3">
          <div className="flex w-72 max-w-full">
            <ListSearch
              value={filters.q}
              onChange={(q) => setFilters({ q })}
              placeholder="Search by name, code or type…"
            />
          </div>
          {!loading && (
            <p className="ml-auto text-xs text-muted-foreground">
              {query ? `${rows.length} of ${journals.length}` : journals.length} journal{journals.length === 1 ? "" : "s"}
            </p>
          )}
        </div>

        <div className="rounded-xl border border-border bg-card overflow-hidden">
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead>
                <tr className="border-b border-border bg-muted/30">
                  {sortTh("name", "Name")}
                  {sortTh("code", "Code")}
                  {sortTh("type", "Type")}
                  {sortTh("debit", "Default Debit Account")}
                  {sortTh("credit", "Default Credit Account")}
                  {sortTh("balance", "Total Balance", "right")}
                  <th className="px-4 py-2.5"><span className="sr-only">Actions</span></th>
                </tr>
              </thead>
              <tbody>
                {loading ? (
                  Array.from({ length: 4 }).map((_, i) => (
                    <tr key={i} className="border-b border-border animate-pulse">
                      {Array.from({ length: 7 }).map((_, j) => (
                        <td key={j} className="px-4 py-3">
                          <div className="h-3 bg-muted rounded w-24" />
                        </td>
                      ))}
                    </tr>
                  ))
                ) : rows.length === 0 ? (
                  <tr>
                    <td colSpan={7} className="px-4 py-12 text-center text-sm text-muted-foreground">
                      {query
                        ? `No journals match "${filters.q.trim()}".`
                        : "No journals configured. Create one to get started."}
                    </td>
                  </tr>
                ) : (
                  rows.map((journal) => {
                    const debit = journal.default_debit_account_id ? accountMap.get(journal.default_debit_account_id) : undefined;
                    const credit = journal.default_credit_account_id ? accountMap.get(journal.default_credit_account_id) : undefined;
                    return (
                    <tr key={journal.id} className="border-b border-border last:border-0">
                      <td className="px-4 py-3 font-medium text-foreground max-w-[260px] truncate" title={journal.name}>{journal.name}</td>
                      <td className="px-4 py-3 font-mono text-xs text-muted-foreground">{journal.code}</td>
                      <td className="px-4 py-3">
                        <span className={`inline-flex items-center rounded-full px-2 py-0.5 text-[10px] font-medium ${TYPE_BADGE[journal.type] ?? "bg-muted text-muted-foreground"}`}>
                          {JOURNAL_TYPE_LABELS[journal.type] ?? journal.type}
                        </span>
                      </td>
                      <td className="px-4 py-3 text-xs text-muted-foreground max-w-[200px] truncate" title={debit}>
                        {debit ?? "—"}
                      </td>
                      <td className="px-4 py-3 text-xs text-muted-foreground max-w-[200px] truncate" title={credit}>
                        {credit ?? "—"}
                      </td>
                      <td className="px-4 py-3 text-right tabular-nums font-medium text-foreground">
                        {formatCurrency(journal.balance ?? "0", "USD")}
                      </td>
                      <td className="px-4 py-3">
                        <div className="flex items-center gap-2 justify-end">
                          {perms.canUpdate && (
                            <button
                              onClick={() => setEditJournal(journal)}
                              className="flex items-center justify-center size-7 rounded-md border border-border hover:bg-muted/50 text-muted-foreground hover:text-foreground transition-colors"
                              title="Edit"
                              aria-label={`Edit ${journal.name}`}
                            >
                              <Pencil className="size-3.5" />
                            </button>
                          )}
                          {perms.canDelete && (
                            <button
                              onClick={() => openDelete(journal)}
                              className="flex items-center justify-center size-7 rounded-md border border-destructive/30 hover:bg-destructive/5 text-destructive/70 hover:text-destructive disabled:opacity-40 transition-colors"
                              title="Delete"
                              aria-label={`Delete ${journal.name}`}
                            >
                              <Trash2 className="size-3.5" />
                            </button>
                          )}
                        </div>
                      </td>
                    </tr>
                    );
                  })
                )}
              </tbody>
            </table>
          </div>
        </div>
      </div>

      <AddJournalModal
        open={addOpen}
        accounts={accounts}
        onClose={() => setAddOpen(false)}
        onSuccess={() => {
          setAddOpen(false);
          qc.invalidateQueries({ queryKey: queryKeys.accounting.journals() });
        }}
      />

      <EditJournalModal
        open={!!editJournal}
        journal={editJournal}
        accounts={accounts}
        onClose={() => setEditJournal(null)}
        onSuccess={() => {
          setEditJournal(null);
          qc.invalidateQueries({ queryKey: queryKeys.accounting.journals() });
        }}
      />

      <ConfirmDialog
        open={!!deleteTarget}
        title="Delete Journal"
        pending={deleting}
        error={deleteError}
        onConfirm={handleDeleteConfirm}
        onCancel={() => { setDeleteTarget(null); setDeleteError(null); }}
        message={
          <>
            Delete <strong className="text-foreground break-words">{deleteTarget?.name}</strong>? This is
            blocked if the journal has any entries.
          </>
        }
      />
    </div>
  );
}

export default function JournalsPage() {
  return (
    <PermissionGate appId="journals" action="read" fallback={<AccessDenied />}>
      <JournalsPageContent />
    </PermissionGate>
  );
}
