"use client";

import { useState, useEffect, useMemo } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertCircle, Plus, Pencil, Trash2, Loader2 } from "lucide-react";
import {
  fetchTaxes,
  fetchTaxGroups,
  fetchAccountsFiltered,
  createTax,
  updateTax,
  deleteTax,
  formatCurrency,
  cleanDecimalInput,
  decimalsIn,
  MAX_AMOUNT,
  TAX_USE_LABELS,
  TAX_AMOUNT_TYPE_LABELS,
  type TaxResponse,
  type TaxGroupResponse,
  type AccountResponse,
  type TaxTypeUse,
  type TaxAmountType,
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

const TYPE_USE: { value: TaxTypeUse; label: string }[] = (["sale", "purchase", "none"] as const).map(
  (value) => ({ value, label: TAX_USE_LABELS[value] ?? value }),
);

const TYPE_USE_BADGE: Record<string, string> = {
  sale: "bg-blue-50 text-blue-700 dark:bg-blue-950 dark:text-blue-300",
  purchase: "bg-orange-50 text-orange-700 dark:bg-orange-950 dark:text-orange-300",
  none: "bg-muted text-muted-foreground",
};

const AMOUNT_TYPE: { value: TaxAmountType; label: string }[] = (["percent", "fixed", "division"] as const).map(
  (value) => ({ value, label: TAX_AMOUNT_TYPE_LABELS[value] ?? value }),
);

/** Mirror TaxCreate (backend). */
const NAME_MAX = 128;
const DESCRIPTION_MAX = 64;
const SEQUENCE_MAX = 1_000_000;
const AMOUNT_DECIMALS = 4;

const FILTER_DEFAULTS = { q: "", sort: "", dir: "asc" as SortDir };

/** "15%" / "15.5%" for a rate, currency + 2 dp for a fixed amount — never the
 *  raw "15.0000" the API returns. */
function formatAmount(tax: TaxResponse): string {
  if (tax.amount_type === "fixed") return formatCurrency(tax.amount, "USD");
  return `${cleanDecimalInput(tax.amount, AMOUNT_DECIMALS)}%`;
}

/** Largest amount the backend accepts for each computation. */
function amountMax(amountType: TaxAmountType): number {
  if (amountType === "percent") return 100;
  if (amountType === "division") return 99.9999;
  return MAX_AMOUNT;
}

function amountError(value: string, amountType: TaxAmountType): string | null {
  if (value.trim() === "") return "Amount is required.";
  const n = Number(value);
  if (!Number.isFinite(n)) return "Amount must be a number.";
  if (n < 0) return "Amount can't be negative.";
  if (decimalsIn(value.trim()) > AMOUNT_DECIMALS) return `Amount can have at most ${AMOUNT_DECIMALS} decimal places.`;
  if (amountType === "percent" && n > 100) return "Amount must be 100 or less for a percentage tax.";
  if (amountType === "division" && n >= 100) return "Amount must be less than 100 for a division tax.";
  if (n > MAX_AMOUNT) return `Amount must be ${MAX_AMOUNT.toLocaleString("en-US")} or less.`;
  return null;
}

function sequenceError(value: string): string | null {
  if (value.trim() === "") return "Sequence is required.";
  const n = Number(value);
  if (!Number.isInteger(n)) return "Sequence must be a whole number.";
  if (n < 0) return "Sequence can't be negative.";
  if (n > SEQUENCE_MAX) return `Sequence must be ${SEQUENCE_MAX.toLocaleString("en-US")} or less.`;
  return null;
}

const fieldErrorClass = "text-[11px] text-destructive";

// ── Tax form modal (create + edit) ──────────────────────────────────────────

function TaxFormModal({
  open,
  tax,
  groups,
  accounts,
  onClose,
  onSuccess,
}: {
  open: boolean;
  tax: TaxResponse | null;
  groups: TaxGroupResponse[];
  accounts: AccountResponse[];
  onClose: () => void;
  onSuccess: (tax: TaxResponse) => void;
}) {
  const isEdit = !!tax;
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [typeTaxUse, setTypeTaxUse] = useState<TaxTypeUse>("sale");
  const [amountType, setAmountType] = useState<TaxAmountType>("percent");
  const [amount, setAmount] = useState("");
  const [priceInclude, setPriceInclude] = useState(false);
  const [includeBaseAmount, setIncludeBaseAmount] = useState(false);
  const [sequence, setSequence] = useState("1");
  const [taxGroupId, setTaxGroupId] = useState("");
  const [accountId, setAccountId] = useState("");
  const [refundAccountId, setRefundAccountId] = useState("");
  const [active, setActive] = useState(true);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [fieldErrors, setFieldErrors] = useState<FieldErrors>({});

  // Reload / reset and clear old errors every time it opens (CB-20).
  useEffect(() => {
    if (!open) return;
    setError(null);
    setFieldErrors({});
    if (tax) {
      setName(tax.name);
      setDescription(tax.description ?? "");
      setTypeTaxUse(tax.type_tax_use);
      setAmountType(tax.amount_type);
      setAmount(cleanDecimalInput(tax.amount, AMOUNT_DECIMALS));
      setPriceInclude(tax.price_include);
      setIncludeBaseAmount(tax.include_base_amount);
      setSequence(String(tax.sequence));
      setTaxGroupId(tax.tax_group_id ?? "");
      setAccountId(tax.account_id ?? "");
      setRefundAccountId(tax.refund_account_id ?? "");
      setActive(tax.active);
    } else {
      setName(""); setDescription(""); setTypeTaxUse("sale");
      setAmountType("percent"); setAmount(""); setPriceInclude(false);
      setIncludeBaseAmount(false); setSequence("1"); setTaxGroupId("");
      setAccountId(""); setRefundAccountId(""); setActive(true);
    }
  }, [open, tax]);

  const dirty =
    !tax ||
    name.trim() !== tax.name ||
    (description.trim() || null) !== (tax.description ?? null) ||
    typeTaxUse !== tax.type_tax_use ||
    amountType !== tax.amount_type ||
    Number(amount) !== Number(tax.amount) ||
    amount.trim() === "" ||
    priceInclude !== tax.price_include ||
    includeBaseAmount !== tax.include_base_amount ||
    sequence.trim() !== String(tax.sequence) ||
    (taxGroupId || null) !== (tax.tax_group_id ?? null) ||
    (accountId || null) !== (tax.account_id ?? null) ||
    (refundAccountId || null) !== (tax.refund_account_id ?? null) ||
    active !== tax.active;

  function edit(field: string) {
    setFieldErrors((f) => clearField(f, field));
  }

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    // Every problem at once, under its own field (CB-18).
    const errs: FieldErrors = {};
    if (!name.trim()) errs.name = "Name is required.";
    const amtErr = amountError(amount, amountType);
    if (amtErr) errs.amount = amtErr;
    const seqErr = sequenceError(sequence);
    if (seqErr) errs.sequence = seqErr;
    setFieldErrors(errs);
    setError(null);
    if (Object.keys(errs).length > 0) return;

    setSubmitting(true);
    const payload = {
      name: name.trim(),
      description: description.trim() || null,
      type_tax_use: typeTaxUse,
      amount_type: amountType,
      amount: amount.trim(),
      price_include: priceInclude,
      include_base_amount: includeBaseAmount,
      sequence: Number(sequence),
      tax_group_id: taxGroupId || null,
      account_id: accountId || null,
      refund_account_id: refundAccountId || null,
    };
    try {
      const result = isEdit
        ? await updateTax(tax!.id, { ...payload, active })
        : await createTax(payload);
      toast("Saved");
      onSuccess(result);
    } catch (err) {
      setFieldErrors(fieldErrorsFrom(err));
      setError(formErrorFrom(err, "Couldn't save the tax. Please try again."));
    } finally {
      setSubmitting(false);
    }
  }

  const accountOptions = [
    { value: "", label: "—" },
    ...accounts.map((a) => ({ value: a.id, label: `${a.code} — ${a.name}` })),
  ];
  const groupOptions = [
    { value: "", label: "—" },
    ...groups.map((g) => ({ value: g.id, label: g.name })),
  ];

  const inputClass = "w-full rounded-lg border border-border bg-card px-3 py-2 text-sm focus:outline-none focus:ring-1 focus:ring-primary";

  return (
    <Modal open={open} onClose={() => { if (!submitting) onClose(); }} title={isEdit ? "Edit Tax" : "Add Tax"} maxWidth="max-w-lg">
      <form onSubmit={handleSubmit} className="space-y-4">
        {error && (
          <div className="flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-3 py-2 text-xs text-destructive">
            <AlertCircle className="size-3.5 shrink-0" />
            {error}
          </div>
        )}
        <div className="space-y-1">
          <label htmlFor="tax-name" className="text-xs font-medium text-muted-foreground">Name *</label>
          <input
            id="tax-name"
            type="text"
            value={name}
            onChange={(e) => { setName(e.target.value); edit("name"); }}
            maxLength={NAME_MAX}
            className={inputClass}
            placeholder="e.g. VAT 15%"
            aria-invalid={!!fieldErrors.name}
            disabled={submitting}
          />
          {fieldErrors.name && <p className={fieldErrorClass}>{fieldErrors.name}</p>}
        </div>
        <div className="space-y-1">
          <label htmlFor="tax-description" className="text-xs font-medium text-muted-foreground">Description</label>
          <input
            id="tax-description"
            type="text"
            value={description}
            onChange={(e) => { setDescription(e.target.value); edit("description"); }}
            maxLength={DESCRIPTION_MAX}
            className={inputClass}
            placeholder="Optional label shown on invoices"
            aria-invalid={!!fieldErrors.description}
            disabled={submitting}
          />
          {fieldErrors.description && <p className={fieldErrorClass}>{fieldErrors.description}</p>}
        </div>
        <div className="grid grid-cols-2 gap-3">
          <div className="space-y-1">
            <label htmlFor="tax-scope" className="text-xs font-medium text-muted-foreground">Tax Scope *</label>
            <select
              id="tax-scope"
              value={typeTaxUse}
              onChange={(e) => { setTypeTaxUse(e.target.value as TaxTypeUse); edit("type_tax_use"); }}
              className={inputClass}
              disabled={submitting}
            >
              {TYPE_USE.map((t) => <option key={t.value} value={t.value}>{t.label}</option>)}
            </select>
            {fieldErrors.type_tax_use && <p className={fieldErrorClass}>{fieldErrors.type_tax_use}</p>}
          </div>
          <div className="space-y-1">
            <label htmlFor="tax-computation" className="text-xs font-medium text-muted-foreground">Computation *</label>
            <select
              id="tax-computation"
              value={amountType}
              onChange={(e) => { setAmountType(e.target.value as TaxAmountType); edit("amount_type"); edit("amount"); }}
              className={inputClass}
              disabled={submitting}
            >
              {AMOUNT_TYPE.map((t) => <option key={t.value} value={t.value}>{t.label}</option>)}
            </select>
            {fieldErrors.amount_type && <p className={fieldErrorClass}>{fieldErrors.amount_type}</p>}
          </div>
        </div>
        <div className="grid grid-cols-2 gap-3">
          <div className="space-y-1">
            <label htmlFor="tax-amount" className="text-xs font-medium text-muted-foreground">
              Amount * {amountType !== "fixed" && "(%)"}
            </label>
            <input
              id="tax-amount"
              type="number"
              value={amount}
              onChange={(e) => { setAmount(e.target.value); edit("amount"); }}
              min={0}
              max={amountMax(amountType)}
              step="0.0001"
              className={inputClass}
              placeholder="e.g. 15"
              aria-invalid={!!fieldErrors.amount}
              disabled={submitting}
            />
            {fieldErrors.amount && <p className={fieldErrorClass}>{fieldErrors.amount}</p>}
          </div>
          <div className="space-y-1">
            <label htmlFor="tax-sequence" className="text-xs font-medium text-muted-foreground">Sequence *</label>
            <input
              id="tax-sequence"
              type="number"
              value={sequence}
              onChange={(e) => { setSequence(e.target.value); edit("sequence"); }}
              min={0}
              max={SEQUENCE_MAX}
              step={1}
              className={inputClass}
              aria-invalid={!!fieldErrors.sequence}
              disabled={submitting}
            />
            {fieldErrors.sequence && <p className={fieldErrorClass}>{fieldErrors.sequence}</p>}
          </div>
        </div>
        <div className="space-y-1">
          <label htmlFor="tax-group" className="text-xs font-medium text-muted-foreground">Tax Group</label>
          <SearchableSelect
            id="tax-group"
            value={taxGroupId}
            onChange={(v) => { setTaxGroupId(v); edit("tax_group_id"); }}
            options={groupOptions}
            placeholder="— None —"
            searchPlaceholder="Search tax groups…"
            disabled={submitting}
          />
          {fieldErrors.tax_group_id && <p className={fieldErrorClass}>{fieldErrors.tax_group_id}</p>}
        </div>
        <div className="space-y-1">
          <label htmlFor="tax-account" className="text-xs font-medium text-muted-foreground">Tax Account</label>
          <SearchableSelect
            id="tax-account"
            value={accountId}
            onChange={(v) => { setAccountId(v); edit("account_id"); }}
            options={accountOptions}
            placeholder="— None —"
            searchPlaceholder="Search accounts…"
            disabled={submitting}
          />
          {fieldErrors.account_id && <p className={fieldErrorClass}>{fieldErrors.account_id}</p>}
        </div>
        <div className="space-y-1">
          <label htmlFor="tax-refund-account" className="text-xs font-medium text-muted-foreground">Refund Tax Account</label>
          <SearchableSelect
            id="tax-refund-account"
            value={refundAccountId}
            onChange={(v) => { setRefundAccountId(v); edit("refund_account_id"); }}
            options={accountOptions}
            placeholder="— None —"
            searchPlaceholder="Search accounts…"
            disabled={submitting}
          />
          {fieldErrors.refund_account_id && <p className={fieldErrorClass}>{fieldErrors.refund_account_id}</p>}
        </div>
        <div className="space-y-2">
          <label className="flex cursor-pointer items-center gap-2 text-sm">
            <input type="checkbox" className="size-4 rounded border-input accent-primary" checked={priceInclude} onChange={(e) => setPriceInclude(e.target.checked)} />
            <span className="text-foreground">Included in price</span>
          </label>
          <label className="flex cursor-pointer items-center gap-2 text-sm">
            <input type="checkbox" className="size-4 rounded border-input accent-primary" checked={includeBaseAmount} onChange={(e) => setIncludeBaseAmount(e.target.checked)} />
            <span className="text-foreground">Affects base of subsequent taxes</span>
          </label>
          {isEdit && (
            <label className="flex cursor-pointer items-center gap-2 text-sm">
              <input type="checkbox" className="size-4 rounded border-input accent-primary" checked={active} onChange={(e) => setActive(e.target.checked)} />
              <span className="text-foreground">Active</span>
            </label>
          )}
        </div>
        <div className="flex gap-2 pt-1">
          <button type="button" onClick={onClose} disabled={submitting} className="flex-1 rounded-lg border border-border px-4 py-2 text-sm font-medium hover:bg-muted/50 disabled:opacity-60 transition-colors">Cancel</button>
          <button
            type="submit"
            disabled={submitting || !dirty}
            title={!dirty && !submitting ? "No changes to save" : undefined}
            className="flex-1 flex items-center justify-center gap-2 rounded-lg bg-primary px-4 py-2 text-sm font-medium text-primary-foreground hover:bg-primary/90 disabled:opacity-60 transition-colors">
            {submitting && <Loader2 className="size-3.5 animate-spin" />}
            {submitting ? "Saving…" : isEdit ? "Save Changes" : "Create Tax"}
          </button>
        </div>
      </form>
    </Modal>
  );
}

// ── Page ─────────────────────────────────────────────────────────────────────

function TaxesPageContent() {
  const perms = useAppPermissions("taxes");
  const qc = useQueryClient();

  const [addOpen, setAddOpen] = useState(false);
  const [editTax, setEditTax] = useState<TaxResponse | null>(null);
  const [deleteTarget, setDeleteTarget] = useState<TaxResponse | null>(null);
  const [deleting, setDeleting] = useState(false);
  const [deleteError, setDeleteError] = useState<unknown>(null);

  const { filters, setFilters } = useUrlFilters(FILTER_DEFAULTS);
  const sortState: SortState = { sort: filters.sort, dir: filters.dir };
  const onSort = (field: string) => setFilters(nextSort(sortState, field));

  const { data: taxes = [], isLoading: loading, error: queryError } = useQuery({
    queryKey: queryKeys.accounting.taxes(),
    queryFn: () => fetchTaxes(true),
  });

  const { data: groups = [] } = useQuery({
    queryKey: queryKeys.accounting.taxGroups(),
    queryFn: () => fetchTaxGroups(),
    staleTime: 5 * 60 * 1000,
  });

  const { data: accounts = [] } = useQuery({
    queryKey: queryKeys.accounting.accounts(),
    queryFn: () => fetchAccountsFiltered(true),
    staleTime: 5 * 60 * 1000,
  });

  const error = queryError?.message ?? null;

  function openDelete(tax: TaxResponse) {
    setDeleteError(null);
    setDeleteTarget(tax);
  }

  async function handleDeleteConfirm() {
    if (!deleteTarget) return;
    setDeleting(true);
    setDeleteError(null);
    try {
      await deleteTax(deleteTarget.id);
      setDeleteTarget(null);
      toast("Tax deleted");
      qc.invalidateQueries({ queryKey: queryKeys.accounting.taxes() });
    } catch (err) {
      // A 409 names what still uses the tax — shown inside the dialog.
      setDeleteError(err);
    } finally {
      setDeleting(false);
    }
  }

  const groupMap = useMemo(() => new Map(groups.map((g) => [g.id, g.name])), [groups]);

  const query = filters.q.trim().toLowerCase();
  const rows = useMemo(() => {
    const groupName = (t: TaxResponse) => (t.tax_group_id ? groupMap.get(t.tax_group_id) ?? null : null);
    const matched = query
      ? taxes.filter((t) =>
          [
            t.name,
            t.description ?? "",
            TAX_USE_LABELS[t.type_tax_use] ?? t.type_tax_use,
            TAX_AMOUNT_TYPE_LABELS[t.amount_type] ?? t.amount_type,
            groupName(t) ?? "",
          ].some((v) => v.toLowerCase().includes(query)),
        )
      : taxes;
    return sortRows(matched, { sort: filters.sort, dir: filters.dir }, {
      name: (t) => t.name,
      scope: (t) => TAX_USE_LABELS[t.type_tax_use] ?? t.type_tax_use,
      computation: (t) => TAX_AMOUNT_TYPE_LABELS[t.amount_type] ?? t.amount_type,
      amount: (t) => parseFloat(t.amount),
      group: groupName,
      active: (t) => (t.active ? 0 : 1),
    });
  }, [taxes, query, filters.sort, filters.dir, groupMap]);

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
          <h1 className="text-base font-semibold text-foreground leading-tight">Taxes</h1>
        </div>
        {perms.canCreate && (
          <button
            onClick={() => setAddOpen(true)}
            className="flex items-center gap-1.5 rounded-lg bg-primary px-3 py-1.5 text-xs font-medium text-primary-foreground hover:bg-primary/90 transition-colors"
          >
            <Plus className="size-3.5" />
            New Tax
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
              placeholder="Search by name, scope or group…"
            />
          </div>
          {!loading && (
            <p className="ml-auto text-xs text-muted-foreground">
              {query ? `${rows.length} of ${taxes.length}` : taxes.length} tax{taxes.length === 1 ? "" : "es"}
            </p>
          )}
        </div>

        <div className="rounded-xl border border-border bg-card overflow-hidden">
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead>
                <tr className="border-b border-border bg-muted/30">
                  {sortTh("name", "Name")}
                  {sortTh("scope", "Scope")}
                  {sortTh("computation", "Computation")}
                  {sortTh("amount", "Amount")}
                  {sortTh("group", "Tax Group")}
                  {sortTh("active", "Active")}
                  <th className="px-4 py-2.5"><span className="sr-only">Actions</span></th>
                </tr>
              </thead>
              <tbody>
                {loading ? (
                  Array.from({ length: 4 }).map((_, i) => (
                    <tr key={i} className="border-b border-border animate-pulse">
                      {Array.from({ length: 7 }).map((_, j) => (
                        <td key={j} className="px-4 py-3"><div className="h-3 bg-muted rounded w-20" /></td>
                      ))}
                    </tr>
                  ))
                ) : rows.length === 0 ? (
                  <tr>
                    <td colSpan={7} className="px-4 py-12 text-center text-sm text-muted-foreground">
                      {query
                        ? `No taxes match "${filters.q.trim()}".`
                        : "No taxes configured. Create one to get started."}
                    </td>
                  </tr>
                ) : (
                  rows.map((tax) => {
                    const group = tax.tax_group_id ? groupMap.get(tax.tax_group_id) : undefined;
                    return (
                    <tr key={tax.id} className="border-b border-border last:border-0">
                      <td className="px-4 py-3 font-medium text-foreground max-w-[260px] truncate" title={tax.name}>{tax.name}</td>
                      <td className="px-4 py-3">
                        <span className={`inline-flex items-center rounded-full px-2 py-0.5 text-[10px] font-medium ${TYPE_USE_BADGE[tax.type_tax_use] ?? "bg-muted text-muted-foreground"}`}>
                          {TAX_USE_LABELS[tax.type_tax_use] ?? tax.type_tax_use}
                        </span>
                      </td>
                      <td className="px-4 py-3 text-xs text-muted-foreground">
                        {TAX_AMOUNT_TYPE_LABELS[tax.amount_type] ?? tax.amount_type}
                      </td>
                      <td className="px-4 py-3 tabular-nums">{formatAmount(tax)}</td>
                      <td className="px-4 py-3 text-xs text-muted-foreground max-w-[200px] truncate" title={group}>
                        {group ?? "—"}
                      </td>
                      <td className="px-4 py-3">
                        {tax.active ? (
                          <span className="inline-flex items-center rounded-full bg-green-50 px-2 py-0.5 text-[10px] font-medium text-green-700 dark:bg-green-950 dark:text-green-300">Active</span>
                        ) : (
                          <span className="inline-flex items-center rounded-full bg-muted px-2 py-0.5 text-[10px] font-medium text-muted-foreground">Inactive</span>
                        )}
                      </td>
                      <td className="px-4 py-3">
                        <div className="flex items-center gap-2 justify-end">
                          {perms.canUpdate && (
                            <button
                              onClick={() => setEditTax(tax)}
                              className="flex items-center justify-center size-7 rounded-md border border-border hover:bg-muted/50 text-muted-foreground hover:text-foreground transition-colors"
                              title="Edit"
                              aria-label={`Edit ${tax.name}`}
                            >
                              <Pencil className="size-3.5" />
                            </button>
                          )}
                          {perms.canDelete && (
                            <button
                              onClick={() => openDelete(tax)}
                              className="flex items-center justify-center size-7 rounded-md border border-destructive/30 hover:bg-destructive/5 text-destructive/70 hover:text-destructive disabled:opacity-40 transition-colors"
                              title="Delete"
                              aria-label={`Delete ${tax.name}`}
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

      <TaxFormModal
        open={addOpen}
        tax={null}
        groups={groups}
        accounts={accounts}
        onClose={() => setAddOpen(false)}
        onSuccess={() => {
          setAddOpen(false);
          qc.invalidateQueries({ queryKey: queryKeys.accounting.taxes() });
        }}
      />

      <TaxFormModal
        open={!!editTax}
        tax={editTax}
        groups={groups}
        accounts={accounts}
        onClose={() => setEditTax(null)}
        onSuccess={() => {
          setEditTax(null);
          qc.invalidateQueries({ queryKey: queryKeys.accounting.taxes() });
        }}
      />

      <ConfirmDialog
        open={!!deleteTarget}
        title="Delete Tax"
        pending={deleting}
        error={deleteError}
        onConfirm={handleDeleteConfirm}
        onCancel={() => { setDeleteTarget(null); setDeleteError(null); }}
        message={
          <>
            Delete <strong className="text-foreground break-words">{deleteTarget?.name}</strong>? This is
            blocked if it is applied to any invoice line.
          </>
        }
      />
    </div>
  );
}

export default function TaxesPage() {
  return (
    <PermissionGate appId="taxes" action="read" fallback={<AccessDenied />}>
      <TaxesPageContent />
    </PermissionGate>
  );
}
