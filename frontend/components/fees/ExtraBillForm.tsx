"use client";

/**
 * An extra bill (`/fees/bills/new`): a one-off charge to a student (a lost
 * book, a trip), billed like a term bill to their primary guardian. Posted
 * at once unless "leave as draft" is ticked. `?student_id=` preselects the
 * student (from their fees page or a filtered bills list).
 *
 * The date can't be in the future; the due date defaults to the date plus
 * the Fees settings' days.
 */

import { useMemo, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Plus, Trash2 } from "lucide-react";

import { AccessDenied } from "@/components/shared/AccessDenied";
import { sanitizeDecimalInput } from "@/components/shared/DecimalInput";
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
} from "@/components/erp";
import { useSettings } from "@/context/settings-context";
import { clearField, fieldErrorsFrom, formErrorFrom, type FieldErrors } from "@/lib/api-errors";
import {
  FEE_LIMITS,
  createExtraBill,
  formatMoney,
  fromCents,
  getStudentFees,
  listItems,
  toCents,
} from "@/lib/fees";
import { todayIsoInZone } from "@/lib/format";
import { queryKeys } from "@/lib/query-keys";
import { fetchAcademicYears, termOptions } from "@/lib/school";
import { toast } from "@/lib/toast";
import { useUnsavedChanges } from "@/lib/use-unsaved-changes";

import { ErrorBanner, FieldError, StudentPicker, type PickedStudent } from "./FeesShared";

interface LineDraft {
  key: number;
  fee_item_id: string;
  description: string;
  amount: string;
}

let nextKey = 0;
const blankLine = (): LineDraft => ({ key: ++nextKey, fee_item_id: "", description: "", amount: "" });

function ExtraBillFormInner() {
  const router = useRouter();
  const search = useSearchParams();
  const queryClient = useQueryClient();
  const { settings } = useSettings();
  const today = todayIsoInZone(settings.timezone ?? "UTC");
  const presetStudent = search.get("student_id") ?? "";

  const [student, setStudent] = useState<PickedStudent | null>(null);
  const [studentTouched, setStudentTouched] = useState(false);
  const [termId, setTermId] = useState("");
  const [date, setDate] = useState(today);
  const [dueDate, setDueDate] = useState("");
  const [lines, setLines] = useState<LineDraft[]>(() => [blankLine()]);
  const [leaveAsDraft, setLeaveAsDraft] = useState(false);
  const [errors, setErrors] = useState<FieldErrors>({});
  const [formError, setFormError] = useState<string | null>(null);

  // The preselected student's name, from their fees summary.
  const { data: preset } = useQuery({
    queryKey: queryKeys.fees.students.detail(presetStudent),
    queryFn: () => getStudentFees(presetStudent),
    enabled: Boolean(presetStudent) && !studentTouched,
  });
  const picked = studentTouched ? student : (student ?? (preset ? preset.student : null));
  const guardian = !studentTouched && preset ? preset.guardians.find((g) => g.is_primary) : undefined;

  const { data: years } = useQuery({
    queryKey: queryKeys.school.years(),
    queryFn: fetchAcademicYears,
  });
  const termOpts = useMemo(
    () => [{ value: "", label: "No term" }, ...termOptions(years ?? [])],
    [years],
  );

  const { data: items } = useQuery({
    queryKey: queryKeys.fees.items({}),
    queryFn: () => listItems(),
  });
  const itemOptions = useMemo(
    () => (items ?? []).filter((i) => i.is_active).map((i) => ({ value: i.id, label: i.name })),
    [items],
  );

  const total = fromCents(lines.reduce((sum, l) => sum + toCents(l.amount), 0));
  const dirty = Boolean(
    (studentTouched && student) ||
      termId ||
      date !== today ||
      dueDate ||
      leaveAsDraft ||
      lines.some((l) => l.fee_item_id || l.description.trim() || l.amount),
  );

  const mutation = useMutation({
    mutationFn: () =>
      createExtraBill({
        student_id: picked!.id,
        term_id: termId || null,
        date: date || null,
        due_date: dueDate || null,
        leave_as_draft: leaveAsDraft,
        lines: lines.map((l) => ({
          fee_item_id: l.fee_item_id,
          description: l.description.trim() || null,
          amount: Number(l.amount).toFixed(2),
        })),
      }),
    onSuccess: (bill) => {
      queryClient.invalidateQueries({ queryKey: queryKeys.fees.all() });
      toast(bill.state === "draft" ? "Draft bill created" : `Bill ${bill.number} posted`);
      router.push(`/fees/bills/${bill.id}`);
    },
    onError: (err) => {
      setErrors(fieldErrorsFrom(err));
      setFormError(formErrorFrom(err, "Couldn't create the bill."));
    },
  });

  const { guard, dialog } = useUnsavedChanges(dirty && !mutation.isPending && !mutation.isSuccess);

  const validate = (): boolean => {
    const next: FieldErrors = {};
    if (!picked) next.student_id = "Student is required.";
    if (!date) next.date = "Date is required.";
    else if (date > today) next.date = "The date can't be in the future.";
    if (dueDate && date && dueDate < date) next.due_date = "The due date can't be before the bill date.";
    lines.forEach((l, i) => {
      if (!l.fee_item_id) next[`lines.${i}.fee_item_id`] = "Fee item is required.";
      const n = Number(l.amount);
      if (!l.amount.trim()) next[`lines.${i}.amount`] = "Amount is required.";
      else if (!(n > 0)) next[`lines.${i}.amount`] = "Amount must be more than 0.";
      else if (n > FEE_LIMITS.maxMoney) next[`lines.${i}.amount`] = "Amount is too large.";
    });
    if (lines.length === 0) next.lines = "Add at least one line.";
    setErrors(next);
    setFormError(null);
    return Object.keys(next).length === 0;
  };

  const submit = (e: React.FormEvent) => {
    e.preventDefault();
    if (validate()) mutation.mutate();
  };

  const setLine = (index: number, patch: Partial<LineDraft>, field: string) => {
    setLines((prev) => prev.map((l, i) => (i === index ? { ...l, ...patch } : l)));
    setErrors((prev) => clearField(clearField(prev, `lines.${index}.${field}`), "lines"));
  };

  return (
    <form onSubmit={submit} className="flex h-full min-h-0 flex-col">
      <PageHeader
        crumbs={[
          { label: "Fees", href: "/fees" },
          { label: "Bills", href: "/fees/bills" },
        ]}
        title="New extra bill"
        actions={
          <div className="flex items-center gap-2">
            <GhostButton onClick={() => guard(() => router.push("/fees/bills"))}>Cancel</GhostButton>
            <PrimaryButton type="submit" disabled={mutation.isPending}>
              {mutation.isPending ? "Saving…" : leaveAsDraft ? "Create draft" : "Create and post"}
            </PrimaryButton>
          </div>
        }
      />
      <div className="min-h-0 flex-1 overflow-y-auto">
        <ErrorBanner className="mx-6 mt-6">{formError}</ErrorBanner>
        <FormSection heading="Bill" columns={2}>
          <Field
            label="Student"
            required
            htmlFor="extra-bill-student"
            help={guardian ? `Billed to ${guardian.name}, the primary guardian.` : "Billed to the student's primary guardian."}
          >
            <StudentPicker
              id="extra-bill-student"
              value={picked}
              onChange={(s) => {
                setStudent(s);
                setStudentTouched(true);
                setErrors((p) => clearField(p, "student_id"));
              }}
            />
            <FieldError message={errors.student_id} />
          </Field>
          <Field label="Term" help="Optional: the term the charge belongs to.">
            <SearchableSelect
              value={termId}
              onChange={(v) => {
                setTermId(v);
                setErrors((p) => clearField(p, "term_id"));
              }}
              options={termOpts}
              placeholder="No term"
              searchPlaceholder="Search terms…"
            />
            <FieldError message={errors.term_id} />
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
          <Field label="Due date" help="Blank: the date plus the days set in Fees settings.">
            <ErpInput
              type="date"
              value={dueDate}
              min={date || undefined}
              onChange={(e) => {
                setDueDate(e.target.value);
                setErrors((p) => clearField(p, "due_date"));
              }}
            />
            <FieldError message={errors.due_date} />
          </Field>
          <CheckField
            label="Leave as draft"
            help="A draft is not owed until it is posted; its lines can still be changed."
            checked={leaveAsDraft}
            onChange={setLeaveAsDraft}
          />
        </FormSection>

        <FormSection heading="Lines" columns={1}>
          <ErrorBanner>{errors.lines}</ErrorBanner>
          <div className="space-y-3">
            {lines.map((l, i) => (
              <div key={l.key} className="grid items-start gap-3 md:grid-cols-[14rem_1fr_10rem_2rem]">
                <div>
                  <SearchableSelect
                    value={l.fee_item_id}
                    onChange={(v) => setLine(i, { fee_item_id: v }, "fee_item_id")}
                    options={itemOptions}
                    placeholder="Fee item"
                    searchPlaceholder="Search items…"
                  />
                  <FieldError message={errors[`lines.${i}.fee_item_id`]} />
                </div>
                <div>
                  <ErpInput
                    aria-label="Description"
                    placeholder="Description (blank: the item's name)"
                    maxLength={FEE_LIMITS.lineDescription}
                    value={l.description}
                    onChange={(e) => setLine(i, { description: e.target.value }, "description")}
                  />
                  <FieldError message={errors[`lines.${i}.description`]} />
                </div>
                <div>
                  <ErpInput
                    aria-label="Amount"
                    inputMode="decimal"
                    placeholder="0.00"
                    className="text-right"
                    value={l.amount}
                    onChange={(e) =>
                      setLine(i, { amount: sanitizeDecimalInput(e.target.value, { decimalPlaces: 2 }) }, "amount")
                    }
                  />
                  <FieldError message={errors[`lines.${i}.amount`]} />
                </div>
                <button
                  type="button"
                  aria-label="Remove line"
                  title={lines.length === 1 ? "A bill needs at least one line" : "Remove line"}
                  disabled={lines.length === 1}
                  onClick={() => setLines((prev) => prev.filter((_, j) => j !== i))}
                  className="mt-1.5 rounded p-1 text-muted-foreground hover:bg-muted hover:text-foreground disabled:opacity-40"
                >
                  <Trash2 className="size-4" aria-hidden="true" />
                </button>
              </div>
            ))}
          </div>
          <div className="flex items-center justify-between">
            <GhostButton onClick={() => setLines((prev) => [...prev, blankLine()])}>
              <Plus className="size-3.5" aria-hidden="true" />
              Add a line
            </GhostButton>
            <p className="text-sm">
              Total <span className="ml-2 font-semibold tabular-nums">{formatMoney(total, preset?.currency)}</span>
            </p>
          </div>
        </FormSection>
      </div>
      {dialog}
    </form>
  );
}

export function ExtraBillForm() {
  return (
    <PermissionGate appId="fees" action="create" fallback={<AccessDenied />}>
      <ExtraBillFormInner />
    </PermissionGate>
  );
}
