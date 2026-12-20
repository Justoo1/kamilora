"use client";

import Link from "next/link";
import { PowerOff } from "lucide-react";

/**
 * What every page but Settings → Subscription shows while the school's
 * account is switched off or closed (backend tenants/guard.py, code
 * `school_off`): the server would refuse everything the page asks for.
 */
export function SchoolSwitchedOff({ isAdmin, closed }: { isAdmin: boolean; closed: boolean }) {
  return (
    <div className="flex flex-col items-center justify-center gap-3 px-4 py-24 text-center">
      <PowerOff className="size-12 text-primary/20" aria-hidden="true" />
      <p className="text-sm font-semibold text-foreground">
        {closed ? "This school's account is closed." : "This school's account is switched off."}
      </p>
      <p className="max-w-md text-xs text-muted-foreground">
        Nothing has been deleted.{" "}
        {isAdmin
          ? closed
            ? "You can still download the school's data from Settings → Subscription."
            : "Paying in Settings → Subscription turns everything back on at once. You can also download the school's data there."
          : "Ask an administrator of the school to open Settings → Subscription."}
      </p>
      {isAdmin && (
        <Link href="/settings/subscription" className="text-xs font-medium text-primary hover:underline">
          Open Subscription
        </Link>
      )}
    </div>
  );
}
