"use client";

/**
 * A support session that ended under the operator (the school turned
 * support access off, or the session ran out): the tab is theirs again.
 */

import Link from "next/link";
import { useEffect } from "react";
import { EyeOff } from "lucide-react";

import { clearSupportSession } from "@/lib/support-session";

export default function SupportEndedPage() {
  useEffect(() => clearSupportSession(), []);
  return (
    <div className="mx-auto max-w-md space-y-3 px-6 py-12 text-center">
      <EyeOff className="mx-auto size-8 text-muted-foreground" aria-hidden="true" />
      <h1 className="text-lg font-semibold text-foreground">The support session has ended</h1>
      <p className="text-sm text-muted-foreground">
        The school turned support access off, or the session ran out. Open the school again from its page
        while its support access is on.
      </p>
      <Link href="/operator/schools" className="text-sm text-primary hover:underline">
        Back to schools
      </Link>
    </div>
  );
}
