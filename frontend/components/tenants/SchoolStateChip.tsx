"use client";

/**
 * The header's word on the school's account (backend api/v1/tenants): its
 * trial's days left, read-only, or a support session. Nothing while the
 * school simply works. Administrators follow it to Settings → Subscription.
 */

import Link from "next/link";
import { Clock, Eye, Lock, LogOut } from "lucide-react";

import { useAuth } from "@/context/auth-context";
import { useSettings } from "@/context/settings-context";
import { leaveSupportSession } from "@/lib/support-session";
import { cn } from "@/lib/utils";

const CHIP =
  "inline-flex h-7 max-w-[13rem] shrink-0 items-center gap-1 rounded-full px-2 text-xs font-medium transition-colors";

export function SchoolStateChip() {
  const { state } = useAuth();
  const { formatDateTime } = useSettings();
  if (state.status !== "authenticated") return null;
  const { school, is_admin: isAdmin } = state.user;
  if (!school) return null;

  let label: string;
  let title: string;
  let tone: "attention" | "waiting" | "info";
  let Icon = Clock;
  if (school.support_session) {
    label = "Support session";
    title = school.support_until
      ? `A read-only support session. The school's support access ends ${formatDateTime(school.support_until)}.`
      : "A read-only support session.";
    tone = "attention";
    Icon = Eye;
  } else if (school.state === "read_only") {
    label = "Read-only";
    title =
      "This school's account is read-only until its subscription is paid: you can look things up but not save changes." +
      (isAdmin ? " Open Settings → Subscription to pay." : " An administrator can pay in Settings → Subscription.");
    tone = "waiting";
    Icon = Lock;
  } else if (school.state === "trial") {
    const days = school.trial_days_left ?? 0;
    label = days <= 0 ? "Trial ends today" : `Trial · ${days} day${days === 1 ? "" : "s"} left`;
    title = isAdmin
      ? "Your free trial. Choose a plan in Settings → Subscription."
      : "This school is on a free trial.";
    tone = "info";
  } else {
    return null;
  }

  const className = cn(
    CHIP,
    tone === "attention" && "bg-destructive/10 text-destructive",
    tone === "waiting" && "bg-amber-100 text-amber-800 dark:bg-amber-900/40 dark:text-amber-300",
    tone === "info" && "bg-blue-500/10 text-blue-700 dark:text-blue-300",
  );
  const body = (
    <>
      <Icon className="size-3.5 shrink-0" aria-hidden="true" />
      <span className="hidden truncate sm:inline">{label}</span>
    </>
  );
  if (school.support_session) {
    // The operator's way back to the console; their own sign-in never left.
    return (
      <span className="inline-flex shrink-0 items-center gap-1">
        <span role="status" aria-label={`${label}. ${title}`} title={title} className={className}>
          {body}
        </span>
        <button
          type="button"
          onClick={leaveSupportSession}
          title="Leave the support session and go back to the console"
          className="inline-flex h-7 items-center gap-1 rounded-full border border-border px-2 text-xs font-medium text-foreground hover:bg-muted"
        >
          <LogOut className="size-3.5" aria-hidden="true" />
          Leave
        </button>
      </span>
    );
  }
  if (isAdmin) {
    return (
      <Link
        href="/settings/subscription"
        aria-label={`${label}. ${title}`}
        title={title}
        className={cn(className, "hover:opacity-80")}
      >
        {body}
      </Link>
    );
  }
  return (
    <span role="status" aria-label={`${label}. ${title}`} title={title} className={className}>
      {body}
    </span>
  );
}
