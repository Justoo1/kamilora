"use client";

/**
 * A plan's form (operator console → Plans → New / a plan): its prices, its
 * trial and its limits. Every limit is optional: empty means none. Prices are
 * in the billing company's currency.
 */

import { useState } from "react";
import { useRouter } from "next/navigation";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Trash2 } from "lucide-react";

import {
  CheckField,
  ErpInput,
  ErpSelect,
  ErpTextarea,
  Field,
  FormSection,
  GhostButton,
  PageHeader,
  PrimaryButton,
  StatusPill,
} from "@/components/erp";
import { ConfirmDialog } from "@/components/shared/ConfirmDialog";
import { clearField, fieldErrorsFrom, formErrorFrom, type FieldErrors } from "@/lib/api-errors";
import { ALL_APPS, CATEGORIES, type AppCategory } from "@/lib/apps-registry";
import { queryKeys } from "@/lib/query-keys";
import {
  PERIODS,
  PERIOD_LABELS,
  PLAN_LIMITS,
  createPlan,
  deletePlan,
  updatePlan,
  type Plan,
  type PlanInput,
} from "@/lib/tenants";
import { toast } from "@/lib/toast";
import { useUnsavedChanges } from "@/lib/use-unsaved-changes";

const CRUMBS = [
  { label: "Operator", href: "/operator/schools" },
  { label: "Plans", href: "/operator/plans" },
];
const CORE = new Set(["dashboard", "settings"]);
const CATEGORY_ORDER: AppCategory[] = ["core", "education", "operations", "research", "compliance"];
const MAX_MONEY = 9_999_999_999.99;
const MAX_INT = 2_147_483_647;

type Form = {
  code: string;
  name: string;
  description: string;
  active: boolean;
  public: boolean;
  sort: string;
  period_months: number;
  trial_days: string;
  base_price: string;
  per_student_price: string;
  max_students: string;
  max_staff: string;
  max_storage_mb: string;
  /** null = every app. */
  apps: string[] | null;
};

function toForm(plan: Plan | null): Form {
  return {
    code: plan?.code ?? "",
    name: plan?.name ?? "",
    description: plan?.description ?? "",
    active: plan?.active ?? true,
    public: plan?.public ?? false,
    sort: String(plan?.sort ?? 0),
    period_months: plan?.period_months ?? 12,
    trial_days: String(plan?.trial_days ?? 30),
    base_price: plan ? Number(plan.base_price).toFixed(2) : "0.00",
    per_student_price: plan ? Number(plan.per_student_price).toFixed(2) : "0.00",
    max_students: plan?.max_students?.toString() ?? "",
    max_staff: plan?.max_staff?.toString() ?? "",
    max_storage_mb: plan?.max_storage_mb?.toString() ?? "",
    apps: plan?.apps ?? null,
  };
}

const WHOLE = /^\d+$/;
const MONEY = /^\d+(\.\d{1,2})?$/;

/** Every problem the server would refuse (`PlanIn`), by field. */
export function planProblems(form: Form): FieldErrors {
  const errors: FieldErrors = {};
  if (!form.code.trim()) errors.code = "Code is required.";
  else if (!/^[A-Za-z0-9_-]+$/.test(form.code.trim())) {
    errors.code = "Code can only have letters, digits, _ and -.";
  }
  if (!form.name.trim()) errors.name = "Name is required.";
  const whole = (field: keyof Form, label: string, { required = false, max = MAX_INT } = {}) => {
    const value = String(form[field]).trim();
    if (!value) {
      if (required) errors[field] = `${label} is required.`;
      return;
    }
    if (value.startsWith("-")) errors[field] = `${label} can't be negative.`;
    else if (!WHOLE.test(value)) errors[field] = `${label} must be a whole number.`;
    else if (Number(value) > max) errors[field] = `${label} must be ${max.toLocaleString("en")} or less.`;
  };
  whole("sort", "Order", { required: true });
  whole("trial_days", "Trial days", { required: true, max: 365 });
  whole("max_students", "Most students");
  whole("max_staff", "Most staff accounts");
  whole("max_storage_mb", "Most stored files (MB)");
  for (const [field, label] of [
    ["base_price", "Base price"],
    ["per_student_price", "Price a student"],
  ] as const) {
    const value = form[field].trim();
    if (!value) errors[field] = `${label} is required.`;
    else if (value.startsWith("-")) errors[field] = `${label} can't be negative.`;
    else if (!MONEY.test(value)) errors[field] = `${label} must be an amount with at most 2 decimals.`;
    else if (Number(value) > MAX_MONEY) errors[field] = `${label} is too large.`;
  }
  return errors;
}

function toInput(form: Form): PlanInput {
  const limit = (value: string) => (value.trim() === "" ? null : Number(value));
  return {
    code: form.code.trim(),
    name: form.name.trim(),
    description: form.description.trim() || null,
    active: form.active,
    public: form.public,
    sort: Number(form.sort),
    period_months: form.period_months,
    trial_days: Number(form.trial_days),
    base_price: form.base_price.trim(),
    per_student_price: form.per_student_price.trim(),
    max_students: limit(form.max_students),
    max_staff: limit(form.max_staff),
    max_storage_mb: limit(form.max_storage_mb),
    apps: form.apps,
  };
}

function FieldError({ message }: { message?: string }) {
  return message ? <p className="text-xs text-destructive">{message}</p> : null;
}

export function PlanForm({ plan }: { plan: Plan | null }) {
  const router = useRouter();
  const queryClient = useQueryClient();
  const [form, setForm] = useState<Form>(() => toForm(plan));
  const [saved, setSaved] = useState<Form>(() => toForm(plan));
  const [errors, setErrors] = useState<FieldErrors>({});
  const [formError, setFormError] = useState<string | null>(null);
  const [deleting, setDeleting] = useState(false);

  const dirty = JSON.stringify(form) !== JSON.stringify(saved);

  const set = <K extends keyof Form>(field: K, value: Form[K]) => {
    setForm((prev) => ({ ...prev, [field]: value }));
    setErrors((prev) => clearField(prev, field));
    setFormError(null);
  };

  const mutation = useMutation({
    mutationFn: () => (plan ? updatePlan(plan.id, toInput(form)) : createPlan(toInput(form))),
    onSuccess: (result) => {
      toast("Saved");
      void queryClient.invalidateQueries({ queryKey: queryKeys.tenants.plans.all() });
      const next = toForm(result);
      setForm(next);
      setSaved(next);
      if (!plan) router.replace(`/operator/plans/${result.id}`);
    },
    onError: (err) => {
      setErrors(fieldErrorsFrom(err));
      setFormError(formErrorFrom(err, "Couldn't save the plan."));
    },
  });

  const removal = useMutation({
    mutationFn: () => deletePlan(plan!.id),
    onSuccess: () => {
      toast("Deleted");
      void queryClient.invalidateQueries({ queryKey: queryKeys.tenants.plans.all() });
      router.replace("/operator/plans");
    },
  });

  const { guard, dialog } = useUnsavedChanges(dirty && !mutation.isPending && !removal.isSuccess);

  const submit = (e: React.FormEvent) => {
    e.preventDefault();
    const problems = planProblems(form);
    setErrors(problems);
    setFormError(null);
    if (Object.keys(problems).length === 0) mutation.mutate();
  };

  const everyApp = form.apps === null;
  const chosen = new Set(form.apps ?? []);
  const toggleApp = (id: string, on: boolean) => {
    const next = new Set(chosen);
    if (on) next.add(id);
    else next.delete(id);
    set("apps", [...next].sort());
  };

  const inUse = (plan?.schools ?? 0) > 0;

  return (
    <form onSubmit={submit} noValidate className="flex h-full min-h-0 flex-col">
      <PageHeader
        crumbs={CRUMBS}
        title={plan ? plan.name : "New plan"}
        status={plan && !plan.active ? <StatusPill>Inactive</StatusPill> : undefined}
        actions={
          <div className="flex flex-wrap items-center gap-2">
            {plan && (
              <GhostButton
                onClick={() => {
                  removal.reset();
                  setDeleting(true);
                }}
                disabled={inUse}
                title={inUse ? `${plan.schools} school${plan.schools === 1 ? " is" : "s are"} on this plan: make it inactive instead` : "Delete this plan"}
              >
                <Trash2 className="size-3.5" aria-hidden="true" />
                Delete
              </GhostButton>
            )}
            {dirty && (
              <GhostButton onClick={() => guard(() => setForm(saved))} disabled={mutation.isPending}>
                Discard
              </GhostButton>
            )}
            <PrimaryButton
              type="submit"
              disabled={mutation.isPending || !dirty}
              title={dirty ? undefined : "Nothing has changed yet"}
            >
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
        <FormSection heading="Plan">
          <Field label="Code" required help="Letters, digits, _ and -; kept in capitals.">
            <ErpInput
              value={form.code}
              maxLength={PLAN_LIMITS.code}
              autoComplete="off"
              spellCheck={false}
              aria-invalid={errors.code ? true : undefined}
              onChange={(e) => set("code", e.target.value)}
            />
            <FieldError message={errors.code} />
          </Field>
          <Field label="Name" required>
            <ErpInput
              value={form.name}
              maxLength={PLAN_LIMITS.name}
              aria-invalid={errors.name ? true : undefined}
              onChange={(e) => set("name", e.target.value)}
            />
            <FieldError message={errors.name} />
          </Field>
          <Field label="Description" className="md:col-span-2" help="Shown to schools choosing a plan.">
            <ErpTextarea
              rows={3}
              value={form.description}
              maxLength={PLAN_LIMITS.description}
              onChange={(e) => set("description", e.target.value)}
            />
            <FieldError message={errors.description} />
          </Field>
          <Field label="Order" required help="Lower comes first in lists and at sign-up.">
            <ErpInput
              type="number"
              min={0}
              step={1}
              value={form.sort}
              aria-invalid={errors.sort ? true : undefined}
              onChange={(e) => set("sort", e.target.value)}
            />
            <FieldError message={errors.sort} />
          </Field>
          <div className="flex flex-col gap-3">
            <CheckField
              label="Active"
              help="An inactive plan can't be given to a school; schools on it stay on it."
              checked={form.active}
              onChange={(v) => set("active", v)}
            />
            <CheckField
              label="Offered at sign-up"
              help="Listed on the public Start your school page."
              checked={form.public}
              onChange={(v) => set("public", v)}
            />
          </div>
        </FormSection>

        <FormSection heading="Price">
          <Field label="Billed" required>
            <ErpSelect value={form.period_months} onChange={(e) => set("period_months", Number(e.target.value))}>
              {PERIODS.map((months) => (
                <option key={months} value={months}>
                  {PERIOD_LABELS[months]}
                </option>
              ))}
            </ErpSelect>
            <FieldError message={errors.period_months} />
          </Field>
          <Field label="Trial days" required help="Free days before the first bill; 0 for none.">
            <ErpInput
              type="number"
              min={0}
              max={365}
              step={1}
              value={form.trial_days}
              aria-invalid={errors.trial_days ? true : undefined}
              onChange={(e) => set("trial_days", e.target.value)}
            />
            <FieldError message={errors.trial_days} />
          </Field>
          <Field label="Base price" required help={`Each period${plan ? `, in ${plan.currency}` : ""}.`}>
            <ErpInput
              inputMode="decimal"
              value={form.base_price}
              aria-invalid={errors.base_price ? true : undefined}
              onChange={(e) => set("base_price", e.target.value)}
            />
            <FieldError message={errors.base_price} />
          </Field>
          <Field label="Price a student" required help="Each period, for every active student when the bill is made.">
            <ErpInput
              inputMode="decimal"
              value={form.per_student_price}
              aria-invalid={errors.per_student_price ? true : undefined}
              onChange={(e) => set("per_student_price", e.target.value)}
            />
            <FieldError message={errors.per_student_price} />
          </Field>
        </FormSection>

        <FormSection heading="Limits" columns={3}>
          <Field label="Most students" help="Active students. Empty for no limit.">
            <ErpInput
              type="number"
              min={0}
              step={1}
              value={form.max_students}
              aria-invalid={errors.max_students ? true : undefined}
              onChange={(e) => set("max_students", e.target.value)}
            />
            <FieldError message={errors.max_students} />
          </Field>
          <Field label="Most staff accounts" help="Invitations count. Empty for no limit.">
            <ErpInput
              type="number"
              min={0}
              step={1}
              value={form.max_staff}
              aria-invalid={errors.max_staff ? true : undefined}
              onChange={(e) => set("max_staff", e.target.value)}
            />
            <FieldError message={errors.max_staff} />
          </Field>
          <Field label="Most stored files (MB)" help="Empty for no limit.">
            <ErpInput
              type="number"
              min={0}
              step={1}
              value={form.max_storage_mb}
              aria-invalid={errors.max_storage_mb ? true : undefined}
              onChange={(e) => set("max_storage_mb", e.target.value)}
            />
            <FieldError message={errors.max_storage_mb} />
          </Field>
        </FormSection>

        <FormSection heading="Apps" columns={1}>
          <CheckField
            label="Every app"
            help="Off: only the apps ticked below. Dashboard and Settings are always in."
            checked={everyApp}
            onChange={(v) => set("apps", v ? null : ALL_APPS.filter((a) => !CORE.has(a.id)).map((a) => a.id).sort())}
          />
          <FieldError message={errors.apps} />
          {!everyApp && (
            <div className="grid gap-x-8 gap-y-4 md:grid-cols-2">
              {CATEGORY_ORDER.map((category) => {
                const apps = ALL_APPS.filter((a) => a.category === category && !CORE.has(a.id));
                if (apps.length === 0) return null;
                return (
                  <fieldset key={category} className="space-y-1.5">
                    <legend className="mb-1 text-xs font-semibold uppercase tracking-wide text-muted-foreground">
                      {CATEGORIES[category].label}
                    </legend>
                    {apps.map((app) => (
                      <label key={app.id} className="flex items-center gap-2 text-[13px] text-foreground">
                        <input
                          type="checkbox"
                          checked={chosen.has(app.id)}
                          onChange={(e) => toggleApp(app.id, e.target.checked)}
                          className="size-3.5 accent-[hsl(var(--foreground))]"
                        />
                        {app.name}
                      </label>
                    ))}
                  </fieldset>
                );
              })}
            </div>
          )}
        </FormSection>
      </div>
      {dialog}
      <ConfirmDialog
        open={deleting}
        title="Delete this plan?"
        message={plan ? `${plan.name} will be gone for good. No school is on it.` : ""}
        confirmLabel="Delete"
        destructive
        pending={removal.isPending}
        error={removal.error ?? undefined}
        onConfirm={() => removal.mutate()}
        onCancel={() => setDeleting(false)}
      />
    </form>
  );
}
