"use client";

/**
 * Create or edit a grading scale, saved whole: its bands, the grade levels
 * graded on it, whether reports show an aggregate, and whether it is the
 * school's default.
 *
 * A band holds only its lowest score; it runs up to the next band's lowest
 * score less 0.01 (the top band to 100), so a scale has no gaps and no
 * overlaps. The ranges column shows that as it is typed (`bandRanges`).
 * One band must start at 0. Grades and lowest scores are unique.
 *
 * The aggregate (Ghana's BECE/WASSCE style) adds the points of the subjects
 * always counted to the points of the student's best N other subjects:
 * lower is better.
 */

import { useMemo, useState } from "react";
import { useParams, useRouter } from "next/navigation";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Plus, Trash2 } from "lucide-react";

import { Chatter } from "@/components/shared/Chatter/Chatter";
import { AccessDenied } from "@/components/shared/AccessDenied";
import { ConfirmDialog } from "@/components/shared/ConfirmDialog";
import { sanitizeDecimalInput } from "@/components/shared/DecimalInput";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { RecordNotFound } from "@/components/shared/RecordNotFound";
import {
  CheckField,
  ErpInput,
  ErpTextarea,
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
import {
  EXM_LIMITS,
  SCALE_RES_MODEL,
  bandRanges,
  createGradingScale,
  deleteGradingScale,
  formatMark,
  getGradingScale,
  listGradingScales,
  updateGradingScale,
  type GradingScale,
  type GradingScaleInput,
} from "@/lib/exams";
import { queryKeys } from "@/lib/query-keys";
import { fetchGradeLevels, fetchSubjectOptions, refreshChatter } from "@/lib/school";
import { toast } from "@/lib/toast";
import { useAppPermissions } from "@/lib/use-app-permissions";
import { useUnsavedChanges } from "@/lib/use-unsaved-changes";

const LIST_HREF = "/exams/config/grading-scales";
const MAX_BANDS = 30;

interface BandDraft {
  /** Local key: rows keep their identity while being edited. */
  key: string;
  grade: string;
  min_score: string;
  interpretation: string;
  points: string;
}

let keySeq = 0;
const nextKey = () => `band-${++keySeq}`;

function FieldError({ message }: { message?: string }) {
  return message ? <p className="mt-1 text-xs text-destructive">{message}</p> : null;
}

function bandsFrom(scale?: GradingScale): BandDraft[] {
  if (!scale) return [{ key: nextKey(), grade: "", min_score: "0", interpretation: "", points: "" }];
  return scale.bands.map((b) => ({
    key: nextKey(),
    grade: b.grade,
    min_score: formatMark(b.min_score),
    interpretation: b.interpretation ?? "",
    points: b.points === null ? "" : String(b.points),
  }));
}

/** The bands as compared for "dirty": trimmed values in order. */
const bandsKey = (bands: BandDraft[]) =>
  JSON.stringify(
    bands.map((b) => [b.grade.trim(), b.min_score.trim(), b.interpretation.trim(), b.points.trim()]),
  );

const sortedIds = (ids: string[]) => JSON.stringify([...ids].sort());

/** Every problem with the bands at once, keyed like the API's
 *  (`bands.<index>.<field>`), plus `bands` for the scale as a whole. */
export function bandProblems(bands: BandDraft[]): FieldErrors {
  const out: FieldErrors = {};
  if (bands.length === 0) out.bands = "Add at least one band.";
  const grades = new Map<string, number>();
  const mins = new Map<string, number>();
  bands.forEach((b, i) => {
    const grade = b.grade.trim();
    if (!grade) out[`bands.${i}.grade`] = "Grade is required.";
    else {
      const k = grade.toLowerCase();
      if (grades.has(k)) out[`bands.${i}.grade`] = `Grade ${grade} is used twice.`;
      else grades.set(k, i);
    }
    const raw = b.min_score.trim();
    const min = Number(raw);
    if (!raw) out[`bands.${i}.min_score`] = "Lowest score is required.";
    else if (Number.isNaN(min)) out[`bands.${i}.min_score`] = "Lowest score must be a number.";
    else if (min >= 100) out[`bands.${i}.min_score`] = "Lowest score must be below 100.";
    else {
      const k = String(min);
      if (mins.has(k)) out[`bands.${i}.min_score`] = `Two bands start at ${formatMark(min)}.`;
      else mins.set(k, i);
    }
    const p = b.points.trim();
    if (p && (Number.isNaN(Number(p)) || Number(p) > 100))
      out[`bands.${i}.points`] = "Points must be between 0 and 100.";
  });
  if (bands.length > 0 && !out.bands && !mins.has("0")) {
    out.bands = "One band must start at 0, so every score has a grade.";
  }
  return out;
}

function GradingScaleLoader() {
  const params = useParams<{ id?: string }>();
  const id = params.id;
  const { data, isLoading, error } = useQuery({
    queryKey: queryKeys.exams.scales.detail(id ?? ""),
    queryFn: () => getGradingScale(id!),
    enabled: Boolean(id),
    staleTime: 0,
    retry: (count, err) => !isNotFound(err) && count < 2,
  });

  if (id && isNotFound(error)) {
    return <RecordNotFound listHref={LIST_HREF} listLabel="Grading scales" what="grading scale" />;
  }
  if (id && error && !data) {
    return (
      <div className="p-6 text-sm text-destructive">
        {formErrorFrom(error, "Couldn't load this grading scale.")}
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
  return <GradingScaleFields key={id ?? "new"} initial={data} />;
}

function GradingScaleFields({ initial }: { initial?: GradingScale }) {
  const router = useRouter();
  const queryClient = useQueryClient();
  const canConfigure = useAppPermissions("exams").has("configure");
  const readOnly = !canConfigure;
  const isEdit = Boolean(initial);

  const [saved, setSaved] = useState<GradingScale | undefined>(initial);
  const [name, setName] = useState(initial?.name ?? "");
  const [description, setDescription] = useState(initial?.description ?? "");
  const [isDefault, setIsDefault] = useState(initial?.is_default ?? false);
  const [bands, setBands] = useState<BandDraft[]>(() => bandsFrom(initial));
  const [levelIds, setLevelIds] = useState<string[]>(initial?.grade_levels.map((g) => g.id) ?? []);
  const [showAggregate, setShowAggregate] = useState(initial?.show_aggregate ?? false);
  const [aggSubjectIds, setAggSubjectIds] = useState<string[]>(
    initial?.aggregate_subjects.map((s) => s.id) ?? [],
  );
  const [bestOf, setBestOf] = useState(String(initial?.aggregate_best_of ?? 0));
  const [errors, setErrors] = useState<FieldErrors>({});
  const [formError, setFormError] = useState<string | null>(null);
  const [confirmDelete, setConfirmDelete] = useState(false);

  const { data: levels } = useQuery({
    queryKey: queryKeys.school.gradeLevels(true),
    queryFn: () => fetchGradeLevels(true),
  });
  const { data: subjects } = useQuery({
    queryKey: queryKeys.school.subjects.options(),
    queryFn: fetchSubjectOptions,
  });
  const { data: scales } = useQuery({
    queryKey: queryKeys.exams.scales.list(),
    queryFn: listGradingScales,
  });
  /** grade level id → the other scale it is on now. */
  const levelOwner = useMemo(() => {
    const map = new Map<string, string>();
    for (const s of scales ?? []) {
      if (s.id === saved?.id) continue;
      for (const g of s.grade_levels) map.set(g.id, s.name);
    }
    return map;
  }, [scales, saved?.id]);

  /** Ranges as they would print, matched back to the editor's rows. */
  const ranges = useMemo(() => {
    const numeric = bands
      .map((b, i) => ({ i, min_score: Number(b.min_score) }))
      .filter((b) => b.min_score >= 0 && b.min_score < 100 && !Number.isNaN(b.min_score) && bands[b.i].min_score.trim() !== "");
    const out = new Map<number, string>();
    for (const r of bandRanges(numeric)) {
      out.set(r.i, `${formatMark(r.min_score)} – ${formatMark(r.max_score)}`);
    }
    return out;
  }, [bands]);

  const dirty = saved
    ? name.trim() !== saved.name ||
      description.trim() !== (saved.description ?? "") ||
      isDefault !== saved.is_default ||
      bandsKey(bands) !== bandsKey(bandsFrom(saved)) ||
      sortedIds(levelIds) !== sortedIds(saved.grade_levels.map((g) => g.id)) ||
      showAggregate !== saved.show_aggregate ||
      sortedIds(aggSubjectIds) !== sortedIds(saved.aggregate_subjects.map((s) => s.id)) ||
      bestOf !== String(saved.aggregate_best_of)
    : Boolean(name.trim() || description.trim() || bands.some((b) => b.grade.trim()));

  const reset = (s: GradingScale) => {
    setName(s.name);
    setDescription(s.description ?? "");
    setIsDefault(s.is_default);
    setBands(bandsFrom(s));
    setLevelIds(s.grade_levels.map((g) => g.id));
    setShowAggregate(s.show_aggregate);
    setAggSubjectIds(s.aggregate_subjects.map((x) => x.id));
    setBestOf(String(s.aggregate_best_of));
  };

  const body = (): GradingScaleInput => ({
    name: name.trim(),
    description: description.trim() || null,
    bands: bands.map((b) => ({
      grade: b.grade.trim(),
      min_score: Number(b.min_score),
      interpretation: b.interpretation.trim() || null,
      points: b.points.trim() === "" ? null : Number(b.points),
    })),
    grade_level_ids: levelIds,
    show_aggregate: showAggregate,
    aggregate_subject_ids: showAggregate ? aggSubjectIds : [],
    aggregate_best_of: showAggregate ? Number(bestOf) : 0,
    is_default: isDefault,
  });

  const mutation = useMutation({
    mutationFn: () => (saved ? updateGradingScale(saved.id, body()) : createGradingScale(body())),
    onSuccess: (scale) => {
      setErrors({});
      setFormError(null);
      toast("Saved");
      setSaved(scale);
      reset(scale);
      queryClient.setQueryData(queryKeys.exams.scales.detail(scale.id), scale);
      queryClient.invalidateQueries({ queryKey: queryKeys.exams.scales.all() });
      queryClient.invalidateQueries({ queryKey: queryKeys.exams.settings() });
      refreshChatter(SCALE_RES_MODEL, scale.id);
      if (!isEdit) router.push(`${LIST_HREF}/${scale.id}`);
    },
    onError: (err) => {
      setErrors(fieldErrorsFrom(err));
      setFormError(formErrorFrom(err, "Couldn't save the grading scale."));
    },
  });

  const deleteMutation = useMutation({
    mutationFn: () => deleteGradingScale(saved!.id),
    onSuccess: () => {
      setConfirmDelete(false);
      queryClient.invalidateQueries({ queryKey: queryKeys.exams.scales.all() });
      toast("Deleted");
      router.push(LIST_HREF);
    },
  });

  const { guard, dialog } = useUnsavedChanges(
    dirty && !mutation.isPending && !deleteMutation.isPending,
  );

  const validate = (): boolean => {
    const next: FieldErrors = { ...bandProblems(bands) };
    if (!name.trim()) next.name = "Name is required.";
    if (showAggregate) {
      const n = Number(bestOf);
      if (!bestOf.trim() || !Number.isInteger(n)) next.aggregate_best_of = "Best other subjects must be a whole number.";
      else if (n < 0) next.aggregate_best_of = "Best other subjects can't be negative.";
      else if (n > EXM_LIMITS.bestOf)
        next.aggregate_best_of = `Best other subjects must be ${EXM_LIMITS.bestOf} or less.`;
      else if (n === 0 && aggSubjectIds.length === 0)
        next.aggregate_subject_ids = "Choose the subjects always counted, or how many best other subjects count.";
      if (!next.aggregate_subject_ids && bands.every((b) => b.points.trim() === ""))
        next.bands = "Give the bands points: the aggregate adds them up.";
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

  const patchBand = (i: number, p: Partial<BandDraft>, field: keyof BandDraft) => {
    setBands((prev) => prev.map((b, j) => (j === i ? { ...b, ...p } : b)));
    change(`bands.${i}.${field}`);
    change("bands");
  };

  /** Rows shift when one goes, so their errors no longer line up: cleared. */
  const removeBand = (i: number) => {
    setBands((prev) => prev.filter((_, j) => j !== i));
    setErrors((prev) =>
      Object.fromEntries(Object.entries(prev).filter(([k]) => !k.startsWith("bands"))),
    );
  };

  const addBand = () =>
    setBands((prev) => [
      ...prev,
      { key: nextKey(), grade: "", min_score: "", interpretation: "", points: "" },
    ]);

  const toggle = (list: string[], id: string) =>
    list.includes(id) ? list.filter((x) => x !== id) : [...list, id];

  const cancel = () =>
    guard(() => {
      setErrors({});
      setFormError(null);
      router.push(LIST_HREF);
    });

  const activeLevels = (levels ?? []).filter((l) => l.is_active || levelIds.includes(l.id));

  return (
    <div className="flex h-full flex-col">
      <form onSubmit={submit} className="contents">
        <PageHeader
          crumbs={[
            { label: "Exams", href: "/exams" },
            { label: "Grading scales", href: LIST_HREF },
          ]}
          title={saved ? saved.name : "New Grading Scale"}
          status={saved?.is_default ? <StatusPill tone="good">Default</StatusPill> : undefined}
          actions={
            <div className="flex flex-wrap items-center gap-2">
              {saved && canConfigure && (
                <GhostButton
                  disabled={saved.is_default}
                  title={
                    saved.is_default
                      ? "The default scale can't be deleted. Make another scale the default first."
                      : "Delete this scale"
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
          {formError && (
            <div className="mx-6 mt-6 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
              {formError}
            </div>
          )}

          <FormSection heading="Scale" columns={2}>
            <Field label="Name" required help='For example "WAEC 1–9" or "Primary A–F".'>
              <ErpInput
                value={name}
                maxLength={EXM_LIMITS.scaleName}
                disabled={readOnly}
                autoFocus={!isEdit}
                onChange={(e) => {
                  setName(e.target.value);
                  change("name");
                }}
              />
              <FieldError message={errors.name} />
            </Field>
            <Field label="Default" help="Grade levels with no scale of their own use the default.">
              <CheckField
                label="The school's default scale"
                checked={isDefault}
                disabled={readOnly || Boolean(saved?.is_default)}
                help={
                  saved?.is_default
                    ? "To change the default, make another scale the default."
                    : undefined
                }
                onChange={(v) => {
                  setIsDefault(v);
                  change("is_default");
                }}
              />
              <FieldError message={errors.is_default} />
            </Field>
            <Field label="Description" className="md:col-span-2">
              <ErpTextarea
                rows={2}
                value={description}
                maxLength={EXM_LIMITS.scaleDescription}
                disabled={readOnly}
                onChange={(e) => {
                  setDescription(e.target.value);
                  change("description");
                }}
              />
              <FieldError message={errors.description} />
            </Field>
          </FormSection>

          <FormSection heading="Bands" columns={1}>
            <p className="text-[13px] text-muted-foreground">
              A band runs from its lowest score up to the next band&apos;s, so there are no gaps.
              One band must start at 0. Points are what the aggregate adds up.
            </p>
            <div className="overflow-x-auto">
              <table className="w-full min-w-[640px] text-sm">
                <thead className="border-b border-border bg-muted/40">
                  <tr>
                    <th className="px-3 py-2 text-left text-[13px] font-normal text-muted-foreground">Grade</th>
                    <th className="px-3 py-2 text-left text-[13px] font-normal text-muted-foreground">Lowest score</th>
                    <th className="px-3 py-2 text-left text-[13px] font-normal text-muted-foreground">Range</th>
                    <th className="px-3 py-2 text-left text-[13px] font-normal text-muted-foreground">Meaning</th>
                    <th className="px-3 py-2 text-left text-[13px] font-normal text-muted-foreground">Points</th>
                    <th className="w-0 px-3 py-2"><span className="sr-only">Actions</span></th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-border">
                  {bands.map((b, i) => (
                    <tr key={b.key} className="align-top">
                      <td className="px-3 py-2">
                        <ErpInput
                          aria-label={`Grade of band ${i + 1}`}
                          className="w-24"
                          value={b.grade}
                          maxLength={EXM_LIMITS.grade}
                          disabled={readOnly}
                          placeholder="A1"
                          onChange={(e) => patchBand(i, { grade: e.target.value }, "grade")}
                        />
                        <FieldError message={errors[`bands.${i}.grade`]} />
                      </td>
                      <td className="px-3 py-2">
                        <ErpInput
                          aria-label={`Lowest score of band ${i + 1}`}
                          className="w-28"
                          inputMode="decimal"
                          value={b.min_score}
                          disabled={readOnly}
                          placeholder="75"
                          onChange={(e) =>
                            patchBand(
                              i,
                              { min_score: sanitizeDecimalInput(e.target.value, { decimalPlaces: 2 }) },
                              "min_score",
                            )
                          }
                        />
                        <FieldError message={errors[`bands.${i}.min_score`]} />
                      </td>
                      <td className="whitespace-nowrap px-3 py-2 pt-3.5 tabular-nums text-muted-foreground">
                        {ranges.get(i) ?? "—"}
                      </td>
                      <td className="px-3 py-2">
                        <ErpInput
                          aria-label={`Meaning of band ${i + 1}`}
                          value={b.interpretation}
                          maxLength={EXM_LIMITS.interpretation}
                          disabled={readOnly}
                          placeholder="Excellent"
                          onChange={(e) =>
                            patchBand(i, { interpretation: e.target.value }, "interpretation")
                          }
                        />
                        <FieldError message={errors[`bands.${i}.interpretation`]} />
                      </td>
                      <td className="px-3 py-2">
                        <ErpInput
                          aria-label={`Points of band ${i + 1}`}
                          className="w-24"
                          inputMode="decimal"
                          value={b.points}
                          disabled={readOnly}
                          placeholder="1"
                          onChange={(e) =>
                            patchBand(
                              i,
                              { points: sanitizeDecimalInput(e.target.value, { decimalPlaces: 1 }) },
                              "points",
                            )
                          }
                        />
                        <FieldError message={errors[`bands.${i}.points`]} />
                      </td>
                      <td className="px-3 py-2 pt-2.5">
                        {!readOnly && (
                          <button
                            type="button"
                            aria-label={`Remove band ${b.grade || i + 1}`}
                            title={bands.length === 1 ? "A scale needs at least one band" : "Remove band"}
                            disabled={bands.length === 1}
                            onClick={() => removeBand(i)}
                            className="flex size-7 items-center justify-center rounded-md text-muted-foreground hover:bg-muted hover:text-destructive disabled:cursor-not-allowed disabled:opacity-40"
                          >
                            <Trash2 className="size-3.5" />
                          </button>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <FieldError message={errors.bands} />
            {!readOnly && (
              <div>
                <GhostButton
                  onClick={addBand}
                  disabled={bands.length >= MAX_BANDS}
                  title={bands.length >= MAX_BANDS ? `A scale has at most ${MAX_BANDS} bands` : undefined}
                >
                  <Plus className="size-3.5" aria-hidden="true" /> Add band
                </GhostButton>
              </div>
            )}
          </FormSection>

          <FormSection heading="Grade levels" columns={1}>
            <p className="text-[13px] text-muted-foreground">
              The classes of these grade levels are graded on this scale. A grade level is on one
              scale at a time.
            </p>
            {activeLevels.length === 0 ? (
              <p className="text-[13px] text-muted-foreground">
                {levels === undefined ? "Loading grade levels…" : "No grade levels yet."}
              </p>
            ) : (
              <ul className="grid gap-2 sm:grid-cols-2 lg:grid-cols-3">
                {activeLevels.map((level) => {
                  const owner = levelOwner.get(level.id);
                  const checked = levelIds.includes(level.id);
                  return (
                    <li key={level.id}>
                      <CheckField
                        label={level.name}
                        checked={checked}
                        disabled={readOnly || (Boolean(owner) && !checked)}
                        help={owner && !checked ? `Graded on ${owner}.` : undefined}
                        onChange={() => {
                          setLevelIds((prev) => toggle(prev, level.id));
                          change("grade_level_ids");
                        }}
                      />
                    </li>
                  );
                })}
              </ul>
            )}
            <FieldError message={errors.grade_level_ids} />
          </FormSection>

          <FormSection heading="Aggregate" columns={1}>
            <CheckField
              label="Show an aggregate on reports and the broadsheet"
              help="The points of the subjects always counted plus the student's best other subjects (fewest points). Lower is better."
              checked={showAggregate}
              disabled={readOnly}
              onChange={(v) => {
                setShowAggregate(v);
                change("show_aggregate");
              }}
            />
            {showAggregate && (
              <>
                <Field
                  label="Best other subjects counted"
                  required
                  help="For example 2 for four core subjects plus the best two others."
                >
                  <ErpInput
                    type="number"
                    min={0}
                    max={EXM_LIMITS.bestOf}
                    step={1}
                    className="w-28"
                    value={bestOf}
                    disabled={readOnly}
                    onChange={(e) => {
                      setBestOf(e.target.value.replace(/[^0-9]/g, "").slice(0, 2));
                      change("aggregate_best_of");
                    }}
                  />
                  <FieldError message={errors.aggregate_best_of} />
                </Field>
                <div>
                  <p className="mb-2 text-[13px] text-foreground">Subjects always counted</p>
                  {(subjects ?? []).length === 0 ? (
                    <p className="text-[13px] text-muted-foreground">
                      {subjects === undefined ? "Loading subjects…" : "No subjects yet."}
                    </p>
                  ) : (
                    <ul className="grid gap-2 sm:grid-cols-2 lg:grid-cols-3">
                      {(subjects ?? []).map((s) => (
                        <li key={s.id}>
                          <CheckField
                            label={`${s.code} · ${s.name}`}
                            checked={aggSubjectIds.includes(s.id)}
                            disabled={readOnly}
                            onChange={() => {
                              setAggSubjectIds((prev) => toggle(prev, s.id));
                              change("aggregate_subject_ids");
                            }}
                          />
                        </li>
                      ))}
                    </ul>
                  )}
                  <FieldError message={errors.aggregate_subject_ids} />
                </div>
              </>
            )}
          </FormSection>
        </form>

        {saved && (
          <div className="px-6 pb-8">
            <Chatter resModel={SCALE_RES_MODEL} resId={saved.id} />
          </div>
        )}
      </div>

      <ConfirmDialog
        open={confirmDelete}
        title={`Delete ${saved?.name ?? "grading scale"}?`}
        message={
          saved && saved.grade_levels.length > 0
            ? `${saved.grade_levels.map((g) => g.name).join(", ")} will be graded on the default scale instead.`
            : "The scale is removed for good."
        }
        confirmLabel="Delete"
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

export function GradingScaleForm() {
  const params = useParams<{ id?: string }>();
  return (
    <PermissionGate
      appId="exams"
      action={params.id ? "read" : "configure"}
      fallback={<AccessDenied />}
    >
      <GradingScaleLoader />
    </PermissionGate>
  );
}
