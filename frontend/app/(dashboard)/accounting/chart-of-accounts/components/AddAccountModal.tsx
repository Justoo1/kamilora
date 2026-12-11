"use client";

import { useEffect, useState } from "react";
import { Modal } from "@/components/shared/Modal";
import { createAccount, type CashFlowSection } from "@/lib/accounting";
import { clearField, fieldErrorsFrom, formErrorFrom, type FieldErrors } from "@/lib/api-errors";
import { toast } from "@/lib/toast";

/** Mirror accounting_accounts.code / .name (backend AccountCreate). */
export const ACCOUNT_CODE_MAX = 32;
export const ACCOUNT_NAME_MAX = 255;
/** Letters, digits, dots, underscores and hyphens (backend clean_account_code). */
const ACCOUNT_CODE_RE = /^[A-Za-z0-9._-]+$/;

const ACCOUNT_TYPES = [
  { value: "asset", label: "Asset" },
  { value: "liability", label: "Liability" },
  { value: "equity", label: "Equity" },
  { value: "income", label: "Income (Revenue)" },
  { value: "expense", label: "Expense" },
];

const CASH_FLOW_SECTIONS: { value: CashFlowSection | ""; label: string }[] = [
  { value: "", label: "None (cash / bank account)" },
  { value: "operating", label: "Operating Activities" },
  { value: "investing", label: "Investing & Extraordinary Activities" },
  { value: "financing", label: "Financing Activities" },
  { value: "unclassified", label: "Unclassified Activities" },
];

export function AddAccountModal({
  open,
  onClose,
  onCreated,
}: {
  open: boolean;
  onClose: () => void;
  onCreated: () => void;
}) {
  const [code, setCode] = useState("");
  const [name, setName] = useState("");
  const [type, setType] = useState("asset");
  const [isReconcilable, setIsReconcilable] = useState(false);
  const [cashFlowSection, setCashFlowSection] = useState<CashFlowSection | "">("");
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [fieldErrors, setFieldErrors] = useState<FieldErrors>({});

  // Start clean every time the dialog opens (CB-20).
  useEffect(() => {
    if (!open) return;
    setCode("");
    setName("");
    setType("asset");
    setIsReconcilable(false);
    setCashFlowSection("");
    setError(null);
    setFieldErrors({});
  }, [open]);

  function handleClose() {
    if (submitting) return;
    onClose();
  }

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    const trimmedCode = code.trim();
    const trimmedName = name.trim();
    const errs: FieldErrors = {};
    if (!trimmedCode) errs.code = "Code is required.";
    else if (!ACCOUNT_CODE_RE.test(trimmedCode))
      errs.code = "Code can only contain letters, digits, dots, underscores and hyphens.";
    if (!trimmedName) errs.name = "Name is required.";
    setFieldErrors(errs);
    setError(null);
    if (Object.keys(errs).length > 0) return;

    setSubmitting(true);
    try {
      await createAccount({
        code: trimmedCode.toUpperCase(),
        name: trimmedName,
        type,
        is_reconcilable: isReconcilable,
        cash_flow_section: cashFlowSection || null,
      });
      toast("Saved");
      onCreated();
    } catch (err) {
      setFieldErrors(fieldErrorsFrom(err));
      setError(formErrorFrom(err, "Couldn't create the account. Please try again."));
    } finally {
      setSubmitting(false);
    }
  }

  const fieldClass =
    "h-9 w-full rounded-md border border-input bg-background px-3 text-sm text-foreground focus:outline-none focus:ring-2 focus:ring-ring disabled:opacity-50";

  return (
    <Modal open={open} onClose={handleClose} title="Add Account">
      <form onSubmit={handleSubmit} className="space-y-4">
        {error && (
          <p className="rounded-md bg-destructive/10 px-3 py-2 text-sm text-destructive">
            {error}
          </p>
        )}

        <div className="grid grid-cols-2 gap-3">
          <div>
            <label className="mb-1 block text-xs font-medium text-muted-foreground">
              Code <span className="text-destructive">*</span>
            </label>
            <input
              className={fieldClass}
              value={code}
              onChange={(e) => {
                setCode(e.target.value.toUpperCase());
                setFieldErrors((f) => clearField(f, "code"));
              }}
              maxLength={ACCOUNT_CODE_MAX}
              placeholder="e.g. 1000"
              disabled={submitting}
              aria-invalid={!!fieldErrors.code}
            />
            {fieldErrors.code && <p className="mt-1 text-[11px] text-destructive">{fieldErrors.code}</p>}
          </div>
          <div>
            <label className="mb-1 block text-xs font-medium text-muted-foreground">
              Type <span className="text-destructive">*</span>
            </label>
            <select
              className={fieldClass}
              value={type}
              onChange={(e) => {
                setType(e.target.value);
                setFieldErrors((f) => clearField(f, "type"));
              }}
              disabled={submitting}
            >
              {ACCOUNT_TYPES.map((t) => (
                <option key={t.value} value={t.value}>
                  {t.label}
                </option>
              ))}
            </select>
            {fieldErrors.type && <p className="mt-1 text-[11px] text-destructive">{fieldErrors.type}</p>}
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
            placeholder="e.g. Cash and Cash Equivalents"
            disabled={submitting}
            aria-invalid={!!fieldErrors.name}
          />
          {fieldErrors.name && <p className="mt-1 text-[11px] text-destructive">{fieldErrors.name}</p>}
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
          <span className="text-xs text-muted-foreground">
            (used for AR/AP accounts)
          </span>
        </label>

        <div className="flex justify-end gap-2 pt-1">
          <button
            type="button"
            onClick={handleClose}
            disabled={submitting}
            className="h-9 rounded-md border border-input bg-background px-4 text-sm hover:bg-muted disabled:opacity-50"
          >
            Cancel
          </button>
          <button
            type="submit"
            disabled={submitting}
            className="h-9 rounded-md bg-primary px-4 text-sm text-primary-foreground hover:bg-primary/90 disabled:opacity-50"
          >
            {submitting ? "Saving…" : "Add Account"}
          </button>
        </div>
      </form>
    </Modal>
  );
}
