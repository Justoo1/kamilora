"use client";

/**
 * Create or edit a class; the route decides by the presence of `[id]`.
 *
 * On an existing class the page goes on below the form: its students (add,
 * move, take off, promote), its subjects with their teachers, and the audit
 * trail. The academic year is chosen once, on create: next year's class is a
 * new class, and promotion moves the students across.
 */

import { useMemo, useState } from "react";
import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { AccessDenied } from "@/components/shared/AccessDenied";
import { Chatter } from "@/components/shared/Chatter/Chatter";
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
import { queryKeys } from "@/lib/query-keys";
import { toast } from "@/lib/toast";
import { useAppPermissions } from "@/lib/use-app-permissions";
import { useUnsavedChanges } from "@/lib/use-unsaved-changes";
import {
  CLASS_RES_MODEL,
  MAX_LEN,
  createClass,
  fetchAcademicYears,
  fetchClass,
  fetchGradeLevels,
  fetchProgrammes,
  fetchTeacherOptions,
  refreshChatter,
  updateClass,
  type SchoolClass,
} from "@/lib/school";

import { ClassFieldError } from "./ClassFailureList";
import { ClassElectivesPanel } from "./ClassElectivesPanel";
import { ClassStudentsPanel } from "./ClassStudentsPanel";
import { ClassSubjectsPanel } from "./ClassSubjectsPanel";

function ClassFormLoader() {
  const params = useParams<{ id?: string }>();
  const id = params.id;

  const { data: existing, isLoading, error } = useQuery({
    queryKey: queryKeys.school.classes.detail(id ?? ""),
    queryFn: () => fetchClass(id!),
    enabled: Boolean(id),
    retry: (count, err) => !isNotFound(err) && count < 2,
  });

  if (id && isNotFound(error)) {
    return <RecordNotFound listHref="/school/classes" listLabel="Classes" what="class" />;
  }
  if (id && error && !existing) {
    return (
      <div className="p-6 text-sm text-destructive">
        {formErrorFrom(error, "Couldn't load this class.")}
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

  // Keyed by id: a save writes the returned class into the query cache, the
  // form's `initial` follows it, and the fields then match it again (not dirty).
  return <ClassFormFields key={id ?? "new"} initial={existing} />;
}

function ClassFormFields({ initial }: { initial?: SchoolClass }) {
  const router = useRouter();
  const queryClient = useQueryClient();
  const perms = useAppPermissions("school");
  const isEdit = Boolean(initial);
  const canEdit = isEdit ? perms.canUpdate : perms.canCreate;

  const [name, setName] = useState(initial?.name ?? "");
  const [yearId, setYearId] = useState(initial?.academic_year.id ?? "");
  const [gradeLevelId, setGradeLevelId] = useState(initial?.grade_level.id ?? "");
  const [programmeId, setProgrammeId] = useState(initial?.programme?.id ?? "");
  const [teacherId, setTeacherId] = useState(initial?.class_teacher?.id ?? "");
  const [capacity, setCapacity] = useState(
    initial?.capacity != null ? String(initial.capacity) : "",
  );
  const [room, setRoom] = useState(initial?.room ?? "");
  const [errors, setErrors] = useState<FieldErrors>({});
  const [formError, setFormError] = useState<string | null>(null);

  const { data: years = [] } = useQuery({
    queryKey: queryKeys.school.years(),
    queryFn: fetchAcademicYears,
    enabled: !isEdit,
  });
  // The current year is the default for a new class, once the years load.
  const [yearTouched, setYearTouched] = useState(false);
  const effectiveYearId =
    isEdit || yearTouched ? yearId : yearId || years.find((y) => y.is_current)?.id || "";

  const { data: gradeLevels = [] } = useQuery({
    queryKey: queryKeys.school.gradeLevels(true),
    queryFn: () => fetchGradeLevels(true),
  });
  const { data: programmes = [] } = useQuery({
    queryKey: queryKeys.school.programmes.list(""),
    queryFn: () => fetchProgrammes(),
  });
  const { data: teachers = [] } = useQuery({
    queryKey: queryKeys.school.teachers.options(),
    queryFn: fetchTeacherOptions,
  });

  // Inactive rows stay pickable only when they are the class's current value,
  // so an old class still shows what it had.
  const gradeOptions = useMemo(
    () =>
      gradeLevels
        .filter((g) => g.is_active || g.id === initial?.grade_level.id)
        .map((g) => ({ value: g.id, label: g.is_active ? g.name : `${g.name} (inactive)` })),
    [gradeLevels, initial],
  );
  const programmeOptions = useMemo(
    () => [
      { value: "", label: "—" },
      ...programmes
        .filter((p) => p.is_active || p.id === initial?.programme?.id)
        .map((p) => ({ value: p.id, label: p.is_active ? p.name : `${p.name} (inactive)` })),
    ],
    [programmes, initial],
  );
  const teacherOptions = useMemo(() => {
    const opts = [{ value: "", label: "—" }, ...teachers.map((t) => ({ value: t.id, label: t.name }))];
    const current = initial?.class_teacher;
    if (current && !teachers.some((t) => t.id === current.id)) {
      opts.push({ value: current.id, label: `${current.name} (inactive)` });
    }
    return opts;
  }, [teachers, initial]);

  const capacityNumber = capacity.trim() === "" ? null : Number(capacity);
  const payload = {
    name: name.trim(),
    grade_level_id: gradeLevelId,
    programme_id: programmeId || null,
    class_teacher_id: teacherId || null,
    capacity: capacityNumber,
    room: room.trim() || null,
  };

  const dirty = isEdit
    ? payload.name !== initial!.name ||
      payload.grade_level_id !== initial!.grade_level.id ||
      payload.programme_id !== (initial!.programme?.id ?? null) ||
      payload.class_teacher_id !== (initial!.class_teacher?.id ?? null) ||
      payload.capacity !== initial!.capacity ||
      payload.room !== (initial!.room ?? null)
    : Boolean(
        name.trim() || gradeLevelId || programmeId || teacherId || capacity.trim() || room.trim() || yearTouched,
      );

  const mutation = useMutation({
    mutationFn: () =>
      isEdit
        ? updateClass(initial!.id, payload)
        : createClass({ ...payload, academic_year_id: effectiveYearId }),
    onSuccess: (saved) => {
      setErrors({});
      setFormError(null);
      toast("Saved");
      queryClient.invalidateQueries({ queryKey: queryKeys.school.classes.all() });
      queryClient.invalidateQueries({ queryKey: queryKeys.school.dashboard() });
      queryClient.invalidateQueries({ queryKey: queryKeys.school.teachers.all() });
      if (isEdit) {
        queryClient.setQueryData(queryKeys.school.classes.detail(saved.id), saved);
        refreshChatter(CLASS_RES_MODEL, saved.id);
      } else {
        router.push(`/school/classes/${saved.id}`);
      }
    },
    onError: (err) => {
      setErrors(fieldErrorsFrom(err));
      setFormError(formErrorFrom(err, "Could not save the class."));
    },
  });

  const { guard, dialog } = useUnsavedChanges(dirty && !mutation.isPending);

  const validate = (): boolean => {
    const next: FieldErrors = {};
    if (!name.trim()) next.name = "Name is required.";
    if (!isEdit && !effectiveYearId) next.academic_year_id = "Academic year is required.";
    if (!gradeLevelId) next.grade_level_id = "Grade level is required.";
    if (capacity.trim() !== "") {
      if (!Number.isInteger(capacityNumber)) next.capacity = "Capacity must be a whole number.";
      else if (capacityNumber! < 1) next.capacity = "Capacity must be 1 or more.";
      else if (capacityNumber! > 1000) next.capacity = "Capacity must be 1000 or less.";
    }
    setErrors(next);
    setFormError(null);
    return Object.keys(next).length === 0;
  };

  const submit = (e: React.FormEvent) => {
    e.preventDefault();
    if (!validate()) return;
    mutation.mutate();
  };

  const change = (field: string) => setErrors((prev) => clearField(prev, field));

  const cancel = () =>
    guard(() => {
      setErrors({});
      setFormError(null);
      if (isEdit) {
        setName(initial!.name);
        setGradeLevelId(initial!.grade_level.id);
        setProgrammeId(initial!.programme?.id ?? "");
        setTeacherId(initial!.class_teacher?.id ?? "");
        setCapacity(initial!.capacity != null ? String(initial!.capacity) : "");
        setRoom(initial!.room ?? "");
      } else {
        router.push("/school/classes");
      }
    });

  const title = isEdit ? `${initial!.name} · ${initial!.academic_year.name}` : "New Class";

  return (
    <div className="flex h-full flex-col">
      <form onSubmit={submit} className="contents">
        <PageHeader
          crumbs={[
            { label: "School", href: "/school" },
            { label: "Classes", href: "/school/classes" },
          ]}
          title={title}
          actions={
            canEdit || isEdit ? (
              <div className="flex flex-wrap items-center gap-2">
                {isEdit && (
                  <Link
                    href={
                      perms.canUpdate
                        ? `/school/classes/${initial!.id}/timetable`
                        : `/school/timetable?class_id=${initial!.id}`
                    }
                    title={perms.canUpdate ? "Edit this class's week" : "See this class's week"}
                    className="flex h-8 items-center rounded-md bg-muted px-3 text-sm font-medium text-foreground hover:bg-muted/70"
                  >
                    Timetable
                  </Link>
                )}
                {canEdit && (
                  <>
                    <GhostButton onClick={cancel} disabled={isEdit && !dirty}>
                      {isEdit ? "Discard" : "Cancel"}
                    </GhostButton>
                    <span title={isEdit && !dirty ? "Nothing has changed yet" : undefined}>
                      <PrimaryButton type="submit" disabled={mutation.isPending || (isEdit && !dirty)}>
                        {mutation.isPending ? "Saving…" : isEdit ? "Save changes" : "Create"}
                      </PrimaryButton>
                    </span>
                  </>
                )}
              </div>
            ) : undefined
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

          <fieldset disabled={!canEdit} className="contents">
            <FormSection heading="Class" columns={2}>
              <Field label="Name" required help='As the school writes it, e.g. "Primary 3A" or "JHS 2 Gold".'>
                <ErpInput
                  value={name}
                  maxLength={MAX_LEN.className}
                  autoFocus={!isEdit}
                  onChange={(e) => {
                    setName(e.target.value);
                    change("name");
                  }}
                />
                <ClassFieldError message={errors.name} />
              </Field>

              <Field
                label="Academic year"
                required
                help={isEdit ? "Fixed once the class exists. Next year's class is a new class." : undefined}
              >
                {isEdit ? (
                  <ErpInput value={initial!.academic_year.name} disabled readOnly />
                ) : (
                  <SearchableSelect
                    value={effectiveYearId}
                    onChange={(v) => {
                      setYearId(v);
                      setYearTouched(true);
                      change("academic_year_id");
                    }}
                    options={years.map((y) => ({
                      value: y.id,
                      label: y.is_current ? `${y.name} (current)` : y.name,
                    }))}
                    placeholder="Choose a year"
                    searchPlaceholder="Search years…"
                  />
                )}
                <ClassFieldError message={errors.academic_year_id} />
              </Field>

              <Field label="Grade level" required>
                <SearchableSelect
                  value={gradeLevelId}
                  onChange={(v) => {
                    setGradeLevelId(v);
                    change("grade_level_id");
                  }}
                  options={gradeOptions}
                  placeholder="Choose a grade level"
                  searchPlaceholder="Search grade levels…"
                  disabled={!canEdit}
                />
                <ClassFieldError message={errors.grade_level_id} />
              </Field>

              <Field
                label="Programme"
                help={isEdit ? undefined : "Optional. The programme's subjects are added to a new class."}
              >
                <SearchableSelect
                  value={programmeId}
                  onChange={(v) => {
                    setProgrammeId(v);
                    change("programme_id");
                  }}
                  options={programmeOptions}
                  placeholder="—"
                  searchPlaceholder="Search programmes…"
                  disabled={!canEdit}
                />
                <ClassFieldError message={errors.programme_id} />
              </Field>

              <Field label="Class teacher">
                <SearchableSelect
                  value={teacherId}
                  onChange={(v) => {
                    setTeacherId(v);
                    change("class_teacher_id");
                  }}
                  options={teacherOptions}
                  placeholder="—"
                  searchPlaceholder="Search teachers…"
                  disabled={!canEdit}
                />
                <ClassFieldError message={errors.class_teacher_id} />
              </Field>

              <Field label="Capacity" help="Leave empty for no limit.">
                <ErpInput
                  type="number"
                  min={1}
                  max={1000}
                  step={1}
                  value={capacity}
                  onChange={(e) => {
                    setCapacity(e.target.value);
                    change("capacity");
                  }}
                />
                <ClassFieldError message={errors.capacity} />
              </Field>

              <Field label="Room">
                <ErpInput
                  value={room}
                  maxLength={MAX_LEN.room}
                  onChange={(e) => {
                    setRoom(e.target.value);
                    change("room");
                  }}
                />
                <ClassFieldError message={errors.room} />
              </Field>
            </FormSection>
          </fieldset>
        </form>

        {isEdit && (
          <>
            <ClassStudentsPanel schoolClass={initial!} />
            <ClassSubjectsPanel schoolClass={initial!} />
            <ClassElectivesPanel schoolClass={initial!} />
            <div className="px-6 pb-8">
              <Chatter resModel={CLASS_RES_MODEL} resId={initial!.id} />
            </div>
          </>
        )}
      </div>
      {dialog}
    </div>
  );
}

export function ClassForm() {
  const params = useParams<{ id?: string }>();
  return (
    <PermissionGate
      appId="school"
      action={params.id ? "read" : "create"}
      fallback={<AccessDenied />}
    >
      <ClassFormLoader />
    </PermissionGate>
  );
}
