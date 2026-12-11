"use client";

/**
 * Create or edit an academic year and its terms, saved together.
 *
 * The terms table is the year's whole term list: rows keep their id, so an
 * edit updates them in place; a row removed here is removed on save. The same
 * checks the API makes run here first, all at once (CB-18): end after start,
 * terms inside the year, no two terms overlapping, no repeated term number.
 * The API's own messages come back keyed like `terms.1.start_date` and land
 * under that cell.
 *
 * "Make current term" needs a saved term, so it is offered on saved rows and
 * only while nothing is unsaved.
 */

import { useState } from "react";
import { useParams, useRouter } from "next/navigation";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Plus, Trash2 } from "lucide-react";

import { AccessDenied } from "@/components/shared/AccessDenied";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { RecordNotFound } from "@/components/shared/RecordNotFound";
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
  isNotFound,
  type FieldErrors,
} from "@/lib/api-errors";
import { queryKeys } from "@/lib/query-keys";
import {
  MAX_LEN,
  YEAR_STATE_LABELS,
  createAcademicYear,
  fetchAcademicYear,
  setCurrentTerm,
  updateAcademicYear,
  type AcademicYear,
  type TermInput,
} from "@/lib/school";
import { toast } from "@/lib/toast";
import { useAppPermissions } from "@/lib/use-app-permissions";
import { useUnsavedChanges } from "@/lib/use-unsaved-changes";

function FieldError({ message }: { message?: string }) {
  return message ? <p className="mt-1 text-xs text-destructive">{message}</p> : null;
}

interface TermRow {
  key: string;
  id: string | null;
  name: string;
  sequence: string;
  start_date: string;
  end_date: string;
}

let rowSeq = 0;
const newKey = () => `row-${++rowSeq}`;

function rowsFrom(year?: AcademicYear): TermRow[] {
  return (year?.terms ?? []).map((t) => ({
    key: t.id,
    id: t.id,
    name: t.name,
    sequence: String(t.sequence),
    start_date: t.start_date,
    end_date: t.end_date,
  }));
}

function sameRows(a: TermRow[], b: TermRow[]): boolean {
  if (a.length !== b.length) return false;
  return a.every(
    (r, i) =>
      r.id === b[i].id &&
      r.name === b[i].name &&
      r.sequence === b[i].sequence &&
      r.start_date === b[i].start_date &&
      r.end_date === b[i].end_date,
  );
}

function YearFormLoader() {
  const params = useParams<{ id?: string }>();
  const id = params.id;
  const { data, isLoading, error } = useQuery({
    queryKey: queryKeys.school.year(id ?? ""),
    queryFn: () => fetchAcademicYear(id!),
    enabled: Boolean(id),
    staleTime: 0,
    retry: (count, err) => !isNotFound(err) && count < 2,
  });

  if (id && isNotFound(error)) {
    return (
      <RecordNotFound
        listHref="/school/config/academic-years"
        listLabel="Academic Years"
        what="academic year"
      />
    );
  }
  if (id && error && !data) {
    return (
      <div className="p-6 text-sm text-destructive">
        {formErrorFrom(error, "Couldn't load this academic year.")}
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
  // Keyed on the saved version too, so a save resets the form to what was stored.
  return <YearFormFields key={id ? `${id}-${data?.terms.map((t) => t.id).join()}` : "new"} initial={data} />;
}

function YearFormFields({ initial }: { initial?: AcademicYear }) {
  const router = useRouter();
  const queryClient = useQueryClient();
  const isEdit = Boolean(initial);
  const canConfigure = useAppPermissions("school").has("configure");

  const [name, setName] = useState(initial?.name ?? "");
  const [start, setStart] = useState(initial?.start_date ?? "");
  const [end, setEnd] = useState(initial?.end_date ?? "");
  const [isCurrent, setIsCurrent] = useState(initial?.is_current ?? false);
  const [terms, setTerms] = useState<TermRow[]>(() => rowsFrom(initial));
  const [errors, setErrors] = useState<FieldErrors>({});
  const [formError, setFormError] = useState<string | null>(null);

  const dirty = isEdit
    ? name.trim() !== initial!.name ||
      start !== initial!.start_date ||
      end !== initial!.end_date ||
      isCurrent !== initial!.is_current ||
      !sameRows(terms, rowsFrom(initial))
    : Boolean(name.trim() || start || end || isCurrent || terms.length);

  const termPayload = (): TermInput[] =>
    terms.map((t) => ({
      id: t.id,
      name: t.name.trim(),
      sequence: Number(t.sequence),
      start_date: t.start_date,
      end_date: t.end_date,
    }));

  const invalidate = () => {
    queryClient.invalidateQueries({ queryKey: queryKeys.school.years() });
    queryClient.invalidateQueries({ queryKey: queryKeys.school.dashboard() });
  };

  const mutation = useMutation({
    mutationFn: () => {
      const body = {
        name: name.trim(),
        start_date: start,
        end_date: end,
        is_current: isCurrent,
        terms: termPayload(),
      };
      return isEdit ? updateAcademicYear(initial!.id, body) : createAcademicYear(body);
    },
    onSuccess: (year) => {
      setErrors({});
      setFormError(null);
      toast("Saved");
      invalidate();
      queryClient.setQueryData(queryKeys.school.year(year.id), year);
      if (!isEdit) router.push(`/school/config/academic-years/${year.id}`);
    },
    onError: (err) => {
      setErrors(fieldErrorsFrom(err));
      setFormError(formErrorFrom(err, "Couldn't save the academic year."));
    },
  });

  const currentTermMutation = useMutation({
    mutationFn: (termId: string) => setCurrentTerm(termId),
    onSuccess: (year) => {
      invalidate();
      queryClient.setQueryData(queryKeys.school.year(year.id), year);
      toast("Current term changed");
    },
    onError: (err) =>
      toast(formErrorFrom(err, "Couldn't change the current term.") ?? "Couldn't change the current term.", "error"),
  });

  const { guard, dialog } = useUnsavedChanges(dirty && !mutation.isPending);

  const validate = (): boolean => {
    const next: FieldErrors = {};
    if (!name.trim()) next.name = "Name is required.";
    if (!start) next.start_date = "Start date is required.";
    if (!end) next.end_date = "End date is required.";
    if (start && end && end <= start) next.end_date = "End date must be after Start date.";

    const numbers = new Set<number>();
    const names = new Set<string>();
    terms.forEach((t, i) => {
      const at = `terms.${i}`;
      if (!t.name.trim()) next[`${at}.name`] = "Term name is required.";
      else if (names.has(t.name.trim().toLowerCase())) next[`${at}.name`] = "Two terms have this name.";
      names.add(t.name.trim().toLowerCase());
      const n = Number(t.sequence);
      if (!t.sequence.trim() || !Number.isInteger(n) || n < 1 || n > 12) {
        next[`${at}.sequence`] = "Term number must be a whole number from 1 to 12.";
      } else if (numbers.has(n)) {
        next[`${at}.sequence`] = `Term number ${n} is used twice.`;
      }
      numbers.add(n);
      if (!t.start_date) next[`${at}.start_date`] = "Start date is required.";
      if (!t.end_date) next[`${at}.end_date`] = "End date is required.";
      if (t.start_date && t.end_date && t.end_date <= t.start_date) {
        next[`${at}.end_date`] = "End date must be after Start date.";
      }
      if (start && end && t.start_date && t.end_date && (t.start_date < start || t.end_date > end)) {
        next[`${at}.start_date`] = "The term must lie within the academic year.";
      }
    });
    const ordered = terms
      .map((t, i) => ({ ...t, i }))
      .filter((t) => t.start_date && t.end_date)
      .sort((a, b) => a.start_date.localeCompare(b.start_date));
    for (let k = 1; k < ordered.length; k++) {
      if (ordered[k].start_date <= ordered[k - 1].end_date) {
        next[`terms.${ordered[k].i}.start_date`] ??=
          `Starts before ${ordered[k - 1].name.trim() || "the previous term"} ends. Terms can't overlap.`;
      }
    }
    setErrors(next);
    setFormError(null);
    return Object.keys(next).length === 0;
  };

  const submit = (e: React.FormEvent) => {
    e.preventDefault();
    if (!canConfigure) return;
    if (!validate()) return;
    mutation.mutate();
  };

  const change = (field: string) => setErrors((prev) => clearField(prev, field));

  const updateTerm = (index: number, patch: Partial<TermRow>, field: string) => {
    setTerms((prev) => prev.map((t, i) => (i === index ? { ...t, ...patch } : t)));
    change(`terms.${index}.${field}`);
    change("terms");
  };

  const addTerm = () => {
    const used = new Set(terms.map((t) => Number(t.sequence)));
    let n = 1;
    while (used.has(n)) n += 1;
    setTerms((prev) => [
      ...prev,
      { key: newKey(), id: null, name: `Term ${n}`, sequence: String(n), start_date: "", end_date: "" },
    ]);
    change("terms");
  };

  const removeTerm = (index: number) => {
    setTerms((prev) => prev.filter((_, i) => i !== index));
    // Row indexes shift; stale per-row errors would land on the wrong row.
    setErrors((prev) =>
      Object.fromEntries(Object.entries(prev).filter(([k]) => !k.startsWith("terms"))),
    );
  };

  const cancel = () =>
    guard(() => {
      setErrors({});
      setFormError(null);
      router.push("/school/config/academic-years");
    });

  const savedTerm = (row: TermRow) => initial?.terms.find((t) => t.id === row.id);
  const readOnly = !canConfigure;

  return (
    <form onSubmit={submit} className="flex h-full flex-col">
      <PageHeader
        crumbs={[
          { label: "School", href: "/school" },
          { label: "Academic Years", href: "/school/config/academic-years" },
        ]}
        title={isEdit ? initial!.name : "New Academic Year"}
        status={
          isEdit ? (
            <span className="flex shrink-0 items-center gap-1.5">
              <StatusPill tone={initial!.state === "active" ? "good" : initial!.state === "upcoming" ? "info" : "neutral"}>
                {YEAR_STATE_LABELS[initial!.state]}
              </StatusPill>
              {initial!.is_current && <StatusPill tone="good">Current</StatusPill>}
            </span>
          ) : undefined
        }
        actions={
          <div className="flex flex-wrap items-center gap-2">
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

      <div className="flex-1 overflow-y-auto">
        {formError && (
          <div className="mx-6 mt-6 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
            {formError}
          </div>
        )}

        <FormSection heading="Academic year" columns={2}>
          <Field label="Name" required help='For example "2025/26".'>
            <ErpInput
              value={name}
              maxLength={MAX_LEN.yearName}
              disabled={readOnly}
              autoFocus={!isEdit}
              onChange={(e) => {
                setName(e.target.value);
                change("name");
              }}
            />
            <FieldError message={errors.name} />
          </Field>
          <Field label="Current year" help="The year new classes, the dashboard and the student list use by default. Only one year is current.">
            <CheckField
              label="This is the current academic year"
              checked={isCurrent}
              disabled={readOnly}
              onChange={(v) => {
                setIsCurrent(v);
                change("is_current");
              }}
            />
            <FieldError message={errors.is_current} />
          </Field>
          <Field label="Start date" required>
            <ErpInput
              type="date"
              value={start}
              disabled={readOnly}
              onChange={(e) => {
                setStart(e.target.value);
                change("start_date");
              }}
            />
            <FieldError message={errors.start_date} />
          </Field>
          <Field label="End date" required>
            <ErpInput
              type="date"
              value={end}
              min={start || undefined}
              disabled={readOnly}
              onChange={(e) => {
                setEnd(e.target.value);
                change("end_date");
              }}
            />
            <FieldError message={errors.end_date} />
          </Field>
        </FormSection>

        <section className="border-b border-border">
          <div className="px-6 py-8 lg:pl-[12%] xl:pl-[16%]">
            <div className="mb-4 flex flex-wrap items-center justify-between gap-2">
              <h2 className="text-sm font-semibold text-foreground">Terms</h2>
              {!readOnly && (
                <GhostButton onClick={addTerm}>
                  <Plus className="size-3.5" aria-hidden="true" />
                  Add term
                </GhostButton>
              )}
            </div>
            <FieldError message={errors.terms} />
            <div className="overflow-x-auto">
              <table className="w-full min-w-[720px] text-sm">
                <thead className="border-b border-border bg-muted/40">
                  <tr className="text-left text-[13px] text-muted-foreground">
                    <th className="px-3 py-2 font-normal">Name</th>
                    <th className="w-24 px-3 py-2 font-normal">Number</th>
                    <th className="px-3 py-2 font-normal">Start</th>
                    <th className="px-3 py-2 font-normal">End</th>
                    <th className="px-3 py-2 font-normal">Current</th>
                    {!readOnly && <th className="w-0 px-3 py-2"><span className="sr-only">Actions</span></th>}
                  </tr>
                </thead>
                <tbody className="divide-y divide-border">
                  {terms.map((t, i) => {
                    const saved = savedTerm(t);
                    return (
                      <tr key={t.key} className="align-top">
                        <td className="px-3 py-2">
                          <ErpInput
                            aria-label={`Term ${i + 1} name`}
                            value={t.name}
                            maxLength={MAX_LEN.termName}
                            disabled={readOnly}
                            onChange={(e) => updateTerm(i, { name: e.target.value }, "name")}
                          />
                          <FieldError message={errors[`terms.${i}.name`]} />
                        </td>
                        <td className="px-3 py-2">
                          <ErpInput
                            aria-label={`Term ${i + 1} number`}
                            type="number"
                            min={1}
                            max={12}
                            step={1}
                            value={t.sequence}
                            disabled={readOnly}
                            onChange={(e) => updateTerm(i, { sequence: e.target.value }, "sequence")}
                          />
                          <FieldError message={errors[`terms.${i}.sequence`]} />
                        </td>
                        <td className="px-3 py-2">
                          <ErpInput
                            aria-label={`Term ${i + 1} start date`}
                            type="date"
                            value={t.start_date}
                            min={start || undefined}
                            max={end || undefined}
                            disabled={readOnly}
                            onChange={(e) => updateTerm(i, { start_date: e.target.value }, "start_date")}
                          />
                          <FieldError message={errors[`terms.${i}.start_date`]} />
                        </td>
                        <td className="px-3 py-2">
                          <ErpInput
                            aria-label={`Term ${i + 1} end date`}
                            type="date"
                            value={t.end_date}
                            min={t.start_date || start || undefined}
                            max={end || undefined}
                            disabled={readOnly}
                            onChange={(e) => updateTerm(i, { end_date: e.target.value }, "end_date")}
                          />
                          <FieldError message={errors[`terms.${i}.end_date`]} />
                        </td>
                        <td className="whitespace-nowrap px-3 py-2 pt-4">
                          {saved?.is_current ? (
                            <StatusPill tone="good">Current term</StatusPill>
                          ) : saved && canConfigure ? (
                            <button
                              type="button"
                              className="text-[13px] text-primary hover:underline disabled:cursor-not-allowed disabled:opacity-50"
                              disabled={dirty || currentTermMutation.isPending}
                              title={dirty ? "Save your changes first" : `Make ${saved.name} the current term`}
                              onClick={() => currentTermMutation.mutate(saved.id)}
                            >
                              Make current term
                            </button>
                          ) : (
                            <span className="text-[13px] text-muted-foreground">
                              {saved ? "" : "Save to set"}
                            </span>
                          )}
                        </td>
                        {!readOnly && (
                          <td className="px-3 py-2 pt-3">
                            <button
                              type="button"
                              aria-label={`Remove ${t.name || `term ${i + 1}`}`}
                              title="Remove this term"
                              onClick={() => removeTerm(i)}
                              className="flex size-7 items-center justify-center rounded-md text-muted-foreground hover:bg-muted hover:text-destructive"
                            >
                              <Trash2 className="size-4" />
                            </button>
                          </td>
                        )}
                      </tr>
                    );
                  })}
                  {terms.length === 0 && (
                    <tr>
                      <td colSpan={readOnly ? 5 : 6} className="px-3 py-6 text-center text-muted-foreground">
                        No terms yet.{!readOnly && " Add the year's terms or semesters."}
                      </td>
                    </tr>
                  )}
                </tbody>
              </table>
            </div>
          </div>
        </section>
      </div>
      {dialog}
    </form>
  );
}

export function AcademicYearForm() {
  const params = useParams<{ id?: string }>();
  // Viewing needs read; creating needs configure. Editing is offered only to
  // configure holders inside the form.
  return (
    <PermissionGate
      appId="school"
      action={params.id ? "read" : "configure"}
      fallback={<AccessDenied />}
    >
      <YearFormLoader />
    </PermissionGate>
  );
}
