"use client";

import { useEffect, useRef, useState } from "react";

import { ChevronDown, Loader2, X } from "lucide-react";

import { type UserMini, listDirectory } from "@/lib/synapse";

import { UserAvatar } from "@/components/shared/UserAvatar";

import { cn } from "@/lib/utils";

export interface PersonRef {
  id: string;
  name: string;
}

/**
 * Pick one person to filter by. Searches the company directory on the server
 * (debounced), so it works however many people the company has; "You" is
 * always offered first, since the directory leaves the caller out.
 */
export function PersonFilter({
  value,
  onChange,
  me,
}: {
  value: PersonRef | null;
  onChange: (person: PersonRef | null) => void;
  me: PersonRef | null;
}) {
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState("");
  const [results, setResults] = useState<UserMini[]>([]);
  const [loading, setLoading] = useState(false);
  const [active, setActive] = useState(0);
  const boxRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    if (!open) return;
    let cancelled = false;
    const t = setTimeout(() => {
      setLoading(true);
      listDirectory(query.trim() || undefined)
        .then((users) => !cancelled && setResults(users.slice(0, 20)))
        .catch(() => !cancelled && setResults([]))
        .finally(() => !cancelled && setLoading(false));
    }, 250);
    return () => {
      cancelled = true;
      clearTimeout(t);
    };
  }, [open, query]);

  useEffect(() => {
    if (!open) return;
    const onDown = (e: MouseEvent) => {
      if (boxRef.current && !boxRef.current.contains(e.target as Node)) setOpen(false);
    };
    document.addEventListener("mousedown", onDown);
    return () => document.removeEventListener("mousedown", onDown);
  }, [open]);

  const q = query.trim().toLowerCase();
  const options: PersonRef[] = [
    ...(me && (!q || "you".includes(q) || me.name.toLowerCase().includes(q))
      ? [{ id: me.id, name: "You" }]
      : []),
    ...results.map((u) => ({ id: u.id, name: u.full_name || u.email || "Unknown" })),
  ];
  const users = new Map(results.map((u) => [u.id, u]));

  const pick = (p: PersonRef) => {
    onChange(p);
    setOpen(false);
    setQuery("");
  };

  return (
    <div ref={boxRef} className="relative w-full shrink-0 sm:w-52">
      <div className="flex h-8 items-center rounded-lg border border-border bg-card focus-within:ring-1 focus-within:ring-primary">
        <input
          type="text"
          value={open ? query : (value?.name ?? "")}
          placeholder="Anyone"
          maxLength={100}
          aria-label="From person"
          title={value ? `From ${value.name}` : "From anyone"}
          onFocus={() => {
            setOpen(true);
            setActive(0);
          }}
          onChange={(e) => {
            setQuery(e.target.value);
            setActive(0);
            setOpen(true);
          }}
          onKeyDown={(e) => {
            if (!open) return;
            if (e.key === "ArrowDown" || e.key === "ArrowUp") {
              e.preventDefault();
              const step = e.key === "ArrowDown" ? 1 : -1;
              setActive((i) => (options.length ? (i + step + options.length) % options.length : 0));
            } else if (e.key === "Enter") {
              e.preventDefault();
              if (options[active]) pick(options[active]);
            } else if (e.key === "Escape") {
              // Close the list, not the page around it (CB-22).
              e.preventDefault();
              e.stopPropagation();
              setOpen(false);
              setQuery("");
            }
          }}
          className="min-w-0 flex-1 truncate bg-transparent px-2.5 text-xs text-foreground placeholder:text-muted-foreground focus:outline-none"
        />
        {value ? (
          <button
            type="button"
            onClick={() => onChange(null)}
            className="px-2 text-muted-foreground hover:text-foreground"
            aria-label="Clear person filter"
            title="Clear person filter"
          >
            <X className="size-3.5" />
          </button>
        ) : (
          <ChevronDown className="mr-2 size-3.5 text-muted-foreground" aria-hidden="true" />
        )}
      </div>
      {open && (
        <ul
          role="listbox"
          aria-label="People"
          className="absolute left-0 top-full z-30 mt-1 max-h-64 w-full overflow-y-auto rounded-lg border border-border bg-card py-1 shadow-lg"
        >
          {loading && options.length === 0 ? (
            <li className="flex justify-center py-3 text-muted-foreground">
              <Loader2 className="size-4 animate-spin" />
            </li>
          ) : options.length === 0 ? (
            <li className="px-3 py-2 text-xs text-muted-foreground">No one matches.</li>
          ) : (
            options.map((p, i) => (
              <li key={p.id} role="option" aria-selected={i === active}>
                <button
                  type="button"
                  onMouseDown={(e) => e.preventDefault()}
                  onClick={() => pick(p)}
                  className={cn(
                    "flex w-full items-center gap-2 px-3 py-1.5 text-left text-xs",
                    i === active ? "bg-muted" : "hover:bg-muted/60",
                  )}
                >
                  <UserAvatar user={users.get(p.id) ?? null} size="sm" />
                  <span className="truncate text-foreground">{p.name}</span>
                </button>
              </li>
            ))
          )}
        </ul>
      )}
    </div>
  );
}
