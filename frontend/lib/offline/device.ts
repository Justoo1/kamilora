/**
 * The device profile: who set this device up for offline use, their wrapped
 * data key, and the rules that delete what it keeps.
 *
 * - Ten wrong PINs in a row delete everything on the device.
 * - Signing out deletes the downloaded School data; changes not yet sent
 *   stay (encrypted, for the same person) until they are sent or discarded.
 * - More than `maxDays` without a sync, the downloaded data is deleted at
 *   the next unlock; unsent changes stay.
 * - A deactivated account (the server says so on renewal) deletes everything.
 */

import {
  deriveWrappingKey,
  fromBase64,
  newDataKey,
  PBKDF2_ITERATIONS,
  randomBytes,
  toBase64,
  unwrapDataKey,
  type Sealed,
} from "./crypto";
import { idbClear, idbCount, idbDelete, idbGet, idbPut, offlineSupported } from "./db";
import { lockDevice, notifyOfflineChanged, setUnlocked } from "./session";
import type { OfflineScope } from "./types";

export const MAX_PIN_TRIES = 10;
export const MIN_PIN_LENGTH = 6;
export const MAX_PIN_LENGTH = 128;
/** Where the PIN warning starts ("3 tries left"). */
export const WARN_PIN_TRIES_LEFT = 3;
export const PAGES_CACHE = "kamilora-offline-pages-v1";
export const STATIC_CACHE = "kamilora-offline-static-v1";

export type BundleName = "school" | "attendance" | "exams";

export interface DeviceProfile {
  version: 1;
  userId: string;
  userName: string;
  companyId: string | null;
  createdAt: string;
  scope: OfflineScope;
  maxDays: number;
  salt: string;
  iterations: number;
  wrappedKey: Sealed;
  failedTries: number;
  /** Last time the device downloaded or sent successfully. */
  lastSyncAt: string | null;
  downloadedAt: string | null;
  /** Size of each downloaded bundle as stored, in bytes. */
  sizes: Partial<Record<BundleName, number>>;
}

const PROFILE_KEY = "profile";

export async function readProfile(): Promise<DeviceProfile | null> {
  if (!offlineSupported()) return null;
  try {
    return (await idbGet<DeviceProfile>("meta", PROFILE_KEY)) ?? null;
  } catch {
    return null;
  }
}

async function writeProfile(profile: DeviceProfile): Promise<void> {
  await idbPut("meta", profile, PROFILE_KEY);
  notifyOfflineChanged();
}

export async function updateProfile(patch: Partial<DeviceProfile>): Promise<DeviceProfile | null> {
  const profile = await readProfile();
  if (!profile) return null;
  const next = { ...profile, ...patch };
  await writeProfile(next);
  return next;
}

/** A PIN's problem, or null. Letters are allowed: a passphrase is better. */
export function pinProblem(pin: string): string | null {
  if (!pin.trim()) return "PIN is required.";
  if (pin.length < MIN_PIN_LENGTH) return `PIN must be at least ${MIN_PIN_LENGTH} characters.`;
  if (pin.length > MAX_PIN_LENGTH) return `PIN must be ${MAX_PIN_LENGTH} characters or fewer.`;
  if (/^(.)\1+$/.test(pin)) return "PIN can't be one character repeated.";
  if ("0123456789012345678901234567890".includes(pin) || "9876543210987654321".includes(pin)) {
    return "PIN can't be a run of digits like 123456.";
  }
  return null;
}

export async function setUpDevice(input: {
  userId: string;
  userName: string;
  companyId: string | null;
  pin: string;
  scope: OfflineScope;
  maxDays: number;
}): Promise<DeviceProfile> {
  const problem = pinProblem(input.pin);
  if (problem) throw new Error(problem);
  // A fresh start: nothing of an earlier profile survives.
  await wipeDevice();
  const salt = randomBytes(16);
  const wrapping = await deriveWrappingKey(input.pin, salt, PBKDF2_ITERATIONS);
  const { key, wrapped } = await newDataKey(wrapping);
  const profile: DeviceProfile = {
    version: 1,
    userId: input.userId,
    userName: input.userName,
    companyId: input.companyId,
    createdAt: new Date().toISOString(),
    scope: input.scope,
    maxDays: input.maxDays,
    salt: toBase64(salt),
    iterations: PBKDF2_ITERATIONS,
    wrappedKey: wrapped,
    failedTries: 0,
    lastSyncAt: null,
    downloadedAt: null,
    sizes: {},
  };
  await writeProfile(profile);
  setUnlocked(key, profile.userId);
  return profile;
}

export type UnlockResult =
  | { ok: true; profile: DeviceProfile; expired: boolean }
  | { ok: false; reason: "wrong"; triesLeft: number }
  | { ok: false; reason: "wiped" }
  | { ok: false; reason: "none" };

/** Days since the device last synced, or null if it never did. */
export function daysSinceSync(profile: DeviceProfile, now = Date.now()): number | null {
  const at = profile.lastSyncAt ?? profile.downloadedAt;
  if (!at) return null;
  return (now - Date.parse(at)) / 86_400_000;
}

export function syncOverdue(profile: DeviceProfile, now = Date.now()): boolean {
  const days = daysSinceSync(profile, now);
  return days !== null && days > profile.maxDays;
}

export async function unlockWithPin(pin: string, now = Date.now()): Promise<UnlockResult> {
  const profile = await readProfile();
  if (!profile) return { ok: false, reason: "none" };
  const wrapping = await deriveWrappingKey(pin, fromBase64(profile.salt), profile.iterations);
  let key: CryptoKey;
  try {
    key = await unwrapDataKey(wrapping, profile.wrappedKey);
  } catch {
    const tries = profile.failedTries + 1;
    if (tries >= MAX_PIN_TRIES) {
      await wipeDevice();
      return { ok: false, reason: "wiped" };
    }
    await writeProfile({ ...profile, failedTries: tries });
    return { ok: false, reason: "wrong", triesLeft: MAX_PIN_TRIES - tries };
  }
  let current: DeviceProfile = { ...profile, failedTries: 0 };
  const expired = syncOverdue(profile, now);
  if (expired) {
    await removeDownloads();
    current = { ...current, downloadedAt: null, sizes: {} };
  }
  await writeProfile(current);
  setUnlocked(key, profile.userId);
  return { ok: true, profile: current, expired };
}

async function clearPageCaches(): Promise<void> {
  if (typeof caches === "undefined") return;
  await Promise.all([caches.delete(PAGES_CACHE), caches.delete(STATIC_CACHE)]).catch(() => {});
}

async function removeDownloads(): Promise<void> {
  await Promise.all(
    (["school", "attendance", "exams"] as BundleName[]).map((name) => idbDelete("data", name)),
  );
}

/** Delete the downloaded School, register and score data; keep the queue. */
export async function wipeDownloads(): Promise<void> {
  if (!offlineSupported()) return;
  await removeDownloads();
  const profile = await readProfile();
  if (profile) await writeProfile({ ...profile, downloadedAt: null, sizes: {} });
  else notifyOfflineChanged();
}

/** Delete everything this device keeps for offline use. */
export async function wipeDevice(): Promise<void> {
  lockDevice();
  if (!offlineSupported()) return;
  await Promise.all([idbClear("meta"), idbClear("data"), idbClear("outbox")]);
  await clearPageCaches();
  notifyOfflineChanged();
}

/** Signing out: the downloads go and the device locks. Unsent changes stay
 *  for the same person; with none, the whole profile goes too. */
export async function signOutDevice(): Promise<void> {
  if (!offlineSupported()) return;
  const waiting = await idbCount("outbox").catch(() => 0);
  if (waiting > 0) {
    await wipeDownloads();
    lockDevice();
  } else {
    await wipeDevice();
  }
}
