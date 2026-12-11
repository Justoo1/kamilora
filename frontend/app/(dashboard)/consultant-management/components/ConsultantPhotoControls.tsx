"use client";

import { useRef, useState } from "react";
import { useMutation } from "@tanstack/react-query";
import { Camera, Loader2, Trash2 } from "lucide-react";

import {
  removeConsultantPhoto,
  uploadConsultantPhoto,
  type ConsultantResponse,
} from "@/lib/consultant-management";
import { formErrorFrom } from "@/lib/api-errors";
import { toast } from "@/lib/toast";
import { ConfirmDialog } from "@/components/shared/ConfirmDialog";

/** Matches user_profiles/utils.py — the shared profile-picture rules. */
const ALLOWED_TYPES = ["image/jpeg", "image/png"];
const MAX_BYTES = 5 * 1024 * 1024;

/**
 * Under the consultant's photo: where it comes from when a linked user or
 * employee supplies it, otherwise Upload / Change / Remove for editors.
 */
export function ConsultantPhotoControls({
  consultant,
  canUpdate,
  onUpdated,
}: {
  consultant: ConsultantResponse;
  canUpdate: boolean;
  onUpdated: (updated: ConsultantResponse) => void;
}) {
  const fileInput = useRef<HTMLInputElement>(null);
  const [error, setError] = useState<string | null>(null);
  const [confirmRemove, setConfirmRemove] = useState(false);

  const upload = useMutation({
    mutationFn: (file: File) => uploadConsultantPhoto(consultant.id, file),
    onSuccess: (updated) => {
      setError(null);
      toast("Photo updated");
      onUpdated(updated);
    },
    onError: (err) => setError(formErrorFrom(err, "Couldn't upload the photo.")),
  });

  const remove = useMutation({
    mutationFn: () => removeConsultantPhoto(consultant.id),
    onSuccess: (updated) => {
      setConfirmRemove(false);
      toast("Photo removed");
      onUpdated(updated);
    },
  });

  if (consultant.photo_source === "user" || consultant.photo_source === "employee") {
    const who =
      consultant.photo_source === "user"
        ? `linked user ${consultant.linked_user?.name ?? ""}`
        : `linked employee ${consultant.linked_employee?.name ?? ""}`;
    return (
      <p className="text-[11px] text-muted-foreground" title={`Photo from ${who}`}>
        Photo from the {who.trim()}.
      </p>
    );
  }

  if (!canUpdate) return null;

  function pick(file: File | undefined) {
    if (!file) return;
    if (!ALLOWED_TYPES.includes(file.type)) {
      setError("Choose a JPEG or PNG image.");
      return;
    }
    if (file.size > MAX_BYTES) {
      setError("The photo must be 5 MB or smaller.");
      return;
    }
    setError(null);
    upload.mutate(file);
  }

  const hasUpload = consultant.photo_source === "upload";
  return (
    <div className="flex flex-col items-center gap-1.5">
      <div className="flex flex-wrap items-center justify-center gap-2">
        <button
          type="button"
          onClick={() => fileInput.current?.click()}
          disabled={upload.isPending}
          className="flex items-center gap-1.5 rounded-lg border border-border px-2.5 py-1 text-xs font-medium text-foreground hover:bg-muted/50 disabled:opacity-60 transition-colors"
        >
          {upload.isPending ? (
            <Loader2 className="size-3.5 animate-spin" />
          ) : (
            <Camera className="size-3.5" />
          )}
          {hasUpload ? "Change photo" : "Upload photo"}
        </button>
        {hasUpload && (
          <button
            type="button"
            onClick={() => {
              remove.reset();
              setConfirmRemove(true);
            }}
            aria-label="Remove photo"
            title="Remove photo"
            className="flex items-center justify-center size-7 rounded-lg border border-border text-muted-foreground hover:text-destructive hover:bg-destructive/5 transition-colors"
          >
            <Trash2 className="size-3.5" />
          </button>
        )}
      </div>
      <input
        ref={fileInput}
        type="file"
        accept={ALLOWED_TYPES.join(",")}
        className="hidden"
        onChange={(e) => {
          pick(e.target.files?.[0]);
          e.target.value = ""; // same file again still fires onChange
        }}
      />
      {error ? (
        <p className="text-[11px] text-destructive">{error}</p>
      ) : (
        !hasUpload && (
          <p className="text-[11px] text-muted-foreground">
            JPEG or PNG, up to 5 MB. Or link a user/employee to use their photo.
          </p>
        )
      )}
      <ConfirmDialog
        open={confirmRemove}
        title="Remove photo?"
        message={`${consultant.name}'s photo will be removed.`}
        confirmLabel="Remove"
        destructive
        pending={remove.isPending}
        error={remove.error ? formErrorFrom(remove.error) : undefined}
        onConfirm={() => remove.mutate()}
        onCancel={() => setConfirmRemove(false)}
      />
    </div>
  );
}
