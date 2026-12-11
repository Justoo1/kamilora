"use client";

import { useEffect } from "react";

import { markAllRead } from "@/lib/synapse";
import { SYNAPSE_INBOX_REFRESH_EVENT } from "@/lib/use-synapse-events";
import { toast } from "@/lib/toast";

/** Mark every chat and followed thread read, then let the badges re-seed. */
export async function markEverythingRead(): Promise<void> {
  try {
    await markAllRead();
    window.dispatchEvent(new CustomEvent(SYNAPSE_INBOX_REFRESH_EVENT));
    toast("Everything marked as read");
  } catch {
    toast("Couldn't mark everything as read.", "error");
  }
}

/** Synapse keyboard shortcuts (Teams parity): Shift+Esc marks all as read. */
export function SynapseShortcuts() {
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape" && e.shiftKey && !e.defaultPrevented) {
        e.preventDefault();
        markEverythingRead();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);
  return null;
}
