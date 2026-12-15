"use client";

/**
 * One message a visitor sent: every answer with the question it answered,
 * who sent it and from which page, its status, and notes for the team.
 *
 * Opening a new message marks it read on the server for someone who may file
 * messages, so the inbox and the dashboard are refreshed once it has loaded.
 */

import { useEffect, useRef, useState } from "react";
import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Mail, Trash2 } from "lucide-react";

import { ConfirmDialog } from "@/components/shared/ConfirmDialog";
import { RecordNotFound } from "@/components/shared/RecordNotFound";
import { ErpTextarea, Field, GhostButton, PageHeader, PrimaryButton, StatusPill } from "@/components/erp";
import { WebsiteGate } from "@/components/website/WebsiteGate";
import { useSettings } from "@/context/settings-context";
import { fieldErrorsFrom, formErrorFrom, isNotFound } from "@/lib/api-errors";
import { queryKeys } from "@/lib/query-keys";
import { toast } from "@/lib/toast";
import { useAppPermissions } from "@/lib/use-app-permissions";
import { useUnsavedChanges } from "@/lib/use-unsaved-changes";
import {
  FIELD_TYPE_LABELS,
  SUBMISSION_STATUS_LABELS,
  SUBMISSION_STATUS_TONE,
  WEB_LIMITS,
  deleteSubmission,
  fetchSubmission,
  updateSubmission,
  type Answer,
  type FieldType,
  type Site,
  type Submission,
  type SubmissionStatus,
} from "@/lib/website";

/** An answer as text: tick boxes as Yes or No, null when nothing was given. */
export function answerText(answer: Pick<Answer, "value">): string | null {
  if (typeof answer.value === "boolean") return answer.value ? "Yes" : "No";
  return answer.value?.trim() ? answer.value : null;
}

/** The buttons offered for a message in each status: [new status, label]. */
const STATUS_ACTIONS: Record<SubmissionStatus, [SubmissionStatus, string][]> = {
  new: [["read", "Mark read"], ["replied", "Mark replied"], ["archived", "Archive"], ["spam", "Mark as spam"]],
  read: [["new", "Mark as new"], ["replied", "Mark replied"], ["archived", "Archive"], ["spam", "Mark as spam"]],
  replied: [["read", "Not replied yet"], ["archived", "Archive"], ["spam", "Mark as spam"]],
  archived: [["read", "Move to inbox"], ["spam", "Mark as spam"]],
  spam: [["read", "Not spam"]],
}; // prettier-ignore

/** The mailto link for a reply, or null when the visitor left no address
 *  that can safely go in one. */
export function replyHref(message: Pick<Submission, "submitter_email" | "form">): string | null {
  const email = message.submitter_email?.trim();
  if (!email || !/^[^@\s?&#]+@[^@\s?&#]+\.[^@\s?&#]+$/.test(email)) return null;
  return `mailto:${encodeURIComponent(email).replace(/%40/g, "@")}?subject=${encodeURIComponent(`Re: ${message.form.name}`)}`;
}

function MessageLoader({ site }: { site: Site }) {
  const { id } = useParams<{ id: string }>();
  const queryClient = useQueryClient();
  const perms = useAppPermissions("website");

  const { data, error, isLoading } = useQuery({
    queryKey: queryKeys.website.submissions.detail(id),
    queryFn: () => fetchSubmission(id),
    retry: (count, err) => !isNotFound(err) && count < 2,
  });

  // Once per message: loading it may have turned it from new to read. Only
  // the lists are refreshed, never this message's own query.
  const refreshed = useRef<string | null>(null);
  const loadedId = data?.id;
  const canUpdate = perms.canUpdate;
  useEffect(() => {
    if (!loadedId || !canUpdate || refreshed.current === loadedId) return;
    refreshed.current = loadedId;
    queryClient.invalidateQueries({ queryKey: [...queryKeys.website.submissions.all(), "list"] });
    queryClient.invalidateQueries({ queryKey: queryKeys.website.dashboard() });
    queryClient.invalidateQueries({ queryKey: [...queryKeys.website.forms.all(), "list"] });
  }, [loadedId, canUpdate, queryClient]);

  if (isNotFound(error)) {
    return <RecordNotFound listHref="/website/messages" listLabel="Messages" what="message" />;
  }
  if (error && !data) {
    return (
      <div role="alert" className="p-6 text-sm text-destructive">
        {formErrorFrom(error, "Couldn't load this message.")}
      </div>
    );
  }
  if (isLoading || !data) {
    return (
      <div className="p-6">
        <div className="h-8 w-64 animate-pulse rounded bg-muted/40" />
      </div>
    );
  }
  return <MessageView key={data.id} message={data} site={site} />;
}

function Meta({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="min-w-0">
      <dt className="text-xs text-muted-foreground">{label}</dt>
      <dd className="mt-0.5 break-words text-sm text-foreground">{children}</dd>
    </div>
  );
}

function MessageView({ message, site }: { message: Submission; site: Site }) {
  const router = useRouter();
  const queryClient = useQueryClient();
  const { formatDateTime } = useSettings();
  const perms = useAppPermissions("website");

  const [savedNotes, setSavedNotes] = useState(message.notes ?? "");
  const [notes, setNotes] = useState(message.notes ?? "");
  const [notesError, setNotesError] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [deleteOpen, setDeleteOpen] = useState(false);
  const [askReplied, setAskReplied] = useState(false);

  const notesDirty = notes.trim() !== savedNotes.trim();

  const refreshOthers = () => {
    queryClient.invalidateQueries({ queryKey: [...queryKeys.website.submissions.all(), "list"] });
    queryClient.invalidateQueries({ queryKey: queryKeys.website.dashboard() });
    queryClient.invalidateQueries({ queryKey: [...queryKeys.website.forms.all(), "list"] });
  };
  const store = (next: Submission) =>
    queryClient.setQueryData(queryKeys.website.submissions.detail(next.id), next);

  const statusMutation = useMutation({
    mutationFn: (status: SubmissionStatus) => updateSubmission(message.id, { status }),
    onMutate: () => setActionError(null),
    onSuccess: (next) => {
      store(next);
      setAskReplied(false);
      toast(`Marked ${SUBMISSION_STATUS_LABELS[next.status].toLowerCase()}`);
      refreshOthers();
    },
    onError: (err) => setActionError(formErrorFrom(err, "Couldn't change the status.")),
  });

  const notesMutation = useMutation({
    mutationFn: () => updateSubmission(message.id, { notes: notes.trim() || null }),
    onSuccess: (next) => {
      store(next);
      setSavedNotes(next.notes ?? "");
      setNotes(next.notes ?? "");
      setNotesError(null);
      toast("Saved");
    },
    onError: (err) =>
      setNotesError(fieldErrorsFrom(err).notes ?? formErrorFrom(err, "Couldn't save the notes.")),
  });

  const deleteMutation = useMutation({
    mutationFn: () => deleteSubmission(message.id),
    onSuccess: () => {
      toast("Deleted");
      router.push("/website/messages");
      refreshOthers();
    },
  });

  const { guard, dialog } = useUnsavedChanges(
    notesDirty && !notesMutation.isPending && !deleteMutation.isSuccess,
  );

  const saveNotes = () => {
    if (notes.trim().length > WEB_LIMITS.notes) {
      setNotesError(`Notes must be ${WEB_LIMITS.notes} characters or fewer.`);
      return;
    }
    notesMutation.mutate();
  };

  const who = message.submitter_name ?? message.submitter_email ?? "a visitor";
  const reply = replyHref(message);
  const pagePath = message.page_path;
  const pageUrl =
    pagePath && pagePath.startsWith("/") && !pagePath.startsWith("//") && site.primary_url
      ? `${site.primary_url.replace(/\/+$/, "")}${pagePath}`
      : null;
  const busy = statusMutation.isPending || deleteMutation.isPending;

  return (
    <div className="flex h-full min-h-0 flex-col">
      <PageHeader
        crumbs={[
          { label: "Website", href: "/website" },
          { label: "Messages", href: "/website/messages" },
        ]}
        title={`Message from ${who}`}
        status={
          <StatusPill tone={SUBMISSION_STATUS_TONE[message.status]}>
            {SUBMISSION_STATUS_LABELS[message.status]}
          </StatusPill>
        }
        actions={
          <div className="flex flex-wrap items-center justify-end gap-2">
            {reply ? (
              <a
                href={reply}
                onClick={() => {
                  if (perms.canUpdate && message.status !== "replied") setAskReplied(true);
                }}
                className="flex h-8 items-center gap-1.5 rounded-md bg-primary px-4 text-sm font-medium text-primary-foreground hover:opacity-90"
              >
                <Mail className="size-3.5" aria-hidden="true" />
                Reply by email
              </a>
            ) : (
              <PrimaryButton disabled title="The visitor left no email address to reply to">
                <Mail className="size-3.5" aria-hidden="true" />
                Reply by email
              </PrimaryButton>
            )}
            {perms.canUpdate &&
              STATUS_ACTIONS[message.status].map(([status, label]) => (
                <GhostButton key={status} disabled={busy} onClick={() => statusMutation.mutate(status)}>
                  {label}
                </GhostButton>
              ))}
            {perms.canDelete && (
              <GhostButton
                disabled={busy}
                onClick={() => {
                  deleteMutation.reset();
                  setDeleteOpen(true);
                }}
              >
                <Trash2 className="size-3.5" aria-hidden="true" />
                Delete
              </GhostButton>
            )}
          </div>
        }
      />

      <div className="min-h-0 flex-1 overflow-y-auto">
        {actionError && (
          <div role="alert" className="mx-6 mt-6 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
            {actionError}
          </div>
        )}
        {message.status === "spam" && (
          <div className="mx-6 mt-6 rounded-lg border border-amber-500/30 bg-amber-500/5 px-4 py-3 text-sm text-foreground">
            <p className="font-medium">This message was filed as spam.</p>
            <p className="mt-0.5 text-muted-foreground">
              {message.spam_reason ? `Why: ${message.spam_reason} ` : ""}
              Spam is deleted automatically after 30 days.
              {perms.canUpdate ? " If it is real, choose Not spam." : ""}
            </p>
          </div>
        )}

        <div className="grid gap-8 px-6 py-6 lg:grid-cols-[minmax(0,1fr)_minmax(0,20rem)]">
          <div className="min-w-0 space-y-8">
            <section aria-label="Answers">
              <h2 className="mb-3 text-sm font-semibold text-foreground">Answers</h2>
              {message.answers.length === 0 ? (
                <p className="text-[13px] text-muted-foreground">This message has no answers.</p>
              ) : (
                <dl className="divide-y divide-border rounded-lg border border-border">
                  {message.answers.map((answer) => {
                    const text = answerText(answer);
                    return (
                      <div key={answer.key} className="grid gap-1 px-4 py-3 sm:grid-cols-[14rem_minmax(0,1fr)] sm:gap-4">
                        <dt
                          className="break-words text-[13px] text-muted-foreground"
                          title={FIELD_TYPE_LABELS[answer.type as FieldType]}
                        >
                          {answer.label}
                        </dt>
                        <dd className="whitespace-pre-wrap break-words text-sm text-foreground">
                          {text ?? <span className="text-muted-foreground">No answer</span>}
                        </dd>
                      </div>
                    );
                  })}
                </dl>
              )}
            </section>

            <section aria-label="Notes">
              <Field
                label="Notes for your team"
                help={perms.canUpdate ? "Never shown to the visitor." : undefined}
              >
                <ErpTextarea
                  rows={5}
                  value={notes}
                  maxLength={WEB_LIMITS.notes}
                  disabled={!perms.canUpdate}
                  aria-invalid={notesError ? true : undefined}
                  placeholder={perms.canUpdate ? "Who is dealing with it, what was agreed…" : "No notes"}
                  onChange={(e) => {
                    setNotes(e.target.value);
                    setNotesError(null);
                  }}
                />
              </Field>
              {notesError && <p className="mt-1 text-xs text-destructive">{notesError}</p>}
              {perms.canUpdate && (
                <div className="mt-3 flex flex-wrap items-center gap-2">
                  <PrimaryButton
                    onClick={saveNotes}
                    disabled={!notesDirty || notesMutation.isPending}
                    title={!notesDirty ? "Nothing has changed yet" : undefined}
                  >
                    {notesMutation.isPending ? "Saving…" : "Save notes"}
                  </PrimaryButton>
                  <GhostButton
                    onClick={() =>
                      guard(() => {
                        setNotes(savedNotes);
                        setNotesError(null);
                      })
                    }
                    disabled={!notesDirty || notesMutation.isPending}
                    title={!notesDirty ? "Nothing has changed yet" : undefined}
                  >
                    Discard
                  </GhostButton>
                  <span className="text-xs tabular-nums text-muted-foreground">
                    {notes.length} of {WEB_LIMITS.notes}
                  </span>
                </div>
              )}
            </section>
          </div>

          <aside className="min-w-0">
            <h2 className="mb-3 text-sm font-semibold text-foreground">Details</h2>
            <dl className="space-y-4">
              <Meta label="From">
                {message.submitter_name ?? <span className="text-muted-foreground">No name</span>}
                {message.submitter_email && <span className="block">{message.submitter_email}</span>}
              </Meta>
              <Meta label="Received">{formatDateTime(message.created_at)}</Meta>
              <Meta label="Form">
                <Link href={`/website/forms/${message.form.id}`} className="text-primary hover:underline">
                  {message.form.name}
                </Link>
              </Meta>
              <Meta label="Sent from the page">
                {!pagePath ? (
                  <span className="text-muted-foreground">Not recorded</span>
                ) : pageUrl ? (
                  <a href={pageUrl} target="_blank" rel="noopener noreferrer" className="text-primary hover:underline">
                    {pagePath}
                  </a>
                ) : (
                  pagePath
                )}
              </Meta>
              <Meta label="Status">{SUBMISSION_STATUS_LABELS[message.status]}</Meta>
              <Meta label="Handled by">
                {message.handled_by?.name ?? <span className="text-muted-foreground">Nobody yet</span>}
              </Meta>
              <Meta label="Last changed">{formatDateTime(message.updated_at)}</Meta>
            </dl>
          </aside>
        </div>
      </div>

      <ConfirmDialog
        open={askReplied}
        title="Mark this message as replied?"
        message="Your email program should have opened with a reply. Once you have sent it, mark the message as replied so the team knows it has been dealt with."
        confirmLabel="Mark replied"
        cancelLabel="Not yet"
        destructive={false}
        pending={statusMutation.isPending}
        error={statusMutation.error ?? undefined}
        onConfirm={() => statusMutation.mutate("replied")}
        onCancel={() => setAskReplied(false)}
      />
      <ConfirmDialog
        open={deleteOpen}
        title="Delete this message?"
        message="It is gone for good, with its notes. To keep it out of the inbox without losing it, archive it."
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

export function MessageDetail() {
  return <WebsiteGate>{(site) => <MessageLoader site={site} />}</WebsiteGate>;
}
