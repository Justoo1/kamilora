"use client";

import { useEffect } from "react";

/**
 * Counts one opening of a page. No cookie and nothing about the visitor is
 * sent: only the path, to the site's own address. Failures are ignored.
 */
export function ViewPing({ path }: { path: string }) {
  useEffect(() => {
    const body = JSON.stringify({ path });
    fetch("/api/website/public/view", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body,
      keepalive: true,
    }).catch(() => undefined);
  }, [path]);
  return null;
}
