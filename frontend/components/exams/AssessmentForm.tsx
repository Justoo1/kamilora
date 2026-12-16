"use client";

/**
 * Create or edit an assessment: one class subject in one term, of a type
 * (which says whether it counts towards the class score or the exam score),
 * out of some marks. A new one picks the term first, then one of the class
 * subjects the user may score (their own, or any for a Manager); the class
 * subject and term can't change afterwards, because the scores belong to
 * them. Published term reports lock it (read-only, with the reason), and
 * its audit trail (Chatter) lists every change and every score save.
 *
 * `?term_id=&class_subject_id=` prefill a new one (the score sheet's "New
 * assessment" link).
 */

import { useMemo, useState } from "react";
import Link from "next/link";
import { useParams, useRouter, useSearchParams } from "next/navigation";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Lock } from "lucide-react";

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
  StatusPill,
} from "@/components/erp";
import { useSettings } from "@/context/settings-context";
import {
  clearField,
  fieldErrorsFrom,
  formErrorFrom,
  isNotFound,
  type FieldErrors,
} from "@/lib/api-errors";
import {
  ASSESSMENT_RES_MODEL,
  COMPONENT_LABELS,
  EXM_LIMITS,
  createAssessment,
  deleteAssessment,
  formatMark,
  getAssessment,
  listAssessmentTypes,
  listClassSubjectOptions,
  updateAssessment,
  type Assessment,
  type AssessmentInput,
} from "@/lib/exams";
import { queryKeys } from "@/lib/query-keys";
import { defaultTermId, fetchAcademicYears, refreshChatter, termOptions } from "@/lib/school";
import { toast } from "@/lib/toast";
import { useAppPermissions } from "@/lib/use-app-permissions";
import { useUnsavedChanges } from "@/lib/use-unsaved-changes";

import { sheetHref } from "./AssessmentListContent";

const LIST_HREF = "/exams/assessments";

function FieldError({ message }: { message?: string }) {
  return message ? <p className="mt-1 text-xs text-destructive">{message}</p> : null;
}

/** "20", "12.5": a mark as the input holds it. */
const markText = (n: number | null | undefined) => (n === null || n === undefined ? "" : formatMark(n));

function AssessmentFormLoader() {
  const params = useParams<{ id?: string }>();
  const id = params.id;
  const { data, isLoading, error } = useQuery({
    queryKey: queryKeys.exams.assessments.detail(id ?? ""),
    queryFn: () => getAssessment(id!),
    enabled: Boolean(id),
    staleTime: 0,
    retry: (count, err) => !isNotFound(err) && count < 2,
  });

  if (id && isNotFound(error)) {
    return <RecordNotFound listHref={LIST_HREF} listLabel="Assessments" what="assessment" />;
  }
  if (id && error && !data) {
    return (
      <div className="p-6 text-sm text-destructive">
        {formErrorFrom(error, "Couldn't load this assessment.")}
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
  return <AssessmentFormFields key={id ?? "new"} initial={data} />;
}

function AssessmentFormFields({ initial }: { initial?: Assessment }) {
  const router = useRouter();
  const search = useSearchParams();
  const queryClient = useQueryClient();
  const perms = useAppPermissions("exams");
  const { formatDate } = useSettings();
  const isEdit = Boolean(initial);

  const [saved, setSaved] = useState<Assessment | undefined>(initial);
  const [termId, setTermId] = useState(initial?.term.id ?? search.get("term_id") ?? "");
  const [classSubjectId, setClassSubjectId] = useState(
    initial?.class_subject_id ?? search.get("class_subject_id") ?? "",
  );
  const [typeId, setTypeId] = useState(initial?.type.id ?? "");
  const [name, setName] = useState(initial?.name ?? "");
  const [date, setDate] = useState(initial?.date ?? "");
  const [maxMarks, setMaxMarks] = useState(markText(initial?.max_marks));
  const [description, setDescription] = useState(initial?.description ?? "");
  const [errors, setErrors] = useState<FieldErrors>({});
  const [formError, setFormError] = useState<string | null>(null);
  const [confirmDelete, setConfirmDelete] = useState(false);

  const locked = saved?.locked ?? false;
  const canEdit = saved
    ? saved.can_edit && !saved.locked && perms.canUpdate
    : perms.canCreate;
  const readOnly = !canEdit;

  const { data: years } = useQuery({
    queryKey: queryKeys.school.years(),
    queryFn: fetchAcademicYears,
  });
  // A new assessment opens on the current term.
  const effectiveTermId = termId || (!isEdit && years ? defaultTermId(years) : "");
  const termOpts = useMemo(() => termOptions(years ?? []), [years]);
  const term = useMemo(
    () => (years ?? []).flatMap((y) => y.terms).find((t) => t.id === effectiveTermId),
    [years, effectiveTermId],
  );

  const { data: classSubjects } = useQuery({
    queryKey: queryKeys.exams.classSubjects({ term_id: effectiveTermId }),
    queryFn: () => listClassSubjectOptions({ term_id: effectiveTermId }),
    enabled: !isEdit && Boolean(effectiveTermId),
  });
  const scorable = useMemo(() => (classSubjects ?? []).filter((c) => c.can_score), [classSubjects]);
  const classSubjectOptions = useMemo(
    () =>
      scorable.map((c) => ({
        value: c.id,
        label: `${c.name}${c.is_elective ? " (elective)" : ""}`,
      })),
    [scorable],
  );

  const { data: types } = useQuery({
    queryKey: queryKeys.exams.assessmentTypes(true),
    queryFn: () => listAssessmentTypes(true),
  });
  // Inactive types can't be picked for a new assessment, but an existing one
  // keeps showing its own.
  const typeOptions = useMemo(
    () =>
      (types ?? [])
        .filter((t) => t.is_active || t.id === saved?.type.id)
        .map((t) => ({
          value: t.id,
          label: `${t.name} — ${COMPONENT_LABELS[t.component]}${t.is_active ? "" : " (inactive)"}`,
        })),
    [types, saved?.type.id],
  );

  const dirty = saved
    ? typeId !== saved.type.id ||
      name.trim() !== saved.name ||
      (date || null) !== (saved.date ?? null) ||
      maxMarks !== markText(saved.max_marks) ||
      description.trim() !== (saved.description ?? "")
    : // A class subject prefilled from the link is not a change of the user's.
      Boolean(
        (classSubjectId && classSubjectId !== (search.get("class_subject_id") ?? "")) ||
          typeId ||
          name.trim() ||
          date ||
          maxMarks ||
          description.trim(),
      );

  const invalidate = (id: string) => {
    queryClient.invalidateQueries({ queryKey: queryKeys.exams.all() });
    refreshChatter(ASSESSMENT_RES_MODEL, id);
  };

  const mutation = useMutation({
    mutationFn: () => {
      const common = {
        type_id: typeId,
        name: name.trim(),
        date: date || null,
        max_marks: Number(maxMarks),
        description: description.trim() || null,
      };
      if (saved) return updateAssessment(saved.id, common);
      const body: AssessmentInput = {
        ...common,
        class_subject_id: classSubjectId,
        term_id: effectiveTermId,
      };
      return createAssessment(body);
    },
    onSuccess: (a) => {
      setErrors({});
      setFormError(null);
      toast("Saved");
      queryClient.setQueryData(queryKeys.exams.assessments.detail(a.id), a);
      invalidate(a.id);
      setSaved(a);
      setTypeId(a.type.id);
      setName(a.name);
      setDate(a.date ?? "");
      setMaxMarks(markText(a.max_marks));
      setDescription(a.description ?? "");
      if (!isEdit) router.push(`${LIST_HREF}/${a.id}`);
    },
    onError: (err) => {
      setErrors(fieldErrorsFrom(err));
      setFormError(formErrorFrom(err, "Couldn't save the assessment."));
    },
  });

  const deleteMutation = useMutation({
    mutationFn: () => deleteAssessment(saved!.id),
    onSuccess: () => {
      setConfirmDelete(false);
      queryClient.invalidateQueries({ queryKey: queryKeys.exams.all() });
      toast("Deleted");
      router.push(LIST_HREF);
    },
  });

  const { guard, dialog } = useUnsavedChanges(
    dirty && !mutation.isPending && !deleteMutation.isPending,
  );

  const validate = (): boolean => {
    const next: FieldErrors = {};
    if (!saved) {
      if (!effectiveTermId) next.term_id = "Term is required.";
      if (!classSubjectId) next.class_subject_id = "Class subject is required.";
    }
    if (!typeId) next.type_id = "Type is required.";
    if (!name.trim()) next.name = "Name is required.";
    const marks = Number(maxMarks);
    if (!maxMarks.trim()) next.max_marks = "Out of is required.";
    else if (Number.isNaN(marks)) next.max_marks = "Out of must be a number.";
    else if (marks <= 0) next.max_marks = "Out of must be more than 0.";
    else if (marks > EXM_LIMITS.maxMarks)
      next.max_marks = `Out of must be ${EXM_LIMITS.maxMarks} or less.`;
    if (date && term) {
      if (date < term.start_date || date > term.end_date)
        next.date = `Date must be within ${term.name} (${formatDate(term.start_date)} – ${formatDate(term.end_date)}).`;
    }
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

  const cancel = () =>
    guard(() => {
      setErrors({});
      setFormError(null);
      router.push(LIST_HREF);
    });

  const title = saved
    ? `${saved.school_class.name} · ${saved.subject.name} · ${saved.name}`
    : "New Assessment";

  const readOnlyReason = saved
    ? saved.locked
      ? "The class's term reports are published, so this assessment and its scores are read-only until they are reopened."
      : !saved.can_edit || !perms.canUpdate
        ? "You can only change assessments of the subjects you teach."
        : null
    : null;

  return (
    <div className="flex h-full flex-col">
      {/* Two forms, as ClassForm: the header's Save submits the first; the
          audit trail sits outside both (it has its own form). */}
      <form onSubmit={submit} className="contents">
        <PageHeader
          crumbs={[
            { label: "Exams", href: "/exams" },
            { label: "Assessments", href: LIST_HREF },
          ]}
          title={title}
          status={
            locked ? (
              <StatusPill tone="neutral">
                <Lock className="mr-1 inline size-3" aria-hidden="true" />
                Locked
              </StatusPill>
            ) : undefined
          }
          actions={
            <div className="flex flex-wrap items-center gap-2">
              {saved && (
                <Link
                  href={sheetHref(saved.class_subject_id, saved.term.id)}
                  className="text-[13px] text-primary hover:underline"
                >
                  {canEdit ? "Enter scores" : "View scores"}
                </Link>
              )}
              {saved && perms.canDelete && (
                <GhostButton
                  disabled={locked}
                  title={
                    locked
                      ? "Term reports are published: reopen them to delete this assessment."
                      : "Delete this assessment and its scores"
                  }
                  onClick={() => {
                    deleteMutation.reset();
                    setConfirmDelete(true);
                  }}
                >
                  Delete
                </GhostButton>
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
          {readOnlyReason && (
            <div className="mx-6 mt-6 rounded-lg border border-border bg-muted/40 px-4 py-3 text-sm text-muted-foreground">
              {readOnlyReason}
            </div>
          )}
          {formError && (
            <div className="mx-6 mt-6 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
              {formError}
            </div>
          )}

          <FormSection heading="Assessment" columns={2}>
            <Field label="Term" required htmlFor="assessment-term">
              {saved ? (
                <p className="py-1.5 text-sm" id="assessment-term">
                  {saved.term.name} · {saved.academic_year.name}
                </p>
              ) : (
                <SearchableSelect
                  id="assessment-term"
                  value={effectiveTermId}
                  onChange={(v) => {
                    setTermId(v);
                    setClassSubjectId("");
                    change("term_id");
                  }}
                  options={termOpts}
                  placeholder="Choose a term"
                  searchPlaceholder="Search terms…"
                  disabled={readOnly}
                />
              )}
              <FieldError message={errors.term_id} />
            </Field>

            <Field
              label="Class subject"
              required
              htmlFor="assessment-class-subject"
              help={saved ? undefined : "Only the subjects you may enter scores for are listed."}
            >
              {saved ? (
                <p className="truncate py-1.5 text-sm" id="assessment-class-subject" title={`${saved.school_class.name} · ${saved.subject.name}`}>
                  {saved.school_class.name} · {saved.subject.name}
                  {saved.teacher && (
                    <span className="text-muted-foreground"> — {saved.teacher.name}</span>
                  )}
                </p>
              ) : (
                <>
                  <SearchableSelect
                    id="assessment-class-subject"
                    value={classSubjectId}
                    onChange={(v) => {
                      setClassSubjectId(v);
                      change("class_subject_id");
                    }}
                    options={classSubjectOptions}
                    placeholder={effectiveTermId ? "Choose a class subject" : "Choose a term first"}
                    searchPlaceholder="Search classes and subjects…"
                    disabled={readOnly || !effectiveTermId}
                  />
                  {effectiveTermId && classSubjects && scorable.length === 0 && (
                    <p className="mt-1 text-xs text-muted-foreground">
                      You don&apos;t teach any subject in this term&apos;s classes.
                    </p>
                  )}
                </>
              )}
              <FieldError message={errors.class_subject_id} />
            </Field>

            <Field
              label="Type"
              required
              htmlFor="assessment-type"
              help="The type decides whether it counts towards the class score or the exam score."
            >
              <SearchableSelect
                id="assessment-type"
                value={typeId}
                onChange={(v) => {
                  setTypeId(v);
                  change("type_id");
                }}
                options={typeOptions}
                placeholder="Choose a type"
                searchPlaceholder="Search types…"
                disabled={readOnly}
              />
              <FieldError message={errors.type_id} />
            </Field>

            <Field label="Name" required help='For example "Class test 1".'>
              <ErpInput
                value={name}
                maxLength={EXM_LIMITS.assessmentName}
                disabled={readOnly}
                autoFocus={!isEdit}
                onChange={(e) => {
                  setName(e.target.value);
                  change("name");
                }}
              />
              <FieldError message={errors.name} />
            </Field>

            <Field label="Date" help={term ? `Within ${term.name}.` : undefined}>
              <ErpInput
                type="date"
                value={date}
                min={term?.start_date}
                max={term?.end_date}
                disabled={readOnly}
                onChange={(e) => {
                  setDate(e.target.value);
                  change("date");
                }}
              />
              <FieldError message={errors.date} />
            </Field>

            <Field
              label="Out of"
              required
              help="The most marks a student can get, for example 20 (up to 1000, 2 decimal places)."
            >
              <ErpInput
                inputMode="decimal"
                value={maxMarks}
                disabled={readOnly}
                onChange={(e) => {
                  setMaxMarks(sanitizeDecimalInput(e.target.value, { decimalPlaces: 2 }));
                  change("max_marks");
                }}
              />
              <FieldError message={errors.max_marks} />
            </Field>

            <Field label="Description" className="md:col-span-2">
              <ErpTextarea
                rows={3}
                value={description}
                maxLength={EXM_LIMITS.assessmentDescription}
                disabled={readOnly}
                onChange={(e) => {
                  setDescription(e.target.value);
                  change("description");
                }}
              />
              <FieldError message={errors.description} />
            </Field>
          </FormSection>

          {saved && (
            <FormSection heading="Scores" columns={2}>
              <Field label="Scores entered">
                <p className="text-sm tabular-nums">
                  {saved.scores_entered} of {saved.scores_expected}
                </p>
              </Field>
              <Field label="Counts towards">
                <p className="text-sm">{COMPONENT_LABELS[saved.component]}</p>
              </Field>
            </FormSection>
          )}
        </form>

        {saved && (
          <div className="px-6 pb-8">
            <Chatter resModel={ASSESSMENT_RES_MODEL} resId={saved.id} />
          </div>
        )}
      </div>

      <ConfirmDialog
        open={confirmDelete}
        title={`Delete ${saved?.name ?? "assessment"}?`}
        message={`The assessment is removed for good with its ${saved?.scores_entered ?? 0} score${saved?.scores_entered === 1 ? "" : "s"}. Students' results change to match.`}
        confirmLabel="Delete permanently"
        destructive
        pending={deleteMutation.isPending}
        error={deleteMutation.error ?? undefined}
        onConfirm={() => deleteMutation.mutate()}
        onCancel={() => setConfirmDelete(false)}
      />
      {dialog}
    </div>
  );
}

export function AssessmentForm() {
  const params = useParams<{ id?: string }>();
  return (
    <PermissionGate
      appId="exams"
      action={params.id ? "read" : "create"}
      fallback={<AccessDenied />}
    >
      <AssessmentFormLoader />
    </PermissionGate>
  );
}
