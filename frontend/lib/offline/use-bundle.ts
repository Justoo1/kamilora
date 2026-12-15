"use client";

/** Read a downloaded bundle (decrypted) once the device is unlocked; re-read
 *  whenever offline data changes (a sync updates registers and sheets). */

import { useEffect, useState } from "react";
import type { BundleName } from "./device";
import { readEntry, type OutboxSummary } from "./outbox";
import { isUnlocked, onOfflineChanged } from "./session";
import { readBundle } from "./store";
import type { AttendanceBundle, ExamsBundle, RegisterChange, SchoolBundle, ScoresChange } from "./types";

type BundleOf<N extends BundleName> = N extends "school"
  ? SchoolBundle
  : N extends "attendance"
    ? AttendanceBundle
    : ExamsBundle;

export interface Loaded<T> {
  data: T | null;
  loading: boolean;
  error: string | null;
}

function useOfflineRead<T>(read: () => Promise<T | null>, deps: unknown[]): Loaded<T> {
  const [state, setState] = useState<Loaded<T>>({ data: null, loading: true, error: null });
  useEffect(() => {
    let live = true;
    const load = () => {
      if (!isUnlocked()) {
        setState({ data: null, loading: false, error: null });
        return;
      }
      read()
        .then((data) => live && setState({ data, loading: false, error: null }))
        .catch((err: unknown) =>
          live &&
          setState({
            data: null,
            loading: false,
            error: err instanceof Error ? err.message : "Couldn't read this device's offline data.",
          }),
        );
    };
    load();
    const off = onOfflineChanged(load);
    return () => {
      live = false;
      off();
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, deps);
  return state;
}

export function useOfflineBundle<N extends BundleName>(name: N): Loaded<BundleOf<N>> {
  return useOfflineRead(() => readBundle(name), [name]);
}

/** A queued change and its readable summary, or null when none is queued. */
export function useOutboxEntry<T extends RegisterChange | ScoresChange>(
  id: string | null,
): Loaded<{ summary: OutboxSummary; change: T }> {
  return useOfflineRead(() => (id ? readEntry<T>(id) : Promise.resolve(null)), [id]);
}
