"use client";

/**
 * The changes on this device not sent yet: what each is, its state, when it
 * last changed, and what can be done with it. Registers and score sheets open
 * on their own offline pages, where a conflict or a changed class is settled.
 */

import { useEffect, useMemo, useState } from "react";
import Link from "next/link";
import { AlertTriangle, FileDown, Loader2, Trash2 } from "lucide-react";
import { ConfirmDialog } from "@/components/shared/ConfirmDialog";
import { SortHeader, ariaSort } from "@/components/shared/SortHeader";
import { Button } from "@/components/ui/button";
import { useSettings } from "@/context/settings-context";
import { sortRows, nextSort, type SortState } from "@/lib/list-sort";
import {
  discardEntry,
  NEEDS_ATTENTION,
  OUTBOX_STATE_LABELS,
  readEntry,
  type OutboxState,
  type OutboxSummary,
} from "@/lib/offline/outbox";
import { readBundle } from "@/lib/offline/store";
import type { ScoresChange } from "@/lib/offline/types";
import { cn } from "@/lib/utils";
import { exportLockedScores } from "./export-scores";
import { entryHref, entryTitle, KIND_LABELS } from "./format";
import { Banner, Section } from "./parts";

/** What the person reads under an entry, by state. */
const STATE_NOTES: Partial<Record<OutboxState, string>> = {
  conflict: "Someone else changed it first. Open it to choose what to keep.",
  roster_changed: "The class has changed. Open it to mark the students new to it.",
  waiting_network:
    "Your account sends changes only from the school's network. It will be sent when this device is next connected there.",
};

/** The reason the server gave, read from the (encrypted) entry. */
const SHOWS_REASON: ReadonlySet<OutboxState> = new Set(["refused", "locked"]);

function StateBadge({ state }: { state: OutboxState }) {
  const attention = NEEDS_ATTENTION.has(state);
  return (
    <span
      className={cn(
        "inline-flex max-w-full items-center gap-1 rounded-full px-2 py-0.5 text-xs font-medium",
        attention
          ? "bg-destructive/10 text-destructive"
          : state === "waiting_network"
            ? "bg-amber-100 text-amber-800 dark:bg-amber-900/40 dark:text-amber-300"
            : "bg-muted text-muted-foreground",
      )}
    >
      {attention && <AlertTriangle className="size-3 shrink-0" aria-hidden="true" />}
      <span className="truncate">{OUTBOX_STATE_LABELS[state]}</span>
      {attention && <span className="sr-only"> (needs your attention)</span>}
    </span>
  );
}

/** The server's reasons for the refused and locked entries, by id. */
function useReasons(entries: OutboxSummary[]): Record<string, string | null> {
  const key = entries
    .filter((e) => SHOWS_REASON.has(e.state))
    .map((e) => `${e.id}|${e.updatedAt}`)
    .join("\n");
  const [reasons, setReasons] = useState<Record<string, string | null>>({});
  useEffect(() => {
    if (!key) return;
    let live = true;
    const ids = key.split("\n").map((line) => line.split("|")[0]);
    void Promise.all(
      ids.map((id) =>
        readEntry<ScoresChange>(id)
          .then((read) => [id, read?.change.problem ?? null] as const)
          .catch(() => [id, null] as const),
      ),
    ).then((pairs) => {
      if (live) setReasons(Object.fromEntries(pairs));
    });
    return () => {
      live = false;
    };
  }, [key]);
  return reasons;
}

export function OutboxTable({ entries }: { entries: OutboxSummary[] }) {
  const { formatDate, formatDateTime } = useSettings();
  const [sort, setSort] = useState<SortState>({ sort: "", dir: "asc" });
  const [discarding, setDiscarding] = useState<OutboxSummary | null>(null);
  const [discardPending, setDiscardPending] = useState(false);
  const [discardError, setDiscardError] = useState<unknown>(null);
  const [exporting, setExporting] = useState<string | null>(null);
  const [exportError, setExportError] = useState<string | null>(null);
  const reasons = useReasons(entries);

  const rows = useMemo(
    () =>
      sortRows(entries, sort, {
        what: (e) => `${KIND_LABELS[e.kind]} ${entryTitle(e, (d) => d)}`,
        state: (e) => OUTBOX_STATE_LABELS[e.state],
        updated: (e) => e.updatedAt,
      }),
    [entries, sort],
  );
  const onSort = (field: string) => setSort((s) => nextSort(s, field));

  async function discard() {
    if (!discarding) return;
    setDiscardPending(true);
    setDiscardError(null);
    try {
      await discardEntry(discarding.id);
      setDiscarding(null);
    } catch (err) {
      setDiscardError(err instanceof Error ? err : new Error("Couldn't discard this change. Please try again."));
    } finally {
      setDiscardPending(false);
    }
  }

  async function exportScores(entry: OutboxSummary) {
    setExporting(entry.id);
    setExportError(null);
    try {
      const read = await readEntry<ScoresChange>(entry.id);
      if (!read) throw new Error("This change is no longer on the device.");
      const bundle = await readBundle("exams").catch(() => null);
      const sheet =
        bundle?.sheets.find(
          (s) => s.class_subject_id === read.change.classSubjectId && s.term.id === read.change.termId,
        ) ?? null;
      exportLockedScores(read.change, sheet);
    } catch (err) {
      setExportError(err instanceof Error ? err.message : "Couldn't export these scores. Please try again.");
    } finally {
      setExporting(null);
    }
  }

  const th = "px-3 py-2 text-left text-xs font-medium text-muted-foreground";

  return (
    <Section title={`Changes not sent yet (${entries.length.toLocaleString("en-US")})`} id="offline-queue">
      {exportError && (
        <div className="mb-3">
          <Banner tone="error" onDismiss={() => setExportError(null)}>
            {exportError}
          </Banner>
        </div>
      )}
      {entries.length === 0 ? (
        <p className="text-sm text-muted-foreground">Nothing is waiting to be sent.</p>
      ) : (
        <div className="-mx-4 overflow-x-auto sm:-mx-5">
          <table className="w-full min-w-[40rem] table-fixed text-sm">
            <thead className="border-b border-border">
              <tr>
                <th className={cn(th, "w-[45%] pl-4 sm:pl-5")} aria-sort={ariaSort("what", sort)}>
                  <SortHeader field="what" state={sort} onSort={onSort}>
                    What
                  </SortHeader>
                </th>
                <th className={cn(th, "w-[20%]")} aria-sort={ariaSort("state", sort)}>
                  <SortHeader field="state" state={sort} onSort={onSort}>
                    State
                  </SortHeader>
                </th>
                <th className={cn(th, "w-[17%]")} aria-sort={ariaSort("updated", sort)}>
                  <SortHeader field="updated" state={sort} onSort={onSort}>
                    Last change
                  </SortHeader>
                </th>
                <th className={cn(th, "pr-4 text-right sm:pr-5")}>
                  <span className="sr-only">Actions</span>
                </th>
              </tr>
            </thead>
            <tbody className="divide-y divide-border">
              {rows.map((entry) => {
                const title = entryTitle(entry, formatDate);
                const href = entryHref(entry);
                const reason = SHOWS_REASON.has(entry.state) ? reasons[entry.id] : null;
                const note = STATE_NOTES[entry.state];
                const attention = NEEDS_ATTENTION.has(entry.state);
                return (
                  <tr key={entry.id} className={cn(attention && "bg-destructive/[0.03]")}>
                    <td className="py-2.5 pl-4 pr-3 align-top sm:pl-5">
                      <div className="text-xs text-muted-foreground">{KIND_LABELS[entry.kind]}</div>
                      <div className="truncate font-medium text-foreground" title={title}>
                        {title}
                      </div>
                      {reason && <p className="mt-1 break-words text-xs text-destructive">{reason}</p>}
                      {note && <p className="mt-1 text-xs text-muted-foreground">{note}</p>}
                    </td>
                    <td className="px-3 py-2.5 align-top">
                      <StateBadge state={entry.state} />
                    </td>
                    <td className="px-3 py-2.5 align-top text-xs text-muted-foreground">
                      {formatDateTime(entry.updatedAt)}
                    </td>
                    <td className="py-2.5 pl-3 pr-4 align-top sm:pr-5">
                      <div className="flex flex-wrap justify-end gap-1.5">
                        {href && (
                          <Button asChild variant="outline" size="xs">
                            <Link href={href} aria-label={`Open ${KIND_LABELS[entry.kind].toLowerCase()} ${title}`}>
                              Open
                            </Link>
                          </Button>
                        )}
                        {entry.kind === "scores" && entry.state === "locked" && (
                          <Button
                            variant="outline"
                            size="xs"
                            onClick={() => void exportScores(entry)}
                            disabled={exporting === entry.id}
                            aria-label={`Export scores ${title}`}
                            title="Download these scores as an Excel file"
                          >
                            {exporting === entry.id ? (
                              <Loader2 className="size-3 animate-spin" aria-hidden="true" />
                            ) : (
                              <FileDown className="size-3" aria-hidden="true" />
                            )}
                            Export
                          </Button>
                        )}
                        <Button
                          variant="destructive"
                          size="xs"
                          onClick={() => {
                            setDiscardError(null);
                            setDiscarding(entry);
                          }}
                          aria-label={`Discard ${KIND_LABELS[entry.kind].toLowerCase()} ${title}`}
                        >
                          <Trash2 className="size-3" aria-hidden="true" />
                          Discard
                        </Button>
                      </div>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}

      <ConfirmDialog
        open={discarding !== null}
        title="Discard this change?"
        message={
          discarding
            ? `${KIND_LABELS[discarding.kind]}: ${entryTitle(discarding, formatDate)} will not be sent, and what was entered for it on this device is deleted.${
                discarding.kind === "scores" && discarding.state === "locked"
                  ? " Export it first if you want a copy."
                  : ""
              }`
            : ""
        }
        confirmLabel="Discard"
        destructive
        pending={discardPending}
        error={discardError}
        onConfirm={() => void discard()}
        onCancel={() => setDiscarding(null)}
      />
    </Section>
  );
}
