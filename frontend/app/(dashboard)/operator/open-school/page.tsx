"use client";

/**
 * Where "Open school" lands (Phase 15e): keeps the support ticket from the
 * address's fragment for this tab only, then reloads into the school, so
 * every request from then on carries it (lib/support-session.ts).
 */

import { useEffect } from "react";

import { parseSupportStart, setSupportSession } from "@/lib/support-session";

export default function OpenSchoolPage() {
  useEffect(() => {
    const session = parseSupportStart(window.location.hash);
    if (!session) {
      window.location.replace("/operator/schools");
      return;
    }
    setSupportSession(session);
    window.location.replace("/apps");
  }, []);

  return <p className="p-6 text-sm text-muted-foreground">Opening the school…</p>;
}
