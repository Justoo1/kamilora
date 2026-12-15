"use client";

/** Small pieces the four website settings screens share. */

import type { QueryClient } from "@tanstack/react-query";

import { queryKeys } from "@/lib/query-keys";

export const CRUMBS = [{ label: "Website", href: "/website" }];

export function FieldError({ message }: { message?: string | null }) {
  return message ? (
    <p role="alert" className="mt-1 text-xs text-destructive">
      {message}
    </p>
  ) : null;
}

/** Everything drawn from the site's own settings: refetched after a save. */
export function invalidateSite(queryClient: QueryClient) {
  queryClient.invalidateQueries({ queryKey: queryKeys.website.site() });
  queryClient.invalidateQueries({ queryKey: queryKeys.website.preview() });
  queryClient.invalidateQueries({ queryKey: queryKeys.website.dashboard() });
}

/** The banner above a form: what no field owns, or the list of things to fix. */
export function Banner({ children }: { children: React.ReactNode }) {
  return (
    <div
      role="alert"
      className="mx-6 mt-6 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive"
    >
      {children}
    </div>
  );
}
