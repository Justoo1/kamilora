"use client";

import { useState, useEffect } from "react";
import { Modal } from "@/components/shared/Modal";
import {
  updateAccount,
  ACCOUNT_TYPE_LABELS,
  type AccountResponse,
  type CashFlowSection,
} from "@/lib/accounting";
import { clearField, fieldErrorsFrom, formErrorFrom, type FieldErrors } from "@/lib/api-errors";
import { toast } from "@/lib/toast";
import { ACCOUNT_NAME_MAX } from "./AddAccountModal";

/** Mirrors AccountUpdate.notes (backend). */
const NOTES_MAX = 5000;

const CASH_FLOW_SECTIONS: { value: CashFlowSection | ""; label: string }[] = [
  { value: "", label: "None (cash / bank account)" },
  { value: "operating", label: "Operating Activities" },
  { value: "investing", label: "Investing & Extraordinary Activities" },
  { value: "financing", label: "Financing Activities" },
  { value: "unclassified", label: "Unclassified Activities" },
];

export function EditAccountModal({
  open,
  account,
  onClose,
  onUpdated,
}: {
  open: boolean;
  account: AccountResponse | null;
  onClose: () => void;
  onUpdated: () => void;
}) {
  const [name, setName] = useState("");
  const [notes, setNotes] = useState("");
  const [isReconcilable, setIsReconcilable] = useState(false);
  const [cashFlowSection, setCashFlowSection] = useState<CashFlowSection | "">("");
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [fieldErrors, setFieldErrors] = useState<FieldErrors>({});

  // Reload from the record and clear old errors every time it opens (CB-20).
  useEffect(() => {
    if (open && account) {
      setName(account.name);
      setNotes(account.notes ?? "");
      setIsReconcilable(account.is_reconcilable);
      setCashFlowSection(account.cash_flow_section ?? "");
      setError(null);
      setFieldErrors({});
    }
  }, [open, account]);

  const dirty =
    !!account &&
    (name.trim() !== account.name ||
      (notes.trim() || null) !== (account.notes ?? null) ||
      isReconcilable !== account.is_reconcilable ||
      (cashFlowSection || null) !== (account.cash_flow_section ?? null));

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    if (!account) return;
    const trimmedName = name.trim();
    if (!trimmedName) {
      setFieldErrors({ name: "Name is required." });
      return;
    }
    setError(null);
    setFieldErrors({});
    setSubmitting(true);
    try {
      await updateAccount(account.id, {
        name: trimmedName,
        notes: notes.trim() || null,
        is_reconcilable: isReconcilable,
        cash_flow_section: cashFlowSection || null,
      });
      toast("Saved");
      onUpdated();
    } catch (err) {
      setFieldErrors(fieldErrorsFrom(err));
      setError(formErrorFrom(err, "Couldn't update the account. Please try again."));
    } finally {
      setSubmitting(false);
    }
  }

  const fieldClass =
    "h-9 w-full rounded-md border border-input bg-background px-3 text-sm text-foreground focus:outline-none focus:ring-2 focus:ring-ring disabled:opacity-50";

  return (
    <Modal open={open} onClose={() => { if (!submitting) onClose(); }} title="Edit Account">
      <form onSubmit={handleSubmit} className="space-y-4">
        {error && (
          <p className="rounded-md bg-destructive/10 px-3 py-2 text-sm text-destructive">
            {error}
          </p>
        )}

        <div className="grid grid-cols-2 gap-3">
          <div>
            <label className="mb-1 block text-xs font-medium text-muted-foreground">Code</label>
            <input
              className={`${fieldClass} font-mono`}
              value={account?.code ?? ""}
              readOnly
              disabled
            />
          </div>
          <div>
            <label className="mb-1 block text-xs font-medium text-muted-foreground">Type</label>
            <input
              className={fieldClass}
              value={account ? (ACCOUNT_TYPE_LABELS[account.type] ?? account.type) : ""}
              readOnly
              disabled
            />
          </div>
        </div>

        <div>
          <label className="mb-1 block text-xs font-medium text-muted-foreground">
            Name <span className="text-destructive">*</span>
          </label>
          <input
            className={fieldClass}
            value={name}
            onChange={(e) => {
              setName(e.target.value);
              setFieldErrors((f) => clearField(f, "name"));
            }}
            maxLength={ACCOUNT_NAME_MAX}
            disabled={submitting}
            aria-invalid={!!fieldErrors.name}
          />
          {fieldErrors.name && <p className="mt-1 text-[11px] text-destructive">{fieldErrors.name}</p>}
        </div>

        <div>
          <label className="mb-1 block text-xs font-medium text-muted-foreground">Notes</label>
          <textarea
            className="w-full rounded-md border border-input bg-background px-3 py-2 text-sm text-foreground focus:outline-none focus:ring-2 focus:ring-ring disabled:opacity-50"
            value={notes}
            onChange={(e) => {
              setNotes(e.target.value);
              setFieldErrors((f) => clearField(f, "notes"));
            }}
            rows={3}
            maxLength={NOTES_MAX}
            disabled={submitting}
            placeholder="Optional notes"
            aria-invalid={!!fieldErrors.notes}
          />
          {fieldErrors.notes && <p className="mt-1 text-[11px] text-destructive">{fieldErrors.notes}</p>}
        </div>

        <div>
          <label className="mb-1 block text-xs font-medium text-muted-foreground">
            Cash Flow Section
          </label>
          <select
            className={fieldClass}
            value={cashFlowSection}
            onChange={(e) => {
              setCashFlowSection(e.target.value as CashFlowSection | "");
              setFieldErrors((f) => clearField(f, "cash_flow_section"));
            }}
            disabled={submitting}
          >
            {CASH_FLOW_SECTIONS.map((s) => (
              <option key={s.value} value={s.value}>
                {s.label}
              </option>
            ))}
          </select>
          {fieldErrors.cash_flow_section && (
            <p className="mt-1 text-[11px] text-destructive">{fieldErrors.cash_flow_section}</p>
          )}
          <p className="mt-1 text-xs text-muted-foreground">
            Controls how this account is classified in the Cash Flow Statement.
          </p>
        </div>

        <label className="flex cursor-pointer items-center gap-2 text-sm">
          <input
            type="checkbox"
            className="size-4 rounded border-input accent-primary"
            checked={isReconcilable}
            onChange={(e) => setIsReconcilable(e.target.checked)}
            disabled={submitting}
          />
          <span className="text-foreground">Reconcilable</span>
          <span className="text-xs text-muted-foreground">(used for AR/AP accounts)</span>
        </label>

        <div className="flex justify-end gap-2 pt-1">
          <button
            type="button"
            onClick={onClose}
            disabled={submitting}
            className="h-9 rounded-md border border-input bg-background px-4 text-sm hover:bg-muted disabled:opacity-50"
          >
            Cancel
          </button>
          <button
            type="submit"
            disabled={submitting || !dirty}
            title={!dirty && !submitting ? "No changes to save" : undefined}
            className="h-9 rounded-md bg-primary px-4 text-sm text-primary-foreground hover:bg-primary/90 disabled:opacity-50"
          >
            {submitting ? "Saving…" : "Save Changes"}
          </button>
        </div>
      </form>
    </Modal>
  );
}
