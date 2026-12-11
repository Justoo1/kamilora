"use client";

/**
 * Create or edit a subject. Which programmes offer it is set on the programme
 * (its subject checklist), so here it is shown read-only with links.
 * A subject a programme or class uses can't be deleted; the API's 409 says so
 * in the dialog, and inactive is the way to retire it.
 */

import { useState } from "react";
import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { AccessDenied } from "@/components/shared/AccessDenied";
import { ConfirmDialog } from "@/components/shared/ConfirmDialog";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { RecordNotFound } from "@/components/shared/RecordNotFound";
import {
  CheckField,
  ErpInput,
  ErpSelect,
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
import { queryKeys } from "@/lib/query-keys";
import {
  MAX_LEN,
  createSubject,
  deleteSubject,
  fetchSubject,
  updateSubject,
  type Subject,
} from "@/lib/school";
import { toast } from "@/lib/toast";
import { useAppPermissions } from "@/lib/use-app-permissions";
import { useUnsavedChanges } from "@/lib/use-unsaved-changes";

const LIST_HREF = "/school/config/subjects";
const CODE_RE = /^[A-Z0-9_-]+$/;

/** Codes are one case and letters, digits, `_` and `-` only (CB-12). */
const normaliseCode = (v: string) => v.toUpperCase().replace(/\s+/g, "");

function FieldError({ message }: { message?: string }) {
  return message ? <p className="mt-1 text-xs text-destructive">{message}</p> : null;
}

function SubjectFormLoader() {
  const params = useParams<{ id?: string }>();
  const id = params.id;
  const { data, isLoading, error } = useQuery({
    queryKey: queryKeys.school.subjects.detail(id ?? ""),
    queryFn: () => fetchSubject(id!),
    enabled: Boolean(id),
    staleTime: 0,
    retry: (count, err) => !isNotFound(err) && count < 2,
  });

  if (id && isNotFound(error)) {
    return <RecordNotFound listHref={LIST_HREF} listLabel="Subjects" what="subject" />;
  }
  if (id && error && !data) {
    return (
      <div className="p-6 text-sm text-destructive">
        {formErrorFrom(error, "Couldn't load this subject.")}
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
  return <SubjectFormFields key={id ?? "new"} initial={data} />;
}

function SubjectFormFields({ initial }: { initial?: Subject }) {
  const router = useRouter();
  const queryClient = useQueryClient();
  const isEdit = Boolean(initial);
  const perms = useAppPermissions("school");
  const canConfigure = perms.has("configure");
  const readOnly = !canConfigure;

  // The baseline moves on each save, so Save disables again until the next change.
  const [saved, setSaved] = useState<Subject | undefined>(initial);
  const [name, setName] = useState(initial?.name ?? "");
  const [code, setCode] = useState(initial?.code ?? "");
  const [description, setDescription] = useState(initial?.description ?? "");
  const [isCore, setIsCore] = useState(initial?.is_core ?? true);
  const [isActive, setIsActive] = useState(initial?.is_active ?? true);
  const [errors, setErrors] = useState<FieldErrors>({});
  const [formError, setFormError] = useState<string | null>(null);
  const [confirmDelete, setConfirmDelete] = useState(false);

  const dirty = saved
    ? name.trim() !== saved.name ||
      code.trim() !== saved.code ||
      description.trim() !== (saved.description ?? "") ||
      isCore !== saved.is_core ||
      isActive !== saved.is_active
    : Boolean(name.trim() || code.trim() || description.trim());

  const invalidate = () => {
    queryClient.invalidateQueries({ queryKey: queryKeys.school.subjects.all() });
    queryClient.invalidateQueries({ queryKey: queryKeys.school.programmes.all() });
  };

  const mutation = useMutation({
    mutationFn: () => {
      const body = {
        name: name.trim(),
        code: code.trim(),
        description: description.trim() || null,
        is_core: isCore,
        is_active: isActive,
      };
      return saved ? updateSubject(saved.id, body) : createSubject(body);
    },
    onSuccess: (subject) => {
      setErrors({});
      setFormError(null);
      toast("Saved");
      invalidate();
      queryClient.setQueryData(queryKeys.school.subjects.detail(subject.id), subject);
      setSaved(subject);
      setName(subject.name);
      setCode(subject.code);
      setDescription(subject.description ?? "");
      if (!isEdit) router.push(`${LIST_HREF}/${subject.id}`);
    },
    onError: (err) => {
      setErrors(fieldErrorsFrom(err));
      setFormError(formErrorFrom(err, "Couldn't save the subject."));
    },
  });

  const deleteMutation = useMutation({
    mutationFn: () => deleteSubject(saved!.id),
    onSuccess: () => {
      setConfirmDelete(false);
      invalidate();
      toast("Deleted");
      router.push(LIST_HREF);
    },
  });

  const { guard, dialog } = useUnsavedChanges(
    dirty && !mutation.isPending && !deleteMutation.isPending,
  );

  const validate = (): boolean => {
    const next: FieldErrors = {};
    if (!name.trim()) next.name = "Name is required.";
    if (!code.trim()) next.code = "Code is required.";
    else if (!CODE_RE.test(code.trim())) {
      next.code = "Code can only contain letters, digits, _ and -.";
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

  const inUse = saved ? saved.programmes.length + saved.class_count > 0 : false;

  return (
    <form onSubmit={submit} className="flex h-full flex-col">
      <PageHeader
        crumbs={[
          { label: "School", href: "/school" },
          { label: "Subjects", href: LIST_HREF },
        ]}
        title={saved ? `${saved.code} · ${saved.name}` : "New Subject"}
        status={
          saved && !saved.is_active ? <StatusPill tone="neutral">Inactive</StatusPill> : undefined
        }
        actions={
          <div className="flex flex-wrap items-center gap-2">
            {saved && canConfigure && (
              <GhostButton
                disabled={inUse}
                title={
                  inUse
                    ? "This subject is used by a programme or class. Mark it inactive instead."
                    : "Delete this subject"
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

      <div className="flex-1 overflow-y-auto">
        {formError && (
          <div className="mx-6 mt-6 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
            {formError}
          </div>
        )}

        <FormSection heading="Subject" columns={2}>
          <Field label="Name" required help='For example "Integrated Science".'>
            <ErpInput
              value={name}
              maxLength={MAX_LEN.subjectName}
              disabled={readOnly}
              autoFocus={!isEdit}
              onChange={(e) => {
                setName(e.target.value);
                change("name");
              }}
            />
            <FieldError message={errors.name} />
          </Field>
          <Field label="Code" required help="Letters, digits, _ and -. Shown on timetables and reports.">
            <ErpInput
              value={code}
              maxLength={MAX_LEN.code}
              disabled={readOnly}
              className="font-mono uppercase"
              placeholder="SCI"
              onChange={(e) => {
                setCode(normaliseCode(e.target.value));
                change("code");
              }}
            />
            <FieldError message={errors.code} />
          </Field>
          <Field label="Type" help="Core subjects are taken by every student in a class; electives by some.">
            <ErpSelect
              value={isCore ? "core" : "elective"}
              disabled={readOnly}
              onChange={(e) => {
                setIsCore(e.target.value === "core");
                change("is_core");
              }}
            >
              <option value="core">Core</option>
              <option value="elective">Elective</option>
            </ErpSelect>
            <FieldError message={errors.is_core} />
          </Field>
          <Field label="Status" help="An inactive subject is kept for history but not offered for new classes.">
            <CheckField
              label="Active"
              checked={isActive}
              disabled={readOnly}
              onChange={(v) => {
                setIsActive(v);
                change("is_active");
              }}
            />
            <FieldError message={errors.is_active} />
          </Field>
          <Field label="Description" className="md:col-span-2">
            <ErpTextarea
              rows={4}
              value={description}
              maxLength={MAX_LEN.longText}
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
          <FormSection heading="Where it is used" columns={2}>
            <Field label="Programmes" help="Set on each programme's subject list.">
              {saved.programmes.length ? (
                <ul className="flex flex-wrap gap-1.5">
                  {saved.programmes.map((p) => (
                    <li key={p.id}>
                      <Link
                        href={`/school/config/programmes/${p.id}`}
                        className="inline-block max-w-[16rem] truncate rounded-md bg-muted px-2 py-1 text-[13px] hover:underline"
                        title={p.name}
                      >
                        {p.name}
                      </Link>
                    </li>
                  ))}
                </ul>
              ) : (
                <p className="text-[13px] text-muted-foreground">No programme offers it yet.</p>
              )}
            </Field>
            <Field label="Classes">
              <p className="text-sm tabular-nums">
                {saved.class_count} class{saved.class_count === 1 ? "" : "es"}
              </p>
            </Field>
          </FormSection>
        )}
      </div>

      <ConfirmDialog
        open={confirmDelete}
        title={`Delete ${saved?.name ?? "subject"}?`}
        message="The subject is removed for good. A subject used by a programme or class can't be deleted."
        confirmLabel="Delete"
        destructive
        pending={deleteMutation.isPending}
        error={deleteMutation.error ?? undefined}
        onConfirm={() => deleteMutation.mutate()}
        onCancel={() => setConfirmDelete(false)}
      />
      {dialog}
    </form>
  );
}

export function SubjectForm() {
  const params = useParams<{ id?: string }>();
  return (
    <PermissionGate
      appId="school"
      action={params.id ? "read" : "configure"}
      fallback={<AccessDenied />}
    >
      <SubjectFormLoader />
    </PermissionGate>
  );
}
