"use client";

/**
 * One file from the media library, in a side panel: a larger view, what it
 * is, where it is used, and the two things that can be changed: its name and
 * the description read out to people who can't see the picture.
 */

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Copy, ExternalLink, FileText, Trash2 } from "lucide-react";

import { ConfirmDialog } from "@/components/shared/ConfirmDialog";
import { SlideOver } from "@/components/shared/SlideOver";
import { ErpInput, ErpTextarea, Field, GhostButton, PrimaryButton } from "@/components/erp";
import { useSettings } from "@/context/settings-context";
import { clearField, fieldErrorsFrom, formErrorFrom, isNotFound, type FieldErrors } from "@/lib/api-errors";
import { queryKeys } from "@/lib/query-keys";
import { toast } from "@/lib/toast";
import { resolveUploadUrl } from "@/lib/uploads";
import { useAppPermissions } from "@/lib/use-app-permissions";
import { useUnsavedChanges } from "@/lib/use-unsaved-changes";
import {
  MEDIA_KIND_LABELS,
  WEB_LIMITS,
  deleteMedia,
  fetchMedia,
  updateMedia,
  type MediaItem,
} from "@/lib/website";
import { formatBytes } from "@/lib/website-blocks";

/** A copy wide enough for the panel: the 800 pixel one when there is one. */
function largeUrl(file: MediaItem): string | null {
  return resolveUploadUrl(file.sizes?.["800"] ?? file.url);
}

function Fact({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="flex items-baseline justify-between gap-4 py-1.5">
      <dt className="shrink-0 text-muted-foreground">{label}</dt>
      <dd className="min-w-0 break-words text-right">{children}</dd>
    </div>
  );
}

function PanelBody({
  initial,
  onDirty,
  onDeleted,
}: {
  initial: MediaItem;
  onDirty: (dirty: boolean) => void;
  onDeleted: (id: string) => void;
}) {
  const { formatDateTime } = useSettings();
  const perms = useAppPermissions("website");
  const queryClient = useQueryClient();

  const { data, error } = useQuery({
    queryKey: queryKeys.website.media.detail(initial.id),
    queryFn: () => fetchMedia(initial.id),
    placeholderData: initial,
    retry: (count, err) => !isNotFound(err) && count < 2,
  });
  const file = data ?? initial;

  const [saved, setSaved] = useState({ name: initial.file_name, alt: initial.alt_text ?? "" });
  const [name, setName] = useState(saved.name);
  const [alt, setAlt] = useState(saved.alt);
  const [errors, setErrors] = useState<FieldErrors>({});
  const [formError, setFormError] = useState<string | null>(null);
  const [confirmDelete, setConfirmDelete] = useState(false);

  const nameChanged = name.trim() !== saved.name;
  const altChanged = alt.trim() !== saved.alt;
  const dirty = nameChanged || altChanged;

  const setDirtyState = (nextName: string, nextAlt: string) =>
    onDirty(nextName.trim() !== saved.name || nextAlt.trim() !== saved.alt);

  const invalidate = () => queryClient.invalidateQueries({ queryKey: queryKeys.website.media.all() });

  const save = useMutation({
    mutationFn: () =>
      updateMedia(file.id, {
        ...(nameChanged ? { file_name: name.trim() } : {}),
        ...(altChanged ? { alt_text: alt.trim() || null } : {}),
      }),
    onSuccess: (updated) => {
      const next = { name: updated.file_name, alt: updated.alt_text ?? "" };
      setSaved(next);
      setName(next.name);
      setAlt(next.alt);
      setErrors({});
      setFormError(null);
      onDirty(false);
      queryClient.setQueryData(queryKeys.website.media.detail(file.id), updated);
      invalidate();
      toast("Saved");
    },
    onError: (err) => {
      setErrors(fieldErrorsFrom(err));
      setFormError(formErrorFrom(err, "Couldn't save the file."));
    },
  });

  const remove = useMutation({
    mutationFn: () => deleteMedia(file.id),
    onSuccess: () => {
      setConfirmDelete(false);
      onDirty(false);
      invalidate();
      toast("Deleted");
      onDeleted(file.id);
    },
  });

  if (isNotFound(error)) {
    return <p className="py-10 text-center text-sm text-muted-foreground">This file doesn&apos;t exist or was deleted.</p>;
  }

  const submit = () => {
    const next: FieldErrors = {};
    if (!name.trim()) next.file_name = "File name is required.";
    setErrors(next);
    setFormError(null);
    if (Object.keys(next).length > 0) return;
    save.mutate();
  };

  const address = resolveUploadUrl(file.url);
  const copyLink = async () => {
    try {
      if (!address) throw new Error("no address");
      await navigator.clipboard.writeText(address);
      toast("Link copied");
    } catch {
      toast("Couldn't copy the link. Open the file and copy its address instead.", "error");
    }
  };

  const inUse = file.used_in.length > 0;
  const deleteReason = inUse ? "This file is used on the site. Take it off there first." : undefined;
  const large = file.kind === "image" ? largeUrl(file) : null;

  return (
    <div className="space-y-5">
      {large ? (
        // eslint-disable-next-line @next/next/no-img-element -- stored file, own renditions
        <img
          src={large}
          alt={file.alt_text ?? ""}
          className="max-h-80 w-full rounded-md border border-border bg-muted object-contain"
        />
      ) : (
        <div className="flex h-40 items-center justify-center rounded-md border border-border bg-muted text-muted-foreground">
          <FileText className="size-10" aria-hidden="true" />
        </div>
      )}

      <div className="flex flex-wrap gap-2">
        <GhostButton onClick={copyLink}>
          <Copy className="size-3.5" aria-hidden="true" />
          Copy link
        </GhostButton>
        {address && (
          <a
            href={address}
            target="_blank"
            rel="noopener noreferrer"
            className="flex h-8 items-center gap-1.5 rounded-md bg-muted px-3 text-sm font-medium text-foreground hover:bg-muted/70"
          >
            <ExternalLink className="size-3.5" aria-hidden="true" />
            Open in a new tab
          </a>
        )}
      </div>

      <dl className="divide-y divide-border text-sm">
        <Fact label="Kind">{MEDIA_KIND_LABELS[file.kind]}</Fact>
        {file.kind === "image" && (
          <Fact label="Dimensions">
            {file.width && file.height ? `${file.width} × ${file.height} pixels` : "Not recorded"}
          </Fact>
        )}
        <Fact label="Size">{formatBytes(file.size_bytes)}</Fact>
        <Fact label="Uploaded by">{file.uploaded_by?.name ?? "Not recorded"}</Fact>
        <Fact label="Uploaded">{formatDateTime(file.created_at)}</Fact>
      </dl>

      <div className="text-sm">
        <h3 className="font-medium">Where it is used</h3>
        {inUse ? (
          <ul className="mt-1 list-disc space-y-0.5 break-words pl-5 text-muted-foreground">
            {file.used_in.map((place) => (
              <li key={place}>{place}</li>
            ))}
          </ul>
        ) : (
          <p className="mt-1 text-muted-foreground">Not used anywhere on the site: 0 places.</p>
        )}
      </div>

      <form
        className="space-y-4 border-t border-border pt-5"
        onSubmit={(e) => {
          e.preventDefault();
          submit();
        }}
      >
        {file.kind === "image" && (
          <Field
            label="Description for people who can't see the picture"
            help="Say what the picture shows, in a sentence. Screen readers read it out, and it is shown if the picture can't load."
          >
            <ErpTextarea
              rows={3}
              value={alt}
              maxLength={WEB_LIMITS.alt}
              disabled={!perms.canUpdate}
              aria-invalid={errors.alt_text ? true : undefined}
              onChange={(e) => {
                setAlt(e.target.value);
                setErrors((prev) => clearField(prev, "alt_text"));
                setFormError(null);
                setDirtyState(name, e.target.value);
              }}
            />
            {!alt.trim() && (
              <p className="text-[13px] text-amber-700 dark:text-amber-400">This picture has no description yet.</p>
            )}
            {errors.alt_text && <p className="text-[13px] text-destructive">{errors.alt_text}</p>}
          </Field>
        )}

        <Field label="File name" required help="The ending (such as .jpg or .pdf) always stays the file's own.">
          <ErpInput
            value={name}
            maxLength={WEB_LIMITS.fileName}
            disabled={!perms.canUpdate}
            aria-invalid={errors.file_name ? true : undefined}
            onChange={(e) => {
              setName(e.target.value);
              setErrors((prev) => clearField(prev, "file_name"));
              setFormError(null);
              setDirtyState(e.target.value, alt);
            }}
          />
          {errors.file_name && <p className="text-[13px] text-destructive">{errors.file_name}</p>}
        </Field>

        {formError && (
          <p role="alert" className="text-sm text-destructive">
            {formError}
          </p>
        )}

        {perms.canUpdate ? (
          <PrimaryButton
            type="submit"
            disabled={!dirty || save.isPending}
            title={!dirty ? "Nothing has changed yet" : undefined}
          >
            {save.isPending ? "Saving…" : "Save"}
          </PrimaryButton>
        ) : (
          <p className="text-[13px] text-muted-foreground">You can view this file but not change it.</p>
        )}
      </form>

      {perms.canDelete && (
        <div className="space-y-1.5 border-t border-border pt-5">
          <GhostButton
            disabled={inUse}
            title={deleteReason}
            onClick={() => {
              remove.reset();
              setConfirmDelete(true);
            }}
          >
            <Trash2 className="size-3.5" aria-hidden="true" />
            Delete
          </GhostButton>
          {deleteReason && <p className="text-[13px] text-muted-foreground">{deleteReason}</p>}
        </div>
      )}

      <ConfirmDialog
        open={confirmDelete}
        title={`Delete ${file.file_name}?`}
        message="The file is removed for good and its link stops working."
        confirmLabel="Delete"
        destructive
        pending={remove.isPending}
        error={remove.error ? formErrorFrom(remove.error, "Couldn't delete the file.") : undefined}
        onConfirm={() => remove.mutate()}
        onCancel={() => setConfirmDelete(false)}
      />
    </div>
  );
}

export function MediaDetailPanel({
  file,
  onClose,
  onDeleted,
}: {
  /** The file to show; null keeps the panel shut. */
  file: MediaItem | null;
  onClose: () => void;
  onDeleted: (id: string) => void;
}) {
  const [dirty, setDirty] = useState(false);
  const { guard, dialog } = useUnsavedChanges(dirty && file !== null);
  const close = () =>
    guard(() => {
      setDirty(false);
      onClose();
    });

  return (
    <>
      <SlideOver open={file !== null} onClose={close} title={file?.file_name ?? "File"} width="w-full max-w-[480px]">
        {/* Keyed by the file, so each one opens with its own values and no old errors (CB-20). */}
        {file && (
          <PanelBody
            key={file.id}
            initial={file}
            onDirty={setDirty}
            onDeleted={(id) => {
              setDirty(false);
              onDeleted(id);
            }}
          />
        )}
      </SlideOver>
      {dialog}
    </>
  );
}
