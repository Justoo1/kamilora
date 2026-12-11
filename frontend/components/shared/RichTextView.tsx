"use client";

import { useMemo, useSyncExternalStore } from "react";
import { cn } from "@/lib/utils";
import { sanitizeRichText, isRichTextEmpty } from "@/lib/rich-text";

const noop = () => () => {};

/** SSR-safe "are we on the client" — no effects, no hydration warnings. */
function useIsClient() {
  return useSyncExternalStore(
    noop,
    () => true,
    () => false,
  );
}

/**
 * Renders stored rich-text HTML, sanitized with DOMPurify. Sanitization runs
 * on the client only (DOMPurify needs a DOM); `useSyncExternalStore` handles
 * the server→client transition without a hydration mismatch.
 */
export function RichTextView({
  html,
  className,
  emptyFallback = null,
}: {
  html: string | null | undefined;
  className?: string;
  emptyFallback?: React.ReactNode;
}) {
  const isClient = useIsClient();
  const clean = useMemo(
    () => (isClient ? sanitizeRichText(html ?? "") : ""),
    [isClient, html],
  );

  if (isRichTextEmpty(html)) {
    return <>{emptyFallback}</>;
  }

  return (
    <div
      className={cn("rich-text", className)}
      dangerouslySetInnerHTML={{ __html: clean }}
    />
  );
}
