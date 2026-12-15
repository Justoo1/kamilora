"use client";

/**
 * A page's own settings: its title and address, whether it is the home page,
 * and what search engines and shared links show. The blocks are not here;
 * the editor saves those by itself.
 *
 * The editor keys this on open, so it starts from the page each time.
 */

import { useState } from "react";
import { useMutation } from "@tanstack/react-query";

import { SlideOver } from "@/components/shared/SlideOver";
import { CheckField, ErpInput, ErpTextarea, Field, GhostButton, PrimaryButton } from "@/components/erp";
import { MediaField } from "@/components/website/MediaPicker";
import { clearField, fieldErrorsFrom, formErrorFrom, type FieldErrors } from "@/lib/api-errors";
import { toast } from "@/lib/toast";
import { useUnsavedChanges } from "@/lib/use-unsaved-changes";
import { WEB_LIMITS, slugProblem, updatePage, type MediaFile, type PageUpdate, type WebPage } from "@/lib/website";

function FieldError({ children }: { children?: string }) {
  return children ? <p className="text-[13px] text-destructive">{children}</p> : null;
}

export function PageSettingsPanel({
  open,
  page,
  canEdit,
  canPublish,
  onSaved,
  onClose,
}: {
  open: boolean;
  page: WebPage;
  canEdit: boolean;
  canPublish: boolean;
  onSaved: (page: WebPage) => void;
  onClose: () => void;
}) {
  const [title, setTitle] = useState(page.title);
  const [slug, setSlug] = useState(page.slug);
  const [isHome, setIsHome] = useState(page.is_home);
  const [seoTitle, setSeoTitle] = useState(page.seo_title ?? "");
  const [seoDescription, setSeoDescription] = useState(page.seo_description ?? "");
  const [shareImage, setShareImage] = useState<MediaFile | null>(page.share_image);
  const [noIndex, setNoIndex] = useState(page.no_index);
  const [errors, setErrors] = useState<FieldErrors>({});

  const isPublic = page.status === "published";
  // The address and the home page are what visitors reach: on a public page
  // changing them is publishing.
  const addressLocked = !canEdit || (isPublic && !canPublish);
  const addressNote = isPublic && !canPublish && canEdit ? "Only a Website Manager can change this on a published page." : undefined;

  const body: PageUpdate = {};
  if (title.trim() !== page.title) body.title = title.trim();
  if (slug.trim() !== page.slug) body.slug = slug.trim();
  if (isHome !== page.is_home) body.is_home = isHome;
  if ((seoTitle.trim() || null) !== page.seo_title) body.seo_title = seoTitle.trim() || null;
  if ((seoDescription.trim() || null) !== page.seo_description) body.seo_description = seoDescription.trim() || null;
  if ((shareImage?.id ?? null) !== (page.share_image?.id ?? null)) body.share_media_id = shareImage?.id ?? null;
  if (noIndex !== page.no_index) body.no_index = noIndex;
  const dirty = Object.keys(body).length > 0;

  const { guard, dialog } = useUnsavedChanges(open && dirty);

  const save = useMutation({
    mutationFn: () => updatePage(page.id, body),
    onSuccess: (next) => {
      setErrors({});
      onSaved(next);
      toast("Saved");
      onClose();
    },
    onError: (err) => setErrors(fieldErrorsFrom(err)),
  });

  function submit(e: React.FormEvent) {
    e.preventDefault();
    const found: FieldErrors = {};
    if (!title.trim()) found.title = "Title is required.";
    if (!slug.trim()) found.slug = "Address is required.";
    else {
      const problem = slugProblem(slug);
      if (problem) found.slug = problem;
    }
    setErrors(found);
    if (Object.keys(found).length === 0) save.mutate();
  }

  const banner = save.error && Object.keys(errors).length === 0 ? formErrorFrom(save.error, "Couldn't save the page settings.") : null;
  const close = () => guard(onClose);

  return (
    <>
      <SlideOver open={open} onClose={close} title="Page settings" width="w-full sm:w-[480px]">
        <form onSubmit={submit} className="space-y-5" noValidate>
          <Field label="Title" required help="Shown in the browser tab, in menus that link to this page and in search results.">
            <ErpInput
              value={title}
              maxLength={WEB_LIMITS.title}
              disabled={!canEdit}
              aria-invalid={errors.title ? true : undefined}
              onChange={(e) => {
                setTitle(e.target.value);
                setErrors(clearField(errors, "title"));
              }}
            />
            <FieldError>{errors.title}</FieldError>
          </Field>

          <Field
            label="Address"
            required
            help={
              addressNote ??
              (page.is_home
                ? "The home page opens at the site's own address; this one is used if another page becomes the home page."
                : isPublic
                  ? "Changing it adds a redirect, so links to the old address keep working."
                  : "The last part of the page's link, for example 'about-us'.")
            }
          >
            <ErpInput
              value={slug}
              maxLength={WEB_LIMITS.slug}
              disabled={addressLocked}
              aria-invalid={errors.slug ? true : undefined}
              onChange={(e) => {
                setSlug(e.target.value.toLowerCase());
                setErrors(clearField(errors, "slug"));
              }}
            />
            <FieldError>{errors.slug}</FieldError>
          </Field>

          <div>
            <CheckField
              label="This is the home page"
              help={
                page.is_home
                  ? "To change the home page, open the other page and tick this there."
                  : (addressNote ?? "The page visitors see first. The current home page stops being it.")
              }
              checked={isHome}
              disabled={addressLocked || page.is_home}
              onChange={(v) => {
                setIsHome(v);
                setErrors(clearField(errors, "is_home"));
              }}
            />
            <FieldError>{errors.is_home}</FieldError>
          </div>

          <div className="space-y-5 border-t border-border pt-5">
            <h3 className="text-sm font-semibold">Search engines and shared links</h3>
            <Field label="Search title" help={`Used instead of the title in search results. ${seoTitle.length}/${WEB_LIMITS.seoTitle}`}>
              <ErpInput
                value={seoTitle}
                maxLength={WEB_LIMITS.seoTitle}
                disabled={!canEdit}
                placeholder={page.title}
                aria-invalid={errors.seo_title ? true : undefined}
                onChange={(e) => {
                  setSeoTitle(e.target.value);
                  setErrors(clearField(errors, "seo_title"));
                }}
              />
              <FieldError>{errors.seo_title}</FieldError>
            </Field>
            <Field label="Description" help={`One or two sentences shown under the title in search results. ${seoDescription.length}/${WEB_LIMITS.seoDescription}`}>
              <ErpTextarea
                rows={3}
                value={seoDescription}
                maxLength={WEB_LIMITS.seoDescription}
                disabled={!canEdit}
                aria-invalid={errors.seo_description ? true : undefined}
                onChange={(e) => {
                  setSeoDescription(e.target.value);
                  setErrors(clearField(errors, "seo_description"));
                }}
              />
              <FieldError>{errors.seo_description}</FieldError>
            </Field>
            <Field label="Picture for shared links">
              <MediaField
                file={shareImage}
                disabled={!canEdit}
                missingNote="The site's own picture is used."
                onChange={(file) => {
                  setShareImage(file);
                  setErrors(clearField(errors, "share_media_id"));
                }}
              />
              <FieldError>{errors.share_media_id}</FieldError>
            </Field>
            <CheckField
              label="Hide from search engines"
              help="Asks search engines not to list this page and leaves it out of the sitemap. Anyone with the link can still open it."
              checked={noIndex}
              disabled={!canEdit}
              onChange={setNoIndex}
            />
          </div>

          {banner && (
            <p role="alert" className="text-sm text-destructive">
              {banner}
            </p>
          )}

          <div className="flex justify-end gap-2">
            <GhostButton onClick={close}>{canEdit ? "Cancel" : "Close"}</GhostButton>
            {canEdit && (
              <PrimaryButton type="submit" disabled={!dirty || save.isPending} title={!dirty ? "Nothing has changed." : undefined}>
                {save.isPending ? "Saving…" : "Save"}
              </PrimaryButton>
            )}
          </div>
        </form>
      </SlideOver>
      {dialog}
    </>
  );
}
