"use client";

/**
 * Operator console → Settings: the company that bills the schools, sign-up,
 * and how long a school has before it becomes read-only, is switched off,
 * and its closed data is deleted.
 */

import { useState } from "react";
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
          <Field
            label="Billing company"
            help="Your own company on this server: its Accounting issues the schools' invoices and its online payment settings take their payments."
          >
            <SearchableSelect
              value={form.billing_company_id}
              onChange={(v) => set("billing_company_id", v)}
              options={[
                { value: "", label: "—" },
                ...server.companies.map((c) => ({ value: c.id, label: c.name })),
              ]}
            />
            {errors.billing_company_id && <p className="text-xs text-destructive">{errors.billing_company_id}</p>}
          </Field>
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
