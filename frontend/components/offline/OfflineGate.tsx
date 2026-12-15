"use client";

/**
 * Wraps every offline page below /offline/*: shows the page only when this
 * device is set up for offline use, belongs to the signed-in person and is
 * unlocked. Otherwise it says what to do (set up on the Offline home, or
 * enter the PIN here).
 */

import Link from "next/link";
import { useState } from "react";
import { useAuth } from "@/context/auth-context";
import { unlockWithPin, WARN_PIN_TRIES_LEFT } from "@/lib/offline/device";
import { useOfflineState } from "@/lib/offline/use-offline";

export function UnlockForm({ userName }: { userName: string }) {
  const [pin, setPin] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    if (!pin) {
      setError("PIN is required.");
      return;
    }
    setBusy(true);
    setError(null);
    const result = await unlockWithPin(pin);
    setBusy(false);
    setPin("");
    if (result.ok) return;
    if (result.reason === "wrong") {
      setError(
        result.triesLeft <= WARN_PIN_TRIES_LEFT
          ? `Wrong PIN. ${result.triesLeft} ${result.triesLeft === 1 ? "try" : "tries"} left before everything on this device is deleted.`
          : "Wrong PIN.",
      );
    } else if (result.reason === "wiped") {
      setError(
        "The PIN was entered wrongly ten times, so everything this device kept for offline use has been deleted.",
      );
    } else {
      setError("This device isn't set up for offline use.");
    }
  }

  return (
    <form onSubmit={submit} className="max-w-sm space-y-3" aria-label="Unlock this device">
      <p className="text-sm text-muted-foreground">
        Enter this device&apos;s PIN to open what it keeps for {userName}.
      </p>
      <div>
        <label htmlFor="unlock-pin" className="block text-sm font-medium text-foreground">
          PIN
        </label>
        <input
          id="unlock-pin"
          type="password"
          autoComplete="current-password"
          maxLength={128}
          value={pin}
          onChange={(e) => {
            setPin(e.target.value);
            setError(null);
          }}
          aria-invalid={error ? true : undefined}
          aria-describedby={error ? "unlock-pin-error" : undefined}
          className="mt-1 w-full rounded-lg border border-border bg-background px-3 py-2 text-sm text-foreground"
        />
        {error && (
          <p id="unlock-pin-error" role="alert" className="mt-1 text-sm text-destructive">
            {error}
          </p>
        )}
      </div>
      <button
        type="submit"
        disabled={busy}
        className="rounded-lg bg-primary px-4 py-2 text-sm font-medium text-primary-foreground hover:bg-primary/90 disabled:opacity-60"
      >
        {busy ? "Unlocking…" : "Unlock"}
      </button>
    </form>
  );
}

export function OfflineGate({ children }: { children: React.ReactNode }) {
  const { state } = useAuth();
  const offline = useOfflineState();
  const userId =
    state.status === "authenticated" || state.status === "offline" ? state.user.id : null;

  if (!offline.ready) {
    return (
      <div className="flex justify-center py-16">
        <span
          className="size-6 animate-spin rounded-full border-2 border-primary/30 border-t-primary"
          aria-label="Loading"
        />
      </div>
    );
  }
  const notice = (title: string, body: React.ReactNode) => (
    <div className="mx-auto max-w-lg px-4 py-12">
      <h1 className="text-lg font-semibold text-foreground">{title}</h1>
      <div className="mt-2 text-sm text-muted-foreground">{body}</div>
    </div>
  );
  if (!offline.supported) {
    return notice(
      "Offline use isn't available here",
      "This browser can't keep data on the device (a private window, or an old browser).",
    );
  }
  if (!offline.profile) {
    return notice(
      "This device isn't set up for offline use",
      <>
        Set it up on the{" "}
        <Link href="/offline" className="font-medium text-primary underline">
          Offline home
        </Link>{" "}
        while you&apos;re connected.
      </>,
    );
  }
  if (offline.profile.userId !== userId) {
    return notice(
      "This device is set up for someone else",
      <>
        It keeps offline data for {offline.profile.userName}. See the{" "}
        <Link href="/offline" className="font-medium text-primary underline">
          Offline home
        </Link>
        .
      </>,
    );
  }
  if (!offline.unlocked) {
    return (
      <div className="mx-auto max-w-lg px-4 py-12">
        <h1 className="mb-3 text-lg font-semibold text-foreground">Device locked</h1>
        <UnlockForm userName={offline.profile.userName} />
      </div>
    );
  }
  return <>{children}</>;
}
