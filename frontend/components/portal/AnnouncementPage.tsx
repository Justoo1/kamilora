"use client";

/**
 * One announcement: write it, choose who it is for, publish it to the
 * portal (and email it once, when the school has that switched on), withdraw
 * it with a reason, or take it back to draft.
 *
 * What can change in each state mirrors the server's EDITABLE map: a draft
 * everything, a published announcement only its pin, a withdrawn one nothing
 * (take it back to draft first). The server enforces the same.
 */

import { useState } from "react";
import { useParams, useRouter } from "next/navigation";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { Chatter } from "@/components/shared/Chatter/Chatter";
import { AccessDenied } from "@/components/shared/AccessDenied";
import { ConfirmDialog } from "@/components/shared/ConfirmDialog";
import { Modal } from "@/components/shared/Modal";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { RecordNotFound } from "@/components/shared/RecordNotFound";
import { RichTextEditor } from "@/components/shared/RichTextEditor";
import { CheckField, ErpInput, ErpTextarea, Field, GhostButton, PageHeader, PrimaryButton } from "@/components/erp";
import { Button } from "@/components/ui/button";
import { useSettings } from "@/context/settings-context";
import { clearField, fieldErrorsFrom, formErrorFrom, isNotFound } from "@/lib/api-errors";
import {
  ANNOUNCEMENT_RES_MODEL,
  PORTAL_APP,
  PORTAL_LIMITS,
  announcementToDraft,
  createAnnouncement,
  fetchAnnouncement,
  publishAnnouncement,
  updateAnnouncement,
  withdrawAnnouncement,
  type Announcement,
  type AnnouncementIn,
} from "@/lib/portal";
import { queryKeys } from "@/lib/query-keys";
import { isRichTextEmpty } from "@/lib/rich-text";
import { refreshChatter } from "@/lib/school";
import { toast } from "@/lib/toast";
import { useAppPermissions } from "@/lib/use-app-permissions";
import { useUnsavedChanges } from "@/lib/use-unsaved-changes";

import { ANNOUNCEMENTS_HREF } from "./AnnouncementList";
import { AnnouncementStatusBadge, AudiencePicker, FieldError, audiencePayload, audienceProblems, plural } from "./shared";

type Errors = Record<string, string>;

interface Values {
  title: string;
  body: string;
  audience: AnnouncementIn["audience"];
  grade_level_ids: string[];
  class_ids: string[];
  for_guardians: boolean;
  for_students: boolean;
  pinned: boolean;
}

const EMPTY: Values = {
  title: "",
  body: "",
  audience: "school",
  grade_level_ids: [],
  class_ids: [],
  for_guardians: true,
  for_students: false,
  pinned: false,
};

function valuesOf(a: Announcement): Values {
  return {
    title: a.title,
    body: a.body,
    audience: a.audience,
    grade_level_ids: a.grade_levels.map((g) => g.id),
    class_ids: a.classes.map((c) => c.id),
    for_guardians: a.for_guardians,
    for_students: a.for_students,
    pinned: a.pinned,
  };
}

function payloadOf(v: Values): AnnouncementIn {
  return {
    title: v.title.trim(),
    // The editor turns "" into an empty paragraph as it mounts: that is not a change.
    body: isRichTextEmpty(v.body) ? "" : v.body,
    ...audiencePayload(v),
    for_guardians: v.for_guardians,
    for_students: v.for_students,
    pinned: v.pinned,
  };
}

function problemsIn(v: Values): Errors {
  const errors: Errors = {};
  if (!v.title.trim()) errors.title = "Title is required.";
  if (!v.for_guardians && !v.for_students) errors.for_guardians = "Choose who it is for: guardians, students or both.";
  return { ...errors, ...audienceProblems(v) };
}

// ── Editor ────────────────────────────────────────────────────────────────────

function AnnouncementEditor({ announcement }: { announcement: Announcement | null }) {
  const router = useRouter();
  const queryClient = useQueryClient();
  const { formatDateTime } = useSettings();
  const perms = useAppPermissions(PORTAL_APP);
  const canPublish = perms.has("publish");

  const original = announcement ? valuesOf(announcement) : EMPTY;
  const [values, setValues] = useState<Values>(original);
  const [errors, setErrors] = useState<Errors>({});
  const [formError, setFormError] = useState<string | null>(null);
  const [step, setStep] = useState<"publish" | "withdraw" | "draft" | null>(null);

  const status = announcement?.status ?? "draft";
  const isNew = announcement === null;
  /** Mirrors the server's EDITABLE map. */
  const canEdit = (key: keyof Values): boolean => {
    if (isNew) return perms.canCreate;
    if (status === "draft") return perms.canUpdate;
    if (status === "published") return key === "pinned" && perms.canUpdate && canPublish;
    return false;
  };
  const anyEditable = (Object.keys(EMPTY) as (keyof Values)[]).some(canEdit);

  const payload = payloadOf(values);
  const before = payloadOf(original);
  const changed = (Object.keys(payload) as (keyof AnnouncementIn)[]).filter(
    (k) => JSON.stringify(payload[k]) !== JSON.stringify(before[k]),
  );
  const dirty = changed.length > 0;

  const applied = (saved: Announcement) => {
    queryClient.setQueryData(queryKeys.portal.announcements.detail(saved.id), saved);
    queryClient.invalidateQueries({ queryKey: queryKeys.portal.announcements.all() });
    refreshChatter(ANNOUNCEMENT_RES_MODEL, saved.id);
  };

  const save = useMutation({
    mutationFn: () => {
      if (!announcement) return createAnnouncement(payload);
      const diff: Partial<AnnouncementIn> = {};
      for (const key of changed) (diff as Record<string, unknown>)[key] = payload[key];
      return updateAnnouncement(announcement.id, diff);
    },
    onSuccess: (saved) => {
      setErrors({});
      setFormError(null);
      applied(saved);
      if (isNew) {
        toast("Announcement saved as a draft");
        router.push(`${ANNOUNCEMENTS_HREF}/${saved.id}`);
      } else {
        toast("Saved");
        setValues(valuesOf(saved));
      }
    },
    onError: (err) => {
      const fields = fieldErrorsFrom(err);
      setErrors(fields);
      setFormError(Object.keys(fields).length > 0 ? null : formErrorFrom(err, "The announcement couldn't be saved."));
    },
  });

  const { guard, dialog } = useUnsavedChanges(dirty && !save.isPending && !(isNew && save.isSuccess));

  const set = <K extends keyof Values>(key: K, value: Values[K]) => {
    setValues((prev) => ({ ...prev, [key]: value }));
    setErrors((prev) => clearField(prev, key));
    if (key === "for_students") setErrors((prev) => clearField(prev, "for_guardians"));
  };

  const onSave = () => {
    if (save.isPending || !dirty) return;
    const problems = problemsIn(values);
    setErrors(problems);
    setFormError(null);
    if (Object.keys(problems).length > 0) return;
    save.mutate();
  };

  const cancel = () =>
    guard(() => {
      setErrors({});
      setFormError(null);
      if (isNew) router.push(ANNOUNCEMENTS_HREF);
      else setValues(original);
    });

  const transition = useMutation({
    mutationFn: ({ to, reason }: { to: "publish" | "withdraw" | "draft"; reason?: string }) => {
      const id = announcement!.id;
      if (to === "publish") return publishAnnouncement(id);
      if (to === "withdraw") return withdrawAnnouncement(id, reason ?? "");
      return announcementToDraft(id);
    },
    onSuccess: (saved, { to }) => {
      setStep(null);
      applied(saved);
      setValues(valuesOf(saved));
      toast(to === "publish" ? "Published" : to === "withdraw" ? "Withdrawn from the portal" : "Back to draft");
    },
  });

  // ── Header actions ──────────────────────────────────────────────────────────

  const saveTitle = !dirty ? (isNew ? "Nothing has been written yet" : "Nothing has changed yet") : undefined;
  const actions: React.ReactNode[] = [];
  if (anyEditable && (dirty || isNew)) {
    actions.push(
      <GhostButton key="cancel" onClick={cancel} disabled={save.isPending}>
        {isNew ? "Cancel" : "Discard changes"}
      </GhostButton>,
    );
  }
  if (anyEditable) {
    actions.push(
      <PrimaryButton key="save" onClick={onSave} disabled={save.isPending || !dirty} title={saveTitle}>
        {save.isPending ? "Saving…" : isNew ? "Save draft" : "Save"}
      </PrimaryButton>,
    );
  }
  if (announcement && status === "draft" && canPublish) {
    const why = dirty
      ? "Save your changes first"
      : isRichTextEmpty(values.body)
        ? "Write the message before publishing"
        : undefined;
    actions.push(
      <PrimaryButton
        key="publish"
        onClick={() => {
          transition.reset();
          setStep("publish");
        }}
        disabled={Boolean(why)}
        title={why}
      >
        Publish
      </PrimaryButton>,
    );
  }
  if (announcement && status === "published" && canPublish) {
    actions.push(
      <GhostButton
        key="withdraw"
        onClick={() => {
          transition.reset();
          setStep("withdraw");
        }}
        disabled={dirty}
        title={dirty ? "Save or discard your changes first" : undefined}
      >
        Withdraw
      </GhostButton>,
    );
  }
  if (announcement && status === "withdrawn" && perms.canUpdate) {
    actions.push(
      <GhostButton
        key="draft"
        onClick={() => {
          transition.reset();
          setStep("draft");
        }}
      >
        Back to draft
      </GhostButton>,
    );
  }

  // ── Publishing: what will happen ────────────────────────────────────────────

  const publishMessage = announcement ? (
    <div className="space-y-2">
      <p>
        It appears on the portal for the families of {plural(announcement.reach_students, "student")} straight away.
      </p>
      <p>
        {announcement.emailed_at
          ? "It was emailed when first published and is not emailed again."
          : announcement.email_on
            ? `It is also emailed once, to ${plural(announcement.reach_emails, "address", "addresses")}.`
            : "Email for announcements is switched off for this school (Settings → Technical → Email Configuration), so it is shown on the portal only."}
      </p>
    </div>
  ) : null;

  const lockedNote =
    status === "published"
      ? canPublish
        ? "Published: only the pin can be changed. Withdraw it to take it off the portal."
        : "Published: it can't be changed."
      : status === "withdrawn"
        ? "Withdrawn: families no longer see it. Take it back to draft to change and publish it again."
        : null;

  const crumbs = [
    { label: "School", href: "/school" },
    { label: "Announcements", href: ANNOUNCEMENTS_HREF },
  ];

  return (
    <div className="flex h-full flex-col">
      <PageHeader
        crumbs={crumbs}
        title={isNew ? "New announcement" : announcement.title}
        status={announcement ? <AnnouncementStatusBadge status={status} /> : undefined}
        actions={actions.length > 0 ? <div className="flex flex-wrap items-center justify-end gap-2">{actions}</div> : undefined}
      />

      <div className="flex-1 overflow-y-auto">
        {announcement && (
          <p className="border-b border-border px-6 py-2 text-[13px] text-muted-foreground">
            {announcement.author ? `Written by ${announcement.author.name}` : "Written"}
            {announcement.published_at &&
              ` · Published ${formatDateTime(announcement.published_at)}${announcement.published_by ? ` by ${announcement.published_by.name}` : ""}`}
            {announcement.emailed_at &&
              ` · Emailed to ${plural(announcement.emailed_count ?? 0, "address", "addresses")} ${formatDateTime(announcement.emailed_at)}`}
            {status === "draft" && ` · Reaches the families of ${plural(announcement.reach_students, "student")}`}
          </p>
        )}
        {announcement?.status === "withdrawn" && announcement.withdrawn_reason && (
          <p className="border-b border-amber-500/30 bg-amber-500/5 px-6 py-2 text-[13px] text-foreground">
            Withdrawn {announcement.withdrawn_at ? formatDateTime(announcement.withdrawn_at) : ""}:{" "}
            {announcement.withdrawn_reason}
          </p>
        )}
        {lockedNote && <p className="border-b border-border px-6 py-2 text-[13px] text-muted-foreground">{lockedNote}</p>}

        <form
          className="mx-auto max-w-3xl space-y-5 px-6 py-6"
          onSubmit={(e) => {
            e.preventDefault();
            onSave();
          }}
        >
          {formError && (
            <p role="alert" className="rounded-md border border-destructive/40 bg-destructive/10 p-3 text-sm text-destructive">
              {formError}
            </p>
          )}

          <Field label="Title" required>
            <ErpInput
              value={values.title}
              maxLength={PORTAL_LIMITS.title}
              disabled={!canEdit("title")}
              aria-invalid={errors.title ? true : undefined}
              onChange={(e) => set("title", e.target.value)}
            />
            <FieldError message={errors.title} />
          </Field>

          <div className="space-y-2">
            <p className="text-[13px] text-foreground">Who it is for</p>
            <AudiencePicker
              value={values}
              disabled={!canEdit("audience")}
              errors={{ grade_level_ids: errors.grade_level_ids, class_ids: errors.class_ids }}
              onChange={(next) => {
                setValues((prev) => ({ ...prev, ...next }));
                setErrors((prev) => clearField(clearField(prev, "grade_level_ids"), "class_ids"));
              }}
            />
            <div className="flex flex-wrap gap-x-6 gap-y-2 pt-1">
              <CheckField
                label="Guardians"
                checked={values.for_guardians}
                disabled={!canEdit("for_guardians")}
                onChange={(v) => set("for_guardians", v)}
              />
              <CheckField
                label="Students"
                checked={values.for_students}
                disabled={!canEdit("for_students")}
                onChange={(v) => set("for_students", v)}
              />
            </div>
            <FieldError message={errors.for_guardians} />
          </div>

          <CheckField
            label="Pin to the top"
            help="Pinned announcements stay above newer ones on the families' home page."
            checked={values.pinned}
            disabled={!canEdit("pinned")}
            onChange={(v) => set("pinned", v)}
          />

          <div className="space-y-1.5">
            <p className="text-[13px] text-foreground">Message</p>
            <RichTextEditor
              value={values.body}
              onChange={(html) => set("body", html)}
              readOnly={!canEdit("body")}
              ariaLabel="Message"
              minHeightClass="min-h-[12rem]"
              maxHeightClass="max-h-[32rem]"
            />
            <FieldError message={errors.body} />
          </div>
        </form>

        {announcement && (
          <div className="border-t border-border px-6 py-5">
            <Chatter resModel={ANNOUNCEMENT_RES_MODEL} resId={announcement.id} title="History" />
          </div>
        )}
      </div>

      {step === "publish" && (
        <ConfirmDialog
          open
          title="Publish this announcement?"
          message={publishMessage}
          confirmLabel="Publish"
          destructive={false}
          pending={transition.isPending}
          error={transition.error ? formErrorFrom(transition.error, "Couldn't publish it.") : undefined}
          onConfirm={() => transition.mutate({ to: "publish" })}
          onCancel={() => setStep(null)}
        />
      )}
      {step === "draft" && (
        <ConfirmDialog
          open
          title="Take it back to draft?"
          message="It stays off the portal until published again. It is not emailed a second time."
          confirmLabel="Back to draft"
          destructive={false}
          pending={transition.isPending}
          error={transition.error ? formErrorFrom(transition.error, "That didn't work.") : undefined}
          onConfirm={() => transition.mutate({ to: "draft" })}
          onCancel={() => setStep(null)}
        />
      )}
      {step === "withdraw" && (
        <WithdrawDialog
          pending={transition.isPending}
          error={transition.error}
          onConfirm={(reason) => transition.mutate({ to: "withdraw", reason })}
          onCancel={() => setStep(null)}
        />
      )}
      {dialog}
    </div>
  );
}

function WithdrawDialog({
  pending,
  error,
  onConfirm,
  onCancel,
}: {
  pending: boolean;
  error: unknown;
  onConfirm: (reason: string) => void;
  onCancel: () => void;
}) {
  const [reason, setReason] = useState("");
  const [missing, setMissing] = useState(false);
  const serverField = error ? fieldErrorsFrom(error).reason : undefined;
  const serverForm = error && !serverField ? formErrorFrom(error, "Couldn't withdraw it.") : null;

  return (
    <Modal open onClose={pending ? () => {} : onCancel} title="Withdraw this announcement?">
      <form
        className="space-y-4"
        onSubmit={(e) => {
          e.preventDefault();
          if (!reason.trim()) {
            setMissing(true);
            return;
          }
          onConfirm(reason.trim());
        }}
      >
        <p className="text-sm text-muted-foreground">
          Families stop seeing it on the portal at once. An email already sent can&apos;t be taken back.
        </p>
        <Field label="Reason" required help="Kept in the announcement's history.">
          <ErpTextarea
            rows={3}
            maxLength={PORTAL_LIMITS.reason}
            value={reason}
            aria-invalid={missing || serverField ? true : undefined}
            onChange={(e) => {
              setReason(e.target.value);
              setMissing(false);
            }}
          />
          <FieldError message={missing ? "Reason is required." : serverField} />
        </Field>
        {serverForm && (
          <p role="alert" className="rounded-md border border-destructive/40 bg-destructive/10 p-3 text-sm text-destructive">
            {serverForm}
          </p>
        )}
        <div className="flex justify-end gap-2">
          <Button type="button" variant="outline" onClick={onCancel} disabled={pending}>
            Cancel
          </Button>
          <Button type="submit" variant="destructive" disabled={pending}>
            {pending ? "Withdrawing…" : "Withdraw"}
          </Button>
        </div>
      </form>
    </Modal>
  );
}

// ── Routes ────────────────────────────────────────────────────────────────────

function AnnouncementLoader() {
  const { id } = useParams<{ id: string }>();
  const { data, isLoading, error } = useQuery({
    queryKey: queryKeys.portal.announcements.detail(id),
    queryFn: () => fetchAnnouncement(id),
    enabled: Boolean(id),
    retry: (count, err) => !isNotFound(err) && count < 2,
  });

  if (isNotFound(error)) {
    return <RecordNotFound listHref={ANNOUNCEMENTS_HREF} listLabel="Announcements" what="announcement" />;
  }
  if (error && !data) {
    return (
      <div role="alert" className="p-6 text-sm text-destructive">
        {formErrorFrom(error, "Couldn't load this announcement.")}
      </div>
    );
  }
  if (isLoading || !data) {
    return (
      <div className="p-6" aria-busy="true">
        <div className="h-8 w-64 animate-pulse rounded bg-muted/40" />
      </div>
    );
  }
  // Keyed on the version, so the form starts again from what the server holds.
  return <AnnouncementEditor key={`${data.id}:${data.updated_at}:${data.status}`} announcement={data} />;
}

export function AnnouncementPage() {
  return (
    <PermissionGate appId={PORTAL_APP} action="read" fallback={<AccessDenied />}>
      <AnnouncementLoader />
    </PermissionGate>
  );
}

export function NewAnnouncementPage() {
  return (
    <PermissionGate appId={PORTAL_APP} action="create" fallback={<AccessDenied />}>
      <AnnouncementEditor announcement={null} />
    </PermissionGate>
  );
}
