"use client";

/**
 * Payroll settings (`/payroll/settings`): SSNIT and PAYE on or off (a
 * company outside Ghana switches them off), the SSNIT rates and optional
 * monthly cap on insurable earnings, and where a pay run posts in
 * accounting: the payroll journal and seven accounts.
 *
 * "Set up payroll accounts" fills every empty account (and the journal)
 * with the usual ones, adding any the chart lacks. Readers see the values;
 * `configure` edits them.
 */

import { useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { AccessDenied } from "@/components/shared/AccessDenied";
import { Chatter } from "@/components/shared/Chatter/Chatter";
import { sanitizeDecimalInput } from "@/components/shared/DecimalInput";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { SearchableSelect } from "@/components/shared/SearchableSelect";
import { CheckField, ErpInput, Field, FormSection, GhostButton, PageHeader, PrimaryButton } from "@/components/erp";
import { clearField, fieldErrorsFrom, formErrorFrom, type FieldErrors } from "@/lib/api-errors";
import {
  ACCOUNT_FIELDS,
  PAYROLL_APP,
  SETTINGS_RES_MODEL,
  decimalText,
  getOptions,
  getSettings,
  refreshChatter,
  settingsProblems,
  setupAccounts,
  updateSettings,
  type AccountField,
  type PayrollSettings,
  type SettingsInput,
} from "@/lib/payroll";
import { queryKeys } from "@/lib/query-keys";
import { toast } from "@/lib/toast";
import { useAppPermissions } from "@/lib/use-app-permissions";
import { useUnsavedChanges } from "@/lib/use-unsaved-changes";

function FieldError({ message }: { message?: string }) {
  return message ? <p className="mt-1 text-xs text-destructive">{message}</p> : null;
}

interface FormState {
  ssnit_enabled: boolean;
  paye_enabled: boolean;
  ssnit_employee_rate: string;
  ssnit_employer_rate: string;
  ssnit_tier1_rate: string;
  ssnit_tier2_rate: string;
  ssnit_cap: string;
  journal_id: string;
  accounts: Record<AccountField, string>;
}

function fromSettings(s: PayrollSettings): FormState {
  return {
    ssnit_enabled: s.ssnit_enabled,
    paye_enabled: s.paye_enabled,
    ssnit_employee_rate: decimalText(s.ssnit_employee_rate),
    ssnit_employer_rate: decimalText(s.ssnit_employer_rate),
    ssnit_tier1_rate: decimalText(s.ssnit_tier1_rate),
    ssnit_tier2_rate: decimalText(s.ssnit_tier2_rate),
    ssnit_cap: decimalText(s.ssnit_cap),
    journal_id: s.journal?.id ?? "",
    accounts: Object.fromEntries(ACCOUNT_FIELDS.map((f) => [f.key, s[f.key]?.id ?? ""])) as Record<AccountField, string>,
  };
}

function toInput(f: FormState): SettingsInput {
  const acc = (k: AccountField) => f.accounts[k] || null;
  return {
    ssnit_enabled: f.ssnit_enabled,
    paye_enabled: f.paye_enabled,
    ssnit_employee_rate: f.ssnit_employee_rate.trim(),
    ssnit_employer_rate: f.ssnit_employer_rate.trim(),
    ssnit_tier1_rate: f.ssnit_tier1_rate.trim(),
    ssnit_tier2_rate: f.ssnit_tier2_rate.trim(),
    ssnit_cap: f.ssnit_cap.trim() || null,
    journal_id: f.journal_id || null,
    salaries_expense_account_id: acc("salaries_expense_account"),
    employer_ssnit_expense_account_id: acc("employer_ssnit_expense_account"),
    paye_payable_account_id: acc("paye_payable_account"),
    tier1_payable_account_id: acc("tier1_payable_account"),
    tier2_payable_account_id: acc("tier2_payable_account"),
    deductions_payable_account_id: acc("deductions_payable_account"),
    net_payable_account_id: acc("net_payable_account"),
  };
}

function SettingsInner() {
  const { data, error } = useQuery({ queryKey: queryKeys.payroll.settings(), queryFn: getSettings });
  if (error && !data) {
    return <div className="p-6 text-sm text-destructive">{formErrorFrom(error, "Couldn't load the payroll settings.")}</div>;
  }
  if (!data) {
    return (
      <div className="p-6">
        <div className="h-8 w-64 animate-pulse rounded bg-muted/40" />
      </div>
    );
  }
  return <SettingsFields key={data.id} initial={data} />;
}

function SettingsFields({ initial }: { initial: PayrollSettings }) {
  const queryClient = useQueryClient();
  const readOnly = !useAppPermissions(PAYROLL_APP).has("configure");

  const [saved, setSaved] = useState(initial);
  const [baseline, setBaseline] = useState(() => fromSettings(initial));
  const [form, setForm] = useState(baseline);
  const [errors, setErrors] = useState<FieldErrors>({});
  const [formError, setFormError] = useState<string | null>(null);

  const { data: options } = useQuery({ queryKey: queryKeys.payroll.options(), queryFn: getOptions });
  const accountOptions = useMemo(
    () => [
      { value: "", label: "Not set" },
      ...(options?.accounts ?? []).map((a) => ({ value: a.id, label: `${a.code} ${a.name}` })),
    ],
    [options],
  );
  // Only general journals are offered; one saved before that rule (a bank
  // journal, say) still shows, so the form says what is set.
  const journalOptions = useMemo(() => {
    const offered = (options?.journals ?? []).map((j) => ({ value: j.id, label: `${j.name} (${j.code})` }));
    const current = saved.journal;
    if (current && !offered.some((o) => o.value === current.id)) {
      offered.push({ value: current.id, label: current.name });
    }
    return [{ value: "", label: "Not set" }, ...offered];
  }, [options, saved.journal]);

  const dirty = JSON.stringify(form) !== JSON.stringify(baseline);

  const accept = (next: PayrollSettings, message: string) => {
    setErrors({});
    setFormError(null);
    setSaved(next);
    const fresh = fromSettings(next);
    setBaseline(fresh);
    setForm(fresh);
    queryClient.setQueryData(queryKeys.payroll.settings(), next);
    queryClient.invalidateQueries({ queryKey: queryKeys.payroll.options() });
    queryClient.invalidateQueries({ queryKey: queryKeys.payroll.runs.all() });
    refreshChatter(SETTINGS_RES_MODEL, next.id);
    toast(message);
  };

  const mutation = useMutation({
    mutationFn: () => updateSettings(toInput(form)),
    onSuccess: (next) => accept(next, "Saved"),
    onError: (err) => {
      setErrors(fieldErrorsFrom(err));
      setFormError(formErrorFrom(err, "Couldn't save the payroll settings."));
    },
  });

  const setup = useMutation({
    mutationFn: setupAccounts,
    onSuccess: (next) => accept(next, "Payroll accounts set up"),
    onError: (err) => setFormError(formErrorFrom(err, "Couldn't set up the payroll accounts.")),
  });

  const { guard, dialog } = useUnsavedChanges(dirty && !mutation.isPending);

  const set = <K extends keyof FormState>(key: K, value: FormState[K]) => {
    setForm((f) => ({ ...f, [key]: value }));
    setErrors((e) => clearField(e, key));
  };
  const rate = (key: "ssnit_employee_rate" | "ssnit_employer_rate" | "ssnit_tier1_rate" | "ssnit_tier2_rate") => (
    <ErpInput
      inputMode="decimal"
      value={form[key]}
      disabled={readOnly}
      onChange={(e) => {
        set(key, sanitizeDecimalInput(e.target.value, { decimalPlaces: 2 }));
        setErrors((x) => clearField(x, "ssnit_tier2_rate"));
      }}
    />
  );

  const submit = (e: React.FormEvent) => {
    e.preventDefault();
    if (readOnly) return;
    const problems = settingsProblems(form);
    setErrors(problems);
    setFormError(null);
    if (Object.keys(problems).length === 0) mutation.mutate();
  };

  const discard = () =>
    guard(() => {
      setForm(baseline);
      setErrors({});
      setFormError(null);
    });

  return (
    <form onSubmit={submit} className="flex h-full flex-col">
      <PageHeader
        crumbs={[{ label: "Employees", href: "/hr" }]}
        title="Payroll settings"
        actions={
          !readOnly ? (
            <div className="flex flex-wrap items-center gap-2">
              {saved.missing.length > 0 && (
                <GhostButton
                  onClick={() => setup.mutate()}
                  disabled={setup.isPending || dirty}
                  title={dirty ? "Save or discard your changes first" : undefined}
                >
                  {setup.isPending ? "Setting up…" : "Set up payroll accounts"}
                </GhostButton>
              )}
              <GhostButton onClick={discard} disabled={!dirty} title={!dirty ? "Nothing has changed yet" : undefined}>
                Discard
              </GhostButton>
              <PrimaryButton
                type="submit"
                disabled={mutation.isPending || !dirty}
                title={!dirty ? "Nothing has changed yet" : undefined}
              >
                {mutation.isPending ? "Saving…" : "Save changes"}
              </PrimaryButton>
            </div>
          ) : undefined
        }
      />
      <div className="flex-1 overflow-y-auto">
        {formError && (
          <div role="alert" className="mx-6 mt-6 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
            {formError}
          </div>
        )}
        {saved.missing.length > 0 && (
          <div
            role="status"
            className="mx-6 mt-6 rounded-lg border border-amber-500/30 bg-amber-500/5 px-4 py-3 text-sm text-amber-800 dark:text-amber-300"
          >
            <p className="font-medium">Pay runs can&apos;t be posted until these are set:</p>
            <p className="mt-1">{saved.missing.join(", ")}.</p>
            {!readOnly && (
              <p className="mt-1 text-xs">
                &quot;Set up payroll accounts&quot; fills them with the usual accounts, adding any your chart
                lacks.
              </p>
            )}
          </div>
        )}
        <FormSection heading="Statutory deductions" columns={2}>
          <CheckField
            label="SSNIT"
            help="Social security contributions. Switch off for a company outside Ghana."
            checked={form.ssnit_enabled}
            disabled={readOnly}
            onChange={(v) => set("ssnit_enabled", v)}
          />
          <CheckField
            label="PAYE"
            help="Income tax deducted from pay, worked out from the tax bands."
            checked={form.paye_enabled}
            disabled={readOnly}
            onChange={(v) => set("paye_enabled", v)}
          />
        </FormSection>
        <FormSection heading="SSNIT rates (% of basic salary)" columns={2}>
          <Field label="Employee rate (%)" required help="Deducted from pay. 5.5% in Ghana.">
            {rate("ssnit_employee_rate")}
            <FieldError message={errors.ssnit_employee_rate} />
          </Field>
          <Field label="Employer rate (%)" required help="Paid by the employer on top. 13% in Ghana.">
            {rate("ssnit_employer_rate")}
            <FieldError message={errors.ssnit_employer_rate} />
          </Field>
          <Field label="Tier 1 rate (%)" required help="Paid to SSNIT. 13.5% in Ghana.">
            {rate("ssnit_tier1_rate")}
            <FieldError message={errors.ssnit_tier1_rate} />
          </Field>
          <Field
            label="Tier 2 rate (%)"
            required
            help="Paid to the Tier 2 trustee. 5% in Ghana. Tier 1 and Tier 2 add up to the two rates above."
          >
            {rate("ssnit_tier2_rate")}
            <FieldError message={errors.ssnit_tier2_rate} />
          </Field>
          <Field
            label="Monthly cap on insurable earnings"
            help="SSNIT is worked out on basic salary up to this amount. Leave blank for no cap."
          >
            <ErpInput
              inputMode="decimal"
              value={form.ssnit_cap}
              disabled={readOnly}
              onChange={(e) => set("ssnit_cap", sanitizeDecimalInput(e.target.value, { decimalPlaces: 2 }))}
            />
            <FieldError message={errors.ssnit_cap} />
          </Field>
        </FormSection>
        <FormSection heading="Accounting" columns={2}>
          <Field label="Payroll journal" htmlFor="pay-journal" help="Where each pay run's entry is posted.">
            <SearchableSelect
              id="pay-journal"
              value={form.journal_id}
              onChange={(v) => set("journal_id", v)}
              options={journalOptions}
              placeholder="Not set"
              searchPlaceholder="Search journals…"
              disabled={readOnly}
            />
            <FieldError message={errors.journal_id} />
          </Field>
          {ACCOUNT_FIELDS.map((f) => (
            <Field key={f.key} label={f.label} htmlFor={`pay-${f.key}`} help={f.help}>
              <SearchableSelect
                id={`pay-${f.key}`}
                value={form.accounts[f.key]}
                onChange={(v) => {
                  setForm((x) => ({ ...x, accounts: { ...x.accounts, [f.key]: v } }));
                  setErrors((e) => clearField(e, `${f.key}_id`));
                }}
                options={accountOptions}
                placeholder="Not set"
                searchPlaceholder="Search accounts…"
                disabled={readOnly}
              />
              <FieldError message={errors[`${f.key}_id`]} />
            </Field>
          ))}
        </FormSection>
        <div className="border-t border-border px-6 py-5">
          <Chatter resModel={SETTINGS_RES_MODEL} resId={saved.id} />
        </div>
      </div>
      {dialog}
    </form>
  );
}

export function PayrollSettingsForm() {
  return (
    <PermissionGate appId={PAYROLL_APP} action="read" fallback={<AccessDenied />}>
      <SettingsInner />
    </PermissionGate>
  );
}
