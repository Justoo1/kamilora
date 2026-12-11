"use client";

/**
 * Create or edit a programme and the subjects it offers. The checklist lists
 * every active subject, plus any inactive one the programme already has, so
 * saving never drops a subject the person can't see.
 */

import { useMemo, useState } from "react";
import { useParams, useRouter } from "next/navigation";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { AccessDenied } from "@/components/shared/AccessDenied";
import { ConfirmDialog } from "@/components/shared/ConfirmDialog";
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
import { queryKeys } from "@/lib/query-keys";
import {
  MAX_LEN,
  createProgramme,
  deleteProgramme,
  fetchProgramme,
  fetchSubjectOptions,
  updateProgramme,
  type Programme,
} from "@/lib/school";
import { toast } from "@/lib/toast";
import { useAppPermissions } from "@/lib/use-app-permissions";
import { useUnsavedChanges } from "@/lib/use-unsaved-changes";

const LIST_HREF = "/school/config/programmes";
const CODE_RE = /^[A-Z0-9_-]+$/;
const normaliseCode = (v: string) => v.toUpperCase().replace(/\s+/g, "");

function FieldError({ message }: { message?: string }) {
  return message ? <p className="mt-1 text-xs text-destructive">{message}</p> : null;
}

function sameSet(a: Set<string>, b: Set<string>) {
  return a.size === b.size && [...a].every((x) => b.has(x));
}

function ProgrammeFormLoader() {
  const params = useParams<{ id?: string }>();
  const id = params.id;
  const { data, isLoading, error } = useQuery({
    queryKey: queryKeys.school.programmes.detail(id ?? ""),
    queryFn: () => fetchProgramme(id!),
    enabled: Boolean(id),
    staleTime: 0,
    retry: (count, err) => !isNotFound(err) && count < 2,
  });

  if (id && isNotFound(error)) {
    return <RecordNotFound listHref={LIST_HREF} listLabel="Programmes" what="programme" />;
  }
  if (id && error && !data) {
    return (
      <div className="p-6 text-sm text-destructive">
        {formErrorFrom(error, "Couldn't load this programme.")}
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
  return <ProgrammeFormFields key={id ?? "new"} initial={data} />;
}

function ProgrammeFormFields({ initial }: { initial?: Programme }) {
  const router = useRouter();
  const queryClient = useQueryClient();
  const isEdit = Boolean(initial);
  const canConfigure = useAppPermissions("school").has("configure");
  const readOnly = !canConfigure;

  const [saved, setSaved] = useState<Programme | undefined>(initial);
  const [name, setName] = useState(initial?.name ?? "");
  const [code, setCode] = useState(initial?.code ?? "");
  const [department, setDepartment] = useState(initial?.department ?? "");
  const [description, setDescription] = useState(initial?.description ?? "");
  const [isActive, setIsActive] = useState(initial?.is_active ?? true);
  const [subjectIds, setSubjectIds] = useState<Set<string>>(
    () => new Set(initial?.subjects.map((s) => s.id) ?? []),
  );
  const [subjectSearch, setSubjectSearch] = useState("");
  const [errors, setErrors] = useState<FieldErrors>({});
  const [formError, setFormError] = useState<string | null>(null);
  const [confirmDelete, setConfirmDelete] = useState(false);

  const { data: subjectOptions, error: subjectsError } = useQuery({
    queryKey: queryKeys.school.subjects.options(),
    queryFn: fetchSubjectOptions,
  });

  // Active subjects, plus the programme's own inactive ones.
  const checklist = useMemo(() => {
    const rows = (subjectOptions ?? []).map((s) => ({
      id: s.id,
      label: `${s.code} · ${s.name}`,
      is_core: s.is_core,
      inactive: false,
    }));
    const known = new Set(rows.map((r) => r.id));
    for (const s of saved?.subjects ?? []) {
      if (!known.has(s.id)) rows.push({ id: s.id, label: s.name, is_core: false, inactive: true });
    }
    return rows.sort((a, b) => a.label.localeCompare(b.label));
  }, [subjectOptions, saved]);

  const visible = useMemo(() => {
    const q = subjectSearch.trim().toLowerCase();
    return q ? checklist.filter((r) => r.label.toLowerCase().includes(q)) : checklist;
  }, [checklist, subjectSearch]);

  const savedIds = useMemo(() => new Set(saved?.subjects.map((s) => s.id) ?? []), [saved]);
  const dirty = saved
    ? name.trim() !== saved.name ||
      code.trim() !== saved.code ||
      department.trim() !== (saved.department ?? "") ||
      description.trim() !== (saved.description ?? "") ||
      isActive !== saved.is_active ||
      !sameSet(subjectIds, savedIds)
    : Boolean(name.trim() || code.trim() || department.trim() || description.trim() || subjectIds.size);

  const invalidate = () => {
    queryClient.invalidateQueries({ queryKey: queryKeys.school.programmes.all() });
    queryClient.invalidateQueries({ queryKey: queryKeys.school.subjects.all() });
  };

  const mutation = useMutation({
    mutationFn: () => {
      const body = {
        name: name.trim(),
        code: code.trim(),
        department: department.trim() || null,
        description: description.trim() || null,
        is_active: isActive,
        subject_ids: [...subjectIds],
      };
      return saved ? updateProgramme(saved.id, body) : createProgramme(body);
    },
    onSuccess: (programme) => {
      setErrors({});
      setFormError(null);
      toast("Saved");
      invalidate();
      queryClient.setQueryData(queryKeys.school.programmes.detail(programme.id), programme);
      setSaved(programme);
      setName(programme.name);
      setCode(programme.code);
      setDepartment(programme.department ?? "");
      setDescription(programme.description ?? "");
      setSubjectIds(new Set(programme.subjects.map((s) => s.id)));
      if (!isEdit) router.push(`${LIST_HREF}/${programme.id}`);
    },
    onError: (err) => {
      setErrors(fieldErrorsFrom(err));
      setFormError(formErrorFrom(err, "Couldn't save the programme."));
    },
  });

  const deleteMutation = useMutation({
    mutationFn: () => deleteProgramme(saved!.id),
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

  const toggleSubject = (id: string) => {
    setSubjectIds((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
    change("subject_ids");
  };

  const setVisible = (on: boolean) => {
    setSubjectIds((prev) => {
      const next = new Set(prev);
      visible.forEach((r) => (on ? next.add(r.id) : next.delete(r.id)));
      return next;
    });
    change("subject_ids");
  };

  const cancel = () =>
    guard(() => {
      setErrors({});
      setFormError(null);
      router.push(LIST_HREF);
    });

  const inUse = (saved?.class_count ?? 0) > 0;

  return (
    <form onSubmit={submit} className="flex h-full flex-col">
      <PageHeader
        crumbs={[
          { label: "School", href: "/school" },
          { label: "Programmes", href: LIST_HREF },
        ]}
        title={saved ? `${saved.code} · ${saved.name}` : "New Programme"}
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
                    ? `Used by ${saved.class_count} class${saved.class_count === 1 ? "" : "es"}. Mark it inactive instead.`
                    : "Delete this programme"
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

        <FormSection heading="Programme" columns={2}>
          <Field label="Name" required help='For example "General Science".'>
            <ErpInput
              value={name}
              maxLength={MAX_LEN.programmeName}
              disabled={readOnly}
              autoFocus={!isEdit}
              onChange={(e) => {
                setName(e.target.value);
                change("name");
              }}
            />
            <FieldError message={errors.name} />
          </Field>
          <Field label="Code" required help="Letters, digits, _ and -.">
            <ErpInput
              value={code}
              maxLength={MAX_LEN.code}
              disabled={readOnly}
              className="font-mono uppercase"
              placeholder="GSCI"
              onChange={(e) => {
                setCode(normaliseCode(e.target.value));
                change("code");
              }}
            />
            <FieldError message={errors.code} />
          </Field>
          <Field label="Department">
            <ErpInput
              value={department}
              maxLength={MAX_LEN.department}
              disabled={readOnly}
              onChange={(e) => {
                setDepartment(e.target.value);
                change("department");
              }}
            />
            <FieldError message={errors.department} />
          </Field>
          <Field label="Status" help="An inactive programme is kept for history but not offered for new classes.">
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
              rows={3}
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
          {saved && (
            <Field label="Classes">
              <p className="text-sm tabular-nums">
                {saved.class_count} class{saved.class_count === 1 ? "" : "es"}
              </p>
            </Field>
          )}
        </FormSection>

        <section className="border-b border-border">
          <div className="px-6 py-8 lg:pl-[12%] xl:pl-[16%]">
            <div className="mb-4 flex flex-wrap items-center justify-between gap-2">
              <h2 className="text-sm font-semibold text-foreground">
                Subjects{" "}
                <span className="font-normal tabular-nums text-muted-foreground">
                  ({subjectIds.size} selected)
                </span>
              </h2>
              <div className="flex flex-wrap items-center gap-2">
                <input
                  type="search"
                  aria-label="Search subjects"
                  placeholder="Search subjects…"
                  maxLength={MAX_LEN.search}
                  value={subjectSearch}
                  onChange={(e) => setSubjectSearch(e.target.value)}
                  className="h-8 w-56 rounded-md border border-border bg-card px-2.5 text-[13px] focus:border-ring focus:outline-none focus:ring-1 focus:ring-ring"
                />
                {!readOnly && visible.length > 0 && (
                  <>
                    <GhostButton onClick={() => setVisible(true)}>Select shown</GhostButton>
                    <GhostButton onClick={() => setVisible(false)}>Clear shown</GhostButton>
                  </>
                )}
              </div>
            </div>
            <FieldError message={errors.subject_ids} />
            {subjectsError && (
              <p className="text-sm text-destructive">
                {formErrorFrom(subjectsError, "Couldn't load the subjects.")}
              </p>
            )}
            {subjectOptions === undefined && !subjectsError ? (
              <p className="text-[13px] text-muted-foreground">Loading subjects…</p>
            ) : visible.length === 0 ? (
              <p className="text-[13px] text-muted-foreground">
                {checklist.length === 0
                  ? "No active subjects yet. Add them under Subjects first."
                  : "No subject matches this search."}
              </p>
            ) : (
              <ul className="grid gap-x-6 gap-y-1 sm:grid-cols-2 xl:grid-cols-3">
                {visible.map((r) => (
                  <li key={r.id} className="min-w-0">
                    <label
                      className="flex min-w-0 items-center gap-2 rounded px-1 py-1 text-[13px] hover:bg-muted/40"
                      title={r.label}
                    >
                      <input
                        type="checkbox"
                        checked={subjectIds.has(r.id)}
                        disabled={readOnly}
                        onChange={() => toggleSubject(r.id)}
                        className="size-3.5 shrink-0"
                      />
                      <span className="truncate">{r.label}</span>
                      {r.inactive ? (
                        <span className="shrink-0 text-[11px] text-muted-foreground">inactive</span>
                      ) : r.is_core ? (
                        <span className="shrink-0 text-[11px] text-muted-foreground">core</span>
                      ) : null}
                    </label>
                  </li>
                ))}
              </ul>
            )}
          </div>
        </section>
      </div>

      <ConfirmDialog
        open={confirmDelete}
        title={`Delete ${saved?.name ?? "programme"}?`}
        message="The programme is removed for good; its subjects stay. A programme a class uses can't be deleted."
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

export function ProgrammeForm() {
  const params = useParams<{ id?: string }>();
  return (
    <PermissionGate
      appId="school"
      action={params.id ? "read" : "configure"}
      fallback={<AccessDenied />}
    >
      <ProgrammeFormLoader />
    </PermissionGate>
  );
}
