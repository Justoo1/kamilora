"use client";

import { useMemo, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { queryKeys } from "@/lib/query-keys";
import { useRouter } from "next/navigation";
import { AlertCircle, ArrowLeft, Loader2 } from "lucide-react";
import { addDays, format, parseISO } from "date-fns";
import {
  confirmCreditNote,
  createCreditNote,
  fetchAccounts,
  fetchBill,
  fetchInvoice,
  fetchJournals,
  fetchTaxes,
  getPartner,
  type InvoiceListItem,
  type InvoiceResponse,
  type PartnerSummary,
} from "@/lib/accounting";
import { useSettings } from "@/context/settings-context";
import { todayIsoInZone } from "@/lib/format";
import { clearField, fieldErrorsFrom, formErrorFrom, type FieldErrors } from "@/lib/api-errors";
import { toast } from "@/lib/toast";
import { useUnsavedChanges } from "@/lib/use-unsaved-changes";
import { PartnerCombobox } from "@/components/shared/PartnerCombobox";
import {
  clearLineError,
  emptyLine,
  headerErrorsFromApi,
  InvoiceLineEditor,
  lineErrorsFromApi,
  lineItemFromInvoiceLine,
  linesTouched,
  validateLineItems,
  type LineErrorMap,
  type LineItem,
} from "../../invoices/new/components/InvoiceLineEditor";
import { SourceDocCombobox } from "./components/SourceDocCombobox";
import { LinkStockPanel } from "../../invoices/new/components/LinkStockPanel";
import { InvoiceTotalsPanel } from "../../invoices/new/components/InvoiceTotalsPanel";
import { RichTextEditor } from "@/components/shared/RichTextEditor";
import { isRichTextEmpty } from "@/lib/rich-text";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { AccessDenied } from "@/components/shared/AccessDenied";

const CURRENCIES = ["USD", "EUR", "GBP", "CAD", "AUD", "JPY", "CHF"];
/** Header fields that have an input on this form (API error keys). */
const HEADER_FIELDS = new Set([
  "partner_id",
  "journal_id",
  "date",
  "due_date",
  "currency",
  "ref",
  "note",
  "source_invoice_id",
  "lines",
]);
const MAX_NOTE_LENGTH = 20_000;

type CreditNoteType = "out_refund" | "in_refund";

function FieldError({ children }: { children?: string | null }) {
  if (!children) return null;
  return <p className="text-xs text-destructive">{children}</p>;
}

function NewCreditNotePageContent() {
  const router = useRouter();
  const qc = useQueryClient();
  const { defaultCurrency, settings } = useSettings();

  // Type — drives partner kind & default journal
  const [cnType, setCnType] = useState<CreditNoteType>("out_refund");
  const isVendor = cnType === "in_refund";

  // Header fields
  const [initialDate] = useState(() => todayIsoInZone(settings.timezone));
  const [partner, setPartner] = useState<PartnerSummary | null>(null);
  const [partnerTerms, setPartnerTerms] = useState<number | null>(null);
  const [journalIdOverride, setJournalIdOverride] = useState("");
  const [cnDate, setCnDate] = useState(initialDate);
  const [dueDate, setDueDate] = useState("");
  const [currencyOverride, setCurrencyOverride] = useState<string | null>(null);
  const currency = currencyOverride ?? defaultCurrency;
  const currencyOptions = CURRENCIES.includes(currency) ? CURRENCIES : [currency, ...CURRENCIES];
  const [ref, setRef] = useState("");
  const [poNumber, setPoNumber] = useState("");
  const [studyNumber, setStudyNumber] = useState("");
  const [note, setNote] = useState("");

  // Optional source invoice/bill this credit note reverses
  const [sourceDoc, setSourceDoc] = useState<InvoiceListItem | null>(null);

  // Line items
  const [lines, setLines] = useState<LineItem[]>([emptyLine()]);

  // Config data
  const { data: journals = [], isLoading: journalsLoading } = useQuery({
    queryKey: queryKeys.accounting.journals(),
    queryFn: () => fetchJournals(),
    staleTime: 5 * 60 * 1000,
  });
  const { data: accounts = [], isLoading: accountsLoading } = useQuery({
    queryKey: queryKeys.accounting.accounts(),
    queryFn: () => fetchAccounts(),
    staleTime: 5 * 60 * 1000,
  });
  const { data: allTaxes = [], isLoading: taxesLoading } = useQuery({
    queryKey: queryKeys.accounting.taxes(),
    queryFn: () => fetchTaxes(),
    staleTime: 5 * 60 * 1000,
  });
  const dataLoading = journalsLoading || accountsLoading || taxesLoading;

  // Taxes scoped to the current credit-note type (customer → sale, vendor → purchase)
  const taxes = useMemo(
    () => allTaxes.filter((t) => t.type_tax_use === (isVendor ? "purchase" : "sale")),
    [allTaxes, isVendor],
  );

  // UI state
  const [submitting, setSubmitting] = useState(false);
  const [submitMode, setSubmitMode] = useState<"draft" | "confirm">("draft");
  const [saved, setSaved] = useState(false);
  const [fieldErrors, setFieldErrors] = useState<FieldErrors>({});
  const [lineErrors, setLineErrors] = useState<LineErrorMap>({});
  const [formError, setFormError] = useState<string | null>(null);

  const defaultJournalId = useMemo(() => {
    const wanted = cnType === "out_refund" ? "sales" : "purchase";
    const match = journals.find((j) => j.type === wanted) ?? journals[0];
    return match?.id ?? "";
  }, [journals, cnType]);
  const journalId = journalIdOverride || defaultJournalId;

  const isDirty =
    cnType !== "out_refund" ||
    partner !== null ||
    journalIdOverride !== "" ||
    cnDate !== initialDate ||
    dueDate !== "" ||
    currencyOverride !== null ||
    ref !== "" ||
    !isRichTextEmpty(note) ||
    sourceDoc !== null ||
    linesTouched(lines);
  const { guard, dialog } = useUnsavedChanges(isDirty && !submitting && !saved);

  // CB-03 — a due date already behind us is allowed, but worth a second look.
  const dueInPast = !!dueDate && dueDate < todayIsoInZone(settings.timezone);

  function clear(field: string) {
    setFieldErrors((prev) => clearField(prev, field));
  }

  // Switching type resets the partner (customer vs vendor lists differ) and
  // re-selects the appropriate default journal.
  function handleTypeChange(next: CreditNoteType) {
    setCnType(next);
    setPartner(null);
    setPartnerTerms(null);
    setDueDate("");
    setSourceDoc(null);
    setJournalIdOverride("");
    setFieldErrors({});
    // Sale and purchase taxes differ — clear any selected taxes on switch.
    setLines((prev) => prev.map((l) => ({ ...l, tax_ids: [] })));
  }

  // Linking a source invoice/bill pre-fills the partner, currency and line items
  // from that document (all still editable). Clearing the link leaves the form as-is.
  async function handleSourceChange(doc: InvoiceListItem | null) {
    setSourceDoc(doc);
    clear("source_invoice_id");
    if (!doc) return;
    setCurrencyOverride(doc.currency);
    try {
      const full = isVendor ? await fetchBill(doc.id) : await fetchInvoice(doc.id);
      setLines(full.lines.map((l) => lineItemFromInvoiceLine(l, crypto.randomUUID())));
      setLineErrors({});
      clear("lines");
      const p = await getPartner(doc.partner_id);
      setPartner({ id: p.id, name: p.name });
      setPartnerTerms(p.payment_terms ?? null);
      clear("partner_id");
    } catch {
      // Non-fatal: linking still records source_invoice_id; lines stay as entered.
    }
  }

  // When a partner is selected, fetch full partner to get payment_terms
  async function handlePartnerChange(selected: PartnerSummary | null) {
    setPartner(selected);
    clear("partner_id");
    if (!selected) {
      setPartnerTerms(null);
      return;
    }
    try {
      const full = await getPartner(selected.id);
      const terms = full.payment_terms ?? null;
      setPartnerTerms(terms);
      if (terms && cnDate) {
        setDueDate(format(addDays(parseISO(cnDate), terms), "yyyy-MM-dd"));
        clear("due_date");
      }
    } catch {
      setPartnerTerms(null);
    }
  }

  function handleDateChange(date: string) {
    setCnDate(date);
    clear("date");
    clear("due_date");
    if (partnerTerms && date) {
      setDueDate(format(addDays(parseISO(date), partnerTerms), "yyyy-MM-dd"));
    }
  }

  function validateHeader(): FieldErrors {
    const errs: FieldErrors = {};
    if (!partner) errs.partner_id = `${isVendor ? "Vendor" : "Customer"} is required.`;
    if (!journalId) errs.journal_id = "Journal is required.";
    if (!cnDate) errs.date = "Credit note date is required.";
    if (cnDate && dueDate && dueDate < cnDate) {
      errs.due_date = "Due date must be on or after Credit note date.";
    }
    if (note.length > MAX_NOTE_LENGTH) errs.note = `Notes must be ${MAX_NOTE_LENGTH} characters or fewer.`;
    if (lines.length === 0) errs.lines = "At least one line item is required.";
    return errs;
  }

  async function handleSubmit(mode: "draft" | "confirm") {
    // Every problem at once (CB-18): header and lines together.
    const headerErrs = validateHeader();
    const lineErrs = validateLineItems(lines);
    setFieldErrors(headerErrs);
    setLineErrors(lineErrs);
    setFormError(null);
    if (Object.keys(headerErrs).length > 0 || Object.keys(lineErrs).length > 0) return;

    setSubmitting(true);
    setSubmitMode(mode);

    let created: InvoiceResponse;
    try {
      created = await createCreditNote({
        partner_id: partner!.id,
        journal_id: journalId,
        date: cnDate,
        due_date: dueDate || null,
        invoice_type: cnType,
        source_invoice_id: sourceDoc?.id ?? null,
        currency,
        ref: ref.trim() || null,
        po_number: poNumber.trim() || null,
        study_number: studyNumber.trim() || null,
        note: isRichTextEmpty(note) ? null : note.trim(),
        lines: lines.map((l) => ({
          account_id: l.account_id,
          product_id: l.product_id ?? null,
          settlements: l.settlements ?? [],
          description: l.description.trim(),
          quantity: l.quantity.trim(),
          price_unit: l.price_unit.trim(),
          discount: l.discount.trim() || "0",
          tax_ids: l.tax_ids,
        })),
      });
    } catch (err) {
      const fields = fieldErrorsFrom(err);
      const header = headerErrorsFromApi(fields);
      setFieldErrors(header);
      setLineErrors(lineErrorsFromApi(fields, lines));
      const unplaced = Object.entries(header)
        .filter(([k]) => !HEADER_FIELDS.has(k))
        .map(([, v]) => v)
        .join(" ");
      setFormError(formErrorFrom(err, "Couldn't save the credit note. Please try again.") ?? (unplaced || null));
      setSubmitting(false);
      return;
    }

    // Saved: stop guarding before navigating away (CB-22).
    setSaved(true);
    qc.invalidateQueries({ queryKey: queryKeys.accounting.creditNotes.all() });
    if (mode === "confirm") {
      try {
        await confirmCreditNote(created.id);
        toast("Saved");
      } catch (err) {
        // The draft exists — open it rather than leave a form that would
        // create a second copy on retry.
        toast(
          `Saved as a draft, but it couldn't be confirmed: ${err instanceof Error ? err.message : "please try again."}`,
          "error",
        );
      }
    } else {
      toast("Saved");
    }
    router.push(`/accounting/credit-notes/${created.id}`);
  }

  const inputClass = (hasError?: string) =>
    `h-9 w-full rounded-md border bg-background px-3 text-sm text-foreground focus:outline-none focus:ring-2 focus:ring-ring disabled:opacity-50 ${
      hasError ? "border-destructive" : "border-input"
    }`;

  const partnerLabel = isVendor ? "Vendor" : "Customer";

  return (
    <div className="flex flex-col h-full">
      {/* Page header */}
      <div className="flex items-center justify-between px-5 py-3.5 border-b border-border bg-card/50 shrink-0 gap-4 flex-wrap">
        <div className="flex items-center gap-3 min-w-0">
          <button
            onClick={() => guard(() => router.push("/accounting/credit-notes"))}
            className="flex items-center gap-1 text-xs text-muted-foreground hover:text-foreground transition-colors shrink-0"
          >
            <ArrowLeft className="size-3.5" />
            Credit Notes
          </button>
          <span className="text-muted-foreground/40 text-xs">/</span>
          <p className="text-xs font-medium text-foreground truncate">New Credit Note</p>
        </div>

        <div className="flex items-center gap-2 shrink-0 flex-wrap">
          <button
            type="button"
            onClick={() => guard(() => router.push("/accounting/credit-notes"))}
            disabled={submitting}
            className="rounded-lg border border-border px-3 py-1.5 text-xs font-medium hover:bg-muted/50 transition-colors disabled:opacity-50"
          >
            Cancel
          </button>
          <button
            type="button"
            onClick={() => handleSubmit("draft")}
            disabled={submitting || dataLoading}
            title={dataLoading ? "Loading journals, accounts and taxes…" : undefined}
            className="rounded-lg border border-border px-3 py-1.5 text-xs font-medium hover:bg-muted/50 transition-colors disabled:opacity-50 flex items-center gap-1.5"
          >
            {submitting && submitMode === "draft" && <Loader2 className="size-3 animate-spin" />}
            Save as Draft
          </button>
          <button
            type="button"
            onClick={() => handleSubmit("confirm")}
            disabled={submitting || dataLoading}
            title={dataLoading ? "Loading journals, accounts and taxes…" : undefined}
            className="rounded-lg bg-primary text-primary-foreground px-3 py-1.5 text-xs font-medium hover:bg-primary/90 transition-colors disabled:opacity-50 flex items-center gap-1.5"
          >
            {submitting && submitMode === "confirm" && <Loader2 className="size-3 animate-spin" />}
            Save &amp; Confirm
          </button>
        </div>
      </div>

      {/* Scrollable form body */}
      <div className="flex-1 overflow-auto px-5 py-5">
        {formError && (
          <div className="mb-4 flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/10 px-4 py-3 text-xs text-destructive">
            <AlertCircle className="size-3.5 shrink-0" />
            {formError}
          </div>
        )}

        {/* Type selector */}
        <div className="rounded-lg border border-border bg-card/50 p-5 mb-5">
          <h2 className="text-xs font-semibold text-muted-foreground uppercase tracking-wide mb-3">
            Credit Note Type
          </h2>
          <div className="inline-flex items-center gap-1 rounded-lg border border-border bg-muted/40 p-1">
            <button
              type="button"
              onClick={() => handleTypeChange("out_refund")}
              disabled={submitting}
              className={`rounded-md px-3 py-1.5 text-xs font-medium transition-colors disabled:opacity-50 ${
                cnType === "out_refund"
                  ? "bg-card text-foreground shadow-sm"
                  : "text-muted-foreground hover:text-foreground"
              }`}
            >
              Customer Credit Note
            </button>
            <button
              type="button"
              onClick={() => handleTypeChange("in_refund")}
              disabled={submitting}
              className={`rounded-md px-3 py-1.5 text-xs font-medium transition-colors disabled:opacity-50 ${
                cnType === "in_refund"
                  ? "bg-card text-foreground shadow-sm"
                  : "text-muted-foreground hover:text-foreground"
              }`}
            >
              Vendor Credit Note
            </button>
          </div>
        </div>

        {/* Header fields */}
        <div className="rounded-lg border border-border bg-card/50 p-5 mb-5">
          <h2 className="text-xs font-semibold text-muted-foreground uppercase tracking-wide mb-4">
            Credit Note Details
          </h2>
          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3">
            {/* Partner */}
            <div className="space-y-1.5">
              <label className="text-xs font-medium text-foreground">
                {partnerLabel} <span className="text-destructive">*</span>
              </label>
              <PartnerCombobox
                value={partner}
                onChange={handlePartnerChange}
                error={fieldErrors.partner_id}
                disabled={submitting}
                isVendor={isVendor}
              />
            </div>

            {/* Journal */}
            <div className="space-y-1.5">
              <label className="text-xs font-medium text-foreground">
                Journal <span className="text-destructive">*</span>
              </label>
              <select
                value={journalId}
                onChange={(e) => {
                  setJournalIdOverride(e.target.value);
                  clear("journal_id");
                }}
                disabled={submitting || dataLoading}
                className={inputClass(fieldErrors.journal_id)}
              >
                <option value="">Select journal…</option>
                {journals.map((j) => (
                  <option key={j.id} value={j.id}>
                    {j.name} ({j.code})
                  </option>
                ))}
              </select>
              <FieldError>{fieldErrors.journal_id}</FieldError>
            </div>

            {/* Currency */}
            <div className="space-y-1.5">
              <label className="text-xs font-medium text-foreground">Currency</label>
              <select
                value={currency}
                onChange={(e) => {
                  setCurrencyOverride(e.target.value);
                  clear("currency");
                }}
                disabled={submitting}
                className={inputClass(fieldErrors.currency)}
              >
                {currencyOptions.map((c) => (
                  <option key={c} value={c}>
                    {c}
                  </option>
                ))}
              </select>
              <FieldError>{fieldErrors.currency}</FieldError>
            </div>

            {/* Date */}
            <div className="space-y-1.5">
              <label className="text-xs font-medium text-foreground">
                Credit Note Date <span className="text-destructive">*</span>
              </label>
              <input
                type="date"
                value={cnDate}
                onChange={(e) => handleDateChange(e.target.value)}
                disabled={submitting}
                className={inputClass(fieldErrors.date)}
              />
              <FieldError>{fieldErrors.date}</FieldError>
            </div>

            {/* Due Date */}
            <div className="space-y-1.5">
              <label className="text-xs font-medium text-foreground">Due Date</label>
              <input
                type="date"
                value={dueDate}
                onChange={(e) => {
                  setDueDate(e.target.value);
                  clear("due_date");
                }}
                min={cnDate || undefined}
                disabled={submitting}
                className={inputClass(fieldErrors.due_date)}
              />
              <FieldError>{fieldErrors.due_date}</FieldError>
              {!fieldErrors.due_date && dueInPast && (
                <p className="text-xs text-amber-600 dark:text-amber-400">
                  This due date is already in the past — the credit note will show as overdue once posted.
                </p>
              )}
            </div>

            {/* Reference */}
            <div className="space-y-1.5">
              <label className="text-xs font-medium text-foreground">Reference</label>
              <input
                type="text"
                value={ref}
                onChange={(e) => {
                  setRef(e.target.value);
                  clear("ref");
                }}
                placeholder="e.g. RMA-1234"
                maxLength={255}
                disabled={submitting}
                className={inputClass(fieldErrors.ref)}
              />
              <FieldError>{fieldErrors.ref}</FieldError>
            </div>

            {/* P.O Number */}
            <div className="space-y-1.5">
              <label className="text-xs font-medium text-foreground">P.O Number</label>
              <input
                type="text"
                value={poNumber}
                onChange={(e) => setPoNumber(e.target.value)}
                placeholder="Optional"
                maxLength={100}
                disabled={submitting}
                className={inputClass()}
              />
            </div>

            {/* Study Number */}
            <div className="space-y-1.5">
              <label className="text-xs font-medium text-foreground">Study Number</label>
              <input
                type="text"
                value={studyNumber}
                onChange={(e) => setStudyNumber(e.target.value)}
                placeholder="Optional"
                maxLength={100}
                disabled={submitting}
                className={inputClass()}
              />
            </div>

            {/* Source invoice / bill */}
            <div className="space-y-1.5 sm:col-span-2 lg:col-span-3">
              <label className="text-xs font-medium text-foreground">
                Link {isVendor ? "Bill" : "Invoice"}{" "}
                <span className="text-muted-foreground font-normal">(optional)</span>
              </label>
              <SourceDocCombobox
                value={sourceDoc}
                onChange={handleSourceChange}
                isVendor={isVendor}
                disabled={submitting}
                error={fieldErrors.source_invoice_id}
              />
              <FieldError>{fieldErrors.source_invoice_id}</FieldError>
              <p className="text-xs text-muted-foreground">
                Linking a posted {isVendor ? "bill" : "invoice"} pre-fills the partner and line
                items from it (still editable).
              </p>
            </div>
          </div>

          {/* Notes — full width below the grid */}
          <div className="mt-4 space-y-1.5">
            <label className="text-xs font-medium text-foreground">Notes</label>
            <RichTextEditor
              value={note}
              onChange={(v) => {
                setNote(v);
                clear("note");
              }}
              disabled={submitting}
              placeholder="Reason for the credit note…"
            />
            <FieldError>{fieldErrors.note}</FieldError>
          </div>
        </div>

        {/* Line items */}
        <div className="rounded-lg border border-border bg-card/50 p-5 mb-5">
          <h2 className="text-xs font-semibold text-muted-foreground uppercase tracking-wide mb-4">
            Line Items
          </h2>
          {fieldErrors.lines && (
            <p className="mb-3 text-xs text-destructive">{fieldErrors.lines}</p>
          )}
          {/* Returns sent back after they were billed or invoiced. A linked line
              clears what the return left in Stock Input (vendor) or takes its
              cost back off cost of goods sold (customer) when it posts — the
              mirror of a bill or invoice linking a receipt or delivery. */}
          <div className="mb-4">
            <LinkStockPanel
              partnerId={partner?.id ?? null}
              kind={isVendor ? "input" : "output"}
              returns
              accounts={accounts}
              onAdd={(line) => {
                clear("lines");
                setLines((current) => {
                  const kept = current.filter(
                    (l) => l.description.trim() !== "" || l.settlements?.length,
                  );
                  return [...kept, line];
                });
              }}
            />
          </div>
          <InvoiceLineEditor
            lines={lines}
            accounts={accounts}
            accountTypes={isVendor ? ["expense", "income"] : ["income"]}
            taxes={taxes}
            currency={currency}
            errors={lineErrors}
            onChange={(next) => {
              setLines(next);
              clear("lines");
            }}
            onFieldChange={(key, field) => setLineErrors((prev) => clearLineError(prev, key, field))}
            disabled={submitting || dataLoading}
          />
        </div>

        {/* Totals */}
        <div className="flex justify-end">
          <InvoiceTotalsPanel lines={lines} currency={currency} taxes={taxes} />
        </div>
      </div>
      {dialog}
    </div>
  );
}

export default function NewCreditNotePage() {
  return (
    <PermissionGate appId="accounting" action="create" fallback={<AccessDenied />}>
      <NewCreditNotePageContent />
    </PermissionGate>
  );
}
