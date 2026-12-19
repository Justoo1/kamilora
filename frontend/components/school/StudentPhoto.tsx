"use client";

/**
 * A student's photo, or their initials when there is none.
 *
 * Photos are personal data, so they come from authenticated routes (School's
 * `/students/{id}/photo`, or the portal's for a family) as a blob, never from
 * a public URL. The query is keyed on the photo's version, which changes
 * with the photo, so a new photo replaces the cached one; the offline pages
 * pass the thumbnail they already hold as `dataUri`.
 */

import { useEffect, useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";

import { apiClient } from "@/lib/api-client";
import { queryKeys } from "@/lib/query-keys";
import { fetchStudentPhoto, type PhotoSize } from "@/lib/school";
import { cn } from "@/lib/utils";

const SIZES = {
  xs: "h-7 w-7 text-[10px]",
  sm: "h-9 w-9 text-xs",
  md: "h-14 w-14 text-base",
  lg: "h-28 w-24 text-2xl",
} as const;

export type PhotoBoxSize = keyof typeof SIZES;

export function initialsOf(name: string): string {
  const parts = name.trim().split(/\s+/).filter(Boolean);
  if (parts.length === 0) return "?";
  const first = parts[0][0] ?? "";
  const last = parts.length > 1 ? parts[parts.length - 1][0] ?? "" : "";
  return (first + last).toUpperCase();
}

// Revokes waiting to happen, by URL. A URL is revoked a moment after its
// component lets go of it, not at once: React (in development) runs an
// effect's cleanup and then the effect again on a mounted component, and a
// URL revoked in between stays in the memo but no longer loads, so a photo
// already cached when the component mounts (a register redrawn after a save)
// fell back to initials.
const pendingRevokes = new Map<string, ReturnType<typeof setTimeout>>();

function useObjectUrl(blob: Blob | undefined): string | null {
  const url = useMemo(() => (blob ? URL.createObjectURL(blob) : null), [blob]);
  useEffect(() => {
    if (!url) return;
    const pending = pendingRevokes.get(url);
    if (pending !== undefined) {
      clearTimeout(pending);
      pendingRevokes.delete(url);
    }
    return () => {
      pendingRevokes.set(
        url,
        setTimeout(() => {
          pendingRevokes.delete(url);
          URL.revokeObjectURL(url);
        }, 1000),
      );
    };
  }, [url]);
  return url;
}

export function StudentPhoto({
  studentId,
  name,
  version,
  size = "sm",
  photoSize,
  source = "school",
  dataUri,
  className,
}: {
  studentId: string;
  name: string;
  /** `photo_version` from the API; null or undefined = no photo. */
  version?: string | null;
  size?: PhotoBoxSize;
  /** Which image to fetch; the thumbnail unless the box is large. */
  photoSize?: PhotoSize;
  source?: "school" | "portal";
  /** A thumbnail already at hand (offline mode). */
  dataUri?: string | null;
  className?: string;
}) {
  const wanted: PhotoSize = photoSize ?? (size === "lg" ? "full" : "thumb");
  // The src that failed to load, so a new photo gets a fresh try.
  const [brokenSrc, setBrokenSrc] = useState<string | null>(null);
  const { data } = useQuery({
    queryKey: [...queryKeys.school.students.photo(studentId, wanted, version ?? ""), source],
    queryFn: () =>
      source === "portal"
        ? apiClient.getBlob(
            `/portal/my/students/${studentId}/photo?size=${wanted}&v=${encodeURIComponent(version ?? "")}`,
          )
        : fetchStudentPhoto(studentId, wanted, version ?? ""),
    enabled: Boolean(version) && !dataUri,
    staleTime: Infinity,
    gcTime: 10 * 60 * 1000,
    retry: false,
  });
  const objectUrl = useObjectUrl(data);
  const src = dataUri ?? objectUrl;
  const box = cn(
    "relative inline-flex shrink-0 items-center justify-center overflow-hidden bg-muted font-semibold text-muted-foreground",
    size === "lg" ? "rounded-md" : "rounded-full",
    SIZES[size],
    className,
  );

  if (src && src !== brokenSrc) {
    return (
      <span className={box}>
        {/* eslint-disable-next-line @next/next/no-img-element -- a blob: or data: URL, which next/image can't optimise */}
        <img
          src={src}
          alt={`Photo of ${name}`}
          className="h-full w-full object-cover"
          onError={() => setBrokenSrc(src)}
        />
      </span>
    );
  }
  return (
    <span className={box} aria-label={`No photo of ${name}`} title={name}>
      {initialsOf(name)}
    </span>
  );
}
