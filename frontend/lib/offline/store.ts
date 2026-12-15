/** The encrypted records: downloaded bundles and the sync log. */

import { seal, unseal, type Sealed } from "./crypto";
import { idbGet, idbPut } from "./db";
import type { BundleName } from "./device";
import { notifyOfflineChanged, requireKey } from "./session";
import type { AttendanceBundle, ExamsBundle, SchoolBundle, SyncLogEntry } from "./types";

export const LOG_LIMIT = 40;

type BundleOf<N extends BundleName> = N extends "school"
  ? SchoolBundle
  : N extends "attendance"
    ? AttendanceBundle
    : ExamsBundle;

/** Store a bundle; returns its stored size in bytes. */
export async function saveBundle<N extends BundleName>(name: N, value: BundleOf<N>): Promise<number> {
  const sealed = await seal(requireKey(), value);
  await idbPut("data", sealed, name);
  notifyOfflineChanged();
  return sealed.ct.length + sealed.iv.length;
}

export async function readBundle<N extends BundleName>(name: N): Promise<BundleOf<N> | null> {
  const sealed = await idbGet<Sealed>("data", name);
  if (!sealed) return null;
  return unseal<BundleOf<N>>(requireKey(), sealed);
}

export async function readLog(): Promise<SyncLogEntry[]> {
  const sealed = await idbGet<Sealed>("data", "log");
  if (!sealed) return [];
  return unseal<SyncLogEntry[]>(requireKey(), sealed);
}

export async function appendLog(entries: SyncLogEntry[]): Promise<void> {
  if (!entries.length) return;
  const log = [...entries.slice().reverse(), ...(await readLog())].slice(0, LOG_LIMIT);
  await idbPut("data", await seal(requireKey(), log), "log");
  notifyOfflineChanged();
}
