"use client";

import Link from "next/link";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { BellRing, CheckCircle2, MessageSquare } from "lucide-react";

import { getDigest, updateAssistantPreferences } from "@/lib/ai-assistant";
import { queryKeys } from "@/lib/query-keys";
import { toast } from "@/lib/toast";

import { cn } from "@/lib/utils";

/**
 * "Needs your attention today" — counts from the registers this user can
 * open (overdue deviations, expiring substances, their own overdue
 * activities…), each linking to its register and, where it helps, offering a
 * question to ask the assistant. The user can have it emailed each morning.
 * Counts are read live (cached five minutes), never written by the model.
 */
export function DigestPanel({
  onAsk,
  compact = false,
}: {
  onAsk: (question: string) => void;
  compact?: boolean;
}) {
  const qc = useQueryClient();
  const { data: digest, isLoading } = useQuery({
    queryKey: queryKeys.aiAssistant.digest(),
    queryFn: getDigest,
    staleTime: 5 * 60 * 1000,
  });

  const { mutate: setEmail, isPending: savingEmail } = useMutation({
    mutationFn: (on: boolean) => updateAssistantPreferences({ daily_digest: on }),
    onSuccess: (prefs) => {
      qc.invalidateQueries({ queryKey: queryKeys.aiAssistant.digest() });
      toast(prefs.daily_digest ? "Morning email switched on" : "Morning email switched off");
    },
  });

  if (isLoading) {
    return (
      <div className="flex flex-col gap-2 animate-pulse" aria-label="Loading">
        <div className="h-3 w-40 rounded bg-muted" />
        <div className="h-8 rounded-lg bg-muted" />
        <div className="h-8 rounded-lg bg-muted" />
      </div>
    );
  }
  if (!digest) return null;

  return (
    <section
      aria-label="Needs your attention today"
      className="rounded-xl border border-border bg-card"
    >
      <div className="flex items-center gap-2 border-b border-border bg-muted/20 px-3 py-2 rounded-t-xl">
        <BellRing className="size-3.5 text-primary" aria-hidden />
        <h2 className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">
          Needs your attention today
        </h2>
      </div>
      {digest.items.length === 0 ? (
        <p className="flex items-center gap-2 px-3 py-3 text-xs text-muted-foreground">
          <CheckCircle2 className="size-4 text-emerald-600" aria-hidden />
          Nothing overdue or due soon in the areas you can open.
        </p>
      ) : (
        <ul className="divide-y divide-border">
          {digest.items.map((item) => (
            <li key={item.key} className="flex items-center gap-2 px-3 py-2">
              <span className="min-w-8 rounded-md bg-primary/10 px-1.5 py-0.5 text-center font-mono text-xs font-semibold tabular-nums text-primary">
                {item.count}
              </span>
              {item.link ? (
                <Link
                  href={item.link}
                  title={item.label}
                  className="min-w-0 flex-1 truncate text-sm text-foreground hover:text-primary hover:underline"
                >
                  {item.label}
                </Link>
              ) : (
                <span title={item.label} className="min-w-0 flex-1 truncate text-sm text-foreground">
                  {item.label}
                </span>
              )}
              {item.ask && (
                <button
                  type="button"
                  onClick={() => onAsk(item.ask!)}
                  aria-label={`Ask the assistant: ${item.ask}`}
                  title={item.ask}
                  className={cn(
                    "flex shrink-0 items-center gap-1 rounded-md px-2 py-1 text-xs text-muted-foreground hover:bg-primary/10 hover:text-primary transition-colors",
                  )}
                >
                  <MessageSquare className="size-3.5" aria-hidden />
                  {!compact && "Ask"}
                </button>
              )}
            </li>
          ))}
        </ul>
      )}
      <div className="border-t border-border px-3 py-2">
        <label
          className={cn(
            "flex items-center gap-2 text-xs text-muted-foreground",
            digest.email_available ? "cursor-pointer" : "cursor-not-allowed opacity-60",
          )}
        >
          <input
            type="checkbox"
            checked={digest.daily_digest_email}
            disabled={savingEmail || !digest.email_available}
            onChange={(e) => setEmail(e.target.checked)}
            className="size-3.5 accent-primary"
          />
          Email me this each morning
        </label>
        {!digest.email_available && (
          <p className="mt-1 text-[11px] text-muted-foreground">
            Your company has these emails switched off (Settings → Technical → Email
            Configuration).
          </p>
        )}
      </div>
    </section>
  );
}
