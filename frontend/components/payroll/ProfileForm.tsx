"use client";

/**
 * An employee's pay profile (`/payroll/profiles/new`, `/payroll/profiles/[id]`):
 * basic monthly salary, TIN or Ghana Card number, SSNIT number, how they are
 * paid, exemptions, on the payroll or not, and their allowances and
 * deductions. Saved whole (the lines replace the old ones), with one audit
 * entry listing every change. Changing a profile never touches a posted
 * run: its payslips are frozen copies.
 *
 * Readers see the values; `create` adds, `update` edits, `delete` removes a
 * profile whose employee has no payslips.
 */

import { useState } from "react";
import { useParams, useRouter } from "next/navigation";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Plus, Trash2 } from "lucide-react";

import { AccessDenied } from "@/components/shared/AccessDenied";
import { Chatter } from "@/components/shared/Chatter/Chatter";
import { ConfirmDialog } from "@/components/shared/ConfirmDialog";
import { sanitizeDecimalInput } from "@/components/shared/DecimalInput";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { RecordNotFound } from "@/components/shared/RecordNotFound";
import {
  CheckField,
  ErpInput,
  ErpSelect,
  Field,
  FormSection,
  GhostButton,
  PageHeader,
  PrimaryButton,
} from "@/components/erp";
import { EmployeeCombobox, type EmployeePick } from "@/components/payroll/EmployeeCombobox";
import { clearField, fieldErrorsFrom, formErrorFrom, isNotFound, type FieldErrors } from "@/lib/api-errors";
import {
  AMOUNT_TYPE_LABELS,
  PAYMENT_METHODS,
  PAYMENT_METHOD_LABELS,
  PAYROLL_APP,
  PAY_LIMITS,
  PROFILE_RES_MODEL,
  componentProblems,
  createProfile,
  decimalText,
  deleteProfile,
  fromMonthInput,
  getProfile,
  moneyProblem,
  paymentProblems,
  refreshChatter,
  toMonthInput,
  updateProfile,
  type AmountType,
  type ComponentInput,
  type ComponentKind,
  type PaymentMethod,
  type Profile,
  type ProfileInput,
} from "@/lib/payroll";
import { queryKeys } from "@/lib/query-keys";
import { toast } from "@/lib/toast";
import { useAppPermissions } from "@/lib/use-app-permissions";
import { useUnsavedChanges } from "@/lib/use-unsaved-changes";

function FieldError({ message }: { message?: string }) {
  return message ? <p className="mt-1 text-xs text-destructive">{message}</p> : null;
}

/** The form's own state: every input as typed. */
interface FormState {
  employee_id: string;
  basic_salary: string;
  tax_id: string;
  ssnit_number: string;
  payment_method: PaymentMethod;
  bank_name: string;
  bank_branch: string;
  bank_account_number: string;
  mobile_money_number: string;
  ssnit_exempt: boolean;
  paye_exempt: boolean;
  on_payroll: boolean;
  components: ComponentRow[];
}

interface ComponentRow {
  key: string;
  kind: ComponentKind;
  name: string;
  amount_type: AmountType;
  amount: string;
  taxable: boolean;
  before_tax: boolean;
  /** "YYYY-MM" or "". */
  start_month: string;
  end_month: string;
}

let rowSeq = 0;
const newKey = () => `row-${++rowSeq}`;

function fromProfile(p: Profile | null): FormState {
  return {
    employee_id: p?.employee.id ?? "",
    basic_salary: p ? decimalText(p.basic_salary) : "",
    tax_id: p?.tax_id ?? "",
    ssnit_number: p?.ssnit_number ?? "",
    payment_method: p?.payment_method ?? "bank",
    bank_name: p?.bank_name ?? "",
    bank_branch: p?.bank_branch ?? "",
    bank_account_number: p?.bank_account_number ?? "",
    mobile_money_number: p?.mobile_money_number ?? "",
    ssnit_exempt: p?.ssnit_exempt ?? false,
    paye_exempt: p?.paye_exempt ?? false,
    on_payroll: p?.on_payroll ?? true,
    components: (p?.components ?? []).map((c) => ({
      key: newKey(),
      kind: c.kind,
      name: c.name,
      amount_type: c.amount_type,
      amount: decimalText(c.amount),
      taxable: c.taxable,
      before_tax: c.before_tax,
      start_month: toMonthInput(c.start_month),
      end_month: toMonthInput(c.end_month),
    })),
  };
}

/** What the API receives: text trimmed, blanks as null, months as the 1st. */
export function toProfileInput(form: FormState): ProfileInput {
  const text = (s: string) => s.trim() || null;
  return {
    basic_salary: form.basic_salary.trim(),
    tax_id: text(form.tax_id),
    ssnit_number: text(form.ssnit_number),
    payment_method: form.payment_method,
    bank_name: text(form.bank_name),
    bank_branch: text(form.bank_branch),
    bank_account_number: text(form.bank_account_number),
    mobile_money_number: text(form.mobile_money_number),
    ssnit_exempt: form.ssnit_exempt,
    paye_exempt: form.paye_exempt,
    on_payroll: form.on_payroll,
    components: form.components.map(
      (c): ComponentInput => ({
        kind: c.kind,
        name: c.name.trim(),
        amount_type: c.amount_type,
        amount: c.amount.trim(),
        taxable: c.kind === "allowance" ? c.taxable : false,
        before_tax: c.kind === "deduction" ? c.before_tax : false,
        start_month: fromMonthInput(c.start_month),
        end_month: fromMonthInput(c.end_month),
      }),
    ),
  };
}

function sameForm(a: FormState, b: FormState): boolean {
  // Row keys are React's, not the profile's: leave them out of the comparison.
  const strip = (f: FormState) =>
    JSON.stringify({ ...f, components: f.components.map((c) => ({ ...c, key: undefined })) });
  return strip(a) === strip(b);
}

function ProfileInner() {
  const params = useParams<{ id?: string }>();
  const id = params.id;
  const { data, error, isLoading } = useQuery({
    queryKey: queryKeys.payroll.profiles.detail(id ?? "new"),
    queryFn: () => getProfile(id as string),
    enabled: Boolean(id),
    retry: (count, err) => !isNotFound(err) && count < 2,
  });
  if (!id) return <ProfileFields key="new" initial={null} />;
  if (isNotFound(error)) {
    return <RecordNotFound listHref="/payroll/profiles" listLabel="Pay profiles" what="pay profile" />;
  }
  if (error && !data) {
    return (
      <div className="m-6 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
        {formErrorFrom(error, "Couldn't load the pay profile.")}
      </div>
    );
  }
  if (isLoading || !data) {
    return (
      <div className="p-6">
        <div className="h-8 w-64 animate-pulse rounded bg-muted/40" />
      </div>
    );
  }
  return <ProfileFields key={data.id} initial={data} />;
}

function ProfileFields({ initial }: { initial: Profile | null }) {
  const router = useRouter();
  const queryClient = useQueryClient();
  const perms = useAppPermissions(PAYROLL_APP);
  const isNew = initial === null;
  const readOnly = isNew ? !perms.canCreate : !perms.canUpdate;

  const [saved, setSaved] = useState<Profile | null>(initial);
  const [baseline, setBaseline] = useState(() => fromProfile(initial));
  const [form, setForm] = useState(baseline);
  const [errors, setErrors] = useState<FieldErrors>({});
  const [formError, setFormError] = useState<string | null>(null);
  const [deleteOpen, setDeleteOpen] = useState(false);

  // Only the new-profile form picks an employee; the form keeps the id.
  const [employee, setEmployee] = useState<EmployeePick | null>(null);

  const dirty = !sameForm(form, baseline);
  const set = <K extends keyof FormState>(key: K, value: FormState[K]) => {
    setForm((f) => ({ ...f, [key]: value }));
    setErrors((e) => clearField(e, key));
  };
  const setRow = (index: number, patch: Partial<ComponentRow>) => {
    setForm((f) => ({
      ...f,
      components: f.components.map((c, i) => (i === index ? { ...c, ...patch } : c)),
    }));
    setErrors((e) => {
      let next = e;
      for (const k of Object.keys(patch)) next = clearField(next, `components.${index}.${k}`);
      return next;
    });
  };
  const addRow = (kind: ComponentKind) =>
    setForm((f) => ({
      ...f,
      components: [
        ...f.components,
        {
          key: newKey(),
          kind,
          name: "",
          amount_type: "fixed",
          amount: "",
          taxable: true,
          before_tax: false,
          start_month: "",
          end_month: "",
        },
      ],
    }));
  // Removing a row shifts the indexes the errors are keyed by: drop the
  // line errors and let the next save re-check.
  const removeRow = (index: number) => {
    setForm((f) => ({ ...f, components: f.components.filter((_, i) => i !== index) }));
    setErrors((e) => Object.fromEntries(Object.entries(e).filter(([k]) => !k.startsWith("components."))));
  };

  const mutation = useMutation({
    mutationFn: () => {
      const body = toProfileInput(form);
      return isNew ? createProfile({ ...body, employee_id: form.employee_id }) : updateProfile(saved!.id, body);
    },
    onSuccess: (next) => {
      setErrors({});
      setFormError(null);
      queryClient.setQueryData(queryKeys.payroll.profiles.detail(next.id), next);
      queryClient.invalidateQueries({ queryKey: queryKeys.payroll.profiles.all() });
      queryClient.invalidateQueries({ queryKey: queryKeys.payroll.runs.all() });
      if (isNew) {
        toast("Pay profile created");
        const fresh = fromProfile(next);
        setBaseline(fresh);
        setForm(fresh);
        router.replace(`/payroll/profiles/${next.id}`);
        return;
      }
      toast("Saved");
      setSaved(next);
      const fresh = fromProfile(next);
      setBaseline(fresh);
      setForm(fresh);
      refreshChatter(PROFILE_RES_MODEL, next.id);
    },
    onError: (err) => {
      setErrors(fieldErrorsFrom(err));
      setFormError(formErrorFrom(err, "Couldn't save the pay profile."));
    },
  });

  const remove = useMutation({
    mutationFn: () => deleteProfile(saved!.id),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: queryKeys.payroll.profiles.all() });
      toast("Pay profile deleted");
      router.push("/payroll/profiles");
    },
  });

  const { guard, dialog } = useUnsavedChanges(dirty && !mutation.isPending);

  const validate = (): boolean => {
    const next: FieldErrors = {};
    if (isNew && !form.employee_id) next.employee_id = "Employee is required.";
    const basic = moneyProblem("Basic salary", form.basic_salary);
    if (basic) next.basic_salary = basic;
    Object.assign(next, paymentProblems(form));
    if (form.components.length > PAY_LIMITS.components) {
      next.components = `At most ${PAY_LIMITS.components} allowances and deductions.`;
    }
    Object.assign(next, componentProblems(toProfileInput(form).components));
    setErrors(next);
    setFormError(null);
    return Object.keys(next).length === 0;
  };

  const submit = (e: React.FormEvent) => {
    e.preventDefault();
    if (readOnly || !validate()) return;
    mutation.mutate();
  };

  const discard = () =>
    guard(() => {
      setForm(baseline);
      setErrors({});
      setFormError(null);
    });

  const title = isNew ? "New pay profile" : saved!.employee.name;
  const rows = form.components;

  return (
    <form onSubmit={submit} className="flex h-full flex-col">
      <PageHeader
        crumbs={[
          { label: "Employees", href: "/hr" },
          { label: "Pay profiles", href: "/payroll/profiles" },
        ]}
        title={title}
        actions={
          <div className="flex flex-wrap items-center gap-2">
            {!isNew && perms.canDelete && (
              <GhostButton onClick={() => setDeleteOpen(true)}>Delete</GhostButton>
            )}
            {!readOnly && (
              <>
                <GhostButton
                  onClick={isNew ? () => guard(() => router.push("/payroll/profiles")) : discard}
                  disabled={!isNew && !dirty}
                  title={!isNew && !dirty ? "Nothing has changed yet" : undefined}
                >
                  {isNew ? "Cancel" : "Discard"}
                </GhostButton>
                <PrimaryButton
                  type="submit"
                  disabled={mutation.isPending || (!isNew && !dirty)}
                  title={!isNew && !dirty ? "Nothing has changed yet" : undefined}
                >
                  {mutation.isPending ? "Saving…" : isNew ? "Create" : "Save changes"}
                </PrimaryButton>
              </>
            )}
          </div>
        }
      />
      <div className="flex-1 overflow-y-auto">
        {formError && (
          <div role="alert" className="mx-6 mt-6 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
            {formError}
          </div>
        )}
        <FormSection heading="Employee and salary" columns={2}>
          {isNew ? (
            <Field label="Employee" required htmlFor="pay-employee" help="Employees who have no pay profile yet.">
              <EmployeeCombobox
                inputId="pay-employee"
                value={employee}
                onChange={(e) => {
                  setEmployee(e);
                  set("employee_id", e?.id ?? "");
                }}
                disabled={readOnly}
              />
              <FieldError message={errors.employee_id} />
            </Field>
          ) : (
            <Field label="Employee">
              <a href={`/hr/employees/${saved!.employee.id}`} className="pt-2 text-sm text-primary hover:underline">
                {saved!.employee.name}
              </a>
              <span className="text-xs text-muted-foreground">
                {[saved!.employee_number, saved!.department, saved!.job_title].filter(Boolean).join(" · ")}
                {!saved!.employee_active && " · inactive: left out of pay runs"}
              </span>
            </Field>
          )}
          <Field label="Basic monthly salary" required>
            <ErpInput
              inputMode="decimal"
              value={form.basic_salary}
              disabled={readOnly}
              onChange={(e) => set("basic_salary", sanitizeDecimalInput(e.target.value, { decimalPlaces: 2 }))}
            />
            <FieldError message={errors.basic_salary} />
          </Field>
          <Field label="TIN / Ghana Card number">
            <ErpInput
              maxLength={PAY_LIMITS.taxId}
              value={form.tax_id}
              disabled={readOnly}
              onChange={(e) => set("tax_id", e.target.value)}
            />
            <FieldError message={errors.tax_id} />
          </Field>
          <Field label="SSNIT number">
            <ErpInput
              maxLength={PAY_LIMITS.ssnitNumber}
              value={form.ssnit_number}
              disabled={readOnly}
              onChange={(e) => set("ssnit_number", e.target.value)}
            />
            <FieldError message={errors.ssnit_number} />
          </Field>
          <CheckField
            label="On the payroll"
            help="Pay runs pay everyone on the payroll whose employee record isn't inactive."
            checked={form.on_payroll}
            disabled={readOnly}
            onChange={(v) => set("on_payroll", v)}
          />
          <div className="flex flex-col gap-3">
            <CheckField
              label="SSNIT exempt"
              help="No SSNIT is deducted or paid by the employer (e.g. a pensioner)."
              checked={form.ssnit_exempt}
              disabled={readOnly}
              onChange={(v) => set("ssnit_exempt", v)}
            />
            <CheckField
              label="PAYE exempt"
              help="No PAYE is deducted."
              checked={form.paye_exempt}
              disabled={readOnly}
              onChange={(v) => set("paye_exempt", v)}
            />
          </div>
        </FormSection>

        <FormSection heading="Payment" columns={2}>
          <Field label="Paid by" required>
            <ErpSelect
              value={form.payment_method}
              disabled={readOnly}
              onChange={(e) => {
                set("payment_method", e.target.value as PaymentMethod);
                setErrors((x) => clearField(clearField(clearField(x, "bank_name"), "bank_account_number"), "mobile_money_number"));
              }}
            >
              {PAYMENT_METHODS.map((m) => (
                <option key={m} value={m}>
                  {PAYMENT_METHOD_LABELS[m]}
                </option>
              ))}
            </ErpSelect>
          </Field>
          {form.payment_method === "bank" && (
            <>
              <Field label="Bank" required>
                <ErpInput
                  maxLength={PAY_LIMITS.bankName}
                  value={form.bank_name}
                  disabled={readOnly}
                  onChange={(e) => set("bank_name", e.target.value)}
                />
                <FieldError message={errors.bank_name} />
              </Field>
              <Field label="Branch">
                <ErpInput
                  maxLength={PAY_LIMITS.bankBranch}
                  value={form.bank_branch}
                  disabled={readOnly}
                  onChange={(e) => set("bank_branch", e.target.value)}
                />
                <FieldError message={errors.bank_branch} />
              </Field>
              <Field label="Account number" required>
                <ErpInput
                  maxLength={PAY_LIMITS.bankAccount}
                  value={form.bank_account_number}
                  disabled={readOnly}
                  onChange={(e) => set("bank_account_number", e.target.value)}
                />
                <FieldError message={errors.bank_account_number} />
              </Field>
            </>
          )}
          {form.payment_method === "mobile_money" && (
            <Field label="Mobile money number" required>
              <ErpInput
                inputMode="tel"
                maxLength={PAY_LIMITS.mobileMoney}
                value={form.mobile_money_number}
                disabled={readOnly}
                onChange={(e) => set("mobile_money_number", e.target.value)}
              />
              <FieldError message={errors.mobile_money_number} />
            </Field>
          )}
        </FormSection>

        <FormSection heading="Allowances and deductions" columns={1}>
          <p className="text-[13px] text-muted-foreground">
            A percentage is of the basic salary. Leave the months blank for every month. Taxable allowances count
            in taxable income; deductions taken before tax lower it.
          </p>
          <FieldError message={errors.components} />
          <div className="overflow-x-auto">
            <table className="w-full min-w-[900px] text-sm">
              <thead>
                <tr className="text-left text-xs text-muted-foreground">
                  <th className="py-1 pr-2 font-medium">Type</th>
                  <th className="py-1 pr-2 font-medium">Name</th>
                  <th className="py-1 pr-2 font-medium">Amount</th>
                  <th className="py-1 pr-2 font-medium">Value</th>
                  <th className="py-1 pr-2 font-medium">Tax</th>
                  <th className="py-1 pr-2 font-medium">From month</th>
                  <th className="py-1 pr-2 font-medium">To month</th>
                  <th className="py-1">
                    <span className="sr-only">Remove</span>
                  </th>
                </tr>
              </thead>
              <tbody>
                {rows.map((row, i) => (
                  <tr key={row.key} className="align-top" data-testid={`component-${i}`}>
                    <td className="py-1 pr-2">
                      <ErpSelect
                        aria-label={`Line ${i + 1} type`}
                        value={row.kind}
                        disabled={readOnly}
                        onChange={(e) => setRow(i, { kind: e.target.value as ComponentKind })}
                      >
                        <option value="allowance">Allowance</option>
                        <option value="deduction">Deduction</option>
                      </ErpSelect>
                    </td>
                    <td className="py-1 pr-2">
                      <ErpInput
                        aria-label={`Line ${i + 1} name`}
                        maxLength={PAY_LIMITS.componentName}
                        value={row.name}
                        disabled={readOnly}
                        onChange={(e) => setRow(i, { name: e.target.value })}
                      />
                      <FieldError message={errors[`components.${i}.name`]} />
                    </td>
                    <td className="py-1 pr-2">
                      <ErpSelect
                        aria-label={`Line ${i + 1} amount type`}
                        value={row.amount_type}
                        disabled={readOnly}
                        onChange={(e) => {
                          setRow(i, { amount_type: e.target.value as AmountType });
                          setErrors((x) => clearField(x, `components.${i}.amount`));
                        }}
                      >
                        {(Object.keys(AMOUNT_TYPE_LABELS) as AmountType[]).map((t) => (
                          <option key={t} value={t}>
                            {AMOUNT_TYPE_LABELS[t]}
                          </option>
                        ))}
                      </ErpSelect>
                    </td>
                    <td className="w-32 py-1 pr-2">
                      <ErpInput
                        aria-label={`Line ${i + 1} ${row.amount_type === "percent" ? "percentage" : "amount"}`}
                        inputMode="decimal"
                        value={row.amount}
                        disabled={readOnly}
                        onChange={(e) => setRow(i, { amount: sanitizeDecimalInput(e.target.value, { decimalPlaces: 2 }) })}
                      />
                      <FieldError message={errors[`components.${i}.amount`]} />
                    </td>
                    <td className="py-1 pr-2 pt-2.5">
                      {row.kind === "allowance" ? (
                        <label className="flex items-center gap-2 whitespace-nowrap text-[13px]">
                          <input
                            type="checkbox"
                            checked={row.taxable}
                            disabled={readOnly}
                            onChange={(e) => setRow(i, { taxable: e.target.checked })}
                            className="size-4"
                          />
                          Taxable
                        </label>
                      ) : (
                        <label className="flex items-center gap-2 whitespace-nowrap text-[13px]">
                          <input
                            type="checkbox"
                            checked={row.before_tax}
                            disabled={readOnly}
                            onChange={(e) => setRow(i, { before_tax: e.target.checked })}
                            className="size-4"
                          />
                          Before tax
                        </label>
                      )}
                    </td>
                    <td className="py-1 pr-2">
                      <ErpInput
                        type="month"
                        aria-label={`Line ${i + 1} from month`}
                        value={row.start_month}
                        disabled={readOnly}
                        onChange={(e) => setRow(i, { start_month: e.target.value })}
                      />
                      <FieldError message={errors[`components.${i}.start_month`]} />
                    </td>
                    <td className="py-1 pr-2">
                      <ErpInput
                        type="month"
                        aria-label={`Line ${i + 1} to month`}
                        value={row.end_month}
                        disabled={readOnly}
                        onChange={(e) => setRow(i, { end_month: e.target.value })}
                      />
                      <FieldError message={errors[`components.${i}.end_month`]} />
                    </td>
                    <td className="py-1 pt-2">
                      {!readOnly && (
                        <button
                          type="button"
                          aria-label={`Remove line ${i + 1}`}
                          onClick={() => removeRow(i)}
                          className="rounded p-1 text-muted-foreground hover:bg-muted hover:text-foreground"
                        >
                          <Trash2 className="size-4" aria-hidden="true" />
                        </button>
                      )}
                    </td>
                  </tr>
                ))}
                {rows.length === 0 && (
                  <tr>
                    <td colSpan={8} className="py-3 text-muted-foreground">
                      No allowances or deductions.
                    </td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>
          {!readOnly && (
            <div className="flex gap-2">
              <GhostButton onClick={() => addRow("allowance")} disabled={rows.length >= PAY_LIMITS.components}>
                <Plus className="size-3.5" aria-hidden="true" />
                Add allowance
              </GhostButton>
              <GhostButton onClick={() => addRow("deduction")} disabled={rows.length >= PAY_LIMITS.components}>
                <Plus className="size-3.5" aria-hidden="true" />
                Add deduction
              </GhostButton>
            </div>
          )}
        </FormSection>

        {!isNew && (
          <div className="border-t border-border px-6 py-5">
            <Chatter resModel={PROFILE_RES_MODEL} resId={saved!.id} />
          </div>
        )}
      </div>
      {!isNew && (
        <ConfirmDialog
          open={deleteOpen}
          title={`Delete ${saved!.employee.name}'s pay profile?`}
          message="The salary, payment details and allowances are removed for good. A profile whose employee has payslips can't be deleted: take them off the payroll instead."
          confirmLabel="Delete permanently"
          destructive
          pending={remove.isPending}
          error={remove.error ?? undefined}
          onConfirm={() => remove.mutate()}
          onCancel={() => {
            remove.reset();
            setDeleteOpen(false);
          }}
        />
      )}
      {dialog}
    </form>
  );
}

export function ProfileForm() {
  return (
    <PermissionGate appId={PAYROLL_APP} action="read" fallback={<AccessDenied />}>
      <ProfileInner />
    </PermissionGate>
  );
}
