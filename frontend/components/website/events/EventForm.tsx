"use client";

/**
 * One event: added on /website/events/new, kept on /website/events/[id].
 *
 * The date and time rules are the server's (`check_event_times`): the end
 * date is on or after the start date; an event that is not all day needs a
 * start time; and when it starts and ends on one day, the end time is after
 * the start time. Times are clock times in the company's time zone.
 *
 * Putting an event on the site, or taking it off, needs the `publish` right,
 * and so does any change to an event that is already on the site. The API
 * enforces this; the screen mirrors it.
 *
 * Saving an edit sends only what changed, so the audit trail records exactly
 * that.
 */

import { useMemo, useState } from "react";
import { useParams, useRouter } from "next/navigation";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ExternalLink } from "lucide-react";

import { AccessDenied } from "@/components/shared/AccessDenied";
import { Chatter } from "@/components/shared/Chatter/Chatter";
import { ConfirmDialog } from "@/components/shared/ConfirmDialog";
import { RecordNotFound } from "@/components/shared/RecordNotFound";
import { RichTextEditor } from "@/components/shared/RichTextEditor";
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
import { MediaField } from "@/components/website/MediaPicker";
import { WebsiteGate } from "@/components/website/WebsiteGate";
import { AddressField, FieldError, cleanSlug, slugFromTitle } from "@/components/website/posts/shared";
import { useSettings } from "@/context/settings-context";
import {
  clearField,
  fieldErrorsFrom,
  formErrorFrom,
  isNotFound,
  type FieldErrors,
} from "@/lib/api-errors";
import { queryKeys } from "@/lib/query-keys";
import { isRichTextEmpty } from "@/lib/rich-text";
import { refreshChatter } from "@/lib/school";
import { toast } from "@/lib/toast";
import { useAppPermissions } from "@/lib/use-app-permissions";
import { useUnsavedChanges } from "@/lib/use-unsaved-changes";
import {
  EVENT_RES_MODEL,
  WEB_LIMITS,
  createEvent,
  deleteEvent,
  fetchEvent,
  slugProblem,
  updateEvent,
  type EventIn,
  type MediaFile,
  type WebEvent,
} from "@/lib/website";

import { eventWhenText, publishedLabel } from "./event-labels";

const LIST_HREF = "/website/events";

/** The fields as the inputs hold them. */
interface Values {
  title: string;
  slug: string;
  is_all_day: boolean;
  start_date: string;
  end_date: string;
  start_time: string;
  end_time: string;
  location: string;
  summary: string;
  description: string;
  cover: MediaFile | null;
  is_published: boolean;
}

function valuesFrom(event?: WebEvent): Values {
  return {
    title: event?.title ?? "",
    slug: event?.slug ?? "",
    is_all_day: event?.is_all_day ?? true,
    start_date: event?.start_date ?? "",
    end_date: event?.end_date ?? "",
    start_time: event?.start_time ?? "",
    end_time: event?.end_time ?? "",
    location: event?.location ?? "",
    summary: event?.summary ?? "",
    description: event?.description ?? "",
    cover: event?.cover ?? null,
    is_published: event?.is_published ?? false,
  };
}

/** What the API takes: trimmed text, null for empty, no times on an all-day event. */
function payloadFrom(v: Values): EventIn {
  const text = (s: string) => s.trim() || null;
  return {
    title: v.title.trim(),
    slug: cleanSlug(v.slug) || null,
    is_all_day: v.is_all_day,
    start_date: v.start_date,
    end_date: v.end_date || null,
    start_time: v.is_all_day ? null : v.start_time || null,
    end_time: v.is_all_day ? null : v.end_time || null,
    location: text(v.location),
    summary: text(v.summary),
    description: isRichTextEmpty(v.description) ? "" : v.description,
    cover_media_id: v.cover?.id ?? null,
    is_published: v.is_published,
  };
}

/**
 * The server's `check_event_times`, with every problem reported at once
 * rather than the first one only. Keyed by the field each message sits under.
 */
export function eventTimeProblems(
  v: Pick<Values, "is_all_day" | "start_date" | "end_date" | "start_time" | "end_time">,
): FieldErrors {
  const out: FieldErrors = {};
  if (!v.start_date) out.start_date = "Start date is required.";
  if (v.start_date && v.end_date && v.end_date < v.start_date) {
    out.end_date = "End date must be on or after Start date.";
  }
  if (v.is_all_day) return out;
  if (!v.start_time) out.start_time = "Start time is required.";
  const sameDay = !v.end_date || v.end_date === v.start_date;
  if (v.start_time && v.end_time && sameDay && v.end_time <= v.start_time) {
    out.end_time = "End time must be after Start time.";
  }
  return out;
}

// ── Loader ────────────────────────────────────────────────────────────────────

function EventFormLoader() {
  const params = useParams<{ id?: string }>();
  const id = params.id;
  const perms = useAppPermissions("website");
  // Bumped after each save so the fields remount from the saved event and the
  // form is clean again (Save disabled until the next change, CB-21).
  const [version, setVersion] = useState(0);

  const { data: existing, isLoading, error } = useQuery({
    queryKey: queryKeys.website.events.detail(id ?? ""),
    queryFn: () => fetchEvent(id!),
    enabled: Boolean(id),
    retry: (count, err) => !isNotFound(err) && count < 2,
  });

  if (!id && !perms.canCreate) return <AccessDenied />;
  if (id && isNotFound(error)) {
    return <RecordNotFound listHref={LIST_HREF} listLabel="Events" what="event" />;
  }
  if (id && error && !existing) {
    return (
      <div role="alert" className="p-6 text-sm text-destructive">
        {formErrorFrom(error, "Couldn't load this event.")}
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
    <EventFormFields
      key={`${id ?? "new"}-${version}`}
      initial={existing}
      onSaved={() => setVersion((v) => v + 1)}
    />
  );
}

// ── Fields ────────────────────────────────────────────────────────────────────

function EventFormFields({ initial, onSaved }: { initial?: WebEvent; onSaved: () => void }) {
  const router = useRouter();
  const queryClient = useQueryClient();
  const { formatDate } = useSettings();
  const perms = useAppPermissions("website");
  const canPublish = perms.has("publish");

  const isEdit = Boolean(initial);
  // An event on the site is changed only by someone who may publish.
  const lockedByPublished = isEdit && initial!.is_published && !canPublish;
  const readOnly = isEdit && (!perms.canUpdate || lockedByPublished);

  const original = useMemo(() => valuesFrom(initial), [initial]);
  const [values, setValues] = useState<Values>(original);
  // On a new event the address follows the title until someone types their own.
  const [slugTouched, setSlugTouched] = useState(isEdit);
  const [errors, setErrors] = useState<FieldErrors>({});
  const [formError, setFormError] = useState<string | null>(null);
  const [deleteOpen, setDeleteOpen] = useState(false);
  const [leaving, setLeaving] = useState(false);

  /** Set one value and clear the messages it could have caused. */
  const set = <K extends keyof Values>(key: K, value: Values[K], ...alsoClear: string[]) => {
    setValues((prev) => ({ ...prev, [key]: value }));
    setErrors((prev) => [key, ...alsoClear].reduce((acc, field) => clearField(acc, field), prev));
  };

  const payload = payloadFrom(values);
  const before = payloadFrom(original);
  const changed = (Object.keys(payload) as (keyof EventIn)[]).filter((k) => payload[k] !== before[k]);
  const dirty = changed.length > 0;

  const invalidateLists = () => {
    queryClient.invalidateQueries({ queryKey: queryKeys.website.events.all() });
    queryClient.invalidateQueries({ queryKey: queryKeys.website.dashboard() });
    queryClient.invalidateQueries({ queryKey: queryKeys.website.preview() });
  };

  const save = useMutation({
    mutationFn: () => {
      if (!isEdit) return createEvent(payload);
      const diff: Partial<EventIn> = {};
      for (const key of changed) (diff as Record<string, unknown>)[key] = payload[key];
      return updateEvent(initial!.id, diff);
    },
    onSuccess: (event) => {
      setErrors({});
      setFormError(null);
      toast("Saved");
      queryClient.setQueryData(queryKeys.website.events.detail(event.id), event);
      invalidateLists();
      refreshChatter(EVENT_RES_MODEL, event.id);
      if (isEdit) onSaved();
      else router.push(`${LIST_HREF}/${event.id}`);
    },
    onError: (err) => {
      setErrors(fieldErrorsFrom(err));
      setFormError(formErrorFrom(err, "Couldn't save the event."));
    },
  });

  const remove = useMutation({
    mutationFn: () => deleteEvent(initial!.id),
    onSuccess: () => {
      setLeaving(true);
      toast("Deleted");
      invalidateLists();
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
    Object.assign(next, eventTimeProblems(values));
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

  return (
    <div className="flex h-full flex-col">
      <PageHeader
        crumbs={[
          { label: "Website", href: "/website" },
          { label: "Events", href: LIST_HREF },
        ]}
        title={isEdit ? initial!.title : "New event"}
        status={
          isEdit ? (
            <span className="flex shrink-0 items-center gap-1.5">
              <StatusPill tone={initial!.is_published ? "good" : "neutral"}>
                {publishedLabel(initial!.is_published)}
              </StatusPill>
              {initial!.is_past && <StatusPill tone="neutral">Past</StatusPill>}
            </span>
          ) : undefined
        }
        actions={
          <div className="flex flex-wrap items-center justify-end gap-2">
            {isEdit && initial!.is_published && initial!.public_url && (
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
              <GhostButton
                onClick={() => {
                  remove.reset();
                  setDeleteOpen(true);
                }}
              >
                Delete
              </GhostButton>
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
                  {save.isPending ? "Saving…" : isEdit ? "Save changes" : "Save event"}
                </PrimaryButton>
              </>
            )}
          </div>
        }
      />

      <div className="flex-1 overflow-y-auto">
        {isEdit && (
          <p className="mx-6 mt-5 text-[13px] text-muted-foreground">
            {eventWhenText(initial!, formatDate)}
            {initial!.is_past ? " · This event is over." : ""}
          </p>
        )}
        {readOnly && (
          <p className="mx-6 mt-5 rounded-md border border-amber-300/60 bg-amber-50 px-4 py-2.5 text-sm text-amber-900 dark:border-amber-500/30 dark:bg-amber-500/10 dark:text-amber-200">
            {lockedByPublished
              ? "This event is on the site, so only someone who may publish can change it."
              : "You can read this event but not change it."}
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

          <FormSection heading="Event" columns={2}>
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
              prefix="/events"
              required={isEdit}
              disabled={readOnly}
              error={errors.slug}
              onChange={(v) => {
                setSlugTouched(true);
                set("slug", v);
              }}
            />
            <Field label="Location">
              <ErpInput
                value={values.location}
                maxLength={WEB_LIMITS.location}
                disabled={readOnly}
                onChange={(e) => set("location", e.target.value)}
              />
              <FieldError message={errors.location} />
            </Field>
          </FormSection>

          <FormSection heading="When" columns={2}>
            <div className="md:col-span-2">
              <CheckField
                label="All day"
                help="Untick to give the event a start and an end time."
                checked={values.is_all_day}
                disabled={readOnly}
                onChange={(checked) => set("is_all_day", checked, "start_time", "end_time")}
              />
              <FieldError message={errors.is_all_day} />
            </div>
            <Field label="Start date" required>
              <ErpInput
                type="date"
                value={values.start_date}
                disabled={readOnly}
                aria-invalid={errors.start_date ? true : undefined}
                onChange={(e) => set("start_date", e.target.value, "end_date", "end_time")}
              />
              <FieldError message={errors.start_date} />
            </Field>
            <Field label="End date" help="Leave blank for an event on one day.">
              <ErpInput
                type="date"
                min={values.start_date || undefined}
                value={values.end_date}
                disabled={readOnly}
                aria-invalid={errors.end_date ? true : undefined}
                onChange={(e) => set("end_date", e.target.value, "end_time")}
              />
              <FieldError message={errors.end_date} />
            </Field>
            {!values.is_all_day && (
              <>
                <Field label="Start time" required>
                  <ErpInput
                    type="time"
                    value={values.start_time}
                    disabled={readOnly}
                    aria-invalid={errors.start_time ? true : undefined}
                    onChange={(e) => set("start_time", e.target.value, "end_time")}
                  />
                  <FieldError message={errors.start_time} />
                </Field>
                <Field label="End time">
                  <ErpInput
                    type="time"
                    value={values.end_time}
                    disabled={readOnly}
                    aria-invalid={errors.end_time ? true : undefined}
                    onChange={(e) => set("end_time", e.target.value)}
                  />
                  <FieldError message={errors.end_time} />
                </Field>
              </>
            )}
          </FormSection>

          <FormSection heading="Details" columns={2}>
            <Field
              label="Summary"
              className="md:col-span-2"
              help="One or two sentences shown with the title in the list of events."
            >
              <ErpTextarea
                rows={2}
                maxLength={WEB_LIMITS.summary}
                value={values.summary}
                disabled={readOnly}
                onChange={(e) => set("summary", e.target.value)}
              />
              <FieldError message={errors.summary} />
            </Field>
            <div className="flex flex-col gap-1.5 md:col-span-2">
              <span className="text-[13px] leading-tight text-foreground">Description</span>
              <RichTextEditor
                value={values.description}
                onChange={(html) => set("description", html)}
                readOnly={readOnly}
                ariaLabel="Description"
                minHeightClass="min-h-[10rem]"
                maxHeightClass="max-h-[32rem]"
              />
              <FieldError message={errors.description} />
            </div>
            <Field label="Cover picture" help="Shown above the event and in the list of events.">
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
                label="Show on the site"
                help={
                  canPublish
                    ? "When ticked, visitors can see this event."
                    : "Only someone who may publish can put an event on the site or take it off."
                }
                checked={values.is_published}
                disabled={readOnly || !canPublish}
                onChange={(checked) => set("is_published", checked)}
              />
              <FieldError message={errors.is_published} />
            </div>
          </FormSection>
        </form>

        {isEdit && (
          <div className="border-t border-border px-6 py-5">
            <Chatter resModel={EVENT_RES_MODEL} resId={initial!.id} />
          </div>
        )}
      </div>

      {isEdit && (
        <ConfirmDialog
          open={deleteOpen}
          title={`Delete ${initial!.title}?`}
          message={
            initial!.is_published
              ? "The event is deleted for good and comes off the site straight away."
              : "The event is deleted for good."
          }
          confirmLabel="Delete permanently"
          destructive
          pending={remove.isPending}
          error={remove.error ? formErrorFrom(remove.error, "Couldn't delete the event.") : undefined}
          onConfirm={() => remove.mutate()}
          onCancel={() => setDeleteOpen(false)}
        />
      )}
      {unsavedDialog}
    </div>
  );
}

export function EventForm() {
  return <WebsiteGate>{() => <EventFormLoader />}</WebsiteGate>;
}
