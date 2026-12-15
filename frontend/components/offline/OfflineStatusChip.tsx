"use client";

/**
 * The header's offline status, linking to the Offline home: nothing on a
 * device not set up (or set up for someone else); otherwise what needs the
 * person first, then what is waiting, else "Offline ready".
 */

import Link from "next/link";
import { AlertTriangle, CloudOff, CloudUpload, Lock } from "lucide-react";
import { useAuth } from "@/context/auth-context";
import { useOfflineState } from "@/lib/offline/use-offline";
import { cn } from "@/lib/utils";

export function OfflineStatusChip() {
  const { state } = useAuth();
  const offline = useOfflineState();
  const userId = state.status === "authenticated" ? state.user.id : null;
  if (!offline.ready || !offline.profile || !userId || offline.profile.userId !== userId) return null;

  let label: string;
  let short: string;
  let tone: "attention" | "waiting" | "ready";
  let Icon = CloudOff;
  if (offline.attention > 0) {
    label = `${offline.attention} need${offline.attention === 1 ? "s" : ""} attention`;
    short = String(offline.attention);
    tone = "attention";
    Icon = AlertTriangle;
  } else if (offline.waiting > 0 && !offline.unlocked) {
    label = `${offline.waiting} waiting · unlock to send`;
    short = String(offline.waiting);
    tone = "waiting";
    Icon = Lock;
  } else if (offline.waiting > 0) {
    label = `${offline.waiting} waiting to sync`;
    short = String(offline.waiting);
    tone = "waiting";
    Icon = CloudUpload;
  } else {
    label = "Offline ready";
    short = "";
    tone = "ready";
  }
  const name = `Offline: ${label}`;

  return (
    <Link
      href="/offline"
      aria-label={name}
      title={name}
      className={cn(
        "inline-flex h-7 max-w-[11rem] shrink-0 items-center gap-1 rounded-full px-2 text-xs font-medium transition-colors",
        tone === "attention" && "bg-destructive/10 text-destructive hover:bg-destructive/20",
        tone === "waiting" &&
          "bg-amber-100 text-amber-800 hover:bg-amber-200 dark:bg-amber-900/40 dark:text-amber-300",
        tone === "ready" && "bg-muted text-muted-foreground hover:bg-primary/10 hover:text-primary",
      )}
    >
      <Icon className="size-3.5 shrink-0" aria-hidden="true" />
      {/* The words from md up; below that the icon and count only. */}
      <span className="hidden truncate md:inline">{label}</span>
      {short && <span className="tabular-nums md:hidden">{short}</span>}
    </Link>
  );
}
