"use client";

/**
 * A student's record: admission form on /school/students/new, the record
 * itself on /school/students/[id]. One component for both, as `DeviceForm`.
 *
 * On the record page the fields sit above three panels that are not part of
 * the form (Guardians, Classes, Audit Trail); each saves on its own. They are
 * outside the `<form>` element so a guardian dialog's Enter key can never
 * submit the student form, which is why Save is a click handler rather than
 * the form's own submit button.
 *
 * Saving an edit sends only the fields that changed, so the audit trail
 * (field tracking) records exactly what the person changed.
 */

import { useMemo, useState } from "react";
import { useParams, useRouter } from "next/navigation";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { StudentAttendancePanel } from "@/components/attendance/StudentAttendancePanel";
import { StudentResultsPanel } from "@/components/exams/StudentResultsPanel";
import { StudentPortalPanel } from "@/components/portal/StudentPortalPanel";
import { StudentFeesPanel } from "@/components/fees/StudentFeesPanel";
import { AccessDenied } from "@/components/shared/AccessDenied";
import { Chatter } from "@/components/shared/Chatter/Chatter";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { RecordNotFound } from "@/components/shared/RecordNotFound";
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
  StatusPill,
  TabRow,
} from "@/components/erp";
import { useAuth } from "@/context/auth-context";
import { useSettings } from "@/context/settings-context";
import {
  clearField,
  fieldErrorsFrom,
  formErrorFrom,
  isNotFound,
  type FieldErrors,
} from "@/lib/api-errors";
import { isAppEnabledForRegion } from "@/lib/apps-registry";
import { todayIsoInZone } from "@/lib/format";
import { queryKeys } from "@/lib/query-keys";
import { toast } from "@/lib/toast";
import { useAppPermissions } from "@/lib/use-app-permissions";
import { useUnsavedChanges } from "@/lib/use-unsaved-changes";
import {
  GENDER_LABELS,
  MAX_LEN,
  STUDENT_RES_MODEL,
  STUDENT_STATUS_LABELS,
  STUDENT_STATUS_TONE,
  createStudent,
  fetchAcademicYears,
  fetchClassOptions,
  fetchStudent,
  refreshChatter,
  updateStudent,
  type Gender,
  type Student,
  type StudentInput,
  type StudentStatus,
} from "@/lib/school";

import { StudentClassesPanel } from "./StudentClassesPanel";
import { StudentElectivesPanel } from "./StudentElectivesPanel";
import { StudentGuardiansPanel } from "./StudentGuardiansPanel";
import { StudentPhotoPanel } from "./StudentPhotoPanel";

function FieldError({ message }: { message?: string }) {
  return message ? <p className="mt-1 text-xs text-destructive">{message}</p> : null;
}

const EMAIL = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;

/** Every editable field as the inputs hold it: strings, "" for empty. */
interface Values {
  student_number: string;
  first_name: string;
  middle_name: string;
  last_name: string;
  gender: Gender | "";
  date_of_birth: string;
  admission_date: string;
  status: StudentStatus;
  left_on: string;
  phone: string;
  email: string;
  address: string;
  city: string;
  previous_school: string;
  medical_notes: string;
  notes: string;
}

function valuesFrom(s?: Student): Values {
  return {
    student_number: s?.student_number ?? "",
    first_name: s?.first_name ?? "",
    middle_name: s?.middle_name ?? "",
    last_name: s?.last_name ?? "",
    gender: s?.gender ?? "",
    date_of_birth: s?.date_of_birth ?? "",
    admission_date: s?.admission_date ?? "",
    status: s?.status ?? "active",
    left_on: s?.left_on ?? "",
    phone: s?.phone ?? "",
    email: s?.email ?? "",
    address: s?.address ?? "",
    city: s?.city ?? "",
    previous_school: s?.previous_school ?? "",
    medical_notes: s?.medical_notes ?? "",
    notes: s?.notes ?? "",
  };
}

const TEXT_KEYS = [
  "student_number",
  "first_name",
  "middle_name",
  "last_name",
  "phone",
  "email",
  "address",
  "city",
  "previous_school",
  "medical_notes",
  "notes",
] as const;

/** What the API takes: trimmed text, null for empty. */
function payloadFrom(v: Values): Required<Omit<StudentInput, "class_id">> {
  const text = (s: string) => s.trim() || null;
  return {
    student_number: text(v.student_number),
    first_name: v.first_name.trim(),
    middle_name: text(v.middle_name),
    last_name: v.last_name.trim(),
    gender: v.gender || null,
    date_of_birth: v.date_of_birth || null,
    admission_date: v.admission_date || null,
    status: v.status,
    left_on: v.status === "active" ? null : v.left_on || null,
    phone: text(v.phone),
    email: text(v.email),
    address: text(v.address),
    city: text(v.city),
    previous_school: text(v.previous_school),
    medical_notes: text(v.medical_notes),
    notes: text(v.notes),
  };
}

// ── Loader ────────────────────────────────────────────────────────────────────

function StudentFormLoader() {
  const params = useParams<{ id?: string }>();
  const id = params.id;
  // Bumped after each save so the fields remount from the saved record and the
  // form is clean again (Save disabled until the next change, CB-21).
  const [version, setVersion] = useState(0);

  const { data: existing, isLoading, error } = useQuery({
    queryKey: queryKeys.school.students.detail(id ?? ""),
    queryFn: () => fetchStudent(id!),
    enabled: Boolean(id),
    retry: (count, err) => !isNotFound(err) && count < 2,
  });

  if (id && isNotFound(error)) {
    return <RecordNotFound listHref="/school/students" listLabel="Students" what="student" />;
  }
  if (id && error && !existing) {
    return (
      <div className="p-6 text-sm text-destructive">
        {formErrorFrom(error, "Couldn't load this student.")}
      </div>
    );
  }
  if (id && (isLoading || !existing)) {
    return (
      <div className="p-6">
        <div className="h-8 w-64 animate-pulse rounded bg-muted/40" />
      </div>
    );
  }

  return (
    <StudentFormFields
      key={`${id ?? "new"}-${version}`}
      initial={existing}
      onSaved={() => setVersion((v) => v + 1)}
    />
  );
}

// ── Fields ────────────────────────────────────────────────────────────────────

type PanelTab = "guardians" | "classes" | "attendance" | "exams" | "fees" | "portal";

function StudentFormFields({ initial, onSaved }: { initial?: Student; onSaved: () => void }) {
  const router = useRouter();
  const queryClient = useQueryClient();
  const { settings, formatDate } = useSettings();
  const perms = useAppPermissions("school");
  // The Attendance app adds its tab here for people who can read it.
  const attendancePerms = useAppPermissions("attendance");
  // And the Exams app its results tab.
  const examsPerms = useAppPermissions("exams");
  // And the Fees app its tab, where the app is enabled.
  const feesPerms = useAppPermissions("fees");
  // And the Portal its access tab (who in the family can sign in).
  const portalPerms = useAppPermissions("portal");
  const { state: authState } = useAuth();
  const showFees =
    feesPerms.canRead &&
    (authState.status !== "authenticated" ||
      isAppEnabledForRegion("fees", authState.user.enabled_apps));
  const isEdit = Boolean(initial);
  const readOnly = isEdit && !perms.canUpdate;
  const today = todayIsoInZone(settings.timezone);

  const original = useMemo(() => valuesFrom(initial), [initial]);
  const [values, setValues] = useState<Values>(original);
  const [classId, setClassId] = useState("");
  const [errors, setErrors] = useState<FieldErrors>({});
  const [formError, setFormError] = useState<string | null>(null);
  const [tab, setTab] = useState<PanelTab>("guardians");

  const { data: years } = useQuery({
    queryKey: queryKeys.school.years(),
    queryFn: fetchAcademicYears,
    enabled: !isEdit,
  });
  const currentYear = years?.find((y) => y.is_current) ?? null;
  const { data: classes } = useQuery({
    queryKey: queryKeys.school.classes.options({ academic_year_id: currentYear?.id ?? "" }),
    queryFn: () => fetchClassOptions({ academic_year_id: currentYear?.id, limit: 200 }),
    enabled: !isEdit && Boolean(currentYear),
  });
  const classOptions = useMemo(
    () => [
      { value: "", label: "—" },
      ...(classes ?? []).map((c) => ({
        value: c.id,
        label:
          c.capacity !== null
            ? `${c.name} (${c.student_count} of ${c.capacity})`
            : `${c.name} (${c.student_count})`,
      })),
    ],
    [classes],
  );

  const set = <K extends keyof Values>(key: K, value: Values[K]) => {
    setValues((prev) => ({ ...prev, [key]: value }));
    setErrors((prev) => clearField(prev, key));
  };

  const payload = payloadFrom(values);
  const before = payloadFrom(original);
  const changed = (Object.keys(payload) as (keyof typeof payload)[]).filter(
    (k) => payload[k] !== before[k],
  );
  const dirty = isEdit
    ? changed.length > 0
    : TEXT_KEYS.some((k) => values[k].trim() !== "") ||
      Boolean(values.gender || values.date_of_birth || values.admission_date || classId);

  const mutation = useMutation({
    mutationFn: () => {
      if (isEdit) {
        const diff: Partial<StudentInput> = {};
        for (const key of changed) {
          (diff as Record<string, unknown>)[key] = payload[key];
        }
        // Leaving or returning: the server fills in or clears Left on, so the
        // pair always travels together.
        if (diff.status !== undefined) diff.left_on = payload.left_on;
        return updateStudent(initial!.id, diff);
      }
      // Status and Left on are edit-only: a new student is always active.
      const body: StudentInput = { ...payload, class_id: classId || null };
      delete body.status;
      delete body.left_on;
      return createStudent(body);
    },
    onSuccess: (student) => {
      setErrors({});
      setFormError(null);
      toast("Saved");
      queryClient.setQueryData(queryKeys.school.students.detail(student.id), student);
      queryClient.invalidateQueries({ queryKey: queryKeys.school.students.all() });
      queryClient.invalidateQueries({ queryKey: queryKeys.school.dashboard() });
      queryClient.invalidateQueries({ queryKey: queryKeys.school.classes.all() });
      if (isEdit) {
        refreshChatter(STUDENT_RES_MODEL, student.id);
        onSaved();
      } else {
        router.push(`/school/students/${student.id}`);
      }
    },
    onError: (err) => {
      setErrors(fieldErrorsFrom(err));
      setFormError(formErrorFrom(err, "Could not save the student."));
    },
  });

  const { guard, dialog } = useUnsavedChanges(dirty && !mutation.isPending && !mutation.isSuccess);

  const validate = (): boolean => {
    // Every problem at once (CB-18), mirroring the server's rules.
    const next: FieldErrors = {};
    if (!values.first_name.trim()) next.first_name = "First name is required.";
    if (!values.last_name.trim()) next.last_name = "Last name is required.";
    if (values.student_number.trim() && !/^[A-Za-z0-9_-]+$/.test(values.student_number.trim())) {
      next.student_number =
        "Student number can only contain letters, digits, underscores and hyphens.";
    }
    if (isEdit && !values.student_number.trim()) {
      next.student_number = "Student number is required.";
    }
    if (values.email.trim() && !EMAIL.test(values.email.trim())) {
      next.email = "Email must be a valid email address.";
    }
    if (values.date_of_birth && values.date_of_birth > today) {
      next.date_of_birth = "Date of birth can't be in the future.";
    }
    if (
      values.date_of_birth &&
      values.admission_date &&
      values.admission_date <= values.date_of_birth
    ) {
      next.admission_date = "Admission date must be after Date of birth.";
    }
    if (values.status !== "active" && !values.left_on) {
      next.left_on = "Left on is required for a student who has left.";
    } else if (values.status !== "active") {
      if (values.left_on > today) next.left_on = "Left on can't be in the future.";
      else if (values.admission_date && values.left_on < values.admission_date) {
        next.left_on = "Left on must be on or after Admission date.";
      }
    }
    setErrors(next);
    setFormError(null);
    return Object.keys(next).length === 0;
  };

  const save = () => {
    if (!validate()) return;
    mutation.mutate();
  };

  const cancel = () =>
    guard(() => {
      setErrors({});
      setFormError(null);
      if (isEdit) {
        setValues(original);
      } else {
        router.push("/school/students");
      }
    });

  const changeStatus = (status: StudentStatus) => {
    setValues((prev) => ({
      ...prev,
      status,
      // Leaving defaults to today; returning clears the date.
      left_on: status === "active" ? "" : prev.left_on || original.left_on || today,
    }));
    setErrors((prev) => clearField(clearField(prev, "status"), "left_on"));
  };

  const textInput = (
    key: (typeof TEXT_KEYS)[number],
    max: number,
    extra?: React.InputHTMLAttributes<HTMLInputElement>,
  ) => (
    <>
      <ErpInput
        value={values[key]}
        maxLength={max}
        disabled={readOnly}
        onChange={(e) => set(key, e.target.value)}
        {...extra}
      />
      <FieldError message={errors[key]} />
    </>
  );

  const leaving = original.status === "active" && values.status !== "active";

  return (
    <div className="flex h-full flex-col">
      <PageHeader
        crumbs={[
          { label: "School", href: "/school" },
          { label: "Students", href: "/school/students" },
        ]}
        title={isEdit ? `${initial!.full_name} · ${initial!.student_number}` : "New Student"}
        status={
          isEdit ? (
            <StatusPill tone={STUDENT_STATUS_TONE[initial!.status]}>
              {STUDENT_STATUS_LABELS[initial!.status]}
            </StatusPill>
          ) : undefined
        }
        actions={
          readOnly ? undefined : (
            <div className="flex flex-wrap items-center gap-2">
              <GhostButton onClick={cancel} disabled={isEdit && !dirty}>
                {isEdit ? "Discard" : "Cancel"}
              </GhostButton>
              <PrimaryButton
                onClick={save}
                disabled={mutation.isPending || (isEdit && !dirty)}
                title={isEdit && !dirty ? "Nothing has changed yet" : undefined}
              >
                {mutation.isPending ? "Saving…" : isEdit ? "Save changes" : "Admit student"}
              </PrimaryButton>
            </div>
          )
        }
      />

      <div className="flex-1 overflow-y-auto">
        {formError && (
          <div className="mx-6 mt-6 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
            {formError}
          </div>
        )}

        {isEdit && <StudentPhotoPanel student={initial!} />}

        <form
          onSubmit={(e) => {
            e.preventDefault();
            if (!readOnly) save();
          }}
        >
          {/* Lets Enter in a field save, as in every other form. */}
          <button type="submit" hidden aria-hidden tabIndex={-1} />

          <FormSection heading="Identity" columns={2}>
            <Field
              label="Student number"
              required={isEdit}
              help={isEdit ? undefined : "Leave blank to number automatically."}
            >
              {textInput("student_number", MAX_LEN.studentNumber, {
                placeholder: isEdit ? undefined : "Automatic",
                className: "font-mono",
              })}
            </Field>
            <Field label="Gender">
              <ErpSelect
                value={values.gender}
                disabled={readOnly}
                onChange={(e) => set("gender", e.target.value as Gender | "")}
              >
                <option value="">—</option>
                {(Object.keys(GENDER_LABELS) as Gender[]).map((g) => (
                  <option key={g} value={g}>
                    {GENDER_LABELS[g]}
                  </option>
                ))}
              </ErpSelect>
              <FieldError message={errors.gender} />
            </Field>
            <Field label="First name" required>
              {textInput("first_name", MAX_LEN.personName, { autoFocus: !isEdit })}
            </Field>
            <Field label="Middle name">{textInput("middle_name", MAX_LEN.personName)}</Field>
            <Field label="Last name" required>
              {textInput("last_name", MAX_LEN.personName)}
            </Field>
            <Field label="Date of birth">
              <ErpInput
                type="date"
                max={today}
                value={values.date_of_birth}
                disabled={readOnly}
                onChange={(e) => set("date_of_birth", e.target.value)}
              />
              <FieldError message={errors.date_of_birth} />
            </Field>
            <Field
              label="Admission date"
              help={isEdit ? undefined : "Leave blank for today."}
            >
              <ErpInput
                type="date"
                min={values.date_of_birth || undefined}
                value={values.admission_date}
                disabled={readOnly}
                onChange={(e) => set("admission_date", e.target.value)}
              />
              <FieldError message={errors.admission_date} />
            </Field>

            {!isEdit && (
              <Field
                label="Class"
                help={
                  currentYear
                    ? `Enrol the student in a ${currentYear.name} class now, or later from the class page.`
                    : "No academic year is current yet, so the student can be put in a class later."
                }
              >
                <SearchableSelect
                  value={classId}
                  onChange={(v) => {
                    setClassId(v);
                    setErrors((prev) => clearField(prev, "class_id"));
                  }}
                  options={classOptions}
                  placeholder="—"
                  searchPlaceholder="Search classes…"
                  disabled={!currentYear}
                />
                <FieldError message={errors.class_id} />
              </Field>
            )}

            {isEdit && (
              <Field
                label="Status"
                help={
                  leaving
                    ? "Saving ends the student's current class enrollment on the Left on date."
                    : values.status === "active" && original.status !== "active"
                      ? "Readmitting keeps the history; put the student in a class afterwards."
                      : undefined
                }
              >
                <ErpSelect
                  value={values.status}
                  disabled={readOnly}
                  onChange={(e) => changeStatus(e.target.value as StudentStatus)}
                >
                  {(Object.keys(STUDENT_STATUS_LABELS) as StudentStatus[]).map((s) => (
                    <option key={s} value={s}>
                      {STUDENT_STATUS_LABELS[s]}
                    </option>
                  ))}
                </ErpSelect>
                <FieldError message={errors.status} />
              </Field>
            )}
            {isEdit && values.status !== "active" && (
              <Field label="Left on" help="The day the student graduated, transferred or withdrew.">
                <ErpInput
                  type="date"
                  max={today}
                  min={values.admission_date || undefined}
                  value={values.left_on}
                  disabled={readOnly}
                  onChange={(e) => set("left_on", e.target.value)}
                />
                <FieldError message={errors.left_on} />
              </Field>
            )}
          </FormSection>

          <FormSection heading="Contact" columns={2}>
            <Field label="Phone">{textInput("phone", MAX_LEN.phone, { type: "tel" })}</Field>
            <Field label="Email">
              {textInput("email", MAX_LEN.email, { type: "email" })}
            </Field>
            <Field label="Address">{textInput("address", MAX_LEN.address)}</Field>
            <Field label="City">{textInput("city", MAX_LEN.city)}</Field>
            <Field label="Previous school">
              {textInput("previous_school", MAX_LEN.previousSchool)}
            </Field>
          </FormSection>

          <FormSection heading="Health & notes" columns={2}>
            <Field
              label="Medical notes"
              help="Allergies, conditions, medication: what a teacher on a trip must know."
            >
              <ErpTextarea
                rows={4}
                maxLength={MAX_LEN.longText}
                value={values.medical_notes}
                disabled={readOnly}
                onChange={(e) => set("medical_notes", e.target.value)}
              />
              <FieldError message={errors.medical_notes} />
            </Field>
            <Field label="Notes">
              <ErpTextarea
                rows={4}
                maxLength={MAX_LEN.longText}
                value={values.notes}
                disabled={readOnly}
                onChange={(e) => set("notes", e.target.value)}
              />
              <FieldError message={errors.notes} />
            </Field>
          </FormSection>
        </form>

        {isEdit && (
          <>
            <TabRow
              tabs={[
                { key: "guardians", label: `Guardians (${initial!.guardians.length})` },
                { key: "classes", label: `Classes (${initial!.enrollments.length})` },
                ...(attendancePerms.canRead
                  ? [{ key: "attendance" as const, label: "Attendance" }]
                  : []),
                ...(examsPerms.canRead ? [{ key: "exams" as const, label: "Exams" }] : []),
                ...(showFees ? [{ key: "fees" as const, label: "Fees" }] : []),
                ...(portalPerms.canRead ? [{ key: "portal" as const, label: "Portal" }] : []),
              ]}
              value={tab}
              onChange={setTab}
            />
            <div className="px-6 py-5">
              {tab === "guardians" ? (
                <StudentGuardiansPanel student={initial!} />
              ) : tab === "classes" ? (
                <>
                  <StudentClassesPanel student={initial!} formatDate={formatDate} />
                  <StudentElectivesPanel studentId={initial!.id} />
                </>
              ) : tab === "exams" ? (
                <StudentResultsPanel studentId={initial!.id} />
              ) : tab === "fees" ? (
                <StudentFeesPanel studentId={initial!.id} />
              ) : tab === "portal" ? (
                <StudentPortalPanel studentId={initial!.id} />
              ) : (
                <StudentAttendancePanel studentId={initial!.id} />
              )}
            </div>
            <div className="border-t border-border px-6 py-5">
              <Chatter resModel={STUDENT_RES_MODEL} resId={initial!.id} />
            </div>
          </>
        )}
      </div>
      {dialog}
    </div>
  );
}

export function StudentForm() {
  const params = useParams<{ id?: string }>();
  return (
    <PermissionGate
      appId="school"
      action={params.id ? "read" : "create"}
      fallback={<AccessDenied />}
    >
      <StudentFormLoader />
    </PermissionGate>
  );
}
