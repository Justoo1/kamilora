"use client";

import Link from "next/link";
import { FileQuestion } from "lucide-react";

/**
 * What a detail page shows when its record 404s (QA common bug CB-23) —
 * instead of "Loading…" forever or a bare error string. Check with
 * `isNotFound(error)` from `lib/api-errors.ts`, and set `retry: false` (or a
 * retry function that skips 404s) on that `useQuery` so it shows at once.
 */
export function RecordNotFound({
  listHref,
  listLabel,
  what = "record",
}: {
  listHref: string;
  listLabel: string;
  what?: string;
}) {
  return (
    <div className="flex flex-col items-center justify-center gap-3 px-4 py-24 text-center">
      <FileQuestion className="size-12 text-primary/20" aria-hidden="true" />
      <p className="text-sm font-semibold text-foreground">
        This {what}{" "}doesn&apos;t exist or was deleted.
      </p>
      <Link href={listHref} className="text-xs font-medium text-primary hover:underline">
        Back to {listLabel}
      </Link>
    </div>
  );
}
