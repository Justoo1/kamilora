"use client";

/**
 * An application's fields: the whole page on /admissions/applications/new
 * (the office enters an application for a family who came in), and the edit
 * mode of the details on /admissions/applications/[id].
 *
 * The checks mirror `backend/app/api/v1/admissions/schemas.py`, with the same
 * wording and the same field keys (`guardians.0.email`), so a message from the
 * server lands under the same input as one found here. Saving an edit sends
 * only what changed, so the history records exactly that; the guardians are
 * one stored value and travel whole.
 */

import { useId, useMemo, useState } from "react";
import { useRouter } from "next/navigation";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { AccessDenied } from "@/components/shared/AccessDenied";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { SearchableSelect } from "@/components/shared/SearchableSelect";
import {
  ErpInput,
  ErpSelect,
  ErpTextarea,
  Field,
  FormSection,
  GhostButton,
  PageHeader,
  PrimaryButton,
} from "@/components/erp";
import { useSettings } from "@/context/settings-context";
import { clearField, fieldErrorsFrom, formErrorFrom, type FieldErrors } from "@/lib/api-errors";
import { todayIsoInZone } from "@/lib/format";
import { queryKeys } from "@/lib/query-keys";
import { refreshChatter } from "@/lib/school";
import { toast } from "@/lib/toast";
import { useUnsavedChanges } from "@/lib/use-unsaved-changes";
import {
  ADM_LIMITS,
  APPLICATION_RES_MODEL,
  GENDER_LABELS,
  RELATIONSHIPS,
  RELATIONSHIP_LABELS,
  createApplication,
  fetchOptions,
  updateApplication,
  type Application,
  type ApplicationInput,
  type Gender,
  type GuardianInput,
  type Relationship,
} from "@/lib/admissions";

const LIST_HREF = "/admissions/applications";

// The server's own patterns (schemas.py `_EMAIL`, `_PHONE`).
const EMAIL = /^[^@\s]+@[^@\s]+\.[^@\s]+$/;
const PHONE = /^[0-9+()\-.\s]{5,32}$/;

const GUARDIAN_TITLES = ["First guardian", "Second guardian"] as const;
const RELATIONSHIP_OPTIONS = RELATIONSHIPS.map((r) => ({ value: r, label: RELATIONSHIP_LABELS[r] }));

function FieldError({ message }: { message?: string }) {
  return message ? (
    <p role="alert" className="mt-1 text-xs text-destructive">
      {message}
    </p>
  ) : null;
}

// ── Values ────────────────────────────────────────────────────────────────────

type GuardianTextKey = "name" | "phone" | "email" | "address" | "occupation";

interface GuardianValues {
  name: string;
  relationship: Relationship;
  phone: string;
  email: string;
  address: string;
  occupation: string;
}

/** Every field as the inputs hold it: strings, "" for empty. */
interface Values {
  first_name: string;
  middle_name: string;
  last_name: string;
  gender: Gender | "";
  date_of_birth: string;
  grade_level_id: string;
  previous_school: string;
  address: string;
  city: string;
  medical_notes: string;
  notes: string;
  guardians: GuardianValues[];
}

type TextKey =
  | "first_name"
  | "middle_name"
  | "last_name"
  | "previous_school"
  | "address"
  | "city"
  | "medical_notes"
  | "notes";

const EMPTY_GUARDIAN: GuardianValues = {
  name: "",
  relationship: "guardian",
  phone: "",
  email: "",
  address: "",
  occupation: "",
};

function knownRelationship(value: string): Relationship {
  return (RELATIONSHIPS as readonly string[]).includes(value) ? (value as Relationship) : "guardian";
}

function valuesFrom(a?: Application): Values {
  const guardians = (a?.guardians ?? []).slice(0, 2).map((g) => ({
    name: g.name ?? "",
    relationship: knownRelationship(g.relationship),
    phone: g.phone ?? "",
    email: g.email ?? "",
    address: g.address ?? "",
    occupation: g.occupation ?? "",
  }));
  return {
    first_name: a?.first_name ?? "",
    middle_name: a?.middle_name ?? "",
    last_name: a?.last_name ?? "",
    gender: a?.gender ?? "",
    date_of_birth: a?.date_of_birth ?? "",
    grade_level_id: a?.grade_level.id ?? "",
    previous_school: a?.previous_school ?? "",
    address: a?.address ?? "",
    city: a?.city ?? "",
    medical_notes: a?.medical_notes ?? "",
    notes: a?.notes ?? "",
    guardians: guardians.length > 0 ? guardians : [{ ...EMPTY_GUARDIAN }],
  };
}

const text = (s: string) => s.trim() || null;

function guardianPayload(g: GuardianValues): GuardianInput {
  return {
    name: g.name.trim(),
    relationship: g.relationship,
    phone: text(g.phone),
    email: text(g.email),
    address: text(g.address),
    occupation: text(g.occupation),
  };
}

/** What the API takes: trimmed text, null for empty. */
function payloadFrom(v: Values): Required<ApplicationInput> {
  return {
    grade_level_id: v.grade_level_id,
    first_name: v.first_name.trim(),
    middle_name: text(v.middle_name),
    last_name: v.last_name.trim(),
    gender: v.gender || null,
    date_of_birth: v.date_of_birth,
    previous_school: text(v.previous_school),
    address: text(v.address),
    city: text(v.city),
    medical_notes: text(v.medical_notes),
    guardians: v.guardians.map(guardianPayload),
    notes: text(v.notes),
  };
}

const sameName = (a: string, b: string) =>
  a.trim().replace(/\s+/g, " ").toLowerCase() === b.trim().replace(/\s+/g, " ").toLowerCase();

/** Every problem at once (CB-18), keyed as the server keys them. */
function problemsIn(v: Values, today: string): FieldErrors {
  const next: FieldErrors = {};
  if (!v.first_name.trim()) next.first_name = "First name is required.";
  if (!v.last_name.trim()) next.last_name = "Last name is required.";
  if (!v.date_of_birth) {
    next.date_of_birth = "Date of birth is required.";
  } else if (v.date_of_birth > today) {
    next.date_of_birth = "Date of birth can't be in the future.";
  } else if (Number(v.date_of_birth.slice(0, 4)) < Number(today.slice(0, 4)) - ADM_LIMITS.maxAgeYears) {
    next.date_of_birth = "Date of birth is too long ago. Check the year.";
  }
  if (!v.grade_level_id) next.grade_level_id = "Applying for is required.";

  v.guardians.forEach((g, i) => {
    if (!g.name.trim()) next[`guardians.${i}.name`] = "Name is required.";
    const phone = g.phone.trim();
    if (phone && (!PHONE.test(phone) || phone.replace(/\D/g, "").length < 5)) {
      next[`guardians.${i}.phone`] = "Phone is not a phone number.";
    }
    if (g.email.trim() && !EMAIL.test(g.email.trim())) {
      next[`guardians.${i}.email`] = "Email is not an email address.";
    }
  });
  const [first, second] = v.guardians;
  if (!first.phone.trim() && !first.email.trim()) {
    next["guardians.0.phone"] = "Give a phone number or an email for the first guardian.";
  }
  if (second && first.name.trim() && sameName(first.name, second.name)) {
    next["guardians.1.name"] = "The second guardian is the same person as the first.";
  }
  return next;
}

/** The keys an input on this form shows a message under. */
function ownedKeys(v: Values): Set<string> {
  const keys = new Set<string>([
    "first_name",
    "middle_name",
    "last_name",
    "gender",
    "date_of_birth",
    "grade_level_id",
    "previous_school",
    "address",
    "city",
    "medical_notes",
    "notes",
  ]);
  v.guardians.forEach((_, i) => {
    for (const k of ["name", "relationship", "phone", "email", "address", "occupation"]) {
      keys.add(`guardians.${i}.${k}`);
    }
  });
  return keys;
}

// ── The form ──────────────────────────────────────────────────────────────────

export function ApplicationForm({
  application,
  onSaved,
  onClose,
}: {
  /** The application being edited; left out for a new one. */
  application?: Application;
  /** Edit mode: called with the saved application. */
  onSaved?: (application: Application) => void;
  /** Edit mode: called when the person cancels. */
  onClose?: () => void;
}) {
  const router = useRouter();
  const queryClient = useQueryClient();
  const { settings } = useSettings();
  const isEdit = Boolean(application);
  const today = todayIsoInZone(settings.timezone);
  const gradeId = useId();

  const original = useMemo(() => valuesFrom(application), [application]);
  const [values, setValues] = useState<Values>(original);
  const [errors, setErrors] = useState<FieldErrors>({});
  const [formError, setFormError] = useState<string | null>(null);

  const { data: options, isLoading: optionsLoading } = useQuery({
    queryKey: queryKeys.admissions.options(),
    queryFn: fetchOptions,
  });
  const gradeOptions = useMemo(() => {
    const levels = [...(options?.grade_levels ?? [])];
    // The application's own level stays choosable even if it is no longer offered.
    if (application && !levels.some((l) => l.id === application.grade_level.id)) {
      levels.unshift(application.grade_level);
    }
    return levels.map((l) => ({ value: l.id, label: l.name }));
  }, [options, application]);

  const set = <K extends keyof Values>(key: K, value: Values[K]) => {
    setValues((prev) => ({ ...prev, [key]: value }));
    setErrors((prev) => clearField(prev, key));
  };

  const setGuardian = <K extends keyof GuardianValues>(index: number, key: K, value: GuardianValues[K]) => {
    setValues((prev) => ({
      ...prev,
      guardians: prev.guardians.map((g, i) => (i === index ? { ...g, [key]: value } : g)),
    }));
    setErrors((prev) => {
      let next = clearField(prev, `guardians.${index}.${key}`);
      // "A phone or an email" sits under Phone and is answered by either.
      if (index === 0 && key === "email") next = clearField(next, "guardians.0.phone");
      // "The same person" sits under the second name and is answered by either name.
      if (key === "name") next = clearField(next, "guardians.1.name");
      return next;
    });
  };

  const addSecond = () => {
    setValues((prev) => ({ ...prev, guardians: [prev.guardians[0], { ...EMPTY_GUARDIAN }] }));
  };
  const removeSecond = () => {
    setValues((prev) => ({ ...prev, guardians: [prev.guardians[0]] }));
    setErrors((prev) =>
      Object.fromEntries(Object.entries(prev).filter(([key]) => !key.startsWith("guardians.1."))),
    );
  };

  const payload = payloadFrom(values);
  const before = payloadFrom(original);
  const changed = (Object.keys(payload) as (keyof typeof payload)[]).filter(
    (k) => JSON.stringify(payload[k]) !== JSON.stringify(before[k]),
  );
  const dirty = changed.length > 0;

  const mutation = useMutation({
    mutationFn: () => {
      if (!application) return createApplication(payload);
      const diff: Partial<ApplicationInput> = {};
      for (const key of changed) {
        (diff as Record<string, unknown>)[key] = payload[key];
      }
      return updateApplication(application.id, diff);
    },
    onSuccess: (saved) => {
      setErrors({});
      setFormError(null);
      queryClient.setQueryData(queryKeys.admissions.applications.detail(saved.id), saved);
      queryClient.invalidateQueries({ queryKey: queryKeys.admissions.applications.all() });
      if (isEdit) {
        toast("Saved");
        refreshChatter(APPLICATION_RES_MODEL, saved.id);
        onSaved?.(saved);
      } else {
        toast("Application saved");
        router.push(`${LIST_HREF}/${saved.id}`);
      }
    },
    onError: (err) => {
      const fromServer = fieldErrorsFrom(err);
      const owned = ownedKeys(values);
      // A message for something no input here shows goes in the banner, never nowhere.
      const stray = Object.entries(fromServer)
        .filter(([key]) => !owned.has(key))
        .map(([, message]) => message);
      setErrors(Object.fromEntries(Object.entries(fromServer).filter(([key]) => owned.has(key))));
      setFormError(
        stray.length > 0 ? stray.join(" ") : formErrorFrom(err, "The application couldn't be saved. Please try again."),
      );
    },
  });

  const { guard, dialog } = useUnsavedChanges(dirty && !mutation.isPending && !mutation.isSuccess);

  const save = () => {
    if (mutation.isPending || !dirty) return;
    const next = problemsIn(values, today);
    setErrors(next);
    setFormError(null);
    if (Object.keys(next).length > 0) return;
    mutation.mutate();
  };

  const cancel = () =>
    guard(() => {
      setErrors({});
      setFormError(null);
      if (isEdit) onClose?.();
      else router.push(LIST_HREF);
    });

  const textInput = (key: TextKey, max: number, extra?: React.InputHTMLAttributes<HTMLInputElement>) => (
    <>
      <ErpInput
        value={values[key]}
        maxLength={max}
        aria-invalid={errors[key] ? true : undefined}
        onChange={(e) => set(key, e.target.value)}
        {...extra}
      />
      <FieldError message={errors[key]} />
    </>
  );

  const guardianInput = (
    index: number,
    key: GuardianTextKey,
    max: number,
    extra?: React.InputHTMLAttributes<HTMLInputElement>,
  ) => {
    const message = errors[`guardians.${index}.${key}`];
    return (
      <>
        <ErpInput
          value={values.guardians[index][key]}
          maxLength={max}
          aria-invalid={message ? true : undefined}
          onChange={(e) => setGuardian(index, key, e.target.value)}
          {...extra}
        />
        <FieldError message={message} />
      </>
    );
  };

  const saveTitle = !dirty ? (isEdit ? "Nothing has changed yet" : "Nothing has been entered yet") : undefined;
  const actions = (
    <div className="flex flex-wrap items-center gap-2">
      <GhostButton onClick={cancel} disabled={mutation.isPending}>
        Cancel
      </GhostButton>
      <PrimaryButton onClick={save} disabled={mutation.isPending || !dirty} title={saveTitle}>
        {mutation.isPending ? "Saving…" : isEdit ? "Save changes" : "Save application"}
      </PrimaryButton>
    </div>
  );

  const body = (
    <>
      {formError && (
        <div
          role="alert"
          className="mx-6 mt-6 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive"
        >
          {formError}
        </div>
      )}

      <form
        noValidate
        onSubmit={(e) => {
          e.preventDefault();
          save();
        }}
      >
        {/* Lets Enter in a field save, as in every other form. */}
        <button type="submit" hidden aria-hidden tabIndex={-1} />

        <FormSection heading="Child" columns={2} gutter={!isEdit}>
          <Field label="First name" required>
            {textInput("first_name", ADM_LIMITS.namePart, { autoFocus: !isEdit })}
          </Field>
          <Field label="Middle name">{textInput("middle_name", ADM_LIMITS.namePart)}</Field>
          <Field label="Last name" required>
            {textInput("last_name", ADM_LIMITS.namePart)}
          </Field>
          <Field label="Gender">
            <ErpSelect value={values.gender} onChange={(e) => set("gender", e.target.value as Gender | "")}>
              <option value="">—</option>
              {(Object.keys(GENDER_LABELS) as Gender[]).map((g) => (
                <option key={g} value={g}>
                  {GENDER_LABELS[g]}
                </option>
              ))}
            </ErpSelect>
            <FieldError message={errors.gender} />
          </Field>
          <Field label="Date of birth" required>
            <ErpInput
              type="date"
              max={today}
              value={values.date_of_birth}
              aria-invalid={errors.date_of_birth ? true : undefined}
              onChange={(e) => set("date_of_birth", e.target.value)}
            />
            <FieldError message={errors.date_of_birth} />
          </Field>
          <Field
            label="Applying for"
            required
            htmlFor={gradeId}
            help={
              !optionsLoading && gradeOptions.length === 0
                ? "No grade levels are set up yet. Add them in School first."
                : undefined
            }
          >
            <SearchableSelect
              id={gradeId}
              value={values.grade_level_id}
              onChange={(v) => set("grade_level_id", v)}
              options={gradeOptions}
              placeholder={optionsLoading ? "Loading…" : "Choose a grade level"}
              searchPlaceholder="Search grade levels…"
            />
            <FieldError message={errors.grade_level_id} />
          </Field>
          <Field label="Previous school">{textInput("previous_school", ADM_LIMITS.school)}</Field>
          <Field label="Address">{textInput("address", ADM_LIMITS.address)}</Field>
          <Field label="Town or city">{textInput("city", ADM_LIMITS.city)}</Field>
          <Field label="Medical notes" help="Allergies, conditions, medication.">
            <ErpTextarea
              rows={3}
              maxLength={ADM_LIMITS.notes}
              value={values.medical_notes}
              onChange={(e) => set("medical_notes", e.target.value)}
            />
            <FieldError message={errors.medical_notes} />
          </Field>
        </FormSection>

        <FormSection heading="Guardians" columns={1} gutter={!isEdit}>
          {values.guardians.map((guardian, index) => (
            <GuardianGroup
              key={index}
              title={GUARDIAN_TITLES[index]}
              note={index === 0 ? "The school writes to this guardian." : undefined}
              onRemove={index === 1 ? removeSecond : undefined}
            >
              <Field label="Name" required>
                {guardianInput(index, "name", ADM_LIMITS.person)}
              </Field>
              <RelationshipField
                value={guardian.relationship}
                onChange={(v) => setGuardian(index, "relationship", v)}
                error={errors[`guardians.${index}.relationship`]}
              />
              <Field label="Phone">{guardianInput(index, "phone", ADM_LIMITS.phone, { type: "tel" })}</Field>
              <Field label="Email">{guardianInput(index, "email", ADM_LIMITS.email, { type: "email" })}</Field>
              <Field label="Address">{guardianInput(index, "address", ADM_LIMITS.address)}</Field>
              <Field label="Occupation">{guardianInput(index, "occupation", ADM_LIMITS.occupation)}</Field>
            </GuardianGroup>
          ))}
          {values.guardians.length < 2 && (
            <div>
              <GhostButton onClick={addSecond}>Add a second guardian</GhostButton>
            </div>
          )}
        </FormSection>

        <FormSection heading="Office notes" columns={1} gutter={!isEdit}>
          <Field label="Office notes" help="Only staff see these.">
            <ErpTextarea
              rows={4}
              maxLength={ADM_LIMITS.notes}
              value={values.notes}
              onChange={(e) => set("notes", e.target.value)}
            />
            <FieldError message={errors.notes} />
          </Field>
        </FormSection>
      </form>
      {dialog}
    </>
  );

  if (isEdit) {
    return (
      <div>
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-border bg-muted/30 px-6 py-3">
          <p className="text-sm font-medium text-foreground">Editing the application</p>
          {actions}
        </div>
        {body}
      </div>
    );
  }

  return (
    <div className="flex h-full flex-col">
      <PageHeader crumbs={[{ label: "Applications", href: LIST_HREF }]} title="New application" actions={actions} />
      <div className="flex-1 overflow-y-auto">{body}</div>
    </div>
  );
}

function GuardianGroup({
  title,
  note,
  onRemove,
  children,
}: {
  title: string;
  note?: string;
  onRemove?: () => void;
  children: React.ReactNode;
}) {
  const headingId = useId();
  return (
    <div role="group" aria-labelledby={headingId} className="rounded-lg border border-border p-4">
      <div className="mb-4 flex flex-wrap items-center justify-between gap-2">
        <div>
          <h3 id={headingId} className="text-sm font-medium text-foreground">
            {title}
          </h3>
          {note && <p className="text-[13px] text-muted-foreground">{note}</p>}
        </div>
        {onRemove && (
          <button
            type="button"
            onClick={onRemove}
            className="text-xs text-destructive underline-offset-2 hover:underline"
          >
            Remove second guardian
          </button>
        )}
      </div>
      <div className="grid gap-x-10 gap-y-5 md:grid-cols-2">{children}</div>
    </div>
  );
}

function RelationshipField({
  value,
  onChange,
  error,
}: {
  value: Relationship;
  onChange: (value: Relationship) => void;
  error?: string;
}) {
  const id = useId();
  return (
    <Field label="Relationship" htmlFor={id}>
      <SearchableSelect
        id={id}
        value={value}
        onChange={(v) => onChange(knownRelationship(v))}
        options={RELATIONSHIP_OPTIONS}
      />
      <FieldError message={error} />
    </Field>
  );
}

/** /admissions/applications/new */
export function NewApplicationPage() {
  return (
    <PermissionGate appId="admissions" action="create" fallback={<AccessDenied />}>
      <ApplicationForm />
    </PermissionGate>
  );
}
