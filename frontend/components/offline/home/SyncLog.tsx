"use client";

import { useEffect, useState } from "react";
import { useSettings } from "@/context/settings-context";
import { isUnlocked, onOfflineChanged } from "@/lib/offline/session";
import { readLog } from "@/lib/offline/store";
import type { SyncLogEntry } from "@/lib/offline/types";
import { Banner, Section } from "./parts";

/** What this device sent and downloaded, newest first (encrypted: needs the PIN). */
export function SyncLog() {
  const { formatDate, formatDateTime } = useSettings();
  const [entries, setEntries] = useState<SyncLogEntry[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let live = true;
    const load = () => {
      if (!isUnlocked()) return;
      readLog()
        .then((log) => {
          if (!live) return;
          setEntries(log);
          setError(null);
        })
        .catch(() => {
          if (live) setError("Couldn't read this device's sync log.");
        });
    };
    load();
    const off = onOfflineChanged(load);
    return () => {
      live = false;
      off();
    };
  }, []);

  return (
    <Section title="Sync log" id="offline-log">
      {error && <Banner tone="error">{error}</Banner>}
      {!error && entries === null && <p className="text-sm text-muted-foreground">Reading the log…</p>}
      {entries && entries.length === 0 && (
        <p className="text-sm text-muted-foreground">Nothing has been sent or downloaded on this device yet.</p>
      )}
      {entries && entries.length > 0 && (
        <ol className="divide-y divide-border" aria-label="Sync log, newest first">
          {entries.map((entry, i) => (
            <li key={`${entry.at}-${i}`} className="py-2.5 first:pt-0 last:pb-0">
              <div className="flex flex-wrap items-baseline gap-x-3 gap-y-0.5">
                <span className="text-xs tabular-nums text-muted-foreground">{formatDateTime(entry.at)}</span>
                <span className="min-w-0 truncate text-sm font-medium text-foreground" title={entry.title}>
                  {entry.title}
                </span>
                {entry.date && <span className="text-xs text-muted-foreground">{formatDate(entry.date)}</span>}
              </div>
              <p className="text-sm text-foreground">{entry.text}</p>
              {entry.details.length > 0 && (
                <ul className="mt-0.5 list-disc pl-5 text-xs text-muted-foreground">
                  {entry.details.map((d, j) => (
                    <li key={j}>{d}</li>
                  ))}
                </ul>
              )}
            </li>
          ))}
        </ol>
      )}
    </Section>
  );
}
