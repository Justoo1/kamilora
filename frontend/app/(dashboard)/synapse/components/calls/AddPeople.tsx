"use client";

import { useEffect, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Search, X } from "lucide-react";

import { formErrorFrom } from "@/lib/api-errors";
import { queryKeys } from "@/lib/query-keys";
import { toast } from "@/lib/toast";
import { MAX_CALL_PEOPLE, callCandidates, inviteToCall, type CallCandidate } from "@/lib/voice-calls";

/** Add people to a call you're on (owner, 2026-12-02): anyone online in Kamilora and not on another call. */
export function AddPeople({
  callId,
  onCall,
  room,
  video,
  onClose,
}: {
  callId: string;
  /** Who is on the call or being rung for it. */
  onCall: string[];
  /** How many more people the call can take. */
  room: number;
  video: boolean;
  onClose: () => void;
}) {
  const qc = useQueryClient();
  const [q, setQ] = useState("");
  const [search, setSearch] = useState("");
  const [busy, setBusy] = useState<string | null>(null);

  useEffect(() => {
    const t = window.setTimeout(() => setSearch(q.trim()), 250);
    return () => window.clearTimeout(t);
  }, [q]);

  // Who is online or on a call changes by the second: always fresh.
  const { data, isError } = useQuery({
    queryKey: queryKeys.synapse.callCandidates(search),
    queryFn: () => callCandidates(search),
    staleTime: 0,
  });
  const rows: CallCandidate[] | null = isError ? [] : (data ?? null);

  const add = async (p: CallCandidate) => {
    setBusy(p.id);
    try {
      await inviteToCall(callId, [p.id], video);
      toast(`Ringing ${p.name}…`);
    } catch (e) {
      toast(formErrorFrom(e, "They couldn't be added.") ?? "They couldn't be added.");
    } finally {
      setBusy(null);
      void qc.invalidateQueries({ queryKey: queryKeys.synapse.callCandidates(search) });
    }
  };

  return (
    <div role="dialog" aria-label="Add people to the call"
      className="absolute bottom-full right-0 z-10 mb-2 w-72 rounded-lg border border-border bg-card p-2 text-sm text-foreground shadow-lg">
      <div className="mb-2 flex items-center gap-2">
        <div className="flex min-w-0 flex-1 items-center gap-1 rounded-md border border-border px-2">
          <Search className="size-3.5 shrink-0 text-muted-foreground" />
          <input autoFocus value={q} onChange={(e) => setQ(e.target.value)} placeholder="Find a person" maxLength={100}
            aria-label="Find a person" className="h-8 min-w-0 flex-1 bg-transparent text-sm outline-none" />
        </div>
        <button type="button" className="text-muted-foreground" aria-label="Close" title="Close" onClick={onClose}>
          <X className="size-4" />
        </button>
      </div>
      <p className="mb-1 text-xs text-muted-foreground">
        {room > 0
          ? `Room for ${room} more (up to ${MAX_CALL_PEOPLE} people on a call).`
          : `The call is full (${MAX_CALL_PEOPLE} people).`}
      </p>
      <ul className="max-h-64 overflow-y-auto">
        {rows === null ? <li className="px-1 py-2 text-xs text-muted-foreground">Loading…</li> : null}
        {rows?.length === 0 ? <li className="px-1 py-2 text-xs text-muted-foreground">Nobody found.</li> : null}
        {rows?.map((p) => {
          const here = onCall.includes(p.id);
          const why = here ? "on this call" : !p.online ? "not online" : p.busy ? "on another call" : null;
          return (
            <li key={p.id} className="flex items-center gap-2 rounded px-1 py-1 hover:bg-muted/50">
              <span className={`size-2 shrink-0 rounded-full ${p.online ? "bg-emerald-500" : "bg-muted-foreground/40"}`} />
              <span className="min-w-0 flex-1 truncate">{p.name}</span>
              {why ? (
                <span className="shrink-0 text-xs text-muted-foreground">{why}</span>
              ) : (
                <button type="button" disabled={room <= 0 || busy !== null} onClick={() => void add(p)}
                  className="shrink-0 rounded-md border border-border px-2 py-0.5 text-xs font-medium hover:bg-muted disabled:opacity-50">
                  {busy === p.id ? "Adding…" : "Add"}
                </button>
              )}
            </li>
          );
        })}
      </ul>
    </div>
  );
}
