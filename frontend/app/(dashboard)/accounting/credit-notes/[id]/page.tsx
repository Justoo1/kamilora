"use client";

import { useState, useEffect, useMemo } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { queryKeys } from "@/lib/query-keys";
import { useRouter, useParams } from "next/navigation";
import { AlertCircle, ArrowLeft, CheckCircle, CreditCard, Trash2, Loader2, ExternalLink, Pencil, Save, X, Printer, RotateCcw, Ban } from "lucide-react";
import { cn } from "@/lib/utils";
import {
  fetchCreditNote,
  fetchInvoicePdf,
  confirmCreditNote,
  deleteCreditNote,
  resetCreditNoteToDraft,
  cancelCreditNote,
  updateCreditNote,
  fetchAccounts,
  fetchJournals,
  getPartner,
  getPaymentState,
  formatCurrency,
  INVOICE_TYPE_LABELS,
  CREDIT_NOTE_PAGER_SCOPE,
  fetchCreditNotePagerPage,
} from "@/lib/accounting";
import { InvoiceStatusBadge } from "../../invoices/components/InvoiceStatusBadge";
import {
  DetailField,
  DocumentLinesTable,
  DocumentTotals,
  FieldErrorText,
  INVOICE_RES_MODEL,
  RegisterPaymentModal,
  ResetOrCancelDialog,
  actionErrorText,
  refreshInvoiceActivity,
  useDocumentEdit,
} from "../../components/InvoiceDetailContent";
import { InvoiceLineEditor } from "../../invoices/new/components/InvoiceLineEditor";
import { RichTextEditor } from "@/components/shared/RichTextEditor";
import { Modal } from "@/components/shared/Modal";
import { ConfirmDialog } from "@/components/shared/ConfirmDialog";
import { RecordNotFound } from "@/components/shared/RecordNotFound";
import { RecordPager } from "@/components/shared/RecordPager";
import { OverdueBadge } from "@/components/shared/OverdueBadge";
import { Chatter } from "@/components/shared/Chatter/Chatter";
import { isRichTextEmpty } from "@/lib/rich-text";
import { isNotFound } from "@/lib/api-errors";
import { toast } from "@/lib/toast";
import { useSettings } from "@/context/settings-context";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { AccessDenied } from "@/components/shared/AccessDenied";
import { useAppPermissions } from "@/lib/use-app-permissions";

function SkeletonBlock({ className }: { className?: string }) {
  return <div className={cn("bg-muted rounded animate-pulse", className)} />;
}

function CreditNoteDetailPageContent() {
  const router = useRouter();
  const { id } = useParams<{ id: string }>();
  const perms = useAppPermissions("accounting");
  const { formatDate } = useSettings();

  const qc = useQueryClient();
  const creditNoteKey = queryKeys.accounting.creditNotes.detail(id);
  const [partnerName, setPartnerName] = useState<string | null>(null);

  const { data: note, isLoading: loading, error: queryError } = useQuery({
    queryKey: creditNoteKey,
    queryFn: () => fetchCreditNote(id),
    staleTime: 0,
    retry: (n, e) => !isNotFound(e) && n < 2,
  });
  const { data: journals = [] } = useQuery({
    queryKey: queryKeys.accounting.journals(),
    queryFn: () => fetchJournals(),
    staleTime: 5 * 60 * 1000,
  });
  const { data: accounts = [] } = useQuery({
    queryKey: queryKeys.accounting.accounts(),
    queryFn: () => fetchAccounts(),
    staleTime: 5 * 60 * 1000,
  });
  const error = queryError ? actionErrorText(queryError, "Couldn't load this credit note.") : null;

  const [confirmOpen, setConfirmOpen] = useState(false);
  const [confirming, setConfirming] = useState(false);
  const [confirmError, setConfirmError] = useState<unknown>(null);
  const [deleting, setDeleting] = useState(false);
  const [paymentModalOpen, setPaymentModalOpen] = useState(false);
  const [showDeleteConfirm, setShowDeleteConfirm] = useState(false);
  const [deleteError, setDeleteError] = useState<unknown>(null);
  const [resetCancelMode, setResetCancelMode] = useState<"reset" | "cancel" | null>(null);
  const [resetCancelPending, setResetCancelPending] = useState(false);
  const [resetCancelError, setResetCancelError] = useState<string | null>(null);

  const [viewDescHtml, setViewDescHtml] = useState<string | null>(null);

  const accountsById = useMemo(
    () => new Map(accounts.map((a) => [a.id, a])),
    [accounts],
  );

  const edit = useDocumentEdit({
    doc: note,
    updateFn: updateCreditNote,
    dateRuleLabel: "Credit note date",
    taxScope: note?.invoice_type === "in_refund" ? "purchase" : "sale",
    onSaved: (updated) => {
      qc.setQueryData(creditNoteKey, updated);
      qc.invalidateQueries({ queryKey: queryKeys.accounting.creditNotes.all() });
    },
  });

  useEffect(() => {
    if (!note) return;
    let cancelled = false;
    getPartner(note.partner_id).then((p) => {
      if (!cancelled) setPartnerName(p.name);
    }).catch(() => {});
    return () => { cancelled = true; };
  }, [note?.partner_id]); // eslint-disable-line react-hooks/exhaustive-deps

  const [pdfLoading, setPdfLoading] = useState(false);

  async function handlePrint() {
    if (!note || pdfLoading) return;
    setPdfLoading(true);
    try {
      const blob = await fetchInvoicePdf(note.id, true);
      const url = URL.createObjectURL(blob);
      window.open(url, "_blank", "noopener");
    } finally {
      setPdfLoading(false);
    }
  }

  async function handleConfirm() {
    setConfirming(true);
    setConfirmError(null);
    try {
      const updated = await confirmCreditNote(id);
      qc.setQueryData(creditNoteKey, updated);
      qc.invalidateQueries({ queryKey: queryKeys.accounting.creditNotes.all() });
      refreshInvoiceActivity(id);
      setConfirmOpen(false);
      toast("Credit note confirmed");
    } catch (err) {
      setConfirmError(new Error(actionErrorText(err, "Couldn't confirm this credit note. Please try again.")));
    } finally {
      setConfirming(false);
    }
  }

  async function handleResetOrCancel(reason: string) {
    if (!resetCancelMode) return;
    setResetCancelPending(true);
    setResetCancelError(null);
    try {
      const fn = resetCancelMode === "reset" ? resetCreditNoteToDraft : cancelCreditNote;
      const updated = await fn(id, { reason });
      qc.setQueryData(creditNoteKey, updated);
      qc.invalidateQueries({ queryKey: queryKeys.accounting.creditNotes.all() });
      refreshInvoiceActivity(id);
      setResetCancelMode(null);
      toast(resetCancelMode === "reset" ? "Reset to draft" : "Cancelled");
    } catch (err) {
      setResetCancelError(
        actionErrorText(
          err,
          resetCancelMode === "reset"
            ? "Couldn't reset this credit note to draft. Please try again."
            : "Couldn't cancel this credit note. Please try again.",
        ),
      );
    } finally {
      setResetCancelPending(false);
    }
  }

  async function handleDeleteConfirm() {
    setDeleting(true);
    setDeleteError(null);
    try {
      await deleteCreditNote(id);
      qc.invalidateQueries({ queryKey: queryKeys.accounting.creditNotes.all() });
      toast("Credit note deleted");
      router.push("/accounting/credit-notes");
    } catch (err) {
      setDeleteError(new Error(actionErrorText(err, "Couldn't delete this credit note. Please try again.")));
      setDeleting(false);
    }
  }

  const journalNames = useMemo(() => new Map(journals.map((j) => [j.id, j.name])), [journals]);

  if (isNotFound(queryError)) {
    return <RecordNotFound listHref="/accounting/credit-notes" listLabel="Credit Notes" what="credit note" />;
  }

  const typeLabel = note ? INVOICE_TYPE_LABELS[note.invoice_type] : "Credit Note";
  const docNumber = note ? (note.number === "/" ? `${typeLabel} (Draft)` : note.number) : "…";
  const lockedReason = note && note.status !== "draft"
    ? "Only draft credit notes can be edited. This one is already posted."
    : null;
  const inputClass = (err?: string) =>
    cn(
      "h-9 w-full rounded-md border bg-background px-3 text-sm text-foreground focus:outline-none focus:ring-2 focus:ring-ring disabled:opacity-50",
      err ? "border-destructive" : "border-input",
    );

  return (
    <div className="flex flex-col h-full">
      {/* Header bar */}
      <div className="flex items-center justify-between px-5 py-3 border-b border-border bg-card/50 shrink-0 gap-4 flex-wrap">
        <div className="flex items-center gap-3 min-w-0">
          <button
            onClick={() => edit.guard(() => router.push("/accounting/credit-notes"))}
            className="flex items-center gap-1 text-xs text-muted-foreground hover:text-foreground transition-colors shrink-0"
          >
            <ArrowLeft className="size-3.5" />
            Credit Notes
          </button>
          <span className="text-muted-foreground/40 text-xs">/</span>
          <p className="text-xs text-muted-foreground truncate" title={docNumber}>
            {docNumber}
          </p>
          {note && (
            <InvoiceStatusBadge
              status={note.status}
              amountTotal={note.amount_total}
              amountResidual={note.amount_residual}
            />
          )}
          {note && (
            <OverdueBadge
              due={note.due_date}
              open={note.status === "posted" && parseFloat(note.amount_residual) > 0}
            />
          )}
        </div>

        <div className="flex items-center gap-3 shrink-0 flex-wrap">
          <RecordPager
            scope={CREDIT_NOTE_PAGER_SCOPE}
            id={id}
            fetchPage={fetchCreditNotePagerPage}
            hrefFor={(noteId) => `/accounting/credit-notes/${noteId}`}
          />

          {note && !loading && (
            <div className="flex items-center gap-2 shrink-0">
              <button
                onClick={handlePrint}
                disabled={pdfLoading}
                className="flex items-center gap-1.5 rounded-lg border border-border px-3 py-1.5 text-xs font-medium hover:bg-muted/50 disabled:opacity-60 transition-colors"
              >
                {pdfLoading
                  ? <Loader2 className="size-3.5 animate-spin" />
                  : <Printer className="size-3.5" />}
                {pdfLoading ? "Generating…" : "Print"}
              </button>
            </div>
          )}

          {note && !loading && note.status === "draft" && !edit.editing && (
            <div className="flex items-center gap-2 shrink-0 flex-wrap">
              {perms.canUpdate && (
                <button
                  onClick={() => void edit.start()}
                  className="flex items-center gap-1.5 rounded-lg border border-border px-3 py-1.5 text-xs font-medium hover:bg-muted/50 transition-colors"
                >
                  <Pencil className="size-3.5" />
                  Edit
                </button>
              )}
              {perms.canUpdate && (
                <button
                  onClick={() => { setConfirmError(null); setConfirmOpen(true); }}
                  disabled={confirming}
                  className="flex items-center gap-1.5 rounded-lg bg-primary px-3 py-1.5 text-xs font-medium text-primary-foreground hover:bg-primary/90 disabled:opacity-60 transition-colors"
                >
                  {confirming ? <Loader2 className="size-3.5 animate-spin" /> : <CheckCircle className="size-3.5" />}
                  Confirm
                </button>
              )}
              {perms.canDelete && (
                <button
                  onClick={() => { setDeleteError(null); setShowDeleteConfirm(true); }}
                  className="flex items-center gap-1.5 rounded-lg border border-destructive/40 px-3 py-1.5 text-xs font-medium text-destructive hover:bg-destructive/5 disabled:opacity-60 transition-colors"
                >
                  <Trash2 className="size-3.5" />
                  Delete
                </button>
              )}
              {perms.canDelete && (
                <button
                  onClick={() => setResetCancelMode("cancel")}
                  className="flex items-center gap-1.5 rounded-lg border border-destructive/40 px-3 py-1.5 text-xs font-medium text-destructive hover:bg-destructive/5 transition-colors"
                >
                  <Ban className="size-3.5" />
                  Cancel
                </button>
              )}
            </div>
          )}

          {note && !loading && note.status === "draft" && edit.editing && (
            <div className="flex items-center gap-2 shrink-0 flex-wrap">
              <button
                onClick={edit.cancel}
                disabled={edit.saving}
                className="flex items-center gap-1.5 rounded-lg border border-border px-3 py-1.5 text-xs font-medium hover:bg-muted/50 disabled:opacity-60 transition-colors"
              >
                <X className="size-3.5" />
                Cancel
              </button>
              <button
                onClick={() => void edit.save()}
                disabled={edit.saving || !edit.dirty}
                title={!edit.dirty ? "Nothing has changed yet" : undefined}
                className="flex items-center gap-1.5 rounded-lg bg-primary px-3 py-1.5 text-xs font-medium text-primary-foreground hover:bg-primary/90 disabled:opacity-60 transition-colors"
              >
                {edit.saving ? <Loader2 className="size-3.5 animate-spin" /> : <Save className="size-3.5" />}
                Save
              </button>
            </div>
          )}

          {note && !loading && note.status !== "draft" && (
            <div className="flex items-center gap-2 shrink-0 flex-wrap">
              {perms.canUpdate && (
                <button
                  disabled
                  title={lockedReason ?? undefined}
                  aria-label={lockedReason ?? "Edit"}
                  className="flex items-center gap-1.5 rounded-lg border border-border px-3 py-1.5 text-xs font-medium opacity-50 cursor-not-allowed"
                >
                  <Pencil className="size-3.5" />
                  Edit
                </button>
              )}
              {/* A posted credit note must itself be paid before the linked payment can
                  be reconciled, so expose Register Payment while it still has a balance. */}
              {note.status === "posted" && perms.canCreate && (() => {
                const paymentState = getPaymentState(
                  note.status,
                  note.amount_total,
                  note.amount_residual,
                );
                if (paymentState !== "unpaid" && paymentState !== "partial") return null;
                return (
                  <button
                    onClick={() => setPaymentModalOpen(true)}
                    className="flex items-center gap-1.5 rounded-lg bg-primary px-3 py-1.5 text-xs font-medium text-primary-foreground hover:bg-primary/90 transition-colors"
                  >
                    <CreditCard className="size-3.5" />
                    Register Payment
                  </button>
                );
              })()}
              {perms.canUpdate && (
                <button
                  onClick={() => setResetCancelMode("reset")}
                  className="flex items-center gap-1.5 rounded-lg border border-border px-3 py-1.5 text-xs font-medium hover:bg-muted/50 transition-colors"
                >
                  <RotateCcw className="size-3.5" />
                  Reset to Draft
                </button>
              )}
              {note.status !== "cancelled" && perms.canDelete && (
                <button
                  onClick={() => setResetCancelMode("cancel")}
                  className="flex items-center gap-1.5 rounded-lg border border-destructive/40 px-3 py-1.5 text-xs font-medium text-destructive hover:bg-destructive/5 transition-colors"
                >
                  <Ban className="size-3.5" />
                  Cancel
                </button>
              )}
            </div>
          )}
        </div>
      </div>

      {/* Content */}
      <div className="flex-1 overflow-auto px-4 py-5 space-y-5">
        {(error || edit.formError) && (
          <div className="flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
            <AlertCircle className="size-4 shrink-0" />
            {error ?? edit.formError}
          </div>
        )}

        {loading ? (
          <div className="space-y-5">
            <div className="rounded-xl border border-border bg-card p-5 space-y-4">
              <SkeletonBlock className="h-5 w-40" />
              <div className="grid grid-cols-2 sm:grid-cols-3 gap-4">
                {Array.from({ length: 6 }).map((_, i) => (
                  <div key={i} className="space-y-1.5">
                    <SkeletonBlock className="h-3 w-16" />
                    <SkeletonBlock className="h-4 w-28" />
                  </div>
                ))}
              </div>
            </div>
          </div>
        ) : note ? (
          <>
            {/* Header card */}
            <div className="rounded-xl border border-border bg-card p-5 space-y-4">
              <div className="flex items-center justify-between gap-3">
                <h2 className="truncate text-sm font-semibold text-foreground">{typeLabel}</h2>
                {note.invoice_type === "out_refund" ? (
                  <span className="inline-flex shrink-0 items-center rounded-full bg-blue-50 px-2.5 py-0.5 text-[11px] font-medium text-blue-700 dark:bg-blue-950 dark:text-blue-300">
                    Customer
                  </span>
                ) : (
                  <span className="inline-flex shrink-0 items-center rounded-full bg-orange-50 px-2.5 py-0.5 text-[11px] font-medium text-orange-700 dark:bg-orange-950 dark:text-orange-300">
                    Vendor
                  </span>
                )}
              </div>

              {edit.editing ? (
                <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-4">
                  <DetailField label="Partner" value={note.partner_name ?? partnerName ?? "…"} />
                  <DetailField label="Journal" value={journalNames.get(note.journal_id) ?? "…"} />
                  <DetailField label="Currency" value={note.currency} />
                  <div className="space-y-1.5">
                    <label className="text-[11px] font-medium text-muted-foreground uppercase tracking-wide">Date</label>
                    <input
                      type="date"
                      value={edit.date}
                      onChange={(e) => edit.setDate(e.target.value)}
                      disabled={edit.saving}
                      className={inputClass(edit.fieldErrors.date)}
                    />
                    <FieldErrorText>{edit.fieldErrors.date}</FieldErrorText>
                  </div>
                  <div className="space-y-1.5">
                    <label className="text-[11px] font-medium text-muted-foreground uppercase tracking-wide">Due Date</label>
                    <input
                      type="date"
                      value={edit.dueDate}
                      onChange={(e) => edit.setDueDate(e.target.value)}
                      min={edit.date || undefined}
                      disabled={edit.saving}
                      className={inputClass(edit.fieldErrors.due_date)}
                    />
                    <FieldErrorText>{edit.fieldErrors.due_date}</FieldErrorText>
                  </div>
                  <div className="space-y-1.5">
                    <label className="text-[11px] font-medium text-muted-foreground uppercase tracking-wide">Reference</label>
                    <input
                      type="text"
                      value={edit.ref}
                      onChange={(e) => edit.setRef(e.target.value)}
                      maxLength={255}
                      disabled={edit.saving}
                      className={inputClass(edit.fieldErrors.ref)}
                    />
                    <FieldErrorText>{edit.fieldErrors.ref}</FieldErrorText>
                  </div>
                  <div className="space-y-1.5">
                    <label className="text-[11px] font-medium text-muted-foreground uppercase tracking-wide">P.O Number</label>
                    <input
                      type="text"
                      value={edit.poNumber}
                      onChange={(e) => edit.setPoNumber(e.target.value)}
                      placeholder="Optional"
                      maxLength={100}
                      disabled={edit.saving}
                      className={inputClass(edit.fieldErrors.po_number)}
                    />
                    <FieldErrorText>{edit.fieldErrors.po_number}</FieldErrorText>
                  </div>
                  <div className="space-y-1.5">
                    <label className="text-[11px] font-medium text-muted-foreground uppercase tracking-wide">Study Number</label>
                    <input
                      type="text"
                      value={edit.studyNumber}
                      onChange={(e) => edit.setStudyNumber(e.target.value)}
                      placeholder="Optional"
                      maxLength={100}
                      disabled={edit.saving}
                      className={inputClass(edit.fieldErrors.study_number)}
                    />
                    <FieldErrorText>{edit.fieldErrors.study_number}</FieldErrorText>
                  </div>
                  <div className="sm:col-span-2 lg:col-span-3 space-y-1.5">
                    <label className="text-[11px] font-medium text-muted-foreground uppercase tracking-wide">Notes</label>
                    <RichTextEditor
                      value={edit.note}
                      onChange={edit.setNote}
                      disabled={edit.saving}
                      placeholder="Reason for the credit note…"
                    />
                    <FieldErrorText>{edit.fieldErrors.note}</FieldErrorText>
                  </div>
                </div>
              ) : (
                <div className="grid grid-cols-2 sm:grid-cols-3 gap-x-6 gap-y-4">
                  <DetailField label="Partner" value={note.partner_name ?? partnerName ?? "…"} />
                  <DetailField label="Credit Note #" value={note.number === "/" ? <span className="italic text-muted-foreground">Draft</span> : note.number} />
                  <DetailField label="Journal" value={journalNames.get(note.journal_id) ?? "…"} />
                  <DetailField label="Date" value={note.date ? formatDate(note.date) : null} />
                  <DetailField label="Due Date" value={note.due_date ? formatDate(note.due_date) : null} />
                  <DetailField label="Currency" value={note.currency} />
                  {note.ref && <DetailField label="Reference" value={note.ref} />}
                  {note.po_number && <DetailField label="P.O Number" value={note.po_number} />}
                  {note.study_number && <DetailField label="Study Number" value={note.study_number} />}
                  {note.source_invoice_id && (
                    <div className="space-y-0.5">
                      <p className="text-[11px] font-medium text-muted-foreground uppercase tracking-wide">Source Document</p>
                      <button
                        onClick={() => router.push(
                          note.invoice_type === "out_refund"
                            ? `/accounting/invoices/${note.source_invoice_id}`
                            : `/accounting/bills/${note.source_invoice_id}`
                        )}
                        className="flex items-center gap-1 text-sm text-primary hover:underline"
                      >
                        View original
                        <ExternalLink className="size-3" aria-hidden="true" />
                      </button>
                    </div>
                  )}
                  {note.move_id && (
                    <div className="space-y-0.5">
                      <p className="text-[11px] font-medium text-muted-foreground uppercase tracking-wide">Journal Entry</p>
                      <button
                        onClick={() => router.push(`/accounting/journal-entries?entry=${note.move_id}`)}
                        className="flex items-center gap-1 text-sm text-primary hover:underline"
                      >
                        View entry
                        <ExternalLink className="size-3" aria-hidden="true" />
                      </button>
                    </div>
                  )}
                  {!isRichTextEmpty(note.note) && (
                    <div className="col-span-2 sm:col-span-3 space-y-1">
                      <p className="text-[11px] font-medium text-muted-foreground uppercase tracking-wide">Notes</p>
                      <RichTextEditor value={note.note ?? ""} onChange={() => {}} readOnly />
                    </div>
                  )}
                </div>
              )}
            </div>

            {/* Line items */}
            {edit.editing ? (
              <div className="rounded-xl border border-border bg-card p-5 space-y-4">
                <h2 className="text-sm font-semibold text-foreground">Line Items</h2>
                {edit.fieldErrors.lines && (
                  <p className="text-xs text-destructive">{edit.fieldErrors.lines}</p>
                )}
                <InvoiceLineEditor
                  lines={edit.lines}
                  accounts={accounts}
                  accountTypes={note.invoice_type === "in_refund" ? ["expense", "income"] : ["income"]}
                  taxes={edit.taxes}
                  currency={note.currency}
                  errors={edit.lineErrors}
                  onChange={edit.setLines}
                  onFieldChange={edit.clearLineField}
                  disabled={edit.saving}
                />
                <div className="border-t border-border pt-4">
                  <div className="ml-auto max-w-xs flex justify-between text-sm font-semibold text-foreground">
                    <span>Total (before tax)</span>
                    <span className="tabular-nums">{formatCurrency(edit.liveTotal, note.currency)}</span>
                  </div>
                </div>
              </div>
            ) : (
              <div className="rounded-xl border border-border bg-card overflow-hidden">
                <div className="px-5 py-3 border-b border-border">
                  <h2 className="text-sm font-semibold text-foreground">Line Items</h2>
                </div>
                <DocumentLinesTable doc={note} accountsById={accountsById} onViewDescription={setViewDescHtml} />
                <DocumentTotals doc={note} />
              </div>
            )}

            {/* Activity — every change to the document, logged by the API (CB-24) */}
            <Chatter resModel={INVOICE_RES_MODEL} resId={note.id} />
          </>
        ) : null}
      </div>
      {note && (
        <RegisterPaymentModal
          open={paymentModalOpen}
          invoice={note}
          journals={journals}
          onClose={() => setPaymentModalOpen(false)}
          onSuccess={() => {
            qc.invalidateQueries({ queryKey: queryKeys.accounting.creditNotes.all() });
            qc.invalidateQueries({ queryKey: queryKeys.accounting.payments.all() });
            refreshInvoiceActivity(id);
            setPaymentModalOpen(false);
          }}
        />
      )}
      <Modal
        open={viewDescHtml !== null}
        onClose={() => setViewDescHtml(null)}
        title="Line Description"
        maxWidth="max-w-2xl"
      >
        <RichTextEditor value={viewDescHtml ?? ""} onChange={() => {}} readOnly maxHeightClass="max-h-[60vh]" />
        <div className="mt-4 flex justify-end">
          <button
            type="button"
            onClick={() => setViewDescHtml(null)}
            className="rounded-lg border border-border px-3 py-1.5 text-xs font-medium hover:bg-muted/50 transition-colors"
          >
            Close
          </button>
        </div>
      </Modal>

      <ConfirmDialog
        open={confirmOpen}
        title="Confirm credit note"
        message="Post this credit note to the ledger? Once confirmed it can no longer be edited or deleted."
        confirmLabel="Confirm"
        destructive={false}
        pending={confirming}
        error={confirmError}
        onCancel={() => { setConfirmOpen(false); setConfirmError(null); }}
        onConfirm={() => void handleConfirm()}
      />

      <ConfirmDialog
        open={showDeleteConfirm}
        title="Delete credit note"
        message="Delete this draft credit note? This cannot be undone."
        confirmLabel="Delete"
        pending={deleting}
        error={deleteError}
        onCancel={() => { setShowDeleteConfirm(false); setDeleteError(null); }}
        onConfirm={() => void handleDeleteConfirm()}
      />
      <ResetOrCancelDialog
        open={resetCancelMode !== null}
        mode={resetCancelMode ?? "reset"}
        what="credit note"
        pending={resetCancelPending}
        serverError={resetCancelError}
        onClose={() => { setResetCancelMode(null); setResetCancelError(null); }}
        onConfirm={(reason) => void handleResetOrCancel(reason)}
      />
      {edit.dialog}
    </div>
  );
}

export default function CreditNoteDetailPage() {
  return (
    <PermissionGate appId="accounting" action="read" fallback={<AccessDenied />}>
      <CreditNoteDetailPageContent />
    </PermissionGate>
  );
}
