"use client";

import { useEffect, useMemo, useState } from "react";
import { useRouter } from "next/navigation";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Landmark, Loader2, Save } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { SettingsSection } from "@/components/settings/SettingsSection";
import { useAuth } from "@/context/auth-context";
import {
  clearField,
  fieldErrorsFrom,
  formErrorFrom,
  type FieldErrors,
} from "@/lib/api-errors";
import {
  getPaymentDetails,
  PAYMENT_DETAIL_MAX_LENGTH,
  updatePaymentDetails,
  type PaymentDetails,
} from "@/lib/company";
import { queryKeys } from "@/lib/query-keys";
import { toast } from "@/lib/toast";
import { useUnsavedChanges } from "@/lib/use-unsaved-changes";

type Field = keyof PaymentDetails;
type Draft = Record<Field, string>;

const FIELDS: { field: Field; label: string; hint: string }[] = [
  { field: "bank_account_name", label: "Account name", hint: "The name the account is held in, usually your organisation's legal name." },
  { field: "bank_name", label: "Bank", hint: "The bank and, if useful, the branch." },
  { field: "bank_account_number", label: "Account number", hint: "Or the IBAN." },
  { field: "bank_branch_code", label: "Branch / routing code", hint: "Whatever your bank uses to route a payment: a branch code, sort code or ABA routing number." },
  { field: "bank_swift_code", label: "SWIFT / BIC", hint: "For international transfers. 8 or 11 characters." },
];

function draftFrom(details: PaymentDetails): Draft {
  return Object.fromEntries(
    (Object.keys(PAYMENT_DETAIL_MAX_LENGTH) as Field[]).map((f) => [f, details[f] ?? ""]),
  ) as Draft;
}

function payloadOf(draft: Draft): PaymentDetails {
  return Object.fromEntries(
    (Object.keys(draft) as Field[]).map((f) => [f, draft[f].trim() || null]),
  ) as PaymentDetails;
}

export default function PaymentDetailsPage() {
  const router = useRouter();
  const qc = useQueryClient();
  const { state } = useAuth();
  const isAdmin = state.status === "authenticated" && state.user.is_admin;

  useEffect(() => {
    if (state.status === "authenticated" && !state.user.is_admin) router.replace("/apps");
  }, [state, router]);

  const { data: server, isLoading } = useQuery({
    queryKey: queryKeys.settings.paymentDetails(),
    queryFn: getPaymentDetails,
    enabled: isAdmin,
  });

  const [draft, setDraft] = useState<Draft | null>(null);
  const [errors, setErrors] = useState<FieldErrors>({});
  const [formError, setFormError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);

  // The form starts from what the server holds, and again after each save.
  useEffect(() => {
    if (server) setDraft(draftFrom(server));
  }, [server]);

  const dirty = useMemo(() => {
    if (!draft || !server) return false;
    const next = payloadOf(draft);
    return (Object.keys(next) as Field[]).some((f) => next[f] !== (server[f] ?? null));
  }, [draft, server]);
  const { dialog } = useUnsavedChanges(dirty);

  if (!isAdmin || isLoading || !server || !draft) {
    return (
      <div className="flex h-full items-center justify-center text-muted-foreground">
        <Loader2 className="size-5 animate-spin" aria-label="Loading" />
      </div>
    );
  }

  const set = (field: Field, value: string) => {
    setDraft({ ...draft, [field]: value });
    setErrors((prev) => clearField(prev, field));
    setFormError(null);
  };

  const handleSave = async () => {
    setSaving(true);
    setErrors({});
    setFormError(null);
    try {
      const saved = await updatePaymentDetails(payloadOf(draft));
      qc.setQueryData(queryKeys.settings.paymentDetails(), saved);
      setDraft(draftFrom(saved));
      toast("Saved");
    } catch (err) {
      setErrors(fieldErrorsFrom(err));
      setFormError(formErrorFrom(err));
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="flex flex-col h-full">
      <div className="flex flex-wrap items-center justify-between gap-3 px-6 py-3 border-b border-border bg-card/50 shrink-0">
        <nav aria-label="Breadcrumb" className="flex items-center gap-1.5 text-xs text-muted-foreground">
          <span className="text-foreground font-medium">Settings</span>
          <span>/</span>
          <span>Payment Details</span>
        </nav>
        <div className="flex items-center gap-2">
          {formError && <p className="text-xs text-destructive">{formError}</p>}
          <Button
            size="sm"
            onClick={handleSave}
            disabled={!dirty || saving}
            title={dirty ? undefined : "Nothing to save"}
            className="h-8 gap-1.5 text-xs bg-primary hover:bg-primary/85 text-white"
          >
            {saving ? <Loader2 className="size-3.5 animate-spin" /> : <Save className="size-3.5" />}
            Save Changes
          </Button>
        </div>
      </div>

      <div className="flex-1 overflow-auto px-4 sm:px-6 py-5 space-y-3 max-w-3xl">
        <p className="px-1 text-xs text-muted-foreground">
          Printed on the payment page of every customer invoice. Leave a field blank to leave it off.
          Only administrators can see these details.
        </p>

        <SettingsSection icon={Landmark} title="Bank transfer">
          {FIELDS.map(({ field, label, hint }) => (
            <div key={field} className="space-y-1.5 py-3">
              <label htmlFor={field} className="text-sm font-medium text-foreground">
                {label}
              </label>
              <Input
                id={field}
                value={draft[field]}
                onChange={(e) => set(field, e.target.value)}
                maxLength={PAYMENT_DETAIL_MAX_LENGTH[field]}
                aria-invalid={errors[field] ? true : undefined}
                aria-describedby={`${field}-hint`}
                className="h-9 text-sm bg-muted/30"
              />
              {errors[field] ? (
                <p className="text-xs text-destructive">{errors[field]}</p>
              ) : (
                <p id={`${field}-hint`} className="text-xs text-muted-foreground">{hint}</p>
              )}
            </div>
          ))}
        </SettingsSection>

        <SettingsSection icon={Landmark} title="Other instructions">
          <div className="space-y-1.5 py-3">
            <label htmlFor="payment_instructions" className="text-sm font-medium text-foreground">
              Payment instructions
            </label>
            <textarea
              id="payment_instructions"
              value={draft.payment_instructions}
              onChange={(e) => set("payment_instructions", e.target.value)}
              maxLength={PAYMENT_DETAIL_MAX_LENGTH.payment_instructions}
              rows={4}
              aria-invalid={errors.payment_instructions ? true : undefined}
              className="w-full rounded-md border border-input bg-muted/30 px-3 py-2 text-sm focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
            />
            {errors.payment_instructions ? (
              <p className="text-xs text-destructive">{errors.payment_instructions}</p>
            ) : (
              <p className="text-xs text-muted-foreground">
                Anything else a customer needs, for example mobile money details or a reference to quote.
              </p>
            )}
          </div>
        </SettingsSection>
      </div>
      {dialog}
    </div>
  );
}
