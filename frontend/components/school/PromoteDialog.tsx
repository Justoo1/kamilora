"use client";

/**
 * End-of-year promotion for the students ticked on a class page.
 *
 * - Promote: into a class of a later year at a higher grade level.
 * - Repeat: into a class of a later year at the same grade level.
 * - Completed the school: no new class; the students are marked graduated.
 *
 * The server checks each rule and lists any student it skipped with the
 * reason; this dialog shows that list instead of closing.
 */

import { useMemo, useState } from "react";
import { useMutation, useQuery } from "@tanstack/react-query";

import { Modal } from "@/components/shared/Modal";
import { SearchableSelect } from "@/components/shared/SearchableSelect";
import { ErpInput, Field, GhostButton, PrimaryButton } from "@/components/erp";
import { useSettings } from "@/context/settings-context";
import { clearField, fieldErrorsFrom, formErrorFrom, type FieldErrors } from "@/lib/api-errors";
import { todayIsoInZone } from "@/lib/format";
import { queryKeys } from "@/lib/query-keys";
import { toast } from "@/lib/toast";
import {
  PROMOTION_ACTION_LABELS,
  fetchClassOptions,
  promoteClass,
  type ClassStudent,
  type PromotionAction,
  type PromotionResult,
  type SchoolClass,
} from "@/lib/school";

import { ClassFailureList, ClassFieldError } from "./ClassFailureList";

const ACTION_HELP: Record<PromotionAction, string> = {
  promote: "Into a class of a later academic year, at a higher grade level.",
  repeat: "Into a class of a later academic year, at the same grade level.",
  complete: "They finish the school: no new class, and their status becomes Graduated.",
};

export function PromoteDialog({
  schoolClass,
  students,
  onClose,
  onDone,
}: {
  schoolClass: SchoolClass;
  students: ClassStudent[];
  onClose: () => void;
  onDone: () => void;
}) {
  const { settings } = useSettings();
  const today = todayIsoInZone(settings.timezone);
  const [action, setAction] = useState<PromotionAction>("promote");
  const [targetId, setTargetId] = useState("");
  const [effectiveOn, setEffectiveOn] = useState("");
  const [errors, setErrors] = useState<FieldErrors>({});
  const [result, setResult] = useState<PromotionResult | null>(null);

  const { data: options = [] } = useQuery({
    queryKey: queryKeys.school.classes.options({ all: true }),
    queryFn: () => fetchClassOptions({ limit: 200 }),
  });
  const targetOptions = useMemo(
    () =>
      options
        .filter((o) => o.id !== schoolClass.id && o.academic_year !== schoolClass.academic_year.name)
        .map((o) => ({
          value: o.id,
          label: `${o.name} · ${o.academic_year} · ${o.grade_level} (${o.student_count}${
            o.capacity != null ? ` of ${o.capacity}` : ""
          })`,
        })),
    [options, schoolClass],
  );

  const needsTarget = action !== "complete";

  const mutation = useMutation({
    mutationFn: () =>
      promoteClass(schoolClass.id, {
        action,
        student_ids: students.map((s) => s.student_id),
        target_class_id: needsTarget ? targetId : null,
        effective_on: !needsTarget && effectiveOn ? effectiveOn : null,
      }),
    onSuccess: (res) => {
      setResult(res);
      if (res.moved > 0) {
        toast(`${res.moved} student${res.moved === 1 ? "" : "s"} moved on`);
        onDone();
      }
      if (res.failed.length === 0) onClose();
    },
    onError: (err) => setErrors(fieldErrorsFrom(err)),
  });

  const submit = () => {
    const next: FieldErrors = {};
    if (needsTarget && !targetId) next.target_class_id = "Target class is required.";
    if (!needsTarget && effectiveOn && effectiveOn > today)
      next.effective_on = "Effective date can't be in the future.";
    setErrors(next);
    if (Object.keys(next).length === 0) mutation.mutate();
  };

  const title = `Promote ${students.length} student${students.length === 1 ? "" : "s"} from ${schoolClass.name}`;
  const bannerError = mutation.error
    ? formErrorFrom(mutation.error, "Couldn't move the students on.")
    : null;

  if (result) {
    return (
      <Modal open onClose={onClose} title={title} maxWidth="max-w-lg">
        <div className="space-y-4">
          <p className="text-sm">
            {result.moved} student{result.moved === 1 ? " was" : "s were"} moved on.
          </p>
          <ClassFailureList
            heading={`${result.failed.length} skipped`}
            failures={result.failed}
          />
          <div className="flex justify-end">
            <PrimaryButton onClick={onClose}>Close</PrimaryButton>
          </div>
        </div>
      </Modal>
    );
  }

  return (
    <Modal open onClose={onClose} title={title} maxWidth="max-w-xl">
      <div className="space-y-4">
        <fieldset className="space-y-2">
          <legend className="mb-1 text-xs font-medium text-muted-foreground">What happens</legend>
          {(Object.keys(PROMOTION_ACTION_LABELS) as PromotionAction[]).map((a) => (
            <label key={a} className="flex cursor-pointer items-start gap-2 text-sm">
              <input
                type="radio"
                name="promotion-action"
                value={a}
                checked={action === a}
                onChange={() => {
                  setAction(a);
                  setErrors({});
                }}
                className="mt-1"
              />
              <span>
                <span className="font-medium">{PROMOTION_ACTION_LABELS[a]}</span>
                <span className="block text-xs text-muted-foreground">{ACTION_HELP[a]}</span>
              </span>
            </label>
          ))}
        </fieldset>

        {needsTarget ? (
          <Field
            label="Target class"
            required
            help="Create next year's classes first if they aren't listed."
          >
            <SearchableSelect
              value={targetId}
              onChange={(v) => {
                setTargetId(v);
                setErrors((p) => clearField(p, "target_class_id"));
              }}
              options={targetOptions}
              placeholder={targetOptions.length ? "Choose a class" : "No class in another year"}
              searchPlaceholder="Search classes…"
            />
            <ClassFieldError message={errors.target_class_id} />
          </Field>
        ) : (
          <Field label="Graduated on" help="Leave empty for today, or the year's last day if it has ended.">
            <ErpInput
              type="date"
              max={today}
              value={effectiveOn}
              onChange={(e) => {
                setEffectiveOn(e.target.value);
                setErrors((p) => clearField(p, "effective_on"));
              }}
            />
            <ClassFieldError message={errors.effective_on} />
          </Field>
        )}

        <p className="text-xs text-muted-foreground">
          {students
            .map((s) => s.full_name)
            .slice(0, 8)
            .join(", ")}
          {students.length > 8 && ` and ${students.length - 8} more`}
        </p>

        {bannerError && (
          <div className="rounded-md border border-destructive/30 bg-destructive/5 px-3 py-2 text-sm text-destructive">
            {bannerError}
          </div>
        )}

        <div className="flex justify-end gap-2">
          <GhostButton onClick={onClose}>Cancel</GhostButton>
          <PrimaryButton onClick={submit} disabled={mutation.isPending}>
            {mutation.isPending ? "Working…" : PROMOTION_ACTION_LABELS[action]}
          </PrimaryButton>
        </div>
      </div>
    </Modal>
  );
}
