"use client";

/**
 * How many score changes each queued sheet holds. The summaries (readable
 * without the PIN) say which sheets have changes waiting and in what state;
 * the count is inside the encrypted entry, so it is read once the device is
 * unlocked, and again whenever an entry changes.
 */

import { useEffect, useState } from "react";
import { readEntry, type OutboxSummary } from "@/lib/offline/outbox";
import type { ScoresChange } from "@/lib/offline/types";

export function useQueuedCounts(summaries: OutboxSummary[]): Record<string, number> {
  const scores = summaries.filter((e) => e.kind === "scores");
  const stamp = scores.map((e) => `${e.id}@${e.updatedAt}`).join("|");
  const [counts, setCounts] = useState<{ stamp: string; counts: Record<string, number> }>({
    stamp: "",
    counts: {},
  });

  useEffect(() => {
    if (!stamp) return;
    let live = true;
    const ids = stamp.split("|").map((part) => part.slice(0, part.lastIndexOf("@")));
    Promise.all(
      ids.map((id) =>
        readEntry<ScoresChange>(id)
          .then((entry) => [id, entry ? Object.keys(entry.change.cells).length : 0] as const)
          .catch(() => [id, 0] as const),
      ),
    ).then((pairs) => {
      if (live) setCounts({ stamp, counts: Object.fromEntries(pairs) });
    });
    return () => {
      live = false;
    };
  }, [stamp]);

  return stamp ? counts.counts : {};
}
