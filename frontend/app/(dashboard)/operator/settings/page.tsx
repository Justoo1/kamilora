"use client";

/**
 * Operator console → Settings: the company that bills the schools (its
 * income account and sales journal for subscription invoices), sign-up,
 * and how long a school has before it becomes read-only, is switched off,
 * and its closed data is deleted.
 */

import { useState } from "react";
import Link from "next/link";
import { AlertTriangle, CheckCircle2 } from "lucide-react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import {
  CheckField,
  ErpInput,
  Field,
  FormSection,
  GhostButton,
  PageHeader,
  PrimaryButton,
} from "@/components/erp";
import { SearchableSelect } from "@/components/shared/SearchableSelect";
import { clearField, fieldErrorsFrom, formErrorFrom, type FieldErrors } from "@/lib/api-errors";
import { queryKeys } from "@/lib/query-keys";
import {
  accountingOptionLabel,
  getOperatorSettings,
  updateOperatorSettings,
  type OperatorSettings,
  type OperatorSettingsInput,
} from "@/lib/tenants";
import { toast } from "@/lib/toast";
import { useUnsavedChanges } from "@/lib/use-unsaved-changes";

const CRUMBS = [{ label: "Operator", href: "/operator/schools" }];

type Form = {
  billing_company_id: string;
  income_account_id: string;
  journal_id: string;
  signup_enabled: boolean;
  default_plan_id: string;
  grace_days: string;
  read_only_days: string;
  delete_after_days: string;
  invoice_days_before: string;
};

const DAYS: { field: keyof Form; label: string; min: number; max: number; help: string }[] = [
  {
    field: "grace_days",
    label: "Days to pay after a period ends",
    min: 0,
    max: 365,
    help: "Then the school becomes read-only. A trial gets none: it becomes read-only the day after it ends.",
  },
  {
    field: "read_only_days",
    label: "Days read-only before switching off",
    min: 0,
    max: 365,
    help: "Paying at any time turns the school back on at once.",
  },
  {
    field: "delete_after_days",
    label: "Days a closed school's data is kept",
    min: 30,
    max: 3650,
    help: "After this, an operator can delete its data for good.",
  },
  {
    field: "invoice_days_before",
    label: "Days before a period ends to send its bill",
    min: 0,
    max: 90,
    help: "The next period's invoice is issued this many days ahead.",
  },
];

function toForm(s: OperatorSettings): Form {
  return {
    billing_company_id: s.billing_company_id ?? "",
    income_account_id: s.income_account_id ?? "",
    journal_id: s.journal_id ?? "",
    signup_enabled: s.signup_enabled,
    default_plan_id: s.default_plan_id ?? "",
    grace_days: String(s.grace_days),
    read_only_days: String(s.read_only_days),
    delete_after_days: String(s.delete_after_days),
    invoice_days_before: String(s.invoice_days_before),
  };
}

function problems(form: Form): FieldErrors {
  const errors: FieldErrors = {};
  for (const { field, label, min, max } of DAYS) {
    const value = String(form[field]).trim();
    if (!value) errors[field] = `${label} is required.`;
    else if (!/^\d+$/.test(value)) errors[field] = `${label} must be a whole number of days.`;
    else if (Number(value) < min || Number(value) > max) {
      errors[field] = `${label} must be between ${min} and ${max}.`;
    }
  }
  return errors;
}

function toInput(form: Form): OperatorSettingsInput {
  return {
    billing_company_id: form.billing_company_id || null,
    income_account_id: form.income_account_id || null,
    journal_id: form.journal_id || null,
    signup_enabled: form.signup_enabled,
    default_plan_id: form.default_plan_id || null,
    grace_days: Number(form.grace_days),
    read_only_days: Number(form.read_only_days),
    delete_after_days: Number(form.delete_after_days),
    invoice_days_before: Number(form.invoice_days_before),
  };
}

function SettingsForm({ server }: { server: OperatorSettings }) {
  const queryClient = useQueryClient();
  const [form, setForm] = useState<Form>(() => toForm(server));
  const [saved, setSaved] = useState<Form>(() => toForm(server));
  const [errors, setErrors] = useState<FieldErrors>({});
  const [formError, setFormError] = useState<string | null>(null);
  const dirty = JSON.stringify(form) !== JSON.stringify(saved);

  const set = <K extends keyof Form>(field: K, value: Form[K]) => {
    setForm((prev) => ({ ...prev, [field]: value }));
    setErrors((prev) => clearField(prev, field));
    setFormError(null);
  };

  // The account and journal belong to the saved billing company: choosing
  // another company empties them until it is saved and its own are listed.
  const companyChanged = form.billing_company_id !== (server.billing_company_id ?? "");
  const setCompany = (value: string) => {
    setForm((prev) => ({
      ...prev,
      billing_company_id: value,
      income_account_id: value === (server.billing_company_id ?? "") ? saved.income_account_id : "",
      journal_id: value === (server.billing_company_id ?? "") ? saved.journal_id : "",
    }));
    setErrors((prev) => clearField(clearField(clearField(prev, "billing_company_id"), "income_account_id"), "journal_id"));
    setFormError(null);
  };

  const mutation = useMutation({
    mutationFn: () => updateOperatorSettings(toInput(form)),
    onSuccess: (result) => {
      toast("Saved");
      queryClient.setQueryData(queryKeys.tenants.settings(), result);
      const next = toForm(result);
      setForm(next);
      setSaved(next);
    },
    onError: (err) => {
      setErrors(fieldErrorsFrom(err));
      setFormError(formErrorFrom(err, "Couldn't save the settings."));
    },
  });
  const { guard, dialog } = useUnsavedChanges(dirty && !mutation.isPending);

  const submit = (e: React.FormEvent) => {
    e.preventDefault();
    const found = problems(form);
    setErrors(found);
    setFormError(null);
    if (Object.keys(found).length === 0) mutation.mutate();
  };

  return (
    <form onSubmit={submit} noValidate className="flex h-full min-h-0 flex-col">
      <PageHeader
        crumbs={CRUMBS}
        title="Settings"
        actions={
          <div className="flex flex-wrap items-center gap-2">
            {dirty && (
              <GhostButton onClick={() => guard(() => setForm(saved))} disabled={mutation.isPending}>
                Discard
              </GhostButton>
            )}
            <PrimaryButton type="submit" disabled={mutation.isPending || !dirty} title={dirty ? undefined : "Nothing has changed yet"}>
              {mutation.isPending ? "Saving…" : "Save"}
            </PrimaryButton>
          </div>
        }
      />
      <div className="min-h-0 flex-1 overflow-auto bg-card">
        {formError && (
          <p role="alert" className="border-b border-destructive/30 bg-destructive/5 px-6 py-3 text-sm text-destructive">
            {formError}
          </p>
        )}
        <FormSection heading="Billing">
          <BillingStatus server={server} />
          <Field
            label="Billing company"
            help={
              server.billing_company_locked
                ? "Invoices have been issued from this company, so it can't change: their payments and each school's contact are in its books."
                : "Your own company on this server: its Accounting issues the schools' invoices and its online payment settings take their payments."
            }
          >
            <SearchableSelect
              value={form.billing_company_id}
              onChange={setCompany}
              disabled={server.billing_company_locked}
              options={[
                { value: "", label: "—" },
                ...server.companies.map((c) => ({ value: c.id, label: c.name })),
              ]}
            />
            {errors.billing_company_id && <p className="text-xs text-destructive">{errors.billing_company_id}</p>}
          </Field>
          {companyChanged ? (
            <p className="text-xs text-muted-foreground">
              Save the billing company first; then choose its income account and sales journal here.
            </p>
          ) : (
            form.billing_company_id && (
              <>
                <Field label="Income account" help="Where subscription income is booked in the billing company.">
                  <SearchableSelect
                    value={form.income_account_id}
                    onChange={(v) => set("income_account_id", v)}
                    options={[
                      { value: "", label: "—" },
                      ...server.income_accounts.map((a) => ({ value: a.id, label: accountingOptionLabel(a) })),
                    ]}
                  />
                  {server.income_accounts.length === 0 && (
                    <p className="text-xs text-muted-foreground">The billing company has no active income accounts yet.</p>
                  )}
                  {errors.income_account_id && <p className="text-xs text-destructive">{errors.income_account_id}</p>}
                </Field>
                <Field
                  label="Sales journal"
                  help="Subscription invoices are numbered in this journal; its default debit account is the receivable."
                >
                  <SearchableSelect
                    value={form.journal_id}
                    onChange={(v) => set("journal_id", v)}
                    options={[
                      { value: "", label: "—" },
                      ...server.sales_journals.map((j) => ({ value: j.id, label: accountingOptionLabel(j) })),
                    ]}
                  />
                  {server.sales_journals.length === 0 && (
                    <p className="text-xs text-muted-foreground">The billing company has no sales journals yet.</p>
                  )}
                  {errors.journal_id && <p className="text-xs text-destructive">{errors.journal_id}</p>}
                </Field>
              </>
            )
          )}
        </FormSection>

        <FormSection heading="Sign-up">
          <CheckField
            label="Schools can sign up themselves"
            help="The public Start your school page, with a free trial. Off: only operators create schools."
            checked={form.signup_enabled}
            onChange={(v) => set("signup_enabled", v)}
          />
          <Field label="Default plan" help="Chosen for a school that signs up without picking one.">
            <SearchableSelect
              value={form.default_plan_id}
              onChange={(v) => set("default_plan_id", v)}
              options={[{ value: "", label: "—" }, ...server.plans.map((p) => ({ value: p.id, label: p.name }))]}
            />
            {errors.default_plan_id && <p className="text-xs text-destructive">{errors.default_plan_id}</p>}
          </Field>
        </FormSection>

        <FormSection heading="Timing">
          {DAYS.map(({ field, label, min, max, help }) => (
            <Field key={field} label={label} required help={help}>
              <ErpInput
                type="number"
                min={min}
                max={max}
                step={1}
                value={form[field] as string}
                aria-invalid={errors[field] ? true : undefined}
                onChange={(e) => set(field, e.target.value)}
              />
              {errors[field] && <p className="text-xs text-destructive">{errors[field]}</p>}
            </Field>
          ))}
        </FormSection>
      </div>
      {dialog}
    </form>
  );
}

/** Whether invoices can be issued, and whether schools can pay online, as saved. */
function BillingStatus({ server }: { server: OperatorSettings }) {
  return (
    <div className="space-y-2 py-1">
      {server.billing_problems.length === 0 ? (
        <p className="flex items-center gap-2 text-sm text-emerald-700 dark:text-emerald-400">
          <CheckCircle2 className="size-4 shrink-0" aria-hidden="true" />
          Billing is ready: each school&apos;s invoice is issued before its period starts.
        </p>
      ) : (
        <div role="status" className="rounded-md border border-amber-500/30 bg-amber-500/5 px-3 py-2">
          <p className="flex items-center gap-2 text-sm font-medium text-amber-800 dark:text-amber-300">
            <AlertTriangle className="size-4 shrink-0" aria-hidden="true" />
            No invoices are issued until this is done:
          </p>
          <ul className="mt-1 list-disc pl-9 text-sm text-amber-800 dark:text-amber-300">
            {server.billing_problems.map((p) => (
              <li key={p}>{p}</li>
            ))}
          </ul>
        </div>
      )}
      {server.billing_company_id &&
        (server.online_ready ? (
          <p className="text-xs text-muted-foreground">
            Schools can pay online, through the billing company&apos;s online payment settings.
          </p>
        ) : (
          <p className="text-xs text-muted-foreground">
            Schools can&apos;t pay online yet, only by bank transfer. To take payments online, set up the billing
            company&apos;s <Link href="/fees/config/online" className="text-primary hover:underline">online payments</Link>{" "}
            while signed in to it.
          </p>
        ))}
    </div>
  );
}

export default function OperatorSettingsPage() {
  const { data, error, isLoading } = useQuery({
    queryKey: queryKeys.tenants.settings(),
    queryFn: getOperatorSettings,
  });
  if (isLoading || !data) {
    return (
      <div className="p-6 text-sm text-muted-foreground">
        {error ? formErrorFrom(error, "Couldn't load the settings.") : "Loading…"}
      </div>
    );
  }
  return <SettingsForm server={data} />;
}
