"use client";

/**
 * The school's exam settings: how a subject's result splits between the
 * class score and the exam score (the two weights add up to 100, 30/70 by
 * default), the pass mark, and the grading scale classes use when their
 * grade level has none of its own. Readers see the values; `configure`
 * edits them.
 */

import { useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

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
import {
  clearField,
  fieldErrorsFrom,
  formErrorFrom,
  type FieldErrors,
} from "@/lib/api-errors";
import {
  formatMark,
  getSettings,
  listGradingScales,
  updateSettings,
  type ExamSettings,
} from "@/lib/exams";
import { queryKeys } from "@/lib/query-keys";
import { toast } from "@/lib/toast";
import { useAppPermissions } from "@/lib/use-app-permissions";
import { useUnsavedChanges } from "@/lib/use-unsaved-changes";

function FieldError({ message }: { message?: string }) {
  return message ? <p className="mt-1 text-xs text-destructive">{message}</p> : null;
}

/** A whole number 0–100, or the reason it isn't. */
export function weightProblem(label: string, raw: string): string | null {
  if (!raw.trim()) return `${label} is required.`;
  const n = Number(raw);
  if (!Number.isInteger(n)) return `${label} must be a whole number.`;
  if (n < 0) return `${label} can't be negative.`;
  if (n > 100) return `${label} must be 100 or less.`;
  return null;
}

function SettingsInner() {
  const { data, error } = useQuery({
    queryKey: queryKeys.exams.settings(),
    queryFn: getSettings,
  });
  if (error && !data) {
    return (
      <div className="p-6 text-sm text-destructive">
        {formErrorFrom(error, "Couldn't load the exam settings.")}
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

function SettingsFields({ initial }: { initial: ExamSettings }) {
  const queryClient = useQueryClient();
  const canConfigure = useAppPermissions("exams").has("configure");
  const readOnly = !canConfigure;

  const [saved, setSaved] = useState(initial);
  const [classWeight, setClassWeight] = useState(String(initial.class_score_weight));
  const [examWeight, setExamWeight] = useState(String(initial.exam_weight));
  const [passMark, setPassMark] = useState(formatMark(initial.pass_mark));
  const [scaleId, setScaleId] = useState(initial.default_scale?.id ?? "");
  const [photos, setPhotos] = useState(initial.report_card_photos ?? true);
  const [errors, setErrors] = useState<FieldErrors>({});
  const [formError, setFormError] = useState<string | null>(null);

  const { data: scales } = useQuery({
    queryKey: queryKeys.exams.scales.list(),
    queryFn: listGradingScales,
  });
  const scaleOptions = useMemo(
    () => [
      { value: "", label: "No default scale" },
      ...(scales ?? []).map((s) => ({ value: s.id, label: s.name })),
    ],
    [scales],
  );

  const dirty =
    classWeight !== String(saved.class_score_weight) ||
    examWeight !== String(saved.exam_weight) ||
    passMark !== formatMark(saved.pass_mark) ||
    scaleId !== (saved.default_scale?.id ?? "") ||
    photos !== (saved.report_card_photos ?? true);

  const mutation = useMutation({
    mutationFn: () =>
      updateSettings({
        class_score_weight: Number(classWeight),
        exam_weight: Number(examWeight),
        pass_mark: Number(passMark),
        default_scale_id: scaleId || null,
        report_card_photos: photos,
      }),
    onSuccess: (next) => {
      setErrors({});
      setFormError(null);
      toast("Saved");
      setSaved(next);
      setClassWeight(String(next.class_score_weight));
      setExamWeight(String(next.exam_weight));
      setPassMark(formatMark(next.pass_mark));
      setScaleId(next.default_scale?.id ?? "");
      setPhotos(next.report_card_photos ?? true);
      queryClient.setQueryData(queryKeys.exams.settings(), next);
      queryClient.invalidateQueries({ queryKey: queryKeys.exams.all() });
    },
    onError: (err) => {
      setErrors(fieldErrorsFrom(err));
      setFormError(formErrorFrom(err, "Couldn't save the exam settings."));
    },
  });

  const { guard, dialog } = useUnsavedChanges(dirty && !mutation.isPending);

  const validate = (): boolean => {
    const next: FieldErrors = {};
    const cw = weightProblem("Class score weight", classWeight);
    const ew = weightProblem("Exam weight", examWeight);
    if (cw) next.class_score_weight = cw;
    if (ew) next.exam_weight = ew;
    if (!cw && !ew && Number(classWeight) + Number(examWeight) !== 100) {
      next.exam_weight = "Class score and exam weights must add up to 100.";
    }
    const pm = Number(passMark);
    if (!passMark.trim()) next.pass_mark = "Pass mark is required.";
    else if (Number.isNaN(pm)) next.pass_mark = "Pass mark must be a number.";
    else if (pm > 100) next.pass_mark = "Pass mark must be 100 or less.";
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
      setClassWeight(String(saved.class_score_weight));
      setExamWeight(String(saved.exam_weight));
      setPassMark(formatMark(saved.pass_mark));
      setScaleId(saved.default_scale?.id ?? "");
      setPhotos(saved.report_card_photos ?? true);
      setErrors({});
      setFormError(null);
    });

  const change = (field: string) => setErrors((prev) => clearField(prev, field));

  /** Typing one weight fills in the other, so the pair always adds to 100. */
  const setWeight = (which: "class" | "exam", raw: string) => {
    const value = raw.replace(/[^0-9]/g, "").slice(0, 3);
    const other = value === "" ? "" : String(Math.max(0, 100 - Number(value)));
    if (which === "class") {
      setClassWeight(value);
      if (value !== "" && Number(value) <= 100) setExamWeight(other);
    } else {
      setExamWeight(value);
      if (value !== "" && Number(value) <= 100) setClassWeight(other);
    }
    change("class_score_weight");
    change("exam_weight");
  };

  return (
    <form onSubmit={submit} className="flex h-full flex-col">
      <PageHeader
        crumbs={[{ label: "Exams", href: "/exams" }]}
        title="Exam settings"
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
        <FormSection heading="Subject results" columns={2}>
          <Field
            label="Class score weight (%)"
            required
            help="Class tests, homework, projects and other class work."
          >
            <ErpInput
              type="number"
              inputMode="numeric"
              min={0}
              max={100}
              step={1}
              value={classWeight}
              disabled={readOnly}
              onChange={(e) => setWeight("class", e.target.value)}
            />
            <FieldError message={errors.class_score_weight} />
          </Field>
          <Field label="Exam weight (%)" required help="The end-of-term exam. The two add up to 100.">
            <ErpInput
              type="number"
              inputMode="numeric"
              min={0}
              max={100}
              step={1}
              value={examWeight}
              disabled={readOnly}
              onChange={(e) => setWeight("exam", e.target.value)}
            />
            <FieldError message={errors.exam_weight} />
          </Field>
          <Field
            label="Pass mark"
            required
            help="A subject total at or above it counts as passed (0–100, 2 decimal places)."
          >
            <ErpInput
              inputMode="decimal"
              value={passMark}
              disabled={readOnly}
              onChange={(e) => {
                setPassMark(sanitizeDecimalInput(e.target.value, { decimalPlaces: 2 }));
                change("pass_mark");
              }}
            />
            <FieldError message={errors.pass_mark} />
          </Field>
          <Field
            label="Default grading scale"
            htmlFor="exam-default-scale"
            help="Used for every grade level that has no scale of its own."
          >
            <SearchableSelect
              id="exam-default-scale"
              value={scaleId}
              onChange={(v) => {
                setScaleId(v);
                change("default_scale_id");
              }}
              options={scaleOptions}
              placeholder="No default scale"
              searchPlaceholder="Search scales…"
              disabled={readOnly}
            />
            <FieldError message={errors.default_scale_id} />
          </Field>
          <Field
            label="Report cards"
            help="Print each student's photo from their School record on the card."
          >
            <CheckField
              label="Photos on report cards"
              checked={photos}
              onChange={setPhotos}
              disabled={readOnly}
            />
          </Field>
        </FormSection>
      </div>
      {dialog}
    </form>
  );
}

export function ExamSettingsForm() {
  return (
    <PermissionGate appId="exams" action="read" fallback={<AccessDenied />}>
      <SettingsInner />
    </PermissionGate>
  );
}
