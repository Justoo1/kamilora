"use client";

/**
 * Create or edit a budget: its name, date range and notes, and a line per
 * income or expense account (one line per account), saved whole.
 *
 * Only a draft is edited (the server refuses the rest, `accounting/
 * budgets.py`). From the header a Budget Manager approves a draft (its lines
 * lock), sets an approved or cancelled budget back to draft with a reason,
 * cancels it (confirmed) or duplicates it to another period; a Budget Admin
 * also deletes a draft. Budget vs actual opens the report on this budget.
 */

import { useMemo, useState } from "react";
import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { BarChart3, Plus, Trash2 } from "lucide-react";

import { Chatter } from "@/components/shared/Chatter/Chatter";
import { AccessDenied } from "@/components/shared/AccessDenied";
import { ConfirmDialog } from "@/components/shared/ConfirmDialog";
import { sanitizeDecimalInput } from "@/components/shared/DecimalInput";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { RecordNotFound } from "@/components/shared/RecordNotFound";
import { SearchableSelect } from "@/components/shared/SearchableSelect";
import {
  ErpInput,
  ErpTextarea,
  Field,
  FormSection,
  GhostButton,
  PageHeader,
  PrimaryButton,
} from "@/components/erp";
import { useSettings } from "@/context/settings-context";
import { fetchAccounts } from "@/lib/accounting";
import {
  clearField,
  fieldErrorsFrom,
  formErrorFrom,
  isNotFound,
  type FieldErrors,
} from "@/lib/api-errors";
import {
  BUDGET_LIMITS,
  BUDGET_RES_MODEL,
  approveBudget,
  budgetAccountOptions,
  budgetActions,
  budgetDraftTotals,
  budgetLineProblems,
  budgetLinesBody,
  cancelBudget,
  createBudget,
  deleteBudget,
  getBudget,
  lockedReason,
  refreshBudgetActivity,
  updateBudget,
  type Budget,
  type BudgetLineDraft,
} from "@/lib/budgets";
import { queryKeys } from "@/lib/query-keys";
import { toast } from "@/lib/toast";
import { useAppPermissions } from "@/lib/use-app-permissions";
import { useUnsavedChanges } from "@/lib/use-unsaved-changes";

import { Money } from "../../components/ui";
import { useCompanyToday } from "../../components/report-dates";
import { BudgetDuplicateDialog, BudgetReasonDialog } from "./BudgetDialogs";
import { BudgetStateBadge } from "./BudgetStateBadge";

const LIST_HREF = "/accounting/budgets";

let keySeq = 0;
const nextKey = () => `line-${++keySeq}`;

function FieldError({ message }: { message?: string }) {
  return message ? <p className="mt-1 text-xs text-destructive">{message}</p> : null;
}

/** "10000.00" → "10000.00"; the API's decimals shown as typed. */
const amountText = (value: string) => {
  const n = Number(value);
  return Number.isNaN(n) ? value : n.toFixed(2);
};

function linesFrom(budget?: Budget): BudgetLineDraft[] {
  if (!budget) return [];
  return budget.lines.map((l) => ({
    key: nextKey(),
    account_id: l.account_id,
    amount: amountText(l.amount),
    note: l.note ?? "",
  }));
}

/** The lines as compared for "dirty": values in order. */
const linesKey = (lines: BudgetLineDraft[]) =>
  JSON.stringify(
    lines.map((l) => [l.account_id, l.amount.trim() === "" ? "" : Number(l.amount), l.note.trim()]),
  );

function BudgetLoader() {
  const params = useParams<{ id?: string }>();
  const id = params.id;
  const { data, isLoading, error } = useQuery({
    queryKey: queryKeys.accounting.budgets.detail(id ?? ""),
    queryFn: () => getBudget(id!),
    enabled: Boolean(id),
    staleTime: 0,
    retry: (count, err) => !isNotFound(err) && count < 2,
  });

  if (id && isNotFound(error)) {
    return <RecordNotFound listHref={LIST_HREF} listLabel="Budgets" what="budget" />;
  }
  if (id && error && !data) {
    return (
      <div className="p-6 text-sm text-destructive">
        {formErrorFrom(error, "Couldn't load this budget.")}
      </div>
    );
  }
  if (id && (isLoading || !data)) {
    return (
      <div className="p-6">
        <div className="h-8 w-64 animate-pulse rounded bg-muted/40" />
      </div>
    );
  }
  return <BudgetFields key={id ?? "new"} initial={data} />;
}

function BudgetFields({ initial }: { initial?: Budget }) {
  const router = useRouter();
  const queryClient = useQueryClient();
  const { defaultCurrency } = useSettings();
  const perms = useAppPermissions("budgets");
  const today = useCompanyToday();
  const year = today.slice(0, 4);

  const [saved, setSaved] = useState<Budget | undefined>(initial);
  const [name, setName] = useState(initial?.name ?? "");
  const [dateFrom, setDateFrom] = useState(initial?.date_from ?? `${year}-01-01`);
  const [dateTo, setDateTo] = useState(initial?.date_to ?? `${year}-12-31`);
  const [notes, setNotes] = useState(initial?.notes ?? "");
  const [lines, setLines] = useState<BudgetLineDraft[]>(() => linesFrom(initial));
  const [errors, setErrors] = useState<FieldErrors>({});
  const [formError, setFormError] = useState<string | null>(null);
  const [dialog, setDialog] = useState<
    null | "delete" | "approve" | "cancel" | "reset" | "duplicate"
  >(null);

  const isEdit = Boolean(saved);
  const actions = budgetActions(saved?.state ?? "draft");
  const canWrite = isEdit ? perms.canUpdate : perms.canCreate;
  const lockReason = saved ? lockedReason(saved.state) : null;
  const readOnly = !canWrite || Boolean(lockReason);
  const canApprove = perms.has("approve");

  const { data: accounts } = useQuery({
    queryKey: queryKeys.accounting.accounts(),
    queryFn: fetchAccounts,
  });
  const accountById = useMemo(
    () => new Map((accounts ?? []).map((a) => [a.id, a])),
    [accounts],
  );
  /** Archived accounts already on the saved budget may stay on it. */
  const keptIds = useMemo(() => saved?.lines.map((l) => l.account_id) ?? [], [saved]);
  const accountOptions = useMemo(
    () => budgetAccountOptions(accounts ?? [], keptIds),
    [accounts, keptIds],
  );

  const totals = budgetDraftTotals(lines, (id) => accountById.get(id)?.type);

  const dirty = saved
    ? name.trim() !== saved.name ||
      dateFrom !== saved.date_from ||
      dateTo !== saved.date_to ||
      notes.trim() !== (saved.notes ?? "") ||
      linesKey(lines) !== linesKey(linesFrom(saved))
    : Boolean(name.trim() || notes.trim() || lines.length > 0);

  const reset = (b: Budget) => {
    setName(b.name);
    setDateFrom(b.date_from);
    setDateTo(b.date_to);
    setNotes(b.notes ?? "");
    setLines(linesFrom(b));
    setErrors({});
    setFormError(null);
  };

  /** A budget changed by a save or a state change: shown, cached, logged. */
  const applySaved = (b: Budget) => {
    setSaved(b);
    reset(b);
    queryClient.setQueryData(queryKeys.accounting.budgets.detail(b.id), b);
    queryClient.invalidateQueries({ queryKey: queryKeys.accounting.budgets.all() });
    refreshBudgetActivity(b.id);
  };

  const body = () => ({
    name: name.trim(),
    date_from: dateFrom,
    date_to: dateTo,
    notes: notes.trim() || null,
    lines: budgetLinesBody(lines),
  });

  const mutation = useMutation({
    mutationFn: () => (saved ? updateBudget(saved.id, body()) : createBudget(body())),
    onSuccess: (b) => {
      toast("Saved");
      applySaved(b);
      if (!isEdit) router.push(`${LIST_HREF}/${b.id}`);
    },
    onError: (err) => {
      const fields = fieldErrorsFrom(err);
      setErrors(fields);
      setFormError(
        Object.keys(fields).length ? null : formErrorFrom(err, "Couldn't save the budget."),
      );
    },
  });

  const approveMutation = useMutation({
    mutationFn: () => approveBudget(saved!.id),
    onSuccess: (b) => {
      setDialog(null);
      toast("Budget approved");
      applySaved(b);
    },
  });

  const cancelMutation = useMutation({
    mutationFn: () => cancelBudget(saved!.id),
    onSuccess: (b) => {
      setDialog(null);
      toast("Budget cancelled");
      applySaved(b);
    },
  });

  const deleteMutation = useMutation({
    mutationFn: () => deleteBudget(saved!.id),
    onSuccess: () => {
      setDialog(null);
      queryClient.invalidateQueries({ queryKey: queryKeys.accounting.budgets.all() });
      toast("Budget deleted");
      router.push(LIST_HREF);
    },
  });

  const busy =
    mutation.isPending ||
    approveMutation.isPending ||
    cancelMutation.isPending ||
    deleteMutation.isPending;
  const { guard, dialog: unsavedDialog } = useUnsavedChanges(dirty && !busy);

  const validate = (): boolean => {
    const next: FieldErrors = { ...budgetLineProblems(lines) };
    if (!name.trim()) next.name = "Name is required.";
    if (!dateFrom) next.date_from = "Start date is required.";
    if (!dateTo) next.date_to = "End date is required.";
    else if (dateFrom && dateTo < dateFrom) next.date_to = "End date must be on or after Start date.";
    setErrors(next);
    setFormError(null);
    return Object.keys(next).length === 0;
  };

  const submit = (e: React.FormEvent) => {
    e.preventDefault();
    if (readOnly || !validate()) return;
    mutation.mutate();
  };

  const change = (field: string) => setErrors((prev) => clearField(prev, field));

  const patchLine = (i: number, patch: Partial<BudgetLineDraft>, field: keyof BudgetLineDraft) => {
    setLines((prev) => prev.map((l, j) => (j === i ? { ...l, ...patch } : l)));
    change(`lines.${i}.${field}`);
    change("lines");
  };

  /** Rows shift when one goes, so their errors no longer line up: cleared. */
  const removeLine = (i: number) => {
    setLines((prev) => prev.filter((_, j) => j !== i));
    setErrors((prev) =>
      Object.fromEntries(Object.entries(prev).filter(([k]) => !k.startsWith("lines"))),
    );
  };

  const addLine = () =>
    setLines((prev) => [...prev, { key: nextKey(), account_id: "", amount: "", note: "" }]);

  const leave = () =>
    guard(() => {
      setErrors({});
      setFormError(null);
      router.push(LIST_HREF);
    });

  /** Accounts other rows already use are left out of a row's picker. */
  const optionsFor = (i: number) => {
    const taken = new Set(lines.filter((_, j) => j !== i).map((l) => l.account_id));
    return accountOptions.filter((o) => !taken.has(o.value));
  };

  const approveBlocked = !saved
    ? null
    : dirty
      ? "Save your changes before approving."
      : saved.lines.length === 0
        ? "Add at least one line and save before approving."
        : null;

  return (
    <div className="flex h-full flex-col">
      <form onSubmit={submit} className="contents" noValidate>
      <PageHeader
        crumbs={[
          { label: "Accounting", href: "/accounting" },
          { label: "Budgets", href: LIST_HREF },
        ]}
        title={saved ? saved.name : "New Budget"}
        status={saved ? <BudgetStateBadge state={saved.state} /> : undefined}
        actions={
          <div className="flex flex-wrap items-center justify-end gap-2">
            {saved && (
              <Link
                href={`/accounting/reports/budget-vs-actual?budget_id=${saved.id}`}
                className="inline-flex h-8 items-center gap-1.5 rounded-md px-3 text-sm text-foreground hover:bg-muted"
              >
                <BarChart3 className="size-3.5" aria-hidden="true" /> Budget vs actual
              </Link>
            )}
            {saved && canApprove && actions.approve && (
              <PrimaryButton
                disabled={busy || Boolean(approveBlocked)}
                title={approveBlocked ?? "Approve: the budget's lines lock"}
                onClick={() => {
                  approveMutation.reset();
                  setDialog("approve");
                }}
              >
                Approve
              </PrimaryButton>
            )}
            {saved && canApprove && actions.resetToDraft && (
              <GhostButton disabled={busy} onClick={() => setDialog("reset")}>
                Set back to draft
              </GhostButton>
            )}
            {saved && canApprove && actions.cancel && (
              <GhostButton
                disabled={busy}
                onClick={() => {
                  cancelMutation.reset();
                  setDialog("cancel");
                }}
              >
                Cancel budget
              </GhostButton>
            )}
            {saved && perms.canCreate && (
              <GhostButton
                disabled={busy || dirty}
                title={dirty ? "Save your changes before duplicating." : "Copy to another period"}
                onClick={() => setDialog("duplicate")}
              >
                Duplicate
              </GhostButton>
            )}
            {saved && perms.canDelete && (
              <GhostButton
                disabled={busy || !actions.delete}
                title={actions.delete ? "Delete this budget" : "Only draft budgets can be deleted."}
                onClick={() => {
                  deleteMutation.reset();
                  setDialog("delete");
                }}
              >
                Delete
              </GhostButton>
            )}
            <GhostButton onClick={leave}>{readOnly ? "Back" : "Discard"}</GhostButton>
            {!readOnly && (
              <PrimaryButton
                type="submit"
                disabled={busy || (isEdit && !dirty)}
                title={isEdit && !dirty ? "Nothing has changed yet" : undefined}
              >
                {mutation.isPending ? "Saving…" : isEdit ? "Save changes" : "Create"}
              </PrimaryButton>
            )}
          </div>
        }
      />
      </form>

      <div className="flex-1 overflow-y-auto">
        <form onSubmit={submit} noValidate>
          {lockReason && canWrite && (
            <div className="mx-6 mt-6 rounded-lg border border-border bg-muted/40 px-4 py-3 text-sm text-muted-foreground">
              {lockReason}
            </div>
          )}
          {formError && (
            <div
              role="alert"
              className="mx-6 mt-6 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive"
            >
              {formError}
            </div>
          )}

          <FormSection heading="Budget" columns={2}>
            <Field label="Name" required help='For example "Operating budget 2027".'>
              <ErpInput
                value={name}
                maxLength={BUDGET_LIMITS.name}
                disabled={readOnly}
                autoFocus={!isEdit}
                onChange={(e) => {
                  setName(e.target.value);
                  change("name");
                }}
              />
              <FieldError message={errors.name} />
            </Field>
            <div className="grid gap-4 sm:grid-cols-2">
              <Field label="Start date" required>
                <ErpInput
                  type="date"
                  value={dateFrom}
                  max={dateTo || undefined}
                  disabled={readOnly}
                  onChange={(e) => {
                    setDateFrom(e.target.value);
                    change("date_from");
                    change("date_to");
                  }}
                />
                <FieldError message={errors.date_from} />
              </Field>
              <Field label="End date" required>
                <ErpInput
                  type="date"
                  value={dateTo}
                  min={dateFrom || undefined}
                  disabled={readOnly}
                  onChange={(e) => {
                    setDateTo(e.target.value);
                    change("date_to");
                  }}
                />
                <FieldError message={errors.date_to} />
              </Field>
            </div>
            <Field label="Notes" className="md:col-span-2">
              <ErpTextarea
                rows={2}
                value={notes}
                maxLength={BUDGET_LIMITS.notes}
                disabled={readOnly}
                onChange={(e) => {
                  setNotes(e.target.value);
                  change("notes");
                }}
              />
              <FieldError message={errors.notes} />
            </Field>
          </FormSection>

          <FormSection heading="Lines" columns={1}>
            <p className="text-[13px] text-muted-foreground">
              One line per income or expense account. Budget vs actual compares each line with what
              was posted to its account in the budget&apos;s dates.
            </p>
            <div className="overflow-x-auto">
              <table className="w-full min-w-[720px] text-sm">
                <thead className="border-b border-border bg-muted/40">
                  <tr>
                    <th className="px-3 py-2 text-left text-[13px] font-normal text-muted-foreground">Account</th>
                    <th className="w-44 px-3 py-2 text-right text-[13px] font-normal text-muted-foreground">
                      Amount ({defaultCurrency})
                    </th>
                    <th className="px-3 py-2 text-left text-[13px] font-normal text-muted-foreground">Note</th>
                    <th className="w-0 px-3 py-2">
                      <span className="sr-only">Actions</span>
                    </th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-border">
                  {lines.map((line, i) => {
                    const account = accountById.get(line.account_id);
                    const savedLine = saved?.lines.find((l) => l.account_id === line.account_id);
                    const label = account
                      ? `${account.code} · ${account.name}`
                      : savedLine
                        ? `${savedLine.account_code} · ${savedLine.account_name}`
                        : "—";
                    return (
                      <tr key={line.key} className="align-top">
                        <td className="max-w-[24rem] px-3 py-2">
                          {readOnly ? (
                            <span className="block truncate pt-1.5" title={label}>
                              {label}
                            </span>
                          ) : (
                            <>
                            <label htmlFor={`budget-line-${i}-account`} className="sr-only">
                              Account of row {i + 1}
                            </label>
                            <SearchableSelect
                              id={`budget-line-${i}-account`}
                              value={line.account_id}
                              onChange={(value) => patchLine(i, { account_id: value }, "account_id")}
                              options={optionsFor(i)}
                              placeholder="Choose an income or expense account"
                              searchPlaceholder="Search by code or name…"
                            />
                            </>
                          )}
                          <FieldError message={errors[`lines.${i}.account_id`]} />
                        </td>
                        <td className="px-3 py-2">
                          <ErpInput
                            aria-label={`Amount of row ${i + 1}`}
                            className="text-right tabular-nums"
                            inputMode="decimal"
                            value={line.amount}
                            disabled={readOnly}
                            placeholder="0.00"
                            onChange={(e) =>
                              patchLine(
                                i,
                                { amount: sanitizeDecimalInput(e.target.value, { decimalPlaces: 2 }) },
                                "amount",
                              )
                            }
                          />
                          <FieldError message={errors[`lines.${i}.amount`]} />
                        </td>
                        <td className="px-3 py-2">
                          <ErpInput
                            aria-label={`Note of row ${i + 1}`}
                            value={line.note}
                            maxLength={BUDGET_LIMITS.lineNote}
                            disabled={readOnly}
                            onChange={(e) => patchLine(i, { note: e.target.value }, "note")}
                          />
                          <FieldError message={errors[`lines.${i}.note`]} />
                        </td>
                        <td className="px-3 py-2 pt-2.5">
                          {!readOnly && (
                            <button
                              type="button"
                              aria-label={`Remove row ${i + 1}`}
                              title="Remove line"
                              onClick={() => removeLine(i)}
                              className="flex size-7 items-center justify-center rounded-md text-muted-foreground hover:bg-muted hover:text-destructive"
                            >
                              <Trash2 className="size-3.5" />
                            </button>
                          )}
                        </td>
                      </tr>
                    );
                  })}
                  {lines.length === 0 && (
                    <tr>
                      <td colSpan={4} className="px-3 py-6 text-center text-[13px] text-muted-foreground">
                        No lines yet.
                      </td>
                    </tr>
                  )}
                </tbody>
                <tfoot className="border-t border-border text-[13px]">
                  <tr>
                    <td className="px-3 py-1.5 text-right text-muted-foreground">Income</td>
                    <td className="px-3 py-1.5 text-right">
                      <Money value={totals.income} currency={defaultCurrency} />
                    </td>
                    <td colSpan={2} />
                  </tr>
                  <tr>
                    <td className="px-3 py-1.5 text-right text-muted-foreground">Expense</td>
                    <td className="px-3 py-1.5 text-right">
                      <Money value={totals.expense} currency={defaultCurrency} />
                    </td>
                    <td colSpan={2} />
                  </tr>
                  <tr>
                    <td className="px-3 py-1.5 text-right font-medium">Net (income less expense)</td>
                    <td className="px-3 py-1.5 text-right">
                      <Money
                        value={Math.round((totals.income - totals.expense) * 100) / 100}
                        currency={defaultCurrency}
                        strong
                      />
                    </td>
                    <td colSpan={2} />
                  </tr>
                </tfoot>
              </table>
            </div>
            <FieldError message={errors.lines} />
            {!readOnly && (
              <div>
                <GhostButton
                  onClick={addLine}
                  disabled={lines.length >= BUDGET_LIMITS.maxLines}
                  title={
                    lines.length >= BUDGET_LIMITS.maxLines
                      ? `A budget has at most ${BUDGET_LIMITS.maxLines} lines`
                      : undefined
                  }
                >
                  <Plus className="size-3.5" aria-hidden="true" /> Add line
                </GhostButton>
              </div>
            )}
          </FormSection>
        </form>

        {saved && (
          <div className="px-6 pb-8">
            <Chatter resModel={BUDGET_RES_MODEL} resId={saved.id} />
          </div>
        )}
      </div>

      <ConfirmDialog
        open={dialog === "approve"}
        title={`Approve ${saved?.name ?? "budget"}?`}
        message="Its lines lock. To change them later, set the budget back to draft and give a reason."
        confirmLabel="Approve"
        destructive={false}
        pending={approveMutation.isPending}
        error={approveMutation.error ?? undefined}
        onConfirm={() => approveMutation.mutate()}
        onCancel={() => setDialog(null)}
      />
      <ConfirmDialog
        open={dialog === "cancel"}
        title={`Cancel ${saved?.name ?? "budget"}?`}
        message="A cancelled budget is read-only. It can be set back to draft later, with a reason."
        confirmLabel="Cancel budget"
        cancelLabel="Keep it"
        destructive
        pending={cancelMutation.isPending}
        error={cancelMutation.error ?? undefined}
        onConfirm={() => cancelMutation.mutate()}
        onCancel={() => setDialog(null)}
      />
      <ConfirmDialog
        open={dialog === "delete"}
        title={`Delete ${saved?.name ?? "budget"}?`}
        message="The draft budget and its lines are removed for good. Its activity log is kept."
        confirmLabel="Delete permanently"
        destructive
        pending={deleteMutation.isPending}
        error={deleteMutation.error ?? undefined}
        onConfirm={() => deleteMutation.mutate()}
        onCancel={() => setDialog(null)}
      />
      {dialog === "reset" && saved && (
        <BudgetReasonDialog
          budget={saved}
          onClose={() => setDialog(null)}
          onDone={(b) => {
            setDialog(null);
            toast("Budget set back to draft");
            applySaved(b);
          }}
        />
      )}
      {dialog === "duplicate" && saved && (
        <BudgetDuplicateDialog
          budget={saved}
          onClose={() => setDialog(null)}
          onDone={(copy) => {
            setDialog(null);
            queryClient.invalidateQueries({ queryKey: queryKeys.accounting.budgets.all() });
            refreshBudgetActivity(saved.id);
            toast("Budget duplicated");
            router.push(`${LIST_HREF}/${copy.id}`);
          }}
        />
      )}
      {unsavedDialog}
    </div>
  );
}

export function BudgetForm() {
  const params = useParams<{ id?: string }>();
  return (
    <PermissionGate appId="budgets" action={params.id ? "read" : "create"} fallback={<AccessDenied />}>
      <BudgetLoader />
    </PermissionGate>
  );
}
