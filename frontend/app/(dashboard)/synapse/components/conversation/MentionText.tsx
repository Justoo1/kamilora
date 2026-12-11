"use client";

import type { UserMini } from "@/lib/synapse";

/** Message text with "@Full Name" for each mentioned person highlighted (D15).
 *  Plain text otherwise — never interpreted as markup. */
export function MentionText({ body, mentions }: { body: string; mentions: UserMini[] }) {
  const names = mentions
    .map((m) => m.full_name || m.email)
    .filter((n): n is string => !!n)
    .sort((a, b) => b.length - a.length);
  if (!names.length) return <>{body}</>;
  const escaped = names.map((n) => n.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"));
  const parts = body.split(new RegExp(`(@(?:${escaped.join("|")}))`, "g"));
  return (
    <>
      {parts.map((part, i) =>
        part.startsWith("@") && names.includes(part.slice(1)) ? (
          <span key={i} className="rounded bg-primary/10 px-0.5 font-medium text-primary">
            {part}
          </span>
        ) : (
          <span key={i}>{part}</span>
        ),
      )}
    </>
  );
}
