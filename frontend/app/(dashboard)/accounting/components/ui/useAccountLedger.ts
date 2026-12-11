"use client";

import { useEffect, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import {
  fetchAllJournalEntries,
  fetchJournals,
  getPartner,
  buildAccountLedger,
  type AccountLedger,
} from "@/lib/accounting";

interface State {
  ledger: AccountLedger | null;
  partnerNames: Map<string, string>;
  loading: boolean;
  error: string | null;
}

export function useAccountLedger(accountId: string | null): State {
  const [partnerNames, setPartnerNames] = useState<Map<string, string>>(new Map());

  const { data: ledger = null, isLoading: loading, error: queryError } = useQuery({
    queryKey: ["accounting", "account-ledger", accountId],
    queryFn: async () => {
      const [entries, journals] = await Promise.all([
        fetchAllJournalEntries(),
        fetchJournals(),
      ]);
      const journalsById = new Map(journals.map((j) => [j.id, j.name]));
      return buildAccountLedger(entries, accountId!, journalsById);
    },
    enabled: !!accountId,
    staleTime: 60_000,
  });

  // Resolve partner names for visible lines (best-effort side effect).
  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect
    if (!ledger) { setPartnerNames(new Map()); return; }
    const ids = new Set(
      ledger.lines.map((l) => l.partnerId).filter((id): id is string => !!id),
    );
    if (ids.size === 0) { setPartnerNames(new Map()); return; }
    let cancelled = false;
    Promise.allSettled(
      Array.from(ids).map((id) => getPartner(id).then((p) => [id, p.name] as const)),
    ).then((results) => {
      if (cancelled) return;
      const map = new Map<string, string>();
      for (const r of results) if (r.status === "fulfilled") map.set(r.value[0], r.value[1]);
      setPartnerNames(map);
    });
    return () => { cancelled = true; };
  }, [ledger]);

  return {
    ledger,
    partnerNames,
    loading,
    error: queryError instanceof Error ? queryError.message : queryError ? "Failed to load journal items" : null,
  };
}
