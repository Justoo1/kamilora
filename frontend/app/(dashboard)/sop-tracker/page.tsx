"use client";

/**
 * Permission-aware landing for /sop-tracker.
 *
 * This used to be a redirect in next.config.ts pointing at
 * /sop-tracker/documents. A server-side redirect cannot see permissions, so
 * anyone holding a SOP group but no document-read verb — a Reading Admin, a SOP
 * Configuration Admin — landed on Access Denied and reasonably concluded the
 * module was shut to them, even though their own screens worked fine.
 *
 * The order below mirrors the sidebar, so "the first thing you can open" is
 * also "the first thing you see listed".
 */

import { useEffect, useRef } from "react";
import { useRouter } from "next/navigation";

import { useAuth } from "@/context/auth-context";
import { useAppPermissions } from "@/lib/use-app-permissions";

const LANDINGS: { href: string; needs: string[] }[] = [
  // Operating Procedures — broad readers and the external reviewer.
  { href: "/sop-tracker/documents", needs: ["read", "read_external"] },
  // Business Procedures — the internal-procedures reader.
  { href: "/sop-tracker/business-procedures", needs: ["read_internal_only"] },
  // Reading Groups — the Reading Admin add-on.
  { href: "/sop-tracker/reading-groups", needs: ["manage_readings"] },
  // Configuration — the SOP Configuration Admin add-on.
  { href: "/sop-tracker/config/document-types", needs: ["configure"] },
];

export default function SopTrackerIndexPage() {
  const router = useRouter();
  const { state } = useAuth();
  const perms = useAppPermissions("sop_tracker");

  // useAppPermissions returns a fresh object every render, so this effect
  // cannot be keyed on it — the ref is what keeps this to a single navigation
  // instead of a replace() on every re-render.
  const redirected = useRef(false);

  useEffect(() => {
    if (state.status === "loading" || redirected.current) return;
    redirected.current = true;
    const target =
      LANDINGS.find((l) => l.needs.some((n) => perms.has(n)))?.href ??
      // Holds a SOP group but none of the above (or is not authenticated):
      // My Readings is open to any member and self-scopes, so it is the safe
      // floor rather than bouncing them out of the module.
      "/sop-tracker/readings";
    router.replace(target);
  }, [state.status, perms, router]);

  return (
    <div className="flex flex-1 items-center justify-center p-8">
      <span
        className="size-6 rounded-full border-2 border-primary/30 border-t-primary animate-spin"
        aria-label="Loading"
      />
    </div>
  );
}
