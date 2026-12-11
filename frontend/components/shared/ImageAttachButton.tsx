"use client";

import { useRef, useState } from "react";
import { ImagePlus, Loader2 } from "lucide-react";

import { uploadAttachment } from "@/lib/support";

/**
 * Attach-a-screenshot button shared by the ticket composer and the new-ticket
 * modal. Uploads the image and hands the caller markdown to insert into its
 * own textarea value — MessageItem renders `![alt](url)` as an image.
 */
export function ImageAttachButton({
  onInsert,
  disabled,
}: {
  onInsert: (markdown: string) => void;
  disabled?: boolean;
}) {
  const inputRef = useRef<HTMLInputElement>(null);
  const [uploading, setUploading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function handleFile(e: React.ChangeEvent<HTMLInputElement>) {
    const file = e.target.files?.[0];
    e.target.value = "";
    if (!file) return;

    setUploading(true);
    setError(null);
    try {
      const { url } = await uploadAttachment(file);
      onInsert(`\n![screenshot](${url})\n`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to upload image.");
    } finally {
      setUploading(false);
    }
  }

  return (
    <div className="relative">
      <input
        ref={inputRef}
        type="file"
        accept="image/png,image/jpeg"
        className="hidden"
        onChange={handleFile}
        disabled={disabled || uploading}
      />
      <button
        type="button"
        onClick={() => inputRef.current?.click()}
        disabled={disabled || uploading}
        title="Attach a screenshot"
        aria-label="Attach a screenshot"
        className="flex items-center justify-center size-9 shrink-0 rounded-lg border border-border text-muted-foreground hover:text-primary hover:bg-primary/5 disabled:opacity-40 disabled:cursor-not-allowed transition-colors"
      >
        {uploading ? (
          <Loader2 className="size-4 animate-spin" />
        ) : (
          <ImagePlus className="size-4" />
        )}
      </button>
      {error && (
        <p className="absolute top-full left-0 mt-1 w-40 text-[11px] text-destructive">
          {error}
        </p>
      )}
    </div>
  );
}
