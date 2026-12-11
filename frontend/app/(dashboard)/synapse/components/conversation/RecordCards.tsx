"use client";

import { useMemo } from "react";
import Link from "next/link";
import { useQuery } from "@tanstack/react-query";

import { ExternalLink, FileQuestion, Lock } from "lucide-react";

import {
  type ChannelMessage,
  type RecordCard,
  type RecordRef,
  refKey,
  resolveRecords,
} from "@/lib/synapse";
import { queryKeys } from "@/lib/query-keys";

/**
 * Cards for every record linked from the loaded messages, resolved in ONE
 * request per window (D13) and cached by the set of references. Each viewer
 * gets their own answer: the API checks the record's own permissions (D9).
 */
export function useRecordCards(messages: ChannelMessage[]): Map<string, RecordCard> {
  const refs = useMemo(() => {
    const seen = new Map<string, RecordRef>();
    for (const m of messages) for (const r of m.record_refs ?? []) seen.set(refKey(r), r);
    return [...seen.values()].slice(0, 50);
  }, [messages]);
  const keys = useMemo(() => refs.map(refKey).sort(), [refs]);
  const { data } = useQuery({
    queryKey: queryKeys.synapse.records(keys),
    queryFn: () => resolveRecords(refs),
    enabled: refs.length > 0,
    staleTime: 30 * 1000,
    placeholderData: (prev) => prev,
  });
  return useMemo(() => new Map((data ?? []).map((c) => [refKey(c), c])), [data]);
}

function Card({ card }: { card: RecordCard | undefined }) {
  if (!card) {
    return <div className="h-12 w-64 animate-pulse rounded-lg border border-border bg-muted/40" />;
  }
  if (!card.found) {
    return (
      <div className="flex w-64 items-center gap-2 rounded-lg border border-dashed border-border px-3 py-2 text-xs text-muted-foreground">
        <FileQuestion className="size-4 shrink-0" /> Record not found
      </div>
    );
  }
  if (!card.accessible) {
    return (
      <div
        className="flex w-64 items-center gap-2 rounded-lg border border-border bg-muted/30 px-3 py-2 text-xs text-muted-foreground"
        title="You don't have access to this record."
      >
        <Lock className="size-4 shrink-0" /> Restricted record
      </div>
    );
  }
  const body = (
    <>
      <div className="flex items-center gap-2">
        <span className="truncate text-[10px] font-medium uppercase tracking-wide text-muted-foreground">
          {card.label}
        </span>
        {card.status && (
          <span className="ml-auto shrink-0 rounded-full bg-muted px-2 py-0.5 text-[10px] font-medium text-foreground">
            {card.status}
          </span>
        )}
      </div>
      <p className="flex items-center gap-1 truncate text-sm font-medium text-foreground" title={card.title ?? undefined}>
        <span className="truncate">{card.title}</span>
        {card.href && <ExternalLink className="size-3 shrink-0 text-muted-foreground" />}
      </p>
      {card.subtitle && (
        <p className="truncate text-xs text-muted-foreground" title={card.subtitle}>
          {card.subtitle}
        </p>
      )}
    </>
  );
  const cls =
    "block w-72 max-w-full rounded-lg border border-border bg-background px-3 py-2 text-left";
  return card.href ? (
    <Link href={card.href} className={`${cls} hover:border-primary/40 hover:bg-muted/40`}>
      {body}
    </Link>
  ) : (
    <div className={cls}>{body}</div>
  );
}

export function RecordCardList({
  refs,
  cards,
}: {
  refs: RecordRef[];
  cards: Map<string, RecordCard>;
}) {
  if (!refs.length) return null;
  return (
    <div className="mt-1.5 flex flex-col gap-1.5">
      {refs.map((r) => (
        <Card key={refKey(r)} card={cards.get(refKey(r))} />
      ))}
    </div>
  );
}
