"use client";

/**
 * One post: written on /website/posts/new, kept on /website/posts/[id].
 *
 * A post is a draft, scheduled or published. Anyone who may edit writes the
 * draft; publishing, scheduling and taking a post off the site need the
 * `publish` right, and so does changing a post that is already public or
 * scheduled (an edit to it goes straight to visitors). The API enforces all
 * of this; the screen only mirrors it so nobody types into a form that
 * cannot be saved.
 *
 * Saving an edit sends only what changed, so the audit trail records exactly
 * that. Publish, schedule and unpublish are separate actions from Save and
 * are held back while the form has unsaved changes.
 */

import { useId, useMemo, useState } from "react";
import { useParams, useRouter } from "next/navigation";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ExternalLink } from "lucide-react";

import { AiDraftButton } from "@/components/shared/AiDraftButton";
import { Chatter } from "@/components/shared/Chatter/Chatter";
import { ConfirmDialog } from "@/components/shared/ConfirmDialog";
import { Modal } from "@/components/shared/Modal";
import { RecordNotFound } from "@/components/shared/RecordNotFound";
import { RichTextEditor } from "@/components/shared/RichTextEditor";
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
import { AccessDenied } from "@/components/shared/AccessDenied";
import { MediaField } from "@/components/website/MediaPicker";
import { WebsiteGate } from "@/components/website/WebsiteGate";
import { useSettings } from "@/context/settings-context";
import {
  clearField,
  fieldErrorsFrom,
  formErrorFrom,
  isNotFound,
  type FieldErrors,
} from "@/lib/api-errors";
import { todayIsoInZone } from "@/lib/format";
import { queryKeys } from "@/lib/query-keys";
import { isRichTextEmpty, plainTextToRichText, richTextToPlain } from "@/lib/rich-text";
import { refreshChatter } from "@/lib/school";
import { toast } from "@/lib/toast";
import { useAppPermissions } from "@/lib/use-app-permissions";
import { useUnsavedChanges } from "@/lib/use-unsaved-changes";
import {
  POST_KIND_LABELS,
  POST_RES_MODEL,
  POST_STATUS_LABELS,
  WEB_LIMITS,
  createPost,
  deletePost,
  fetchPost,
  publishPost,
  slugProblem,
  unpublishPost,
  updatePost,
  type MediaFile,
  type Post,
  type PostIn,
  type PostKind,
} from "@/lib/website";

import { POST_STATUS_TONE } from "./PostListContent";
import { isInFuture, isoToZoned, zonedToIso } from "./schedule-time";
import { AddressField, FieldError, cleanSlug, slugFromTitle } from "./shared";

const LIST_HREF = "/website/posts";

/** The fields as the inputs hold them. */
interface Values {
  title: string;
  slug: string;
  kind: PostKind;
  excerpt: string;
  body: string;
  cover: MediaFile | null;
  is_pinned: boolean;
  seo_description: string;
}

function valuesFrom(post?: Post): Values {
  return {
    title: post?.title ?? "",
    slug: post?.slug ?? "",
    kind: post?.kind ?? "news",
    excerpt: post?.excerpt ?? "",
    body: post?.body ?? "",
    cover: post?.cover ?? null,
    is_pinned: post?.is_pinned ?? false,
    seo_description: post?.seo_description ?? "",
  };
}

/** What the API takes: trimmed text, null for empty, "" for an empty editor. */
function payloadFrom(v: Values): PostIn {
  const text = (s: string) => s.trim() || null;
  return {
    title: v.title.trim(),
    slug: cleanSlug(v.slug) || null,
    kind: v.kind,
    excerpt: text(v.excerpt),
    body: isRichTextEmpty(v.body) ? "" : v.body,
    cover_media_id: v.cover?.id ?? null,
    is_pinned: v.is_pinned,
    seo_description: text(v.seo_description),
  };
}

/** Everything an API error says, for a dialog that has no field to put it under. */
function dialogError(err: unknown, fallback: string, skip: string[] = []): string | null {
  if (err == null) return null;
  const fields = Object.entries(fieldErrorsFrom(err)).filter(([key]) => !skip.includes(key));
  if (fields.length > 0) return fields.map(([, message]) => message).join(" ");
  return formErrorFrom(err, fallback);
}

// ── Loader ────────────────────────────────────────────────────────────────────

function PostFormLoader() {
  const params = useParams<{ id?: string }>();
  const id = params.id;
  const perms = useAppPermissions("website");
  // Bumped after each save so the fields remount from the saved post and the
  // form is clean again (Save disabled until the next change, CB-21).
  const [version, setVersion] = useState(0);

  const { data: existing, isLoading, error } = useQuery({
    queryKey: queryKeys.website.posts.detail(id ?? ""),
    queryFn: () => fetchPost(id!),
    enabled: Boolean(id),
    retry: (count, err) => !isNotFound(err) && count < 2,
  });

  if (!id && !perms.canCreate) return <AccessDenied />;
  if (id && isNotFound(error)) {
    return <RecordNotFound listHref={LIST_HREF} listLabel="News" what="post" />;
  }
  if (id && error && !existing) {
    return (
      <div role="alert" className="p-6 text-sm text-destructive">
        {formErrorFrom(error, "Couldn't load this post.")}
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
    <PostFormFields
      key={`${id ?? "new"}-${version}`}
      initial={existing}
      onSaved={() => setVersion((v) => v + 1)}
    />
  );
}

// ── Dialogs ───────────────────────────────────────────────────────────────────

/** Pick the date and time a post goes public, in the company's time zone. */
function ScheduleDialog({
  post,
  onDone,
  onClose,
}: {
  post: Post;
  onDone: (post: Post) => void;
  onClose: () => void;
}) {
  const { settings } = useSettings();
  const zone = settings.timezone;
  const current = post.status === "scheduled" && post.publish_at ? isoToZoned(post.publish_at, zone) : null;
  const [date, setDate] = useState(current?.date ?? "");
  const [time, setTime] = useState(current?.time ?? "");
  const [errors, setErrors] = useState<FieldErrors>({});
  const [banner, setBanner] = useState<string | null>(null);

  const schedule = useMutation({
    mutationFn: (iso: string) => publishPost(post.id, iso),
    onSuccess: onDone,
    onError: (err) => {
      const fields = fieldErrorsFrom(err);
      setErrors(fields.publish_at ? { time: fields.publish_at } : {});
      setBanner(dialogError(err, "Couldn't schedule the post.", ["publish_at"]));
    },
  });

  const submit = () => {
    const next: FieldErrors = {};
    if (!date) next.date = "Date is required.";
    if (!time) next.time = "Time is required.";
    let iso: string | null = null;
    if (date && time) {
      iso = zonedToIso(date, time, zone);
      if (!iso) next.time = "This time does not exist on this day. Choose another time.";
      else if (!isInFuture(iso)) next.time = "The publish time must be in the future.";
    }
    setErrors(next);
    setBanner(null);
    if (Object.keys(next).length > 0 || !iso) return;
    schedule.mutate(iso);
  };

  return (
    <form
      className="space-y-4"
      noValidate
      onSubmit={(e) => {
        e.preventDefault();
        submit();
      }}
    >
      <p className="text-sm text-muted-foreground">
        The post goes on the site by itself at this time. Times are in the company&apos;s time zone ({zone}).
      </p>
      <div className="grid gap-4 sm:grid-cols-2">
        <Field label="Date" required>
          <ErpInput
            type="date"
            min={todayIsoInZone(zone)}
            value={date}
            aria-invalid={errors.date ? true : undefined}
            onChange={(e) => {
              setDate(e.target.value);
              setErrors((prev) => clearField(clearField(prev, "date"), "time"));
            }}
          />
          <FieldError message={errors.date} />
        </Field>
        <Field label="Time" required>
          <ErpInput
            type="time"
            value={time}
            aria-invalid={errors.time ? true : undefined}
            onChange={(e) => {
              setTime(e.target.value);
              setErrors((prev) => clearField(prev, "time"));
            }}
          />
          <FieldError message={errors.time} />
        </Field>
      </div>
      {banner && (
        <p role="alert" className="rounded-md border border-destructive/30 bg-destructive/5 px-3 py-2 text-sm text-destructive">
          {banner}
        </p>
      )}
      <div className="flex justify-end gap-2">
        <GhostButton onClick={onClose} disabled={schedule.isPending}>
          Cancel
        </GhostButton>
        <PrimaryButton type="submit" disabled={schedule.isPending}>
          {schedule.isPending ? "Scheduling…" : "Schedule"}
        </PrimaryButton>
      </div>
    </form>
  );
}

/** Take a post off the site (or out of the schedule), with the reason why. */
function UnpublishDialog({
  post,
  onDone,
  onClose,
}: {
  post: Post;
  onDone: (post: Post) => void;
  onClose: () => void;
}) {
  const [reason, setReason] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [banner, setBanner] = useState<string | null>(null);
  const scheduled = post.status === "scheduled";

  const unpublish = useMutation({
    mutationFn: () => unpublishPost(post.id, reason.trim()),
    onSuccess: onDone,
    onError: (err) => {
      setError(fieldErrorsFrom(err).reason ?? null);
      setBanner(dialogError(err, "Couldn't change the post.", ["reason"]));
    },
  });

  return (
    <form
      className="space-y-4"
      noValidate
      onSubmit={(e) => {
        e.preventDefault();
        setBanner(null);
        if (!reason.trim()) {
          setError("Reason is required.");
          return;
        }
        unpublish.mutate();
      }}
    >
      <p className="text-sm text-muted-foreground">
        {scheduled
          ? "The post goes back to a draft and will not be published at its set time."
          : "The post goes back to a draft and visitors can no longer open it."}{" "}
        The reason is kept in the audit trail.
      </p>
      <Field label="Reason" required>
        <ErpTextarea
          rows={3}
          autoFocus
          maxLength={WEB_LIMITS.reason}
          value={reason}
          aria-invalid={error ? true : undefined}
          onChange={(e) => {
            setReason(e.target.value);
            setError(null);
          }}
        />
        <FieldError message={error ?? undefined} />
      </Field>
      {banner && (
        <p role="alert" className="rounded-md border border-destructive/30 bg-destructive/5 px-3 py-2 text-sm text-destructive">
          {banner}
        </p>
      )}
      <div className="flex justify-end gap-2">
        <GhostButton onClick={onClose} disabled={unpublish.isPending}>
          Cancel
        </GhostButton>
        <PrimaryButton type="submit" disabled={unpublish.isPending}>
          {unpublish.isPending ? "Working…" : scheduled ? "Cancel the schedule" : "Take off the site"}
        </PrimaryButton>
      </div>
    </form>
  );
}

// ── Fields ────────────────────────────────────────────────────────────────────

type Dialog = "publish" | "schedule" | "unpublish" | "delete" | null;

function PostFormFields({ initial, onSaved }: { initial?: Post; onSaved: () => void }) {
  const router = useRouter();
  const queryClient = useQueryClient();
  const { formatDateTime } = useSettings();
  const perms = useAppPermissions("website");
  const canPublish = perms.has("publish");
  const excerptId = useId();

  const isEdit = Boolean(initial);
  const status = initial?.status ?? "draft";
  // A public or scheduled post is changed only by someone who may publish.
  const lockedByStatus = isEdit && status !== "draft" && !canPublish;
  const readOnly = isEdit && (!perms.canUpdate || lockedByStatus);

  const original = useMemo(() => valuesFrom(initial), [initial]);
  const [values, setValues] = useState<Values>(original);
  // On a new post the address follows the title until someone types their own.
  const [slugTouched, setSlugTouched] = useState(isEdit);
  const [errors, setErrors] = useState<FieldErrors>({});
  const [formError, setFormError] = useState<string | null>(null);
  const [dialog, setDialog] = useState<Dialog>(null);
  const [leaving, setLeaving] = useState(false);

  const set = <K extends keyof Values>(key: K, value: Values[K], field: string = key) => {
    setValues((prev) => ({ ...prev, [key]: value }));
    setErrors((prev) => clearField(prev, field));
  };

  const payload = payloadFrom(values);
  const before = payloadFrom(original);
  const changed = (Object.keys(payload) as (keyof PostIn)[]).filter((k) => payload[k] !== before[k]);
  const dirty = changed.length > 0;
  const bodyEmpty = payload.body === "";

  const refresh = (post: Post) => {
    queryClient.setQueryData(queryKeys.website.posts.detail(post.id), post);
    queryClient.invalidateQueries({ queryKey: queryKeys.website.posts.all() });
    queryClient.invalidateQueries({ queryKey: queryKeys.website.dashboard() });
    queryClient.invalidateQueries({ queryKey: queryKeys.website.preview() });
    refreshChatter(POST_RES_MODEL, post.id);
  };

  const save = useMutation({
    mutationFn: () => {
      if (!isEdit) return createPost(payload);
      const diff: Partial<PostIn> = {};
      for (const key of changed) (diff as Record<string, unknown>)[key] = payload[key];
      return updatePost(initial!.id, diff);
    },
    onSuccess: (post) => {
      setErrors({});
      setFormError(null);
      toast("Saved");
      refresh(post);
      if (isEdit) onSaved();
      else router.push(`${LIST_HREF}/${post.id}`);
    },
    onError: (err) => {
      setErrors(fieldErrorsFrom(err));
      setFormError(formErrorFrom(err, "Couldn't save the post."));
    },
  });

  const publish = useMutation({
    mutationFn: () => publishPost(initial!.id),
    onSuccess: (post) => {
      setDialog(null);
      toast("Published");
      refresh(post);
      onSaved();
    },
  });

  const remove = useMutation({
    mutationFn: () => deletePost(initial!.id),
    onSuccess: () => {
      setLeaving(true);
      toast("Deleted");
      queryClient.invalidateQueries({ queryKey: queryKeys.website.posts.all() });
      queryClient.invalidateQueries({ queryKey: queryKeys.website.dashboard() });
      queryClient.invalidateQueries({ queryKey: queryKeys.website.preview() });
      router.push(LIST_HREF);
    },
  });

  const { guard, dialog: unsavedDialog } = useUnsavedChanges(
    dirty && !readOnly && !leaving && !save.isPending && !save.isSuccess,
  );

  const validate = (): boolean => {
    // Every problem at once (CB-18), mirroring the server's rules.
    const next: FieldErrors = {};
    if (!payload.title) next.title = "Title is required.";
    if (isEdit && !payload.slug) next.slug = "Address is required.";
    const problem = slugProblem(values.slug);
    if (problem) next.slug = problem;
    if (isEdit && status !== "draft" && bodyEmpty) {
      next.body = "Text is required for a post that is public or scheduled.";
    }
    setErrors(next);
    setFormError(null);
    return Object.keys(next).length === 0;
  };

  const onSave = () => {
    if (readOnly || save.isPending) return;
    if (isEdit && !dirty) return;
    if (!validate()) return;
    save.mutate();
  };

  const cancel = () =>
    guard(() => {
      setErrors({});
      setFormError(null);
      if (isEdit) {
        setValues(original);
        setSlugTouched(true);
      } else {
        setLeaving(true);
        router.push(LIST_HREF);
      }
    });

  const afterLifecycle = (message: string) => (post: Post) => {
    setDialog(null);
    toast(message);
    refresh(post);
    onSaved();
  };

  // Why Publish / Schedule / Unpublish can't be pressed right now, if they can't.
  const heldBack = dirty ? "Save or discard your changes first." : undefined;
  const notReady = heldBack ?? (bodyEmpty ? "Write the text of the post before publishing it." : undefined);

  const open = (which: Dialog) => {
    publish.reset();
    remove.reset();
    setDialog(which);
  };

  return (
    <div className="flex h-full flex-col">
      <PageHeader
        crumbs={[
          { label: "Website", href: "/website" },
          { label: "News", href: LIST_HREF },
        ]}
        title={isEdit ? initial!.title : "New post"}
        status={
          isEdit ? (
            <StatusPill tone={POST_STATUS_TONE[status] ?? "neutral"}>
              {POST_STATUS_LABELS[status] ?? status}
            </StatusPill>
          ) : undefined
        }
        actions={
          <div className="flex flex-wrap items-center justify-end gap-2">
            {isEdit && status === "published" && initial!.public_url && (
              <a
                href={initial!.public_url}
                target="_blank"
                rel="noopener noreferrer"
                className="inline-flex h-8 items-center gap-1.5 rounded-md px-2 text-[13px] font-medium text-primary hover:underline"
              >
                <ExternalLink className="size-3.5" aria-hidden="true" />
                View on site
              </a>
            )}
            {isEdit && perms.canDelete && (
              <GhostButton onClick={() => open("delete")}>Delete</GhostButton>
            )}
            {isEdit && canPublish && status !== "draft" && (
              <GhostButton onClick={() => open("unpublish")} disabled={Boolean(heldBack)} title={heldBack}>
                {status === "scheduled" ? "Cancel schedule" : "Unpublish"}
              </GhostButton>
            )}
            {isEdit && canPublish && status !== "published" && (
              <>
                <GhostButton onClick={() => open("schedule")} disabled={Boolean(notReady)} title={notReady}>
                  {status === "scheduled" ? "Change schedule" : "Schedule"}
                </GhostButton>
                <GhostButton onClick={() => open("publish")} disabled={Boolean(notReady)} title={notReady}>
                  Publish now
                </GhostButton>
              </>
            )}
            {!readOnly && (
              <>
                <GhostButton onClick={cancel} disabled={isEdit && !dirty}>
                  {isEdit ? "Discard" : "Cancel"}
                </GhostButton>
                <PrimaryButton
                  onClick={onSave}
                  disabled={save.isPending || (isEdit && !dirty)}
                  title={isEdit && !dirty ? "Nothing has changed yet" : undefined}
                >
                  {save.isPending ? "Saving…" : isEdit ? "Save changes" : "Save draft"}
                </PrimaryButton>
              </>
            )}
          </div>
        }
      />

      <div className="flex-1 overflow-y-auto">
        {isEdit && status === "scheduled" && initial!.publish_at && (
          <p className="mx-6 mt-5 rounded-md border border-border bg-muted/40 px-4 py-2.5 text-sm">
            This post will be published on {formatDateTime(initial!.publish_at)}.
          </p>
        )}
        {isEdit && status === "published" && initial!.published_at && (
          <p className="mx-6 mt-5 text-[13px] text-muted-foreground">
            Published on {formatDateTime(initial!.published_at)}
            {initial!.author ? ` · Written by ${initial!.author.name}` : ""}
          </p>
        )}
        {readOnly && (
          <p className="mx-6 mt-5 rounded-md border border-amber-300/60 bg-amber-50 px-4 py-2.5 text-sm text-amber-900 dark:border-amber-500/30 dark:bg-amber-500/10 dark:text-amber-200">
            {lockedByStatus
              ? status === "scheduled"
                ? "This post is scheduled to go on the site, so only someone who may publish can change it."
                : "This post is on the site, so only someone who may publish can change it."
              : "You can read this post but not change it."}
          </p>
        )}
        {!isEdit && (
          <p className="mx-6 mt-5 text-[13px] text-muted-foreground">
            A new post is saved as a draft. Nobody outside sees it until it is published.
          </p>
        )}
        {isEdit && !readOnly && !canPublish && status === "draft" && (
          <p className="mx-6 mt-5 text-[13px] text-muted-foreground">
            You can write and save this draft. Someone who may publish puts it on the site.
          </p>
        )}
        {formError && (
          <div role="alert" className="mx-6 mt-5 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
            {formError}
          </div>
        )}

        <form
          noValidate
          onSubmit={(e) => {
            e.preventDefault();
            onSave();
          }}
        >
          {/* Lets Enter in a field save, as in every other form. */}
          <button type="submit" hidden aria-hidden tabIndex={-1} />

          <FormSection heading="Post" columns={2}>
            <Field label="Title" required className="md:col-span-2">
              <ErpInput
                value={values.title}
                maxLength={WEB_LIMITS.title}
                disabled={readOnly}
                autoFocus={!isEdit}
                aria-invalid={errors.title ? true : undefined}
                onChange={(e) => {
                  const title = e.target.value;
                  setValues((prev) => ({
                    ...prev,
                    title,
                    slug: slugTouched ? prev.slug : slugFromTitle(title),
                  }));
                  setErrors((prev) => clearField(slugTouched ? prev : clearField(prev, "slug"), "title"));
                }}
              />
              <FieldError message={errors.title} />
            </Field>
            <AddressField
              value={values.slug}
              prefix="/news"
              required={isEdit}
              disabled={readOnly}
              error={errors.slug}
              onChange={(v) => {
                setSlugTouched(true);
                set("slug", v);
              }}
            />
            <Field label="Type">
              <ErpSelect
                value={values.kind}
                disabled={readOnly}
                onChange={(e) => set("kind", e.target.value as PostKind)}
              >
                {(Object.keys(POST_KIND_LABELS) as PostKind[]).map((k) => (
                  <option key={k} value={k}>
                    {POST_KIND_LABELS[k]}
                  </option>
                ))}
              </ErpSelect>
              <FieldError message={errors.kind} />
            </Field>

            <div className="flex flex-col gap-1.5 md:col-span-2">
              <div className="flex flex-wrap items-center gap-2">
                <label htmlFor={excerptId} className="text-[13px] leading-tight text-foreground">
                  Summary
                </label>
                {!readOnly && (
                  <AiDraftButton
                    fieldLabel="Summary"
                    currentText={values.excerpt || richTextToPlain(values.body)}
                    maxWords={60}
                    onInsert={(text) => set("excerpt", text.trim().slice(0, WEB_LIMITS.excerpt))}
                  />
                )}
              </div>
              <ErpTextarea
                id={excerptId}
                rows={2}
                maxLength={WEB_LIMITS.excerpt}
                value={values.excerpt}
                disabled={readOnly}
                onChange={(e) => set("excerpt", e.target.value)}
              />
              <FieldError message={errors.excerpt} />
              <p className="text-[13px] leading-snug text-muted-foreground">
                One or two sentences shown with the title in the list of news.
              </p>
            </div>

            <div className="flex flex-col gap-1.5 md:col-span-2">
              <div className="flex flex-wrap items-center gap-2">
                <span className="text-[13px] leading-tight text-foreground">Text</span>
                {!readOnly && (
                  <AiDraftButton
                    fieldLabel="Text"
                    currentText={richTextToPlain(values.body) || values.title}
                    onInsert={(text) => set("body", plainTextToRichText(text))}
                  />
                )}
              </div>
              <RichTextEditor
                value={values.body}
                onChange={(html) => set("body", html)}
                readOnly={readOnly}
                ariaLabel="Text"
                minHeightClass="min-h-[14rem]"
                maxHeightClass="max-h-[32rem]"
              />
              <FieldError message={errors.body} />
            </div>
          </FormSection>

          <FormSection heading="Picture and placing" columns={2}>
            <Field label="Cover picture" help="Shown above the post and in the list of news.">
              <MediaField
                file={values.cover}
                kind="image"
                disabled={readOnly}
                onChange={(file) => set("cover", file, "cover_media_id")}
              />
              <FieldError message={errors.cover_media_id} />
            </Field>
            <div>
              <CheckField
                label="Pinned"
                help="A pinned post stays at the top of the news, above newer ones."
                checked={values.is_pinned}
                disabled={readOnly}
                onChange={(checked) => set("is_pinned", checked)}
              />
              <FieldError message={errors.is_pinned} />
            </div>
          </FormSection>

          <FormSection heading="Search engines" columns={1}>
            <Field
              label="Search description"
              help="The short text a search engine shows under the title. Leave blank to use the summary."
            >
              <ErpTextarea
                rows={2}
                maxLength={WEB_LIMITS.seoDescription}
                value={values.seo_description}
                disabled={readOnly}
                onChange={(e) => set("seo_description", e.target.value)}
              />
              <FieldError message={errors.seo_description} />
            </Field>
          </FormSection>
        </form>

        {isEdit && (
          <div className="border-t border-border px-6 py-5">
            <Chatter resModel={POST_RES_MODEL} resId={initial!.id} />
          </div>
        )}
      </div>

      {isEdit && (
        <>
          <ConfirmDialog
            open={dialog === "publish"}
            title="Publish this post now?"
            message="It goes on the site straight away, where anyone can read it."
            confirmLabel="Publish now"
            destructive={false}
            pending={publish.isPending}
            error={publish.error ? dialogError(publish.error, "Couldn't publish the post.") : undefined}
            onConfirm={() => publish.mutate()}
            onCancel={() => setDialog(null)}
          />
          <Modal
            open={dialog === "schedule"}
            onClose={() => setDialog(null)}
            title={status === "scheduled" ? "Change when this post is published" : "Schedule this post"}
            maxWidth="max-w-md"
          >
            {/* Mounted only while open, so it starts fresh each time (CB-20). */}
            {dialog === "schedule" && (
              <ScheduleDialog
                post={initial!}
                onDone={afterLifecycle("Scheduled")}
                onClose={() => setDialog(null)}
              />
            )}
          </Modal>
          <Modal
            open={dialog === "unpublish"}
            onClose={() => setDialog(null)}
            title={status === "scheduled" ? "Cancel the schedule?" : "Take this post off the site?"}
            maxWidth="max-w-md"
          >
            {dialog === "unpublish" && (
              <UnpublishDialog
                post={initial!}
                onDone={afterLifecycle(status === "scheduled" ? "Schedule cancelled" : "Taken off the site")}
                onClose={() => setDialog(null)}
              />
            )}
          </Modal>
          <ConfirmDialog
            open={dialog === "delete"}
            title={`Delete ${initial!.title}?`}
            message={
              status === "published"
                ? "The post is deleted for good and comes off the site straight away."
                : "The post is deleted for good."
            }
            confirmLabel="Delete permanently"
            destructive
            pending={remove.isPending}
            error={remove.error ? dialogError(remove.error, "Couldn't delete the post.") : undefined}
            onConfirm={() => remove.mutate()}
            onCancel={() => setDialog(null)}
          />
        </>
      )}
      {unsavedDialog}
    </div>
  );
}

export function PostForm() {
  return <WebsiteGate>{() => <PostFormLoader />}</WebsiteGate>;
}
