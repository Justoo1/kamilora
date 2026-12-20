"use client";

/**
 * Operator console → Schools → New school (Phase 15c): a school opened for
 * someone. It starts on the chosen plan (its trial when the plan has one)
 * and its administrator gets an invitation email to choose a password; the
 * set-up wizard waits for them on their first sign-in.
 */

import { useState } from "react";
import { useRouter } from "next/navigation";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { ErpInput, Field, FormSection, GhostButton, PageHeader, PrimaryButton } from "@/components/erp";
import { SearchableSelect } from "@/components/shared/SearchableSelect";
import { clearField, fieldErrorsFrom, formErrorFrom, type FieldErrors } from "@/lib/api-errors";
import { queryKeys } from "@/lib/query-keys";
import {
  OPENING_LIMITS,
  OTHER_COUNTRY,
  createSchool,
  getOpeningOptions,
  placeProblems,
  type SchoolCreateInput,
} from "@/lib/tenants";
import { toast } from "@/lib/toast";
import { useUnsavedChanges } from "@/lib/use-unsaved-changes";

const CRUMBS = [
  { label: "Operator", href: "/operator/schools" },
  { label: "Schools", href: "/operator/schools" },
];
const EMAIL = /^[^@\s]+@[^@\s]+\.[^@\s]+$/;

type Form = {
  school_name: string;
  country: string;
  country_name: string;
  currency: string;
  timezone: string;
  date_format: string;
  level: string;
  /** null until a plan is picked: the server's default plan then. */
  plan_id: string | null;
  admin_name: string;
  admin_email: string;
};

const EMPTY: Form = {
  school_name: "",
  country: "",
  country_name: "",
  currency: "",
  timezone: "",
  date_format: "",
  level: "",
  plan_id: null,
  admin_name: "",
  admin_email: "",
};

export function newSchoolProblems(form: Form): FieldErrors {
  const problems: FieldErrors = {};
  if (!form.school_name.trim()) problems.school_name = "School name is required.";
  Object.assign(problems, placeProblems(form));
  if (!form.level) problems.level = "Choose what the school teaches.";
  if (!form.admin_name.trim()) problems.admin_name = "Name is required.";
  if (!form.admin_email.trim()) problems.admin_email = "Email is required.";
  else if (!EMAIL.test(form.admin_email.trim())) problems.admin_email = "Enter an email address, like head@school.org.";
  return problems;
}

function toInput(form: Form, planId: string): SchoolCreateInput {
  const other = form.country === OTHER_COUNTRY;
  return {
    school_name: form.school_name.trim(),
    country: form.country,
    country_name: other ? form.country_name.trim() : null,
    currency: other ? form.currency.trim().toUpperCase() : null,
    timezone: other ? form.timezone.trim() : null,
    date_format: other ? form.date_format : null,
    level: form.level,
    plan_id: planId || null,
    admin_name: form.admin_name.trim(),
    admin_email: form.admin_email.trim(),
  };
}

export function NewSchoolForm() {
  const router = useRouter();
  const queryClient = useQueryClient();
  const options = useQuery({ queryKey: [...queryKeys.tenants.all(), "opening-options"], queryFn: getOpeningOptions });
  const [form, setForm] = useState<Form>(EMPTY);
  const [errors, setErrors] = useState<FieldErrors>({});
  const [formError, setFormError] = useState<string | null>(null);

  // The plan picked, else the server's default.
  const planId = form.plan_id ?? options.data?.default_plan_id ?? "";

  const dirty = (Object.keys(EMPTY) as (keyof Form)[]).some(
    (key) => key !== "plan_id" && form[key] !== EMPTY[key],
  );

  const mutation = useMutation({
    mutationFn: () => createSchool(toInput(form, planId)),
    onSuccess: (school) => {
      toast(`${school.school_name} opened; invitation sent`);
      void queryClient.invalidateQueries({ queryKey: queryKeys.tenants.schools.all() });
      setForm(EMPTY);
      router.replace(`/operator/schools/${school.id}`);
    },
    onError: (err) => {
      const fields = fieldErrorsFrom(err);
      setErrors(fields);
      setFormError(Object.keys(fields).length ? null : formErrorFrom(err, "Couldn't open the school."));
    },
  });
  const { guard, dialog } = useUnsavedChanges(dirty && !mutation.isPending && !mutation.isSuccess);

  const set = (field: keyof Form, value: string) => {
    setForm((prev) => {
      const next = { ...prev, [field]: value };
      if (field === "country" && value !== OTHER_COUNTRY) {
        const preset = options.data?.countries.find((c) => c.key === value);
        if (preset) Object.assign(next, { currency: preset.currency, timezone: preset.timezone, date_format: preset.date_format });
      }
      return next;
    });
    setErrors((prev) => clearField(prev, field));
    setFormError(null);
  };

  const submit = (e: React.FormEvent) => {
    e.preventDefault();
    const problems = newSchoolProblems(form);
    setErrors(problems);
    setFormError(null);
    if (Object.keys(problems).length === 0) mutation.mutate();
  };

  const error = (field: keyof Form) =>
    errors[field] ? (
      <p id={`new-school-${field}-error`} role="alert" className="text-xs text-destructive">
        {errors[field]}
      </p>
    ) : null;
  const text = (field: keyof Form, label: string, max: number, props: React.InputHTMLAttributes<HTMLInputElement> = {}) => (
    <Field label={label} required>
      <ErpInput
        value={form[field] ?? ""}
        maxLength={max}
        aria-invalid={errors[field] ? true : undefined}
        aria-describedby={errors[field] ? `new-school-${field}-error` : undefined}
        onChange={(e) => set(field, e.target.value)}
        {...props}
      />
      {error(field)}
    </Field>
  );

  const data = options.data;
  const chosenCountry = data?.countries.find((c) => c.key === form.country);

  return (
    <form onSubmit={submit} noValidate className="flex h-full min-h-0 flex-col">
      <PageHeader
        crumbs={CRUMBS}
        title="New school"
        actions={
          <div className="flex flex-wrap items-center gap-2">
            <GhostButton onClick={() => guard(() => router.push("/operator/schools"))} disabled={mutation.isPending}>
              Cancel
            </GhostButton>
            <PrimaryButton type="submit" disabled={mutation.isPending || !data}>
              {mutation.isPending ? "Opening…" : "Open school"}
            </PrimaryButton>
          </div>
        }
      />
      <div className="min-h-0 flex-1 overflow-auto bg-card">
        {(formError || options.error) && (
          <p role="alert" className="border-b border-destructive/30 bg-destructive/5 px-6 py-3 text-sm text-destructive">
            {formError ?? formErrorFrom(options.error, "Couldn't load the form.")}
          </p>
        )}
        <FormSection heading="School">
          <div className="md:col-span-2">{text("school_name", "School name", OPENING_LIMITS.school_name)}</div>
          <Field
            label="Country"
            required
            help={chosenCountry ? `${chosenCountry.currency} · ${chosenCountry.timezone} · ${chosenCountry.date_format}` : undefined}
          >
            <SearchableSelect
              value={form.country}
              onChange={(v) => set("country", v)}
              options={[
                ...(data?.countries ?? []).map((c) => ({ value: c.key, label: c.label })),
                { value: OTHER_COUNTRY, label: "Other country" },
              ]}
              placeholder="Choose a country"
            />
            {error("country")}
          </Field>
          <Field label="What the school teaches" required>
            <SearchableSelect
              value={form.level}
              onChange={(v) => set("level", v)}
              options={(data?.levels ?? []).map((lv) => ({ value: lv.key, label: lv.label }))}
              placeholder="Choose"
            />
            {error("level")}
          </Field>
          {form.country === OTHER_COUNTRY && (
            <>
              {text("country_name", "Country name", OPENING_LIMITS.country_name)}
              {text("currency", "Currency code", OPENING_LIMITS.currency, { placeholder: "USD", className: "uppercase" })}
              {text("timezone", "Time zone", OPENING_LIMITS.timezone, { placeholder: "Africa/Accra" })}
              <Field label="Date format" required>
                <SearchableSelect
                  value={form.date_format}
                  onChange={(v) => set("date_format", v)}
                  options={(data?.date_formats ?? []).map((f) => ({ value: f, label: f }))}
                  placeholder="Choose"
                />
                {error("date_format")}
              </Field>
            </>
          )}
          <Field label="Plan" help="With no plan the school has no limits and is never billed or switched off.">
            <SearchableSelect
              value={planId}
              onChange={(v) => set("plan_id", v)}
              options={[{ value: "", label: "No plan" }, ...(data?.plans ?? []).map((p) => ({ value: p.id, label: p.name }))]}
            />
            {error("plan_id")}
          </Field>
        </FormSection>
        <FormSection heading="Administrator">
          {text("admin_name", "Name", OPENING_LIMITS.full_name, { autoComplete: "off" })}
          {text("admin_email", "Email", OPENING_LIMITS.email, {
            type: "email",
            autoComplete: "off",
          })}
          <p className="text-[13px] text-muted-foreground md:col-span-2">
            They get an email to choose a password, then the set-up wizard on their first sign-in.
          </p>
        </FormSection>
      </div>
      {dialog}
    </form>
  );
}
