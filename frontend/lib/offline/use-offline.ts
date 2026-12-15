"use client";

/**
 * What the screens need to know about this device's offline use, kept
 * current: the profile, whether it is unlocked, the queue (readable without
 * the PIN), and whether the browser thinks it is online.
 */

import { useSyncExternalStore } from "react";
import { offlineSupported } from "./db";
import { readProfile, type DeviceProfile } from "./device";
import { listOutbox, NEEDS_ATTENTION, type OutboxSummary } from "./outbox";
import { isUnlocked, onOfflineChanged } from "./session";

export interface OfflineSnapshot {
  /** False until the first read of the device's storage. */
  ready: boolean;
  supported: boolean;
  profile: DeviceProfile | null;
  unlocked: boolean;
  online: boolean;
  outbox: OutboxSummary[];
  /** Entries waiting only for a connection. */
  waiting: number;
  /** Entries the person has to settle. */
  attention: number;
}

const EMPTY: OfflineSnapshot = {
  ready: false,
  supported: false,
  profile: null,
  unlocked: false,
  online: true,
  outbox: [],
  waiting: 0,
  attention: 0,
};

let snapshot: OfflineSnapshot = EMPTY;
const listeners = new Set<() => void>();
let started = false;
let reading = 0;

function emit() {
  for (const fn of Array.from(listeners)) fn();
}

export async function refreshOfflineSnapshot(): Promise<void> {
  const run = ++reading;
  const supported = offlineSupported();
  const profile = supported ? await readProfile() : null;
  const outbox = profile ? await listOutbox().catch(() => []) : [];
  if (run !== reading) return;
  snapshot = {
    ready: true,
    supported,
    profile,
    unlocked: isUnlocked(),
    online: typeof navigator === "undefined" ? true : navigator.onLine,
    outbox,
    waiting: outbox.filter((e) => e.state === "pending" || e.state === "waiting_network").length,
    attention: outbox.filter((e) => NEEDS_ATTENTION.has(e.state)).length,
  };
  emit();
}

function start() {
  if (started || typeof window === "undefined") return;
  started = true;
  onOfflineChanged(() => void refreshOfflineSnapshot());
  const onNetwork = () => void refreshOfflineSnapshot();
  window.addEventListener("online", onNetwork);
  window.addEventListener("offline", onNetwork);
  void refreshOfflineSnapshot();
}

function subscribe(fn: () => void) {
  start();
  listeners.add(fn);
  return () => {
    listeners.delete(fn);
  };
}

export function useOfflineState(): OfflineSnapshot {
  return useSyncExternalStore(
    subscribe,
    () => snapshot,
    () => EMPTY,
  );
}

/** Test hook: forget what was read. */
export function resetOfflineSnapshot(): void {
  snapshot = EMPTY;
  reading += 1;
  emit();
}
