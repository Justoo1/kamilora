"use client";

/**
 * Fees settings: the sales journal bills are raised in, the journals a
 * payment may be recorded in (cash, bank, mobile money: journals set up in
 * Accounting), how many days after a term starts its bills fall due, and the
 * automatic reminder schedule. Readers see the values; `configure` edits
 * them. Whether the three fee emails go at all is switched on Settings →
 * Technical → Email Configuration, shown here read-only.
 */

import { useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { AccessDenied } from "@/components/shared/AccessDenied";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { SearchableSelect } from "@/components/shared/SearchableSelect";
import {
  CheckField,
  ErpInput,
  Field,
  FormSection,
  GhostButton,
  PageHeader,
  PrimaryButton,
  StatusPill,
} from "@/components/erp";
import {
  clearField,
  fieldErrorsFrom,
  formErrorFrom,
  type FieldErrors,
} from "@/lib/api-errors";
import {
  FEE_LIMITS,
  fetchJournalOptions,
  getSettings,
  updateSettings,
  type FeeSettings,
} from "@/lib/fees";
import { queryKeys } from "@/lib/query-keys";
import { toast } from "@/lib/toast";
import { useAppPermissions } from "@/lib/use-app-permissions";
import { useUnsavedChanges } from "@/lib/use-unsaved-changes";

function FieldError({ message }: { message?: string }) {
  return message ? <p className="mt-1 text-xs text-destructive">{message}</p> : null;
}

interface Values {
  sales_journal_id: string;
  payment_journal_ids: string[];
  due_days: string;
  reminders_enabled: boolean;
  reminder_first_after_days: string;
  reminder_repeat_days: string;
  reminder_max_count: string;
}

function valuesFrom(s: FeeSettings): Values {
  return {
    sales_journal_id: s.sales_journal?.id ?? "",
    payment_journal_ids: s.payment_journals.map((j) => j.id),
    due_days: String(s.due_days),
    reminders_enabled: s.reminders_enabled,
    reminder_first_after_days: String(s.reminder_first_after_days),
    reminder_repeat_days: String(s.reminder_repeat_days),
    reminder_max_count: String(s.reminder_max_count),
  };
}

const key = (v: Values) =>
  JSON.stringify({ ...v, payment_journal_ids: [...v.payment_journal_ids].sort() });

/** A whole number in [min, max], or the reason it isn't. */
function wholeProblem(label: string, raw: string, min: number, max: number): string | null {
  if (!raw.trim()) return `${label} is required.`;
  const n = Number(raw);
  if (!Number.isInteger(n)) return `${label} must be a whole number.`;
  if (n < min) return `${label} must be at least ${min}.`;
  if (n > max) return `${label} must be ${max} or less.`;
  return null;
}

const digits = (raw: string) => raw.replace(/[^0-9]/g, "").slice(0, 3);

function SettingsInner() {
  const { data, error } = useQuery({
    queryKey: queryKeys.fees.settings(),
    queryFn: getSettings,
  });
  if (error && !data) {
    return (
      <div className="p-6 text-sm text-destructive">
        {formErrorFrom(error, "Couldn't load the fees settings.")}
      </div>
    );
  }
  if (!data) {
    return (
      <div className="p-6">
        <div className="h-8 w-64 animate-pulse rounded bg-muted/40" />
      </div>
    );
  }
  return <SettingsFields initial={data} />;
}

function SettingsFields({ initial }: { initial: FeeSettings }) {
  const queryClient = useQueryClient();
  const canConfigure = useAppPermissions("fees").has("configure");
  const readOnly = !canConfigure;

  const [saved, setSaved] = useState(initial);
  const [values, setValues] = useState<Values>(() => valuesFrom(initial));
  const [errors, setErrors] = useState<FieldErrors>({});
  const [formError, setFormError] = useState<string | null>(null);

  const { data: salesJournals } = useQuery({
    queryKey: queryKeys.fees.journalOptions("sales"),
    queryFn: () => fetchJournalOptions("sales"),
  });
  const { data: paymentJournals } = useQuery({
    queryKey: queryKeys.fees.journalOptions("payment"),
    queryFn: () => fetchJournalOptions("payment"),
  });

  const salesOptions = useMemo(
    () => [
      { value: "", label: "No sales journal" },
      ...(salesJournals ?? []).map((j) => ({ value: j.id, label: `${j.name} (${j.code})` })),
    ],
    [salesJournals],
  );
  /** Offered journals, plus any saved one no longer listed (so it can be unticked). */
  const paymentChoices = useMemo(() => {
    const list = [...(paymentJournals ?? [])];
    for (const j of saved.payment_journals) if (!list.some((x) => x.id === j.id)) list.push(j);
    return list;
  }, [paymentJournals, saved.payment_journals]);

  const dirty = key(values) !== key(valuesFrom(saved));

  const mutation = useMutation({
    mutationFn: () =>
      updateSettings({
        sales_journal_id: values.sales_journal_id || null,
        payment_journal_ids: values.payment_journal_ids,
        due_days: Number(values.due_days),
        reminders_enabled: values.reminders_enabled,
        reminder_first_after_days: Number(values.reminder_first_after_days),
        reminder_repeat_days: Number(values.reminder_repeat_days),
        reminder_max_count: Number(values.reminder_max_count),
      }),
    onSuccess: (next) => {
      setErrors({});
      setFormError(null);
      toast("Saved");
      setSaved(next);
      setValues(valuesFrom(next));
      queryClient.setQueryData(queryKeys.fees.settings(), next);
      queryClient.invalidateQueries({ queryKey: queryKeys.fees.paymentJournals() });
    },
    onError: (err) => {
      setErrors(fieldErrorsFrom(err));
      setFormError(formErrorFrom(err, "Couldn't save the fees settings."));
    },
  });

  const { guard, dialog } = useUnsavedChanges(dirty && !mutation.isPending);

  const validate = (): boolean => {
    const next: FieldErrors = {};
    const due = wholeProblem("Days to due date", values.due_days, 0, FEE_LIMITS.dueDays);
    if (due) next.due_days = due;
    const first = wholeProblem(
      "First reminder after",
      values.reminder_first_after_days,
      0,
      FEE_LIMITS.reminderDays,
    );
    if (first) next.reminder_first_after_days = first;
    const repeat = wholeProblem("Repeat every", values.reminder_repeat_days, 1, FEE_LIMITS.reminderDays);
    if (repeat) next.reminder_repeat_days = repeat;
    const max = wholeProblem("Most reminders per bill", values.reminder_max_count, 1, FEE_LIMITS.reminderMax);
    if (max) next.reminder_max_count = max;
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
      setValues(valuesFrom(saved));
      setErrors({});
      setFormError(null);
    });

  const set = <K extends keyof Values>(field: K, value: Values[K]) => {
    setValues((prev) => ({ ...prev, [field]: value }));
    setErrors((prev) => clearField(prev, field));
  };

  const toggleJournal = (id: string) =>
    set(
      "payment_journal_ids",
      values.payment_journal_ids.includes(id)
        ? values.payment_journal_ids.filter((x) => x !== id)
        : [...values.payment_journal_ids, id],
    );

  const emails = saved.emails;
  const emailRows: [string, boolean][] = [
    ["Bills to guardians (when a bill is posted)", emails.bills],
    ["Receipts to guardians (when a payment is recorded)", emails.receipts],
    ["Fee reminders", emails.reminders],
  ];

  return (
    <form onSubmit={submit} className="flex h-full flex-col">
      <PageHeader
        crumbs={[{ label: "Fees", href: "/fees" }]}
        title="Fees settings"
        actions={
          !readOnly ? (
            <div className="flex flex-wrap items-center gap-2">
              <GhostButton
                onClick={discard}
                disabled={!dirty}
                title={!dirty ? "Nothing has changed yet" : undefined}
              >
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
          <div className="mx-6 mt-6 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
            {formError}
          </div>
        )}
        <FormSection heading="Bills" columns={2}>
          <Field
            label="Sales journal"
            htmlFor="fees-sales-journal"
            help="Bills are customer invoices in this journal. It needs a default debit (receivable) account."
          >
            <SearchableSelect
              id="fees-sales-journal"
              value={values.sales_journal_id}
              onChange={(v) => set("sales_journal_id", v)}
              options={salesOptions}
              placeholder="No sales journal"
              searchPlaceholder="Search journals…"
              disabled={readOnly}
            />
            <FieldError message={errors.sales_journal_id} />
          </Field>
          <Field
            label="Days from term start to due date"
            required
            help="A term's bills fall due this many days after its first day (never before the day they are made)."
          >
            <ErpInput
              type="number"
              inputMode="numeric"
              min={0}
              max={FEE_LIMITS.dueDays}
              step={1}
              className="w-32"
              value={values.due_days}
              disabled={readOnly}
              onChange={(e) => set("due_days", digits(e.target.value))}
            />
            <FieldError message={errors.due_days} />
          </Field>
        </FormSection>

        <FormSection heading="Payments" columns={1}>
          <p className="text-[13px] text-muted-foreground">
            The journals a payment can be recorded in: cash, bank and mobile money accounts set up
            in Accounting as cash or bank journals with a default debit account.
          </p>
          {paymentChoices.length === 0 ? (
            <p className="text-[13px] text-muted-foreground">
              {paymentJournals === undefined
                ? "Loading journals…"
                : "No cash or bank journals yet. Ask your accountant to set them up in Accounting."}
            </p>
          ) : (
            <ul className="grid gap-2 sm:grid-cols-2 lg:grid-cols-3">
              {paymentChoices.map((j) => (
                <li key={j.id}>
                  <CheckField
                    label={`${j.name} (${j.code})`}
                    checked={values.payment_journal_ids.includes(j.id)}
                    disabled={readOnly}
                    onChange={() => toggleJournal(j.id)}
                  />
                </li>
              ))}
            </ul>
          )}
          <FieldError message={errors.payment_journal_ids} />
        </FormSection>

        <FormSection heading="Reminders" columns={2}>
          <CheckField
            className="md:col-span-2"
            label="Send fee reminders automatically"
            help="Each morning, guardians of students with overdue bills get an email listing them, on the schedule below."
            checked={values.reminders_enabled}
            disabled={readOnly}
            onChange={(v) => set("reminders_enabled", v)}
          />
          <Field label="First reminder after (days overdue)" required>
            <ErpInput
              type="number"
              inputMode="numeric"
              min={0}
              max={FEE_LIMITS.reminderDays}
              step={1}
              className="w-32"
              value={values.reminder_first_after_days}
              disabled={readOnly}
              onChange={(e) => set("reminder_first_after_days", digits(e.target.value))}
            />
            <FieldError message={errors.reminder_first_after_days} />
          </Field>
          <Field label="Then repeat every (days)" required>
            <ErpInput
              type="number"
              inputMode="numeric"
              min={1}
              max={FEE_LIMITS.reminderDays}
              step={1}
              className="w-32"
              value={values.reminder_repeat_days}
              disabled={readOnly}
              onChange={(e) => set("reminder_repeat_days", digits(e.target.value))}
            />
            <FieldError message={errors.reminder_repeat_days} />
          </Field>
          <Field
            label="At most this many reminders per bill"
            required
            help="Counts reminders sent by hand from the outstanding report too."
          >
            <ErpInput
              type="number"
              inputMode="numeric"
              min={1}
              max={FEE_LIMITS.reminderMax}
              step={1}
              className="w-32"
              value={values.reminder_max_count}
              disabled={readOnly}
              onChange={(e) => set("reminder_max_count", digits(e.target.value))}
            />
            <FieldError message={errors.reminder_max_count} />
          </Field>
        </FormSection>

        <FormSection heading="Emails" columns={1}>
          <p className="text-[13px] text-muted-foreground">
            Whether each fees email is sent at all is switched on Settings → Technical → Email
            Configuration. They are off until an administrator turns them on.
          </p>
          <ul className="space-y-1.5">
            {emailRows.map(([label, on]) => (
              <li key={label} className="flex items-center gap-2 text-[13px]">
                {on ? (
                  <StatusPill tone="good">On</StatusPill>
                ) : (
                  <StatusPill tone="neutral">Off</StatusPill>
                )}
                {label}
              </li>
            ))}
          </ul>
        </FormSection>
      </div>
      {dialog}
    </form>
  );
}

export function FeeSettingsForm() {
  return (
    <PermissionGate appId="fees" action="read" fallback={<AccessDenied />}>
      <SettingsInner />
    </PermissionGate>
  );
}
