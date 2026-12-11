"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { AlertCircle, CheckCircle2, Info, TriangleAlert, X } from "lucide-react";

import { TOAST_EVENT, type ToastDetail } from "@/lib/toast";
import { cn } from "@/lib/utils";

const LIFETIME_MS = 3000;

/** Renders `toast()` calls. Mounted once, in the dashboard layout.
 *
 *  Two stacks. A warning — stock running low (2026-10-20) — is something to
 *  act on, so it sits at the top, under the header, where it is seen and
 *  announced as an alert (Nii, 2026-10-21: "we need the user to see it").
 *  Everything else ("Saved") stays at the bottom right, out of the way. */
export function Toaster() {
  const [items, setItems] = useState<ToastDetail[]>([]);

  useEffect(() => {
    const onToast = (event: Event) => {
      const detail = (event as CustomEvent<ToastDetail>).detail;
      setItems((current) => {
        // Three at a time in each stack.
        const sameStack = current.filter((t) => (t.tone === "warning") === (detail.tone === "warning"));
        const dropped = sameStack.length >= 3 ? sameStack[0].id : null;
        return [...current.filter((t) => t.id !== dropped), detail];
      });
      window.setTimeout(() => {
        setItems((current) => current.filter((t) => t.id !== detail.id));
      }, detail.duration ?? LIFETIME_MS);
    };
    window.addEventListener(TOAST_EVENT, onToast);
    return () => window.removeEventListener(TOAST_EVENT, onToast);
  }, []);

  const dismiss = (id: number) => setItems((current) => current.filter((x) => x.id !== id));
  const warnings = items.filter((t) => t.tone === "warning");
  const others = items.filter((t) => t.tone !== "warning");

  return (
    <>
      {warnings.length > 0 && (
        <div
          role="alert"
          className="pointer-events-none fixed left-1/2 top-16 z-[60] flex w-max max-w-[calc(100vw-2rem)] -translate-x-1/2 flex-col items-center gap-2"
        >
          {warnings.map((t) => (
            <ToastItem key={t.id} toast={t} onDismiss={dismiss} />
          ))}
        </div>
      )}
      {others.length > 0 && (
        <div
          role="status"
          aria-live="polite"
          className="pointer-events-none fixed bottom-4 right-4 z-[60] flex max-w-[calc(100vw-2rem)] flex-col gap-2"
        >
          {others.map((t) => (
            <ToastItem key={t.id} toast={t} onDismiss={dismiss} />
          ))}
        </div>
      )}
    </>
  );
}

function ToastItem({ toast: t, onDismiss }: { toast: ToastDetail; onDismiss: (id: number) => void }) {
  const Icon =
    t.tone === "error"
      ? AlertCircle
      : t.tone === "warning"
        ? TriangleAlert
        : t.tone === "info"
          ? Info
          : CheckCircle2;
  return (
    <div
      className={cn(
        "pointer-events-auto flex items-center gap-2 rounded-lg border bg-card px-3 py-2 text-sm shadow-lg",
        t.tone === "error"
          ? "border-destructive/40 text-destructive"
          : t.tone === "warning"
            ? "border-amber-500/40 text-foreground"
            : "border-border text-foreground",
      )}
    >
      <Icon
        aria-hidden="true"
        className={cn(
          "size-4 shrink-0",
          t.tone === "success" && "text-emerald-600 dark:text-emerald-400",
          t.tone === "info" && "text-blue-600 dark:text-blue-400",
          t.tone === "warning" && "text-amber-600 dark:text-amber-400",
        )}
      />
      <span className="min-w-0 break-words">{t.message}</span>
      {t.link && (
        <Link href={t.link.href} className="shrink-0 font-medium text-primary hover:underline">
          {t.link.label}
        </Link>
      )}
      <button
        type="button"
        aria-label="Dismiss"
        onClick={() => onDismiss(t.id)}
        className="ml-1 rounded p-0.5 text-muted-foreground hover:text-foreground"
      >
        <X className="size-3.5" />
      </button>
    </div>
  );
}
