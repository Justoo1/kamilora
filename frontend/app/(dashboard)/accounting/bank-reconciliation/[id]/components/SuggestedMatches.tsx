"use client";

import { useState } from "react";

import { Loader2, Sparkles } from "lucide-react";

import type { BankMatchSuggestion } from "@/lib/accounting";
import { useSettings } from "@/context/settings-context";

import { Money } from "../../../components/ui/Money";

/**
 * "Likely matches" for the selected bank line: the outstanding entries that
 * best fit it, each with the reasons (same amount, days apart, same partner,
 * the memo names the invoice). Nothing is matched until the person clicks
 * Match — the ordinary reconcile call. Only an exact-amount entry can be
 * matched from here; anything else needs the entry list below (and perhaps a
 * write-off).
 */
export function SuggestedMatches({
  suggestions,
  loading,
  onMatch,
}: {
  suggestions: BankMatchSuggestion[];
  loading: boolean;
  onMatch: (moveLineId: string) => Promise<void>;
}) {
  const { formatDate } = useSettings();
  const [matching, setMatching] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  return (
    <section
      aria-label="Likely matches"
      className="border-b border-border bg-primary/5 px-4 py-3"
    >
      <h3 className="mb-2 flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wide text-muted-foreground">
        <Sparkles className="size-3.5 text-primary" aria-hidden />
        Likely matches
      </h3>
      {loading ? (
        <div className="h-10 animate-pulse rounded-lg bg-muted" aria-label="Loading" />
      ) : suggestions.length === 0 ? (
        <p className="text-xs text-muted-foreground">
          No likely match — choose from the entries below.
        </p>
      ) : (
        <ul className="flex flex-col gap-1.5">
          {suggestions.map((s) => (
            <li
              key={s.move_line_id}
              className="flex items-start gap-2 rounded-lg border border-border bg-card px-3 py-2"
            >
              <div className="min-w-0 flex-1">
                <div className="flex items-baseline gap-2">
                  <span className="truncate text-xs font-medium text-foreground" title={s.move_ref}>
                    {s.move_ref || "—"}
                  </span>
                  <span className="text-[11px] text-muted-foreground">
                    {s.date ? formatDate(s.date) : ""}
                  </span>
                  <span className="ml-auto text-xs tabular-nums">
                    <Money value={Number(s.net_amount)} />
                  </span>
                </div>
                {s.partner_name && (
                  <p className="truncate text-[11px] text-muted-foreground" title={s.partner_name}>
                    {s.partner_name}
                  </p>
                )}
                <p className="mt-0.5 text-[11px] text-muted-foreground">{s.reasons.join(" · ")}</p>
              </div>
              {s.exact_amount ? (
                <button
                  type="button"
                  disabled={matching !== null}
                  onClick={async () => {
                    setMatching(s.move_line_id);
                    setError(null);
                    try {
                      await onMatch(s.move_line_id);
                    } catch (err) {
                      setError(err instanceof Error ? err.message : "Could not match.");
                    } finally {
                      setMatching(null);
                    }
                  }}
                  className="flex shrink-0 items-center gap-1 rounded-md bg-primary px-2 py-1 text-[11px] font-medium text-primary-foreground hover:bg-primary/90 disabled:opacity-60 transition-colors"
                >
                  {matching === s.move_line_id && <Loader2 className="size-3 animate-spin" />}
                  Match
                </button>
              ) : (
                <span
                  className="shrink-0 text-[10px] text-muted-foreground"
                  title="The amount differs — select it below to match with a write-off."
                >
                  Amount differs
                </span>
              )}
            </li>
          ))}
        </ul>
      )}
      {error && <p className="mt-2 text-xs text-destructive">{error}</p>}
    </section>
  );
}
