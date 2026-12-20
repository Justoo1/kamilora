"use client";

/**
 * "Finish setting up" on the launcher, for a new school's administrators
 * until the set-up wizard is finished or skipped (`school.setup_done`).
 */

import Link from "next/link";
import { ArrowRight, Sparkles } from "lucide-react";

export function SetupPrompt() {
  return (
    <div className="flex flex-wrap items-center gap-4 rounded-xl border border-primary/30 bg-primary/5 px-5 py-4">
      <Sparkles className="size-5 shrink-0 text-primary" aria-hidden />
      <div className="min-w-0 flex-1">
        <p className="text-sm font-semibold text-foreground">Finish setting up your school</p>
        <p className="text-sm text-muted-foreground">
          Your school year, grade levels, subjects, classes and staff, in a few short steps.
        </p>
      </div>
      <Link
        href="/setup"
        className="flex h-9 items-center gap-1.5 rounded-md bg-primary px-4 text-sm font-medium text-primary-foreground hover:opacity-90"
      >
        Continue set-up <ArrowRight className="size-4" aria-hidden />
      </Link>
    </div>
  );
}
