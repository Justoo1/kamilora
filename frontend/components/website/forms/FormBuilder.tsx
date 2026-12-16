"use client";

/**
 * The form builder: `/website/forms/new` and `/website/forms/[id]`. The
 * questions on the left, the form as visitors see it on the right.
 *
 * A saved question keeps the key its answers are stored under, whatever is
 * done to its label, kind or place; a new question is sent without one and
 * the server makes it. An edit sends only the parts that changed, so the
 * audit trail records exactly what the person changed.
 */

import { useMemo, useState } from "react";
import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Download, Inbox, Plus, Trash2, X } from "lucide-react";

import { Chatter } from "@/components/shared/Chatter/Chatter";
import { ConfirmDialog } from "@/components/shared/ConfirmDialog";
import { RecordNotFound } from "@/components/shared/RecordNotFound";
import {
  CheckField,
  ErpInput,
  ErpTextarea,
  Field,
  GhostButton,
  PageHeader,
  PrimaryButton,
  StatusPill,
} from "@/components/erp";
import { WebsiteGate } from "@/components/website/WebsiteGate";
import { useSettings } from "@/context/settings-context";
import { clearField, fieldErrorsFrom, formErrorFrom, isNotFound, type FieldErrors } from "@/lib/api-errors";
import { queryKeys } from "@/lib/query-keys";
import { refreshChatter } from "@/lib/school";
import { toast } from "@/lib/toast";
import { useAppPermissions } from "@/lib/use-app-permissions";
import { useUnsavedChanges } from "@/lib/use-unsaved-changes";
import {
  FORM_RES_MODEL,
  WEB_LIMITS,
  createForm,
  deleteForm,
  exportForm,
  fetchForm,
  updateForm,
  type WebForm,
} from "@/lib/website";

import { FormPreview } from "./FormPreview";
import { QuestionList } from "./QuestionList";
import {
  blankDraft,
  buildExportSheet,
  changedParts,
  cleanEmails,
  draftFrom,
  emailKey,
  newUid,
  payloadFrom,
  previewForm,
  serverErrors,
  validateDraft,
  type FormDraft,
} from "./form-model";

function FieldError({ message }: { message?: string }) {
  return message ? <p className="mt-1 text-xs text-destructive">{message}</p> : null;
}

const iconButton =
  "flex size-7 shrink-0 items-center justify-center rounded-md text-muted-foreground hover:bg-muted hover:text-foreground";

// ── Loader ────────────────────────────────────────────────────────────────────

function FormBuilderLoader() {
  const params = useParams<{ id?: string }>();
  const id = params.id;
  // Bumped after each save so the editor starts again from the saved form and
  // is clean (Save disabled until the next change, CB-21).
  const [version, setVersion] = useState(0);

  const { data: existing, isLoading, error } = useQuery({
    queryKey: queryKeys.website.forms.detail(id ?? ""),
    queryFn: () => fetchForm(id!),
    enabled: Boolean(id),
    retry: (count, err) => !isNotFound(err) && count < 2,
  });

  if (id && isNotFound(error)) {
    return <RecordNotFound listHref="/website/forms" listLabel="Forms" what="form" />;
  }
  if (id && error && !existing) {
    return (
      <div role="alert" className="p-6 text-sm text-destructive">
        {formErrorFrom(error, "Couldn't load this form.")}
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
    <FormEditor key={`${id ?? "new"}-${version}`} initial={existing} onSaved={() => setVersion((v) => v + 1)} />
  );
}

// ── Editor ────────────────────────────────────────────────────────────────────

function FormEditor({ initial, onSaved }: { initial?: WebForm; onSaved: () => void }) {
  const router = useRouter();
  const queryClient = useQueryClient();
  const { formatDateTime } = useSettings();
  const perms = useAppPermissions("website");
  const isEdit = Boolean(initial);
  const readOnly = isEdit && !perms.canUpdate;

  // Made once for this mount: the loader remounts the editor after a save.
  const [original] = useState<FormDraft>(() => (initial ? draftFrom(initial) : blankDraft()));
  const [draft, setDraft] = useState<FormDraft>(original);
  const [errors, setErrors] = useState<FieldErrors>({});
  const [formError, setFormError] = useState<string | null>(null);
  const [exportNote, setExportNote] = useState<string | null>(null);
  const [deleteOpen, setDeleteOpen] = useState(false);

  const payload = useMemo(() => payloadFrom(draft), [draft]);
  const before = useMemo(() => payloadFrom(original), [original]);
  const changes = useMemo(() => changedParts(payload, before), [payload, before]);
  const dirty = Object.keys(changes).length > 0;

  const change = (patch: Partial<FormDraft>, cleared: string[]) => {
    setDraft((prev) => ({ ...prev, ...patch }));
    setErrors((prev) => cleared.reduce(clearField, prev));
  };

  const invalidateLists = () => {
    queryClient.invalidateQueries({ queryKey: [...queryKeys.website.forms.all(), "list"] });
    queryClient.invalidateQueries({ queryKey: queryKeys.website.forms.options() });
    queryClient.invalidateQueries({ queryKey: queryKeys.website.preview() });
  };

  const saveMutation = useMutation({
    mutationFn: () => (isEdit ? updateForm(initial!.id, changes) : createForm(payload)),
    onSuccess: (form) => {
      setErrors({});
      setFormError(null);
      toast("Saved");
      queryClient.setQueryData(queryKeys.website.forms.detail(form.id), form);
      invalidateLists();
      if (isEdit) {
        refreshChatter(FORM_RES_MODEL, form.id);
        onSaved();
      } else {
        router.push(`/website/forms/${form.id}`);
      }
    },
    onError: (err) => {
      const fields = serverErrors(fieldErrorsFrom(err), draft);
      setErrors(fields);
      setFormError(
        formErrorFrom(err, "Couldn't save the form.") ??
          (Object.keys(fields).length ? "Please fix the problems marked below." : null),
      );
    },
  });

  const deleteMutation = useMutation({
    mutationFn: () => deleteForm(initial!.id),
    onSuccess: () => {
      toast("Deleted");
      router.push("/website/forms");
      invalidateLists();
      queryClient.invalidateQueries({ queryKey: [...queryKeys.website.submissions.all(), "list"] });
      queryClient.invalidateQueries({ queryKey: queryKeys.website.dashboard() });
    },
  });

  const exportMutation = useMutation({
    mutationFn: async () => {
      const data = await exportForm(initial!.id);
      if (data.rows.length === 0) return 0;
      const { downloadExport } = await import("./export-xlsx");
      downloadExport(data.form, buildExportSheet(data, formatDateTime));
      setExportNote(
        data.truncated
          ? `This form has ${data.total} messages. The file holds the newest ${data.rows.length}; older ones are not in it.`
          : null,
      );
      return data.rows.length;
    },
    onSuccess: (count) => {
      if (count === 0) toast("There are no messages to export yet", "info");
      else toast(`Exported ${count} message${count === 1 ? "" : "s"}`);
    },
    onError: (err) => setFormError(formErrorFrom(err, "Couldn't export the messages.")),
  });

  const { guard, dialog } = useUnsavedChanges(
    dirty && !readOnly && !saveMutation.isPending && !saveMutation.isSuccess && !deleteMutation.isSuccess,
  );

  const save = () => {
    const found = validateDraft(draft);
    setErrors(found);
    const count = Object.keys(found).length;
    setFormError(
      count ? `${count === 1 ? "One thing needs" : `${count} things need`} fixing before this form can be saved. Each is marked below.` : null,
    );
    if (count) return;
    saveMutation.mutate();
  };

  const cancel = () =>
    guard(() => {
      setErrors({});
      setFormError(null);
      if (isEdit) setDraft(original);
      else router.push("/website/forms");
    });

  const addressCount = draft.notify.length;
  const addressesFull = addressCount >= WEB_LIMITS.notifyEmails;
  const usedOn = initial?.used_on ?? [];
  const title = isEdit ? initial!.name : "New form";

  return (
    <div className="flex h-full min-h-0 flex-col">
      <PageHeader
        crumbs={[
          { label: "Website", href: "/website" },
          { label: "Forms", href: "/website/forms" },
        ]}
        title={title}
        status={
          isEdit ? (
            <StatusPill tone={initial!.is_active ? "good" : "neutral"}>
              {initial!.is_active ? "Active" : "Switched off"}
            </StatusPill>
          ) : undefined
        }
        actions={
          <div className="flex flex-wrap items-center justify-end gap-2">
            {isEdit && (
              <>
                <Link
                  href={`/website/messages?form_id=${initial!.id}`}
                  className="flex h-8 items-center gap-1.5 rounded-md bg-muted px-3 text-sm font-medium text-foreground hover:bg-muted/70"
                >
                  <Inbox className="size-3.5" aria-hidden="true" />
                  Messages ({initial!.submission_count}
                  {initial!.new_count > 0 ? `, ${initial!.new_count} new` : ""})
                </Link>
                <GhostButton onClick={() => exportMutation.mutate()} disabled={exportMutation.isPending}>
                  <Download className="size-3.5" aria-hidden="true" />
                  {exportMutation.isPending ? "Exporting…" : "Export messages"}
                </GhostButton>
                {perms.canDelete && (
                  <GhostButton
                    onClick={() => {
                      deleteMutation.reset();
                      setDeleteOpen(true);
                    }}
                  >
                    <Trash2 className="size-3.5" aria-hidden="true" />
                    Delete
                  </GhostButton>
                )}
              </>
            )}
            {!readOnly && (
              <>
                <GhostButton
                  onClick={cancel}
                  disabled={isEdit && !dirty}
                  title={isEdit && !dirty ? "Nothing has changed yet" : undefined}
                >
                  {isEdit ? "Discard" : "Cancel"}
                </GhostButton>
                <PrimaryButton
                  onClick={save}
                  disabled={saveMutation.isPending || (isEdit && !dirty)}
                  title={isEdit && !dirty ? "Nothing has changed yet" : undefined}
                >
                  {saveMutation.isPending ? "Saving…" : isEdit ? "Save changes" : "Create form"}
                </PrimaryButton>
              </>
            )}
          </div>
        }
      />

      <div className="min-h-0 flex-1 overflow-y-auto">
        {exportNote && (
          <p role="status" className="mx-6 mt-6 rounded-lg border border-amber-500/30 bg-amber-500/10 px-4 py-3 text-sm">
            {exportNote}
          </p>
        )}
        {formError && (
          <div role="alert" className="mx-6 mt-6 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
            {formError}
          </div>
        )}
        {readOnly && (
          <p className="mx-6 mt-6 rounded-lg border border-border bg-muted/40 px-4 py-3 text-[13px] text-muted-foreground">
            You can look at this form but not change it.
          </p>
        )}

        <div className="grid gap-8 px-6 py-6 xl:grid-cols-[minmax(0,1fr)_minmax(0,26rem)]">
          <form
            className="min-w-0 space-y-8"
            noValidate
            onSubmit={(e) => {
              e.preventDefault();
              if (!readOnly) save();
            }}
          >
            <section className="grid gap-x-10 gap-y-5 md:grid-cols-2">
              <Field label="Name" required help="For you only: visitors don't see it.">
                <ErpInput
                  value={draft.name}
                  maxLength={WEB_LIMITS.name}
                  disabled={readOnly}
                  autoFocus={!isEdit}
                  aria-invalid={errors.name ? true : undefined}
                  placeholder="Contact us"
                  onChange={(e) => change({ name: e.target.value }, ["name"])}
                />
                <FieldError message={errors.name} />
              </Field>
              <div>
                <CheckField
                  label="Taking messages"
                  help="Switched off, the form can no longer be sent. Messages already received are kept."
                  checked={draft.is_active}
                  disabled={readOnly}
                  onChange={(is_active) => change({ is_active }, ["is_active"])}
                />
                <FieldError message={errors.is_active} />
              </div>
              {isEdit && (
                <p className="text-[13px] text-muted-foreground md:col-span-2">
                  {usedOn.length
                    ? `On the page${usedOn.length === 1 ? "" : "s"}: ${usedOn.join(", ")}.`
                    : "Not on a page yet. Add a Form block to a page to show it."}
                </p>
              )}
            </section>

            <section>
              <h2 className="mb-1 text-sm font-semibold text-foreground">Questions</h2>
              <p className="mb-3 text-[13px] text-muted-foreground">
                Asked in this order. Changing a question later never changes the answers already received.
              </p>
              <QuestionList
                questions={draft.questions}
                disabled={readOnly}
                errors={errors}
                onChange={(questions, cleared) => change({ questions }, cleared)}
              />
            </section>

            <section>
              <h2 className="mb-4 text-sm font-semibold text-foreground">Sending</h2>
              <div className="grid gap-x-10 gap-y-5 md:grid-cols-2">
                <Field label="Button text" required>
                  <ErpInput
                    value={draft.submit_label}
                    maxLength={WEB_LIMITS.submitLabel}
                    disabled={readOnly}
                    aria-invalid={errors.submit_label ? true : undefined}
                    onChange={(e) => change({ submit_label: e.target.value }, ["submit_label"])}
                  />
                  <FieldError message={errors.submit_label} />
                </Field>
                <Field label="Thank-you message" required help="Shown in place of the form once it is sent.">
                  <ErpTextarea
                    rows={3}
                    value={draft.success_message}
                    maxLength={WEB_LIMITS.successMessage}
                    disabled={readOnly}
                    aria-invalid={errors.success_message ? true : undefined}
                    onChange={(e) => change({ success_message: e.target.value }, ["success_message"])}
                  />
                  <FieldError message={errors.success_message} />
                </Field>
              </div>
            </section>

            <section>
              <h2 className="mb-1 text-sm font-semibold text-foreground">Who is told by email</h2>
              <p className="mb-3 text-[13px] text-muted-foreground">
                Each address gets an email when a message arrives, up to {WEB_LIMITS.notifyEmails}{" "}addresses. Emails
                only go out once an administrator has switched on &quot;Messages sent through the website&quot; in
                Settings, Technical, Email Configuration. Every message is in Messages either way.
              </p>
              {addressCount === 0 && (
                <p className="mb-3 text-[13px] text-muted-foreground">Nobody is told by email.</p>
              )}
              <ul className="max-w-md space-y-1.5">
                {draft.notify.map((row, i) => (
                  <li key={row.uid}>
                    <div className="flex items-center gap-1">
                      <ErpInput
                        type="email"
                        aria-label={`Address ${i + 1}`}
                        value={row.text}
                        maxLength={WEB_LIMITS.email}
                        disabled={readOnly}
                        aria-invalid={errors[emailKey(row.uid)] ? true : undefined}
                        placeholder="office@example.org"
                        onChange={(e) =>
                          change(
                            { notify: draft.notify.map((r) => (r.uid === row.uid ? { ...r, text: e.target.value } : r)) },
                            [emailKey(row.uid), "notify_emails"],
                          )
                        }
                      />
                      {!readOnly && (
                        <button
                          type="button"
                          className={iconButton}
                          aria-label={`Remove address ${i + 1}`}
                          title="Remove address"
                          onClick={() =>
                            change({ notify: draft.notify.filter((r) => r.uid !== row.uid) }, [
                              emailKey(row.uid),
                              "notify_emails",
                            ])
                          }
                        >
                          <X className="size-3.5" />
                        </button>
                      )}
                    </div>
                    <FieldError message={errors[emailKey(row.uid)]} />
                  </li>
                ))}
              </ul>
              <FieldError message={errors.notify_emails} />
              {!readOnly && (
                <div className="mt-2">
                  <GhostButton
                    onClick={() => change({ notify: [...draft.notify, { uid: newUid(), text: "" }] }, [])}
                    disabled={addressesFull}
                    title={addressesFull ? `At most ${WEB_LIMITS.notifyEmails} addresses can be told` : undefined}
                  >
                    <Plus className="size-3.5" aria-hidden="true" />
                    Add address
                  </GhostButton>
                </div>
              )}
              {cleanEmails(draft.notify).length < draft.notify.filter((r) => r.text.trim()).length && (
                <p className="mt-2 text-[13px] text-muted-foreground">An address listed twice is saved once.</p>
              )}
            </section>

            {/* Lets Enter in a field save, as in every other form. */}
            <button type="submit" hidden aria-hidden tabIndex={-1} />
          </form>

          <aside className="min-w-0 xl:sticky xl:top-6 xl:self-start">
            <FormPreview form={previewForm(initial?.id ?? "new", draft)} successMessage={draft.success_message} />
          </aside>
        </div>

        {isEdit && (
          <div className="border-t border-border px-6 py-5">
            <Chatter resModel={FORM_RES_MODEL} resId={initial!.id} />
          </div>
        )}
      </div>

      <ConfirmDialog
        open={deleteOpen}
        title={`Delete ${title}?`}
        message={
          <>
            <p>
              {initial && initial.submission_count > 0
                ? `The ${initial.submission_count} message${initial.submission_count === 1 ? "" : "s"} sent through it ${initial.submission_count === 1 ? "is" : "are"} deleted too. `
                : ""}
              This can&apos;t be undone.
            </p>
            {usedOn.length > 0 && (
              <p className="mt-2">
                A form that is on a page can&apos;t be deleted. This one is on: {usedOn.join(", ")}.
              </p>
            )}
          </>
        }
        confirmLabel="Delete"
        destructive
        pending={deleteMutation.isPending}
        error={deleteMutation.error ?? undefined}
        onConfirm={() => deleteMutation.mutate()}
        onCancel={() => setDeleteOpen(false)}
      />
      {dialog}
    </div>
  );
}

export function FormBuilder() {
  const params = useParams<{ id?: string }>();
  return <WebsiteGate action={params.id ? "read" : "create"}>{() => <FormBuilderLoader />}</WebsiteGate>;
}
