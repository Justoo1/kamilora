"use client";

/**
 * Create or edit a fee structure, saved whole: the academic year, grade
 * level and (optionally) programme it is for, and its lines. A line charges
 * a fee item an amount every term (term left blank) or in one term only;
 * a "new students only" line goes on a student's first term bill (an
 * admission fee), an "optional" one only to students opted into it.
 * An item appears once per term: twice in the same term, or once for every
 * term and again for one term, is marked before the server refuses it.
 *
 * "Copy to another year" makes the same structure for another year; a
 * one-term line goes to the term with the same number there.
 */

import { useMemo, useState } from "react";
import { useParams, useRouter } from "next/navigation";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Plus, Trash2 } from "lucide-react";

import { AccessDenied } from "@/components/shared/AccessDenied";
import { Chatter } from "@/components/shared/Chatter/Chatter";
import { ConfirmDialog } from "@/components/shared/ConfirmDialog";
import { sanitizeDecimalInput } from "@/components/shared/DecimalInput";
import { Modal } from "@/components/shared/Modal";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { RecordNotFound } from "@/components/shared/RecordNotFound";
import { SearchableSelect } from "@/components/shared/SearchableSelect";
import {
  ErpInput,
  Field,
  FormSection,
  GhostButton,
  PageHeader,
  PrimaryButton,
} from "@/components/erp";
import {
  clearField,
  fieldErrorsFrom,
  formErrorFrom,
  isNotFound,
  type FieldErrors,
} from "@/lib/api-errors";
import {
  FEE_LIMITS,
  STRUCTURE_RES_MODEL,
  basePerTerm,
  copyStructure,
  createStructure,
  deleteStructure,
  duplicateLines,
  formatMoney,
  getSettings,
  getStructure,
  listItems,
  moneyText,
  updateStructure,
  type Structure,
  type StructureInput,
} from "@/lib/fees";
import { queryKeys } from "@/lib/query-keys";
import {
  fetchAcademicYears,
  fetchGradeLevels,
  fetchProgrammes,
  refreshChatter,
} from "@/lib/school";
import { toast } from "@/lib/toast";
import { useAppPermissions } from "@/lib/use-app-permissions";
import { useUnsavedChanges } from "@/lib/use-unsaved-changes";

import { STRUCTURES_HREF } from "./FeeStructureList";

const MAX_LINES = 100;

interface LineDraft {
  /** Local key: rows keep their identity while being edited. */
  key: string;
  fee_item_id: string;
  amount: string;
  term_id: string;
  new_students_only: boolean;
  is_optional: boolean;
}

let keySeq = 0;
const nextKey = () => `line-${++keySeq}`;

function FieldError({ message }: { message?: string }) {
  return message ? <p className="mt-1 text-xs text-destructive">{message}</p> : null;
}

const blankLine = (): LineDraft => ({
  key: nextKey(),
  fee_item_id: "",
  amount: "",
  term_id: "",
  new_students_only: false,
  is_optional: false,
});

function linesFrom(s?: Structure): LineDraft[] {
  if (!s) return [blankLine()];
  return s.lines.map((l) => ({
    key: nextKey(),
    fee_item_id: l.fee_item.id,
    amount: l.amount.toFixed(2),
    term_id: l.term?.id ?? "",
    new_students_only: l.new_students_only,
    is_optional: l.is_optional,
  }));
}

const linesKey = (lines: LineDraft[]) =>
  JSON.stringify(
    lines.map((l) => [
      l.fee_item_id,
      moneyText(l.amount),
      l.term_id,
      l.new_students_only,
      l.is_optional,
    ]),
  );

function StructureLoader() {
  const params = useParams<{ id?: string }>();
  const id = params.id;
  const { data, isLoading, error } = useQuery({
    queryKey: queryKeys.fees.structures.detail(id ?? ""),
    queryFn: () => getStructure(id!),
    enabled: Boolean(id),
    staleTime: 0,
    retry: (count, err) => !isNotFound(err) && count < 2,
  });

  if (id && isNotFound(error)) {
    return <RecordNotFound listHref={STRUCTURES_HREF} listLabel="Fee structures" what="fee structure" />;
  }
  if (id && error && !data) {
    return (
      <div className="p-6 text-sm text-destructive">
        {formErrorFrom(error, "Couldn't load this fee structure.")}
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
  return <StructureFields key={id ?? "new"} initial={data} />;
}

function StructureFields({ initial }: { initial?: Structure }) {
  const router = useRouter();
  const queryClient = useQueryClient();
  const canConfigure = useAppPermissions("fees").has("configure");
  const readOnly = !canConfigure;
  const isEdit = Boolean(initial);

  const [saved, setSaved] = useState<Structure | undefined>(initial);
  const [yearId, setYearId] = useState(initial?.academic_year.id ?? "");
  const [levelId, setLevelId] = useState(initial?.grade_level.id ?? "");
  const [programmeId, setProgrammeId] = useState(initial?.programme?.id ?? "");
  const [notes, setNotes] = useState(initial?.notes ?? "");
  const [lines, setLines] = useState<LineDraft[]>(() => linesFrom(initial));
  const [errors, setErrors] = useState<FieldErrors>({});
  const [formError, setFormError] = useState<string | null>(null);
  const [confirmDelete, setConfirmDelete] = useState(false);
  const [copyOpen, setCopyOpen] = useState(false);

  const { data: settings } = useQuery({
    queryKey: queryKeys.fees.settings(),
    queryFn: getSettings,
  });
  const currency = settings?.currency;

  const { data: years } = useQuery({
    queryKey: queryKeys.school.years(),
    queryFn: fetchAcademicYears,
  });
  const { data: levels } = useQuery({
    queryKey: queryKeys.school.gradeLevels(true),
    queryFn: () => fetchGradeLevels(true),
  });
  const { data: programmes } = useQuery({
    queryKey: queryKeys.school.programmes.list(""),
    queryFn: () => fetchProgrammes(),
  });
  const { data: items } = useQuery({
    queryKey: queryKeys.fees.items({ includeInactive: true }),
    queryFn: () => listItems({ includeInactive: true }),
  });

  const yearOptions = useMemo(
    () =>
      (years ?? []).map((y) => ({
        value: y.id,
        label: `${y.name}${y.is_current ? " (current)" : ""}`,
      })),
    [years],
  );
  const levelOptions = useMemo(
    () =>
      (levels ?? [])
        .filter((l) => l.is_active || l.id === levelId)
        .map((l) => ({ value: l.id, label: l.name })),
    [levels, levelId],
  );
  const programmeOptions = useMemo(
    () => [
      { value: "", label: "All programmes of the grade level" },
      ...(programmes ?? [])
        .filter((p) => p.is_active || p.id === programmeId)
        .map((p) => ({ value: p.id, label: p.name })),
    ],
    [programmes, programmeId],
  );
  const year = years?.find((y) => y.id === yearId);
  const termOptions = useMemo(
    () => [
      { value: "", label: "Every term" },
      ...(year?.terms ?? []).map((t) => ({ value: t.id, label: t.name })),
    ],
    [year],
  );
  const itemOptionsFor = (current: string) =>
    (items ?? [])
      .filter((i) => i.is_active || i.id === current)
      .map((i) => ({ value: i.id, label: i.is_active ? i.name : `${i.name} (inactive)` }));

  const duplicates = useMemo(
    () => duplicateLines(lines.map((l) => ({ fee_item_id: l.fee_item_id, term_id: l.term_id || null }))),
    [lines],
  );
  const perTerm = basePerTerm(
    lines.map((l) => ({
      amount: l.amount || 0,
      term_id: l.term_id || null,
      is_optional: l.is_optional,
      new_students_only: l.new_students_only,
    })),
  );

  const dirty = saved
    ? yearId !== saved.academic_year.id ||
      levelId !== saved.grade_level.id ||
      programmeId !== (saved.programme?.id ?? "") ||
      notes.trim() !== (saved.notes ?? "") ||
      linesKey(lines) !== linesKey(linesFrom(saved))
    : Boolean(yearId || levelId || notes.trim() || lines.some((l) => l.fee_item_id || l.amount));

  const reset = (s: Structure) => {
    setYearId(s.academic_year.id);
    setLevelId(s.grade_level.id);
    setProgrammeId(s.programme?.id ?? "");
    setNotes(s.notes ?? "");
    setLines(linesFrom(s));
  };

  const body = (): StructureInput => ({
    academic_year_id: yearId,
    grade_level_id: levelId,
    programme_id: programmeId || null,
    notes: notes.trim() || null,
    lines: lines.map((l) => ({
      fee_item_id: l.fee_item_id,
      amount: moneyText(l.amount) ?? "",
      term_id: l.term_id || null,
      new_students_only: l.new_students_only,
      is_optional: l.is_optional,
    })),
  });

  const mutation = useMutation({
    mutationFn: () => (saved ? updateStructure(saved.id, body()) : createStructure(body())),
    onSuccess: (s) => {
      setErrors({});
      setFormError(null);
      toast("Saved");
      setSaved(s);
      reset(s);
      queryClient.setQueryData(queryKeys.fees.structures.detail(s.id), s);
      queryClient.invalidateQueries({ queryKey: queryKeys.fees.structures.all() });
      queryClient.invalidateQueries({ queryKey: ["fees", "items"] });
      refreshChatter(STRUCTURE_RES_MODEL, s.id);
      if (!isEdit) router.push(`${STRUCTURES_HREF}/${s.id}`);
    },
    onError: (err) => {
      setErrors(fieldErrorsFrom(err));
      setFormError(formErrorFrom(err, "Couldn't save the fee structure."));
    },
  });

  const deleteMutation = useMutation({
    mutationFn: () => deleteStructure(saved!.id),
    onSuccess: () => {
      setConfirmDelete(false);
      queryClient.invalidateQueries({ queryKey: queryKeys.fees.structures.all() });
      toast("Deleted");
      router.push(STRUCTURES_HREF);
    },
  });

  const { guard, dialog } = useUnsavedChanges(
    dirty && !mutation.isPending && !deleteMutation.isPending,
  );

  const validate = (): boolean => {
    const next: FieldErrors = {};
    if (!yearId) next.academic_year_id = "Choose the academic year.";
    if (!levelId) next.grade_level_id = "Choose the grade level.";
    lines.forEach((l, i) => {
      if (!l.fee_item_id) next[`lines.${i}.fee_item_id`] = "Choose a fee item.";
      const amount = moneyText(l.amount);
      if (!amount) next[`lines.${i}.amount`] = "Amount is required.";
      else if (Number(amount) <= 0) next[`lines.${i}.amount`] = "Amount must be more than 0.";
      else if (Number(amount) > FEE_LIMITS.maxMoney)
        next[`lines.${i}.amount`] = "Amount is too large.";
      if (duplicates.has(i) && !next[`lines.${i}.fee_item_id`])
        next[`lines.${i}.fee_item_id`] = "This item is charged twice in the same term.";
    });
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
  const clearLineErrors = () =>
    setErrors((prev) =>
      Object.fromEntries(Object.entries(prev).filter(([k]) => !k.startsWith("lines"))),
    );

  const patchLine = (i: number, p: Partial<LineDraft>, field: keyof LineDraft) => {
    setLines((prev) => prev.map((l, j) => (j === i ? { ...l, ...p } : l)));
    change(`lines.${i}.${field}`);
    change("lines");
  };

  /** Rows shift when one goes, so their errors no longer line up: cleared. */
  const removeLine = (i: number) => {
    setLines((prev) => prev.filter((_, j) => j !== i));
    clearLineErrors();
  };

  const changeYear = (id: string) => {
    setYearId(id);
    change("academic_year_id");
    // A one-term line's term belongs to the old year.
    setLines((prev) => prev.map((l) => ({ ...l, term_id: "" })));
    clearLineErrors();
  };

  const cancel = () =>
    guard(() => {
      setErrors({});
      setFormError(null);
      router.push(STRUCTURES_HREF);
    });

  const title = saved ? saved.title : "New Fee Structure";

  return (
    <div className="flex h-full flex-col">
      <form onSubmit={submit} className="contents">
        <PageHeader
          crumbs={[
            { label: "Fees", href: "/fees" },
            { label: "Fee structures", href: STRUCTURES_HREF },
          ]}
          title={title}
          actions={
            <div className="flex flex-wrap items-center gap-2">
              {saved && canConfigure && (
                <>
                  <GhostButton
                    onClick={() => guard(() => setCopyOpen(true))}
                    disabled={dirty}
                    title={dirty ? "Save or discard your changes first" : "Make the same structure for another year"}
                  >
                    Copy to another year
                  </GhostButton>
                  <GhostButton
                    onClick={() => {
                      deleteMutation.reset();
                      setConfirmDelete(true);
                    }}
                  >
                    Delete
                  </GhostButton>
                </>
              )}
              <GhostButton onClick={cancel}>{readOnly ? "Back" : "Cancel"}</GhostButton>
              {!readOnly && (
                <PrimaryButton
                  type="submit"
                  disabled={mutation.isPending || (isEdit && !dirty)}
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
        <form onSubmit={submit}>
          {formError && (
            <div className="mx-6 mt-6 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
              {formError}
            </div>
          )}

          <FormSection heading="Who pays" columns={2}>
            <Field label="Academic year" required htmlFor="structure-year">
              <SearchableSelect
                id="structure-year"
                value={yearId}
                onChange={changeYear}
                options={yearOptions}
                placeholder="Choose a year"
                searchPlaceholder="Search years…"
                disabled={readOnly}
              />
              <FieldError message={errors.academic_year_id} />
            </Field>
            <Field label="Grade level" required htmlFor="structure-level">
              <SearchableSelect
                id="structure-level"
                value={levelId}
                onChange={(v) => {
                  setLevelId(v);
                  change("grade_level_id");
                }}
                options={levelOptions}
                placeholder="Choose a grade level"
                searchPlaceholder="Search grade levels…"
                disabled={readOnly}
              />
              <FieldError message={errors.grade_level_id} />
            </Field>
            <Field
              label="Programme"
              htmlFor="structure-programme"
              help="Leave blank for every class of the grade level. A programme's own structure wins over this one."
            >
              <SearchableSelect
                id="structure-programme"
                value={programmeId}
                onChange={(v) => {
                  setProgrammeId(v);
                  change("programme_id");
                }}
                options={programmeOptions}
                placeholder="All programmes of the grade level"
                searchPlaceholder="Search programmes…"
                disabled={readOnly}
              />
              <FieldError message={errors.programme_id} />
            </Field>
            <Field label="Notes">
              <ErpInput
                value={notes}
                maxLength={FEE_LIMITS.structureNotes}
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
              Leave the term blank to charge the item every term. &quot;New students only&quot; goes
              on a student&apos;s first term bill; &quot;optional&quot; only to students opted into it
              on their fees page.
            </p>
            <div className="overflow-x-auto">
              <table className="w-full min-w-[820px] text-sm">
                <thead className="border-b border-border bg-muted/40">
                  <tr>
                    <th className="px-3 py-2 text-left text-[13px] font-normal text-muted-foreground">Fee item</th>
                    <th className="px-3 py-2 text-left text-[13px] font-normal text-muted-foreground">Amount</th>
                    <th className="px-3 py-2 text-left text-[13px] font-normal text-muted-foreground">Term</th>
                    <th className="px-3 py-2 text-left text-[13px] font-normal text-muted-foreground">New students only</th>
                    <th className="px-3 py-2 text-left text-[13px] font-normal text-muted-foreground">Optional</th>
                    <th className="w-0 px-3 py-2"><span className="sr-only">Actions</span></th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-border">
                  {lines.map((l, i) => (
                    <tr key={l.key} className={duplicates.has(i) ? "bg-amber-500/5 align-top" : "align-top"}>
                      <td className="px-3 py-2 sm:w-64">
                        <SearchableSelect
                          value={l.fee_item_id}
                          onChange={(v) => patchLine(i, { fee_item_id: v }, "fee_item_id")}
                          options={itemOptionsFor(l.fee_item_id)}
                          placeholder={items === undefined ? "Loading items…" : "Choose an item"}
                          searchPlaceholder="Search items…"
                          disabled={readOnly}
                          floating
                        />
                        <FieldError message={errors[`lines.${i}.fee_item_id`]} />
                        {duplicates.has(i) && !errors[`lines.${i}.fee_item_id`] && (
                          <p className="mt-1 text-xs text-amber-700 dark:text-amber-400">
                            Charged twice in the same term.
                          </p>
                        )}
                      </td>
                      <td className="px-3 py-2">
                        <ErpInput
                          aria-label={`Amount of line ${i + 1}`}
                          className="w-36 text-right tabular-nums"
                          inputMode="decimal"
                          value={l.amount}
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
                      <td className="px-3 py-2 sm:w-48">
                        <SearchableSelect
                          value={l.term_id}
                          onChange={(v) => patchLine(i, { term_id: v }, "term_id")}
                          options={termOptions}
                          placeholder="Every term"
                          searchPlaceholder="Search terms…"
                          disabled={readOnly || !yearId}
                          floating
                        />
                        <FieldError message={errors[`lines.${i}.term_id`]} />
                      </td>
                      <td className="px-3 py-2 pt-3.5">
                        <input
                          type="checkbox"
                          aria-label={`Line ${i + 1}: new students only`}
                          checked={l.new_students_only}
                          disabled={readOnly}
                          onChange={(e) =>
                            patchLine(i, { new_students_only: e.target.checked }, "new_students_only")
                          }
                          className="size-4"
                        />
                      </td>
                      <td className="px-3 py-2 pt-3.5">
                        <input
                          type="checkbox"
                          aria-label={`Line ${i + 1}: optional`}
                          checked={l.is_optional}
                          disabled={readOnly}
                          onChange={(e) => patchLine(i, { is_optional: e.target.checked }, "is_optional")}
                          className="size-4"
                        />
                      </td>
                      <td className="px-3 py-2 pt-2.5">
                        {!readOnly && (
                          <button
                            type="button"
                            aria-label={`Remove line ${i + 1}`}
                            title="Remove line"
                            onClick={() => removeLine(i)}
                            className="flex size-7 items-center justify-center rounded-md text-muted-foreground hover:bg-muted hover:text-destructive"
                          >
                            <Trash2 className="size-3.5" />
                          </button>
                        )}
                      </td>
                    </tr>
                  ))}
                  {lines.length === 0 && (
                    <tr>
                      <td colSpan={6} className="px-3 py-4 text-center text-[13px] text-muted-foreground">
                        No lines yet: nothing would be billed.
                      </td>
                    </tr>
                  )}
                </tbody>
              </table>
            </div>
            <FieldError message={errors.lines} />
            <div className="flex flex-wrap items-center justify-between gap-3">
              {!readOnly ? (
                <GhostButton
                  onClick={() => setLines((prev) => [...prev, blankLine()])}
                  disabled={lines.length >= MAX_LINES}
                  title={lines.length >= MAX_LINES ? `A structure has at most ${MAX_LINES} lines` : undefined}
                >
                  <Plus className="size-3.5" aria-hidden="true" /> Add line
                </GhostButton>
              ) : (
                <span />
              )}
              <p className="text-[13px] text-muted-foreground">
                Every term, before optional and new-student lines:{" "}
                <span className="font-medium tabular-nums text-foreground">
                  {formatMoney(perTerm, currency)}
                </span>
              </p>
            </div>
          </FormSection>
        </form>

        {saved && (
          <div className="px-6 pb-8">
            <Chatter resModel={STRUCTURE_RES_MODEL} resId={saved.id} />
          </div>
        )}
      </div>

      <ConfirmDialog
        open={confirmDelete}
        title={`Delete ${saved?.title ?? "fee structure"}?`}
        message="Bills already made keep their lines; later billing runs won't find this structure."
        confirmLabel="Delete"
        destructive
        pending={deleteMutation.isPending}
        error={deleteMutation.error ?? undefined}
        onConfirm={() => deleteMutation.mutate()}
        onCancel={() => setConfirmDelete(false)}
      />
      {saved && (
        <CopyDialog
          open={copyOpen}
          structure={saved}
          years={(years ?? []).filter((y) => y.id !== saved.academic_year.id)}
          onClose={() => setCopyOpen(false)}
          onCopied={(copy) => {
            setCopyOpen(false);
            queryClient.invalidateQueries({ queryKey: queryKeys.fees.structures.all() });
            toast("Copied");
            router.push(`${STRUCTURES_HREF}/${copy.id}`);
          }}
        />
      )}
      {dialog}
    </div>
  );
}

function CopyDialog({
  open,
  structure,
  years,
  onClose,
  onCopied,
}: {
  open: boolean;
  structure: Structure;
  years: { id: string; name: string; is_current: boolean }[];
  onClose: () => void;
  onCopied: (copy: Structure) => void;
}) {
  return (
    <Modal open={open} onClose={onClose} title="Copy to another year">
      {open && (
        <CopyFields structure={structure} years={years} onClose={onClose} onCopied={onCopied} />
      )}
    </Modal>
  );
}

function CopyFields({
  structure,
  years,
  onClose,
  onCopied,
}: {
  structure: Structure;
  years: { id: string; name: string; is_current: boolean }[];
  onClose: () => void;
  onCopied: (copy: Structure) => void;
}) {
  const [yearId, setYearId] = useState("");
  const [errors, setErrors] = useState<FieldErrors>({});
  const [formError, setFormError] = useState<string | null>(null);
  const mutation = useMutation({
    mutationFn: () => copyStructure(structure.id, yearId),
    onSuccess: onCopied,
    onError: (err) => {
      setErrors(fieldErrorsFrom(err));
      setFormError(formErrorFrom(err, "Couldn't copy the fee structure."));
    },
  });
  const submit = (e: React.FormEvent) => {
    e.preventDefault();
    if (!yearId) {
      setErrors({ academic_year_id: "Choose the year to copy to." });
      return;
    }
    setErrors({});
    setFormError(null);
    mutation.mutate();
  };
  return (
    <form onSubmit={submit} className="space-y-4">
      <p className="text-[13px] text-muted-foreground">
        The same lines for {structure.grade_level.name}
        {structure.programme ? ` · ${structure.programme.name}` : ""} in another year. A line for
        one term goes to the term with the same number there.
      </p>
      {formError && !errors.academic_year_id && (
        <div className="rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
          {formError}
        </div>
      )}
      <Field label="Academic year" required htmlFor="copy-year">
        <SearchableSelect
          id="copy-year"
          value={yearId}
          onChange={(v) => {
            setYearId(v);
            setErrors({});
          }}
          options={years.map((y) => ({
            value: y.id,
            label: `${y.name}${y.is_current ? " (current)" : ""}`,
          }))}
          placeholder={years.length === 0 ? "No other academic years" : "Choose a year"}
          searchPlaceholder="Search years…"
        />
        <FieldError message={errors.academic_year_id} />
      </Field>
      <div className="flex justify-end gap-2 pt-1">
        <GhostButton onClick={onClose}>Cancel</GhostButton>
        <PrimaryButton type="submit" disabled={mutation.isPending || years.length === 0}>
          {mutation.isPending ? "Copying…" : "Copy"}
        </PrimaryButton>
      </div>
    </form>
  );
}

export function FeeStructureForm() {
  const params = useParams<{ id?: string }>();
  return (
    <PermissionGate
      appId="fees"
      action={params.id ? "read" : "configure"}
      fallback={<AccessDenied />}
    >
      <StructureLoader />
    </PermissionGate>
  );
}
