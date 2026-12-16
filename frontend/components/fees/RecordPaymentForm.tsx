"use client";

/**
 * Record a payment (`/fees/payments/new`, `create`): money received for a
 * student, under one receipt.
 *
 * It pays the bills ticked, oldest due first, or, with none ticked, every
 * open bill of the student oldest due first; each part is an accounting
 * payment on that bill's invoice. The split is previewed as the amount is
 * typed. More than is owed is refused by the server, which says how much is
 * owed; the form warns before that.
 *
 * `?student_id=` preselects the student and `?bill_ids=a,b` the bills (the
 * bill page's and the student page's "Record payment").
 */

import { useMemo, useState } from "react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { AccessDenied } from "@/components/shared/AccessDenied";
import { DecimalInput } from "@/components/shared/DecimalInput";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { SearchableSelect } from "@/components/shared/SearchableSelect";
import {
  ErpInput,
  Field,
  FormSection,
  GhostButton,
  ListTable,
  PageHeader,
  PrimaryButton,
  Td,
  Th,
  Tr,
} from "@/components/erp";
import { useSettings } from "@/context/settings-context";
import { clearField, fieldErrorsFrom, formErrorFrom, type FieldErrors } from "@/lib/api-errors";
import {
  FEE_LIMITS,
  fetchPaymentJournals,
  formatMoney,
  fromCents,
  getStudentFees,
  listBills,
  oldestDueFirst,
  planAllocation,
  recordPayment,
  toCents,
} from "@/lib/fees";
import { todayIsoInZone } from "@/lib/format";
import { queryKeys } from "@/lib/query-keys";
import { toast } from "@/lib/toast";
import { useUnsavedChanges } from "@/lib/use-unsaved-changes";

import { ErrorBanner, FieldError, StudentPicker, type PickedStudent } from "./FeesShared";

function RecordPaymentInner() {
  const router = useRouter();
  const search = useSearchParams();
  const queryClient = useQueryClient();
  const { settings, formatDate } = useSettings();
  const today = todayIsoInZone(settings.timezone ?? "UTC");

  const presetStudent = search.get("student_id") ?? "";
  const presetBills = useMemo(
    () => (search.get("bill_ids") ?? "").split(",").map((s) => s.trim()).filter(Boolean),
    [search],
  );

  const [student, setStudent] = useState<PickedStudent | null>(null);
  const [studentTouched, setStudentTouched] = useState(false);
  const [date, setDate] = useState(today);
  const [journalId, setJournalId] = useState("");
  const [amount, setAmount] = useState("");
  const [reference, setReference] = useState("");
  const [payerName, setPayerName] = useState("");
  const [chosen, setChosen] = useState<Set<string> | null>(null);
  const [errors, setErrors] = useState<FieldErrors>({});
  const [formError, setFormError] = useState<string | null>(null);

  const { data: preset } = useQuery({
    queryKey: queryKeys.fees.students.detail(presetStudent),
    queryFn: () => getStudentFees(presetStudent),
    enabled: Boolean(presetStudent) && !studentTouched,
  });
  const picked = studentTouched ? student : (student ?? (preset ? preset.student : null));
  const studentId = picked?.id ?? "";

  const { data: summary } = useQuery({
    queryKey: queryKeys.fees.students.detail(studentId),
    queryFn: () => getStudentFees(studentId),
    enabled: Boolean(studentId),
  });
  const currency = summary?.currency;

  const billParams = { student_id: studentId, state: "open" as const, size: 100 };
  const { data: billsPage, isLoading: billsLoading } = useQuery({
    queryKey: queryKeys.fees.bills.list(billParams),
    queryFn: () => listBills(billParams),
    enabled: Boolean(studentId),
  });
  const openBills = useMemo(() => oldestDueFirst(billsPage?.items ?? []), [billsPage]);

  // Until the user ticks something, the bills from the link are chosen.
  const chosenIds = chosen ?? new Set(studentTouched ? [] : presetBills);
  const targets = chosenIds.size > 0 ? openBills.filter((b) => chosenIds.has(b.id)) : openBills;
  const owed = fromCents(targets.reduce((sum, b) => sum + toCents(b.balance), 0));
  const plan = planAllocation(targets, Number(amount || 0));
  const planned = new Map(plan.parts.map((p) => [p.id, p.amount]));
  const tooMuch = toCents(amount) > 0 && plan.left > 0;

  const { data: journals } = useQuery({
    queryKey: queryKeys.fees.paymentJournals(),
    queryFn: fetchPaymentJournals,
  });
  const journalOptions = (journals ?? []).map((j) => ({ value: j.id, label: j.name }));
  const effectiveJournal = journalId || (journals?.length === 1 ? journals[0].id : "");

  const dirty = Boolean(
    (studentTouched && student) || date !== today || journalId || amount || reference.trim() || payerName.trim() || chosen,
  );

  const mutation = useMutation({
    mutationFn: () =>
      recordPayment({
        student_id: studentId,
        date,
        journal_id: effectiveJournal,
        amount: Number(amount).toFixed(2),
        reference: reference.trim() || null,
        payer_name: payerName.trim() || null,
        bill_ids: [...chosenIds].filter((id) => openBills.some((b) => b.id === id)),
      }),
    onSuccess: (receipt) => {
      // Stale, not refetched here: this form would otherwise re-check the
      // amount against the new, lower balance and show an over-payment
      // error until the receipt page opens. That page fetches afresh.
      queryClient.invalidateQueries({ queryKey: queryKeys.fees.all(), refetchType: "none" });
      toast(`Receipt ${receipt.number} recorded`);
      router.push(`/fees/receipts/${receipt.id}`);
    },
    onError: (err) => {
      setErrors(fieldErrorsFrom(err));
      setFormError(formErrorFrom(err, "Couldn't record the payment."));
    },
  });

  const { guard, dialog } = useUnsavedChanges(dirty && !mutation.isPending && !mutation.isSuccess);

  const validate = (): boolean => {
    const next: FieldErrors = {};
    if (!studentId) next.student_id = "Student is required.";
    if (!date) next.date = "Date is required.";
    else if (date > today) next.date = "The date can't be in the future.";
    if (!effectiveJournal) next.journal_id = "Paid into is required.";
    const n = Number(amount);
    if (!amount.trim()) next.amount = "Amount is required.";
    else if (!(n > 0)) next.amount = "Amount must be more than 0.";
    else if (n > FEE_LIMITS.maxMoney) next.amount = "Amount is too large.";
    setErrors(next);
    setFormError(null);
    return Object.keys(next).length === 0;
  };

  const submit = (e: React.FormEvent) => {
    e.preventDefault();
    if (validate()) mutation.mutate();
  };

  const toggle = (id: string) => {
    const next = new Set(chosenIds);
    if (next.has(id)) next.delete(id);
    else next.add(id);
    setChosen(next);
  };

  return (
    <form onSubmit={submit} className="flex h-full min-h-0 flex-col">
      <PageHeader
        crumbs={[
          { label: "Fees", href: "/fees" },
          { label: "Receipts", href: "/fees/receipts" },
        ]}
        title="Record payment"
        actions={
          <div className="flex items-center gap-2">
            <GhostButton onClick={() => guard(() => router.back())}>Cancel</GhostButton>
            <PrimaryButton
              type="submit"
              disabled={mutation.isPending || mutation.isSuccess || journals?.length === 0}
            >
              {mutation.isPending || mutation.isSuccess ? "Recording…" : "Record payment"}
            </PrimaryButton>
          </div>
        }
      />
      <div className="min-h-0 flex-1 overflow-y-auto">
        <ErrorBanner className="mx-6 mt-6">{formError}</ErrorBanner>
        {journals && journals.length === 0 && (
          <div className="mx-6 mt-6 rounded-lg border border-amber-500/30 bg-amber-500/5 px-4 py-3 text-sm text-amber-800 dark:text-amber-300">
            No journal is offered for fee payments yet. A Fees Manager chooses them (cash, bank, mobile money)
            in <Link href="/fees/config/settings" className="underline">Fees settings</Link>.
          </div>
        )}
        <FormSection heading="Payment" columns={2}>
          <Field label="Student" required htmlFor="payment-student">
            <StudentPicker
              id="payment-student"
              value={picked}
              onChange={(s) => {
                setStudent(s);
                setStudentTouched(true);
                setChosen(null);
                setErrors((p) => clearField(p, "student_id"));
              }}
            />
            <FieldError message={errors.student_id} />
            {summary && (
              <p className="mt-1 text-[13px] text-muted-foreground">
                Owes {formatMoney(summary.balance, summary.currency)}
                {summary.overdue > 0 && `, ${formatMoney(summary.overdue, summary.currency)} of it overdue`}.
              </p>
            )}
          </Field>
          <Field label="Date" required>
            <ErpInput
              type="date"
              value={date}
              max={today}
              onChange={(e) => {
                setDate(e.target.value);
                setErrors((p) => clearField(p, "date"));
              }}
            />
            <FieldError message={errors.date} />
          </Field>
          <Field label="Paid into" required help="Cash, bank or mobile money: the journals offered in Fees settings.">
            <SearchableSelect
              value={effectiveJournal}
              onChange={(v) => {
                setJournalId(v);
                setErrors((p) => clearField(p, "journal_id"));
              }}
              options={journalOptions}
              placeholder="Choose a journal"
              searchPlaceholder="Search journals…"
              disabled={journals?.length === 0}
            />
            <FieldError message={errors.journal_id} />
          </Field>
          <Field label="Amount" required help={currency ? `In ${currency}, up to 2 decimal places.` : "Up to 2 decimal places."}>
            <DecimalInput
              value={amount}
              decimalPlaces={2}
              placeholder="0.00"
              onChange={(v) => {
                setAmount(v);
                setErrors((p) => clearField(p, "amount"));
              }}
            />
            <FieldError message={errors.amount} />
          </Field>
          <Field label="Reference" help="A cheque, transfer or mobile money transaction number.">
            <ErpInput
              value={reference}
              maxLength={FEE_LIMITS.reference}
              onChange={(e) => {
                setReference(e.target.value);
                setErrors((p) => clearField(p, "reference"));
              }}
            />
            <FieldError message={errors.reference} />
          </Field>
          <Field label="Paid by" help="Who brought the money, as it should read on the receipt.">
            <ErpInput
              value={payerName}
              maxLength={FEE_LIMITS.payerName}
              onChange={(e) => {
                setPayerName(e.target.value);
                setErrors((p) => clearField(p, "payer_name"));
              }}
            />
            <FieldError message={errors.payer_name} />
          </Field>
        </FormSection>

        <section className="px-6 py-6 lg:pl-[12%] xl:pl-[16%]">
          <h2 className="mb-1 text-sm font-semibold text-foreground">Bills paid</h2>
          <p className="mb-3 text-[13px] text-muted-foreground">
            Tick the bills this pays, or leave them all unticked to pay the oldest due first.
          </p>
          <ErrorBanner className="mb-3">{errors.bill_ids}</ErrorBanner>
          {!studentId ? (
            <p className="text-sm text-muted-foreground">Choose a student to see their open bills.</p>
          ) : (
            <div className="overflow-x-auto rounded-xl border border-border bg-card">
              <ListTable
                minWidth="min-w-[720px]"
                head={
                  <>
                    <Th className="w-10">
                      <span className="sr-only">Pay this bill</span>
                    </Th>
                    <Th>Bill</Th>
                    <Th>For</Th>
                    <Th>Due</Th>
                    <Th align="right">Owed</Th>
                    <Th align="right">This payment</Th>
                  </>
                }
              >
                {openBills.map((b) => {
                  const part = planned.get(b.id);
                  return (
                    <Tr key={b.id} highlight={chosenIds.has(b.id)} onClick={() => toggle(b.id)}>
                      <Td>
                        <input
                          type="checkbox"
                          checked={chosenIds.has(b.id)}
                          onChange={() => toggle(b.id)}
                          onClick={(e) => e.stopPropagation()}
                          aria-label={`Pay bill ${b.number}`}
                          className="size-3.5 cursor-pointer"
                        />
                      </Td>
                      <Td className="font-mono text-xs">{b.number}</Td>
                      <Td>
                        {b.term ? `${b.term.name}${b.academic_year ? ` · ${b.academic_year.name}` : ""}` : "Extra bill"}
                      </Td>
                      <Td className="whitespace-nowrap">
                        {b.due_date ? formatDate(b.due_date) : "—"}
                        {b.overdue && <span className="ml-1.5 text-xs text-rose-600">overdue</span>}
                      </Td>
                      <Td align="right" className="tabular-nums">{formatMoney(b.balance, b.currency)}</Td>
                      <Td align="right" className="tabular-nums font-medium">
                        {part ? formatMoney(part, b.currency) : <span className="text-muted-foreground">—</span>}
                      </Td>
                    </Tr>
                  );
                })}
                {openBills.length === 0 && (
                  <Tr>
                    <Td colSpan={6} align="center">
                      <span className="text-muted-foreground">
                        {billsLoading ? "Loading bills…" : "This student has no open bills: there is nothing to pay."}
                      </span>
                    </Td>
                  </Tr>
                )}
              </ListTable>
            </div>
          )}
          {studentId && openBills.length > 0 && (
            <p className="mt-3 text-sm">
              {chosenIds.size > 0 ? "Owed on the ticked bills" : "Owed on all open bills"}:{" "}
              <span className="font-medium tabular-nums">{formatMoney(owed, currency)}</span>
            </p>
          )}
          {tooMuch && (
            <p role="alert" className="mt-2 text-sm text-destructive">
              That is {formatMoney(plan.left, currency)} more than is owed
              {chosenIds.size > 0 ? " on the ticked bills" : ""} ({formatMoney(owed, currency)}). A payment
              can&apos;t be more than what is owed.
            </p>
          )}
        </section>
      </div>
      {dialog}
    </form>
  );
}

export function RecordPaymentForm() {
  return (
    <PermissionGate appId="fees" action="create" fallback={<AccessDenied />}>
      <RecordPaymentInner />
    </PermissionGate>
  );
}
