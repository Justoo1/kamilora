"use client";

import { useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Search, X } from "lucide-react";

import { listCompanyUsers, type UserOption } from "@/lib/calendar";
import { queryKeys } from "@/lib/query-keys";
import { cn } from "@/lib/utils";

function displayName(user: UserOption): string {
  return user.full_name?.trim() || user.email;
}

export function AttendeePicker({
  selectedUserIds,
  onChange,
  organizerId,
  allowedUserIds,
  placeholder = "Add attendees…",
  ariaLabel = "Add attendees",
  maxSelected,
}: {
  selectedUserIds: string[];
  onChange: (ids: string[]) => void;
  /** The organizer can't be removed from the attendee list. */
  organizerId?: string | null;
  /** Restrict the dropdown's candidate pool to these user ids — e.g.
   * Facility's skill × species competency pre-filter. `null`/`undefined`
   * (the default) offers every company user, unchanged from before this prop
   * existed. Already-selected users always keep showing as chips even if
   * they fall outside this set (e.g. the task type just changed) — the
   * gate that actually blocks submission runs server-side regardless. */
  allowedUserIds?: string[] | null;
  placeholder?: string;
  ariaLabel?: string;
  /** No more can be added once this many are picked. */
  maxSelected?: number;
}) {
  const [search, setSearch] = useState("");
  const [open, setOpen] = useState(false);

  const { data } = useQuery({
    queryKey: queryKeys.users.directory(),
    queryFn: () => listCompanyUsers(),
    staleTime: 5 * 60 * 1000,
  });

  const users = useMemo(() => data ?? [], [data]);
  const selectedSet = useMemo(() => new Set(selectedUserIds), [selectedUserIds]);

  // Narrows what can be newly added, not what's already selected — see the
  // `allowedUserIds` doc comment above.
  const selectableUsers = useMemo(
    () => (allowedUserIds ? users.filter((u) => allowedUserIds.includes(u.id)) : users),
    [users, allowedUserIds],
  );

  const filtered = useMemo(() => {
    const q = search.trim().toLowerCase();
    const pool = q
      ? selectableUsers.filter(
          (u) =>
            displayName(u).toLowerCase().includes(q) ||
            u.email.toLowerCase().includes(q),
        )
      : selectableUsers;
    return pool.slice(0, 30);
  }, [selectableUsers, search]);

  function toggle(userId: string) {
    if (selectedSet.has(userId)) {
      if (userId === organizerId) return; // organizer is always included
      onChange(selectedUserIds.filter((id) => id !== userId));
    } else if (maxSelected === undefined || selectedUserIds.length < maxSelected) {
      onChange([...selectedUserIds, userId]);
    }
  }

  const selectedUsers = users.filter((u) => selectedSet.has(u.id));

  return (
    <div className="flex flex-col gap-2">
      {selectedUsers.length > 0 && (
        <div className="flex flex-wrap gap-1.5">
          {selectedUsers.map((u) => (
            <span
              key={u.id}
              className="flex items-center gap-1 rounded-full border border-border bg-muted/40 px-2 py-0.5 text-xs text-foreground"
            >
              <span className="max-w-[12rem] truncate" title={displayName(u)}>
                {displayName(u)}
              </span>
              {u.id !== organizerId && (
                <button
                  type="button"
                  onClick={() => toggle(u.id)}
                  aria-label={`Remove ${displayName(u)}`}
                  title={`Remove ${displayName(u)}`}
                  className="text-muted-foreground hover:text-foreground"
                >
                  <X className="size-3" />
                </button>
              )}
            </span>
          ))}
        </div>
      )}

      <div className="relative">
        <Search className="absolute left-2.5 top-1/2 -translate-y-1/2 size-3.5 text-muted-foreground" />
        <input
          type="text"
          value={search}
          onChange={(e) => {
            setSearch(e.target.value);
            setOpen(true);
          }}
          onFocus={() => setOpen(true)}
          onBlur={() => setTimeout(() => setOpen(false), 150)}
          onKeyDown={(e) => {
            // Escape closes this list only. Without stopPropagation it also
            // reaches the shared Modal's window listener and closes the whole
            // event form, losing what was typed (CAL-BUG-06 / CB-22).
            if (e.key === "Escape" && open && filtered.length > 0) {
              e.stopPropagation();
              setOpen(false);
            }
          }}
          maxLength={100}
          aria-label={ariaLabel}
          placeholder={placeholder}
          className="w-full rounded-lg border border-border bg-background pl-8 pr-3 py-1.5 text-xs text-foreground placeholder:text-muted-foreground focus:outline-none focus:ring-1 focus:ring-primary"
        />
        {open && filtered.length > 0 && (
          <div className="absolute z-20 mt-1 w-full max-h-56 overflow-auto rounded-lg border border-border bg-popover shadow-lg">
            {filtered.map((u) => {
              const checked = selectedSet.has(u.id);
              return (
                <button
                  key={u.id}
                  type="button"
                  onMouseDown={(e) => e.preventDefault()}
                  onClick={() => toggle(u.id)}
                  className={cn(
                    "flex w-full items-center gap-2 px-3 py-1.5 text-left text-xs hover:bg-muted/50 transition-colors",
                    checked && "bg-primary/5",
                  )}
                >
                  <span
                    className={cn(
                      "flex size-3.5 shrink-0 items-center justify-center rounded border",
                      checked
                        ? "border-primary bg-primary"
                        : "border-border bg-background",
                    )}
                  >
                    {checked && (
                      <span className="size-1.5 rounded-sm bg-primary-foreground" />
                    )}
                  </span>
                  <span className="flex min-w-0 flex-col">
                    <span className="truncate text-foreground" title={displayName(u)}>
                      {displayName(u)}
                    </span>
                    <span className="truncate text-[11px] text-muted-foreground" title={u.email}>
                      {u.email}
                    </span>
                  </span>
                </button>
              );
            })}
          </div>
        )}
      </div>
    </div>
  );
}
