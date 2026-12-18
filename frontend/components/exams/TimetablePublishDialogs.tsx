"use client";

/**
 * Publishing an exam timetable, and taking it back to draft.
 *
 * Publishing puts each sitting on its invigilators' calendars (one event per
 * sitting) and shows the papers to families on the portal. When the Portal is
 * on, it can also post an announcement to the classes' families (off unless
 * ticked); the announcement is emailed when "School announcements to
 * families" is switched on. Afterwards the dialog lists any invigilator left
 * off a calendar (no sign-in) and what was posted.
 *
 * Back to draft needs a reason, which goes on the timetable's audit trail:
 * the timetable leaves the portal and its calendar events are removed.
 */

import { useState } from "react";
import { useMutation } from "@tanstack/react-query";

import { CheckField, ErpInput, ErpTextarea, Field, GhostButton, PrimaryButton } from "@/components/erp";
import { Modal } from "@/components/shared/Modal";
import { useSettings } from "@/context/settings-context";
import { clearField, fieldErrorsFrom, formErrorFrom, type FieldErrors } from "@/lib/api-errors";
import {
  TIMETABLE_MAX_LEN,
  examTimetableToDraft,
  publishExamTimetable,
  type ExamTimetable,
  type PublishOutcome,
} from "@/lib/exams";

/** "Published: 12 sittings on 9 invigilators' calendars." */
export function publishSummary(out: Pick<PublishOutcome, "sittings" | "events_created" | "invigilators">): string {
  const s = `${out.sittings} sitting${out.sittings === 1 ? "" : "s"}`;
  if (out.events_created === 0) return `Published: ${s}, on nobody's calendar.`;
  return `Published: ${s} on ${out.invigilators} invigilator${out.invigilators === 1 ? "'s" : "s'"} calendar${out.invigilators === 1 ? "" : "s"}.`;
}

export function PublishDialog({
  timetable,
  onClose,
  onPublished,
}: {
  timetable: ExamTimetable;
  onClose: () => void;
  onPublished: (out: PublishOutcome) => void;
}) {
  const { formatDate } = useSettings();
  const again = timetable.status === "published";
  const [announce, setAnnounce] = useState(false);
  const [title, setTitle] = useState(timetable.name);
  const [message, setMessage] = useState(
    `The ${timetable.name.toLowerCase()} run from ${formatDate(timetable.start_date)} to ` +
      `${formatDate(timetable.end_date)}. Each child's papers, with the dates and times, ` +
      "are on the portal under Exams.",
  );
  const [errors, setErrors] = useState<FieldErrors>({});
  const [outcome, setOutcome] = useState<PublishOutcome | null>(null);

  const mutation = useMutation({
    mutationFn: () =>
      publishExamTimetable(
        timetable.id,
        announce ? { announce, title: title.trim(), message: message.trim() } : { announce: false },
      ),
    onSuccess: (out) => {
      onPublished(out);
      if (out.skipped.length > 0 || out.announcement_note) setOutcome(out);
      else onClose();
    },
    onError: (err) => setErrors(fieldErrorsFrom(err)),
  });

  const submit = () => {
    const next: FieldErrors = {};
    if (announce && !title.trim()) next.title = "Title is required.";
    if (announce && !message.trim()) next.message = "Message is required.";
    setErrors(next);
    if (Object.keys(next).length) return;
    mutation.mutate();
  };

  if (outcome) {
    return (
      <Modal open onClose={onClose} title="Published" maxWidth="max-w-lg">
        <div className="space-y-3 text-sm" data-testid="publish-outcome">
          <p>{publishSummary(outcome)}</p>
          {outcome.skipped.length > 0 && (
            <div>
              <p className="font-medium">Not on a calendar:</p>
              <ul className="mt-1 list-disc space-y-0.5 pl-5">
                {outcome.skipped.map((s) => (
                  <li key={s.teacher}>
                    {s.teacher}: {s.reason}
                  </li>
                ))}
              </ul>
              <p className="mt-1 text-xs text-muted-foreground">
                A teacher needs a sign-in (Employees → the teacher&apos;s user) to get calendar events.
              </p>
            </div>
          )}
          {outcome.announcement_note && <p>{outcome.announcement_note}</p>}
          <div className="flex justify-end">
            <PrimaryButton onClick={onClose}>Done</PrimaryButton>
          </div>
        </div>
      </Modal>
    );
  }

  const fieldKeys = mutation.error ? Object.keys(fieldErrorsFrom(mutation.error)) : [];
  const banner =
    mutation.error && fieldKeys.filter((k) => k !== "announce").length === 0
      ? (fieldErrorsFrom(mutation.error).announce ?? formErrorFrom(mutation.error, "Couldn't publish the timetable."))
      : null;
  const n = timetable.sitting_list.length;

  return (
    <Modal open onClose={onClose} title={again ? "Publish the changes" : `Publish ${timetable.name}?`} maxWidth="max-w-lg">
      <div className="space-y-4">
        {banner && (
          <div role="alert" className="rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
            {banner}
          </div>
        )}
        <p className="text-sm text-muted-foreground">
          {again
            ? "The invigilators' calendars are brought up to date with every sitting."
            : n === 1
              ? "The sitting goes on its invigilators' calendars."
              : `Each of the ${n} sittings goes on its invigilators' calendars.`}
          {timetable.portal_on && !again && " Families see their children's papers on the portal."}
        </p>
        {timetable.warnings > 0 && (
          <p className="text-sm text-amber-700 dark:text-amber-300">
            {`${timetable.warnings} warning${timetable.warnings === 1 ? " is" : "s are"} still listed on the sittings.`}{" "}
            They don&apos;t stop publishing.
          </p>
        )}
        {timetable.portal_on && (
          <div className="space-y-3">
            <CheckField
              label="Tell families"
              checked={announce}
              onChange={(v) => {
                setAnnounce(v);
                setErrors({});
              }}
              help={
                'Posts an announcement on the portal to the guardians and students of the classes. It is emailed when "School announcements to families" is switched on in Settings → Technical → Email Configuration.'
              }
            />
            {announce && (
              <>
                <Field label="Title" required>
                  <ErpInput
                    value={title}
                    maxLength={TIMETABLE_MAX_LEN.title}
                    onChange={(e) => {
                      setTitle(e.target.value);
                      setErrors((p) => clearField(p, "title"));
                    }}
                  />
                  {errors.title && <p className="text-xs text-destructive">{errors.title}</p>}
                </Field>
                <Field label="Message" required>
                  <ErpTextarea
                    rows={4}
                    maxLength={TIMETABLE_MAX_LEN.message}
                    value={message}
                    onChange={(e) => {
                      setMessage(e.target.value);
                      setErrors((p) => clearField(p, "message"));
                    }}
                  />
                  {errors.message && <p className="text-xs text-destructive">{errors.message}</p>}
                </Field>
              </>
            )}
          </div>
        )}
        <div className="flex justify-end gap-2">
          <GhostButton onClick={onClose} disabled={mutation.isPending}>
            Cancel
          </GhostButton>
          <PrimaryButton onClick={submit} disabled={mutation.isPending}>
            {mutation.isPending ? "Publishing…" : again ? "Publish again" : "Publish"}
          </PrimaryButton>
        </div>
      </div>
    </Modal>
  );
}

export function ToDraftDialog({
  timetable,
  onClose,
  onDone,
}: {
  timetable: ExamTimetable;
  onClose: () => void;
  onDone: (tt: ExamTimetable) => void;
}) {
  const [reason, setReason] = useState("");
  const [error, setError] = useState<string | null>(null);

  const mutation = useMutation({
    mutationFn: () => examTimetableToDraft(timetable.id, reason.trim()),
    onSuccess: onDone,
    onError: (err) => setError(fieldErrorsFrom(err).reason ?? null),
  });

  const submit = () => {
    if (!reason.trim()) {
      setError("Reason is required.");
      return;
    }
    mutation.mutate();
  };

  const banner =
    mutation.error && !fieldErrorsFrom(mutation.error).reason
      ? formErrorFrom(mutation.error, "Couldn't take the timetable back to draft.")
      : null;

  return (
    <Modal open onClose={onClose} title="Back to draft" maxWidth="max-w-lg">
      <div className="space-y-4">
        <p className="text-sm text-muted-foreground">
          {timetable.portal_on ? `${timetable.name} leaves the portal and its` : `${timetable.name}'s`}{" "}
          sittings are taken off the invigilators&apos; calendars until it is published again.
          {timetable.portal_on && " An announcement already sent to families is not recalled."}
        </p>
        {banner && (
          <div role="alert" className="rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
            {banner}
          </div>
        )}
        <Field label="Reason" required>
          <ErpTextarea
            rows={3}
            maxLength={TIMETABLE_MAX_LEN.reason}
            value={reason}
            onChange={(e) => {
              setReason(e.target.value);
              setError(null);
            }}
          />
          {error && <p className="text-xs text-destructive">{error}</p>}
        </Field>
        <div className="flex justify-end gap-2">
          <GhostButton onClick={onClose} disabled={mutation.isPending}>
            Cancel
          </GhostButton>
          <PrimaryButton onClick={submit} disabled={mutation.isPending}>
            {mutation.isPending ? "Saving…" : "Back to draft"}
          </PrimaryButton>
        </div>
      </div>
    </Modal>
  );
}
