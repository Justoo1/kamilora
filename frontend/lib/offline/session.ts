/**
 * The unlocked data key, held in this tab's memory only. It is gone when the
 * tab closes or reloads, or when the device is locked or wiped; the PIN opens
 * it again. Also the "something changed" signal the offline screens listen to.
 */

interface Unlocked {
  key: CryptoKey;
  userId: string;
}

let unlocked: Unlocked | null = null;
const listeners = new Set<() => void>();

export class OfflineLockedError extends Error {
  constructor() {
    super("Enter this device's PIN to open what it keeps for offline use.");
    this.name = "OfflineLockedError";
  }
}

export function isUnlocked(): boolean {
  return unlocked !== null;
}

export function unlockedUserId(): string | null {
  return unlocked?.userId ?? null;
}

export function requireKey(): CryptoKey {
  if (!unlocked) throw new OfflineLockedError();
  return unlocked.key;
}

export function setUnlocked(key: CryptoKey, userId: string): void {
  unlocked = { key, userId };
  notifyOfflineChanged();
}

export function lockDevice(): void {
  if (!unlocked) return;
  unlocked = null;
  notifyOfflineChanged();
}

/** Something offline changed (queue, downloads, lock state): re-read. */
export function notifyOfflineChanged(): void {
  for (const fn of Array.from(listeners)) fn();
}

export function onOfflineChanged(fn: () => void): () => void {
  listeners.add(fn);
  return () => {
    listeners.delete(fn);
  };
}
