"use client";

/**
 * The studies a substance is for: Odoo's `study_ids` on the substance form.
 *
 * Read mode lists them. Edit mode adds one by number or title and removes one
 * with its ×. The search is Substance Tracker's own (`/lookups/studies`), so a
 * Pharmacy user needs no Projects right. The Formulation Sheet in Documents
 * prints exactly these links, and the study's Test Substances tab lists them.
 */

import { useMemo, useState } from "react";
import Link from "next/link";
import { useQuery } from "@tanstack/react-query";
import { X } from "lucide-react";
import { queryKeys } from "@/lib/query-keys";
import { lookupStudies, type StudyLookup } from "@/lib/substance-tracker";

function studyLabel(study: StudyLookup | undefined): string {
  if (!study) return "…";
  return `${study.study_number ?? "Unnumbered"} · ${study.title}`;
}

export function StudyLinksField({
  inputId,
  value,
  onChange,
  readOnly = false,
}: {
  inputId: string;
  value: string[];
  onChange: (ids: string[]) => void;
  readOnly?: boolean;
}) {
  const [query, setQuery] = useState("");
  const [open, setOpen] = useState(false);
  const ids = useMemo(() => [...value].sort(), [value]);

  const named = useQuery({
    queryKey: queryKeys.substanceTracker.studyLookup({ ids }),
    queryFn: () => lookupStudies({ ids }),
    enabled: ids.length > 0,
    staleTime: 60_000,
  });
  const search = useQuery({
    queryKey: queryKeys.substanceTracker.studyLookup({ q: query.trim() }),
    queryFn: () => lookupStudies({ q: query.trim() }),
    enabled: !readOnly && open,
    staleTime: 30_000,
  });

  const byId = new Map((named.data ?? []).map((study) => [study.id, study]));
  const options = (search.data ?? []).filter((study) => !value.includes(study.id));

  return (
    <div className="space-y-2">
      {value.length === 0 ? (
        <p className="text-xs text-muted-foreground">No studies linked.</p>
      ) : (
        <ul className="flex flex-wrap gap-1.5" aria-label="Linked studies">
          {value.map((id) => (
            <li
              key={id}
              className="inline-flex items-center gap-1 rounded-full border border-border bg-muted/40 px-2.5 py-0.5 text-xs"
            >
              <Link href={`/study-radar/studies/${id}`} className="hover:underline">
                {studyLabel(byId.get(id))}
              </Link>
              {!readOnly && (
                <button
                  type="button"
                  aria-label={`Remove ${studyLabel(byId.get(id))}`}
                  className="text-muted-foreground hover:text-foreground"
                  onClick={() => onChange(value.filter((v) => v !== id))}
                >
                  <X className="h-3 w-3" />
                </button>
              )}
            </li>
          ))}
        </ul>
      )}

      {!readOnly && (
        <div className="relative">
          <input
            id={inputId}
            value={query}
            onChange={(e) => {
              setQuery(e.target.value);
              setOpen(true);
            }}
            onFocus={() => setOpen(true)}
            onBlur={() => setOpen(false)}
            placeholder="Add a study: number or title…"
            role="combobox"
            aria-expanded={open}
            aria-controls={`${inputId}-options`}
            autoComplete="off"
            className="h-9 w-full rounded-md border border-border bg-background px-3 text-sm"
          />
          {open && (
            <ul
              id={`${inputId}-options`}
              role="listbox"
              className="absolute z-20 mt-1 max-h-56 w-full overflow-auto rounded-md border border-border bg-popover py-1 shadow-md"
            >
              {search.isLoading ? (
                <li className="px-3 py-2 text-xs text-muted-foreground">Searching…</li>
              ) : options.length === 0 ? (
                <li className="px-3 py-2 text-xs text-muted-foreground">No studies found</li>
              ) : (
                options.map((study) => (
                  <li
                    key={study.id}
                    role="option"
                    aria-selected={false}
                    className="cursor-pointer px-3 py-2 text-sm hover:bg-accent/50"
                    // mousedown, not click: the input's blur would close the list first.
                    onMouseDown={(e) => {
                      e.preventDefault();
                      onChange([...value, study.id]);
                      setQuery("");
                      setOpen(false);
                    }}
                  >
                    {studyLabel(study)}
                  </li>
                ))
              )}
            </ul>
          )}
        </div>
      )}
    </div>
  );
}
