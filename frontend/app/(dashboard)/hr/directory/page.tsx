"use client";

import { PermissionGate } from "@/components/shared/PermissionGate";
import { AccessDenied } from "@/components/shared/AccessDenied";

import { useMemo } from "react";
import { useQuery } from "@tanstack/react-query";
import { queryKeys } from "@/lib/query-keys";
import { Search, Mail, Phone, ExternalLink, AlertCircle } from "lucide-react";
import { cn } from "@/lib/utils";
import { Input } from "@/components/ui/input";
import { useUrlFilters } from "@/lib/use-url-filters";
import { getDirectory, fetchAllPages, displayName, type DirectoryEntry } from "@/lib/hr";

type DirectoryPerson = {
  id: string;
  name: string;
  title: string;
  email: string;
  phone: string;
  dept: string;
};

function toPerson(entry: DirectoryEntry): DirectoryPerson {
  return {
    id: entry.id,
    name: displayName(entry.first_name, entry.last_name, entry.preferred_name),
    title: entry.job_title ?? "",
    email: entry.work_email ?? "",
    phone: entry.work_phone ?? "",
    dept: entry.department?.name ?? "",
  };
}

function getInitials(name: string) {
  return name.split(" ").slice(0, 2).map((w) => w[0]).join("").toUpperCase();
}

function SkeletonCard() {
  return (
    <div className="flex items-start gap-3 rounded-xl border border-border bg-card p-4 animate-pulse">
      <div className="size-12 rounded-full bg-muted shrink-0" />
      <div className="flex-1 space-y-2">
        <div className="h-3 bg-muted rounded w-2/3" />
        <div className="h-2.5 bg-muted rounded w-1/2" />
        <div className="h-5 bg-muted rounded-full w-1/3 mt-1" />
        <div className="space-y-1.5 mt-2">
          <div className="h-2.5 bg-muted rounded w-full" />
          <div className="h-2.5 bg-muted rounded w-2/3" />
        </div>
      </div>
    </div>
  );
}

export default function DirectoryPage() {
  return (
    <PermissionGate appId="hr_employees" action="read" fallback={<AccessDenied />}>
      <DirectoryPageContent />
    </PermissionGate>
  );
}

function DirectoryPageContent() {
  const { filters, setFilters } = useUrlFilters({ q: "" });
  const search = filters.q;
  const setSearch = (q: string) => setFilters({ q });

  const { data: items = [], isLoading: loading, error: queryError } = useQuery({
    queryKey: queryKeys.hr.directory(),
    queryFn: () => fetchAllPages((page) => getDirectory({ page, size: 100 })),
    staleTime: 5 * 60 * 1000,
  });

  const error = queryError instanceof Error ? queryError.message : null;

  const people = useMemo(() => items.map(toPerson), [items]);

  const filtered = useMemo(() => {
    const q = search.trim().toLowerCase();
    return people.filter(
      (p) =>
        !q ||
        p.name.toLowerCase().includes(q) ||
        p.title.toLowerCase().includes(q) ||
        p.dept.toLowerCase().includes(q),
    );
  }, [search, people]);

  return (
    <div className="flex flex-col h-full">
      {/* Header */}
      <div className="flex items-center gap-3 px-6 py-3 border-b border-border bg-card/50 shrink-0">
        <div className="flex items-center gap-1.5 text-xs text-muted-foreground flex-1">
          <span className="text-foreground font-medium">Employees</span>
          <span>/</span>
          <span>Employee Directory</span>
        </div>
        <div className="relative flex items-center">
          <Search className="absolute left-2.5 size-3.5 text-muted-foreground pointer-events-none" />
          <Input
            placeholder="Search directory…"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            className="pl-8 h-8 w-52 text-sm bg-muted/40"
          />
        </div>
      </div>

      <div className="flex-1 overflow-auto px-6 py-5">
        {error && (
          <div className="flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 mb-4 text-sm text-destructive">
            <AlertCircle className="size-4 shrink-0" />
            {error}
          </div>
        )}

        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-3">
          {loading
            ? Array.from({ length: 9 }).map((_, i) => <SkeletonCard key={i} />)
            : filtered.map((person) => (
                <div
                  key={person.id}
                  className={cn(
                    "flex items-start gap-3 rounded-xl border border-border bg-card p-4",
                    "hover:border-primary/40 hover:shadow-[0_0_16px_rgba(239,84,37,0.10)]",
                    "transition-all duration-200 cursor-pointer group"
                  )}
                >
                  <div className="size-12 rounded-full bg-primary flex items-center justify-center text-white font-bold text-sm shrink-0">
                    {getInitials(person.name)}
                  </div>
                  <div className="flex-1 min-w-0">
                    <div className="flex items-center justify-between gap-2">
                      <p className="font-semibold text-sm text-foreground truncate">{person.name}</p>
                      <ExternalLink className="size-3.5 text-muted-foreground/40 group-hover:text-primary transition-colors shrink-0" />
                    </div>
                    <p className="text-[11px] text-muted-foreground line-clamp-1">{person.title}</p>
                    <span className="inline-block mt-1 text-[10px] font-medium text-primary/80 bg-primary/8 dark:bg-primary/10 px-2 py-0.5 rounded-full">
                      {person.dept}
                    </span>
                    <div className="mt-2 space-y-1">
                      {person.email && (
                        <a href={`mailto:${person.email}`} className="flex items-center gap-1.5 group/link">
                          <Mail className="size-3 text-muted-foreground shrink-0" />
                          <span className="text-[11px] text-muted-foreground truncate group-hover/link:text-primary transition-colors">
                            {person.email}
                          </span>
                        </a>
                      )}
                      {person.phone && (
                        <div className="flex items-center gap-1.5">
                          <Phone className="size-3 text-muted-foreground shrink-0" />
                          <span className="text-[11px] text-muted-foreground">{person.phone}</span>
                        </div>
                      )}
                    </div>
                  </div>
                </div>
              ))
          }
        </div>

        {!loading && filtered.length === 0 && !error && (
          <div className="flex flex-col items-center justify-center py-24 gap-2 text-center">
            <p className="text-sm font-semibold text-foreground">
              {search ? `No results for "${search}"` : "No employees in the directory yet."}
            </p>
            {search && (
              <button onClick={() => setSearch("")} className="text-xs text-primary hover:underline">
                Clear search
              </button>
            )}
          </div>
        )}
      </div>
    </div>
  );
}
