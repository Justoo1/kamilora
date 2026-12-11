"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";
import { useQuery } from "@tanstack/react-query";
import { AlertCircle, ChevronLeft, ChevronRight, LifeBuoy, Plus, Search, X } from "lucide-react";

import { cn } from "@/lib/utils";
import {
  listMyTickets,
  SUPPORT_TICKET_PAGER_SCOPE,
  SUPPORT_TICKET_STATUS_LABELS,
  type SupportTicketStatus,
  type TicketListItem,
} from "@/lib/support";
import { queryKeys } from "@/lib/query-keys";
import { rememberRecordList } from "@/lib/record-pager";
import { ariaSort, nextSort, sortParam, type SortDir } from "@/lib/list-sort";
import { useUrlFilters } from "@/lib/use-url-filters";
import { useDebouncedValue } from "@/lib/use-list-state";
import { useSettings } from "@/context/settings-context";
import { NewSupportTicketModal } from "@/components/shared/NewSupportTicketModal";
import { SortHeader } from "@/components/shared/SortHeader";

const PAGE_SIZE = 20;

const STATUS_TABS: { label: string; value: SupportTicketStatus | "" }[] = [
  { label: "All", value: "" },
  { label: SUPPORT_TICKET_STATUS_LABELS.open, value: "open" },
  { label: SUPPORT_TICKET_STATUS_LABELS.resolved, value: "resolved" },
  { label: SUPPORT_TICKET_STATUS_LABELS.closed, value: "closed" },
];

/** Search, status tab, page and sort all live in the URL (CB-16), so a
 *  filtered/sorted view is a shareable link and survives Back. */
const FILTER_DEFAULTS = {
  q: "",
  status: "",
  page: 1,
  sort: "",
  dir: "asc" as SortDir,
};

const TH_CLASS =
  "px-4 py-2.5 text-left text-xs font-medium text-muted-foreground uppercase tracking-wide";

const STATUS_CLASSES: Record<SupportTicketStatus, string> = {
  open: "bg-amber-50 text-amber-700 dark:bg-amber-950 dark:text-amber-300",
  resolved: "bg-emerald-50 text-emerald-700 dark:bg-emerald-950 dark:text-emerald-300",
  closed: "bg-muted text-muted-foreground",
};

function StatusBadge({ status }: { status: SupportTicketStatus }) {
  return (
    <span
      className={cn(
        "rounded-full px-2.5 py-0.5 text-xs font-medium",
        STATUS_CLASSES[status],
      )}
    >
      {SUPPORT_TICKET_STATUS_LABELS[status]}
    </span>
  );
}

function SkeletonRow() {
  return (
    <tr className="border-b border-border animate-pulse">
      <td className="px-4 py-3">
        <div className="h-3 bg-muted rounded w-56" />
      </td>
      <td className="px-4 py-3">
        <div className="h-4 bg-muted rounded-full w-16" />
      </td>
      <td className="px-4 py-3">
        <div className="h-3 bg-muted rounded w-24" />
      </td>
      <td className="px-4 py-3">
        <div className="h-3 bg-muted rounded w-24" />
      </td>
    </tr>
  );
}

export function TicketListContent() {
  const router = useRouter();
  const { formatDate } = useSettings();
  const { filters, setFilters } = useUrlFilters(FILTER_DEFAULTS);
  const [showNew, setShowNew] = useState(false);

  const statusFilter = (filters.status || "") as SupportTicketStatus | "";
  const page = filters.page;
  // The URL updates per keystroke; the request waits for typing to pause.
  const search = useDebouncedValue(filters.q.trim(), 300);
  const sort = sortParam(filters.sort, filters.dir);

  const listQuery = {
    status: statusFilter || undefined,
    q: search || undefined,
    sort,
  };
  const { data, isLoading: loading, error } = useQuery({
    queryKey: queryKeys.support.tickets.list({
      status: statusFilter || null,
      q: search || null,
      sort: sort ?? null,
      page,
    }),
    queryFn: () => listMyTickets({ ...listQuery, page, size: PAGE_SIZE }),
  });

  const items: TicketListItem[] = data?.items ?? [];
  const totalPages = data?.pages ?? 1;
  const totalItems = data?.total ?? 0;

  // Opening a ticket saves this page and its query, so the ticket page's ‹ ›
  // step through My Tickets in this order, loading further pages as needed.
  function openTicket(id: string) {
    rememberRecordList(
      SUPPORT_TICKET_PAGER_SCOPE,
      {
        total: totalItems,
        pageSize: PAGE_SIZE,
        pages: { [data?.page ?? page]: items.map((t) => t.id) },
        query: listQuery,
      },
      id,
    );
    router.push(`/support/tickets/${id}`);
  }

  function handleStatusTab(value: SupportTicketStatus | "") {
    setFilters({ status: value, page: 1 });
  }

  function handleSort(field: string) {
    setFilters({ ...nextSort(filters, field), page: 1 });
  }

  function setPage(next: number) {
    setFilters({ page: next });
  }

  return (
    <div className="flex flex-col h-full">
      {/* Header */}
      <div className="flex flex-wrap items-center justify-between gap-2 px-5 py-3.5 border-b border-border bg-card/50 shrink-0">
        <div className="min-w-0">
          <p className="text-[11px] text-muted-foreground">Support</p>
          <h1 className="text-base font-semibold text-foreground leading-tight">
            My Tickets
          </h1>
        </div>
        <button
          type="button"
          onClick={() => setShowNew(true)}
          className="flex items-center gap-1.5 rounded-lg bg-primary px-3 py-1.5 text-xs font-medium text-primary-foreground hover:bg-primary/90 transition-colors"
        >
          <Plus className="size-3.5" />
          New Ticket
        </button>
      </div>

      {/* Filter bar */}
      <div className="flex flex-wrap items-center gap-2 px-4 py-3 border-b border-border bg-card/30">
        <div className="relative w-full sm:w-72">
          <Search
            className="absolute left-2.5 top-1/2 size-3.5 -translate-y-1/2 text-muted-foreground"
            aria-hidden="true"
          />
          <input
            type="search"
            value={filters.q}
            onChange={(e) => setFilters({ q: e.target.value, page: 1 })}
            placeholder="Search subject or description"
            aria-label="Search tickets"
            maxLength={200}
            className="h-8 w-full rounded-lg border border-border bg-card pl-8 pr-8 text-xs text-foreground placeholder:text-muted-foreground focus:outline-none focus:ring-1 focus:ring-primary"
          />
          {filters.q && (
            <button
              type="button"
              onClick={() => setFilters({ q: "", page: 1 })}
              aria-label="Clear search"
              title="Clear search"
              className="absolute right-1.5 top-1/2 -translate-y-1/2 flex items-center justify-center size-5 rounded text-muted-foreground hover:text-foreground"
            >
              <X className="size-3.5" />
            </button>
          )}
        </div>
        <div className="flex items-center gap-1 rounded-lg border border-border bg-muted/40 p-1">
          {STATUS_TABS.map((tab) => (
            <button
              key={tab.value}
              onClick={() => handleStatusTab(tab.value)}
              className={cn(
                "rounded-md px-3 py-1 text-xs font-medium transition-colors",
                statusFilter === tab.value
                  ? "bg-card text-foreground shadow-sm"
                  : "text-muted-foreground hover:text-foreground",
              )}
            >
              {tab.label}
            </button>
          ))}
        </div>
      </div>

      {/* Content */}
      <div className="flex-1 overflow-auto px-4 py-4 flex flex-col gap-4">
        {error && (
          <div className="flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
            <AlertCircle className="size-4 shrink-0" />
            {error.message}
          </div>
        )}

        <div className="rounded-xl border border-border bg-card overflow-hidden">
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead>
                <tr className="border-b border-border bg-muted/30">
                  <th className={TH_CLASS} aria-sort={ariaSort("subject", filters)}>
                    <SortHeader field="subject" state={filters} onSort={handleSort}>
                      Subject
                    </SortHeader>
                  </th>
                  <th className={TH_CLASS} aria-sort={ariaSort("status", filters)}>
                    <SortHeader field="status" state={filters} onSort={handleSort}>
                      Status
                    </SortHeader>
                  </th>
                  <th className={TH_CLASS} aria-sort={ariaSort("created_at", filters)}>
                    <SortHeader field="created_at" state={filters} onSort={handleSort}>
                      Filed
                    </SortHeader>
                  </th>
                  <th className={TH_CLASS} aria-sort={ariaSort("updated_at", filters)}>
                    <SortHeader field="updated_at" state={filters} onSort={handleSort}>
                      Last updated
                    </SortHeader>
                  </th>
                </tr>
              </thead>
              <tbody>
                {loading ? (
                  Array.from({ length: 6 }).map((_, i) => <SkeletonRow key={i} />)
                ) : items.length === 0 ? (
                  <tr>
                    <td colSpan={4} className="px-4 py-16 text-center">
                      <div className="flex flex-col items-center gap-2">
                        <LifeBuoy className="size-10 text-muted-foreground/30" />
                        {filters.q || filters.status ? (
                          <>
                            <p className="text-sm font-semibold text-foreground">
                              No tickets match these filters
                            </p>
                            <p className="text-xs text-muted-foreground">
                              Try a different search or status.
                            </p>
                          </>
                        ) : (
                          <>
                            <p className="text-sm font-semibold text-foreground">
                              No tickets yet
                            </p>
                            <p className="text-xs text-muted-foreground">
                              Running into a problem? File a ticket and the team will reply
                              here.
                            </p>
                          </>
                        )}
                      </div>
                    </td>
                  </tr>
                ) : (
                  items.map((ticket) => (
                    <tr
                      key={ticket.id}
                      onClick={() => openTicket(ticket.id)}
                      className="border-b border-border last:border-0 hover:bg-muted/20 transition-colors cursor-pointer"
                    >
                      <td className="max-w-0 w-1/2 px-4 py-3 text-foreground">
                        <span className="block truncate" title={ticket.subject}>
                          {ticket.subject}
                        </span>
                      </td>
                      <td className="px-4 py-3">
                        <StatusBadge status={ticket.status} />
                      </td>
                      <td className="whitespace-nowrap px-4 py-3 text-xs text-muted-foreground">
                        {formatDate(ticket.created_at)}
                      </td>
                      <td className="whitespace-nowrap px-4 py-3 text-xs text-muted-foreground">
                        {formatDate(ticket.updated_at)}
                      </td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </div>
        </div>

        {!loading && totalPages > 1 && (
          <div className="flex flex-wrap items-center justify-between gap-2 px-1 text-xs text-muted-foreground">
            <span>
              Showing {(page - 1) * PAGE_SIZE + 1}–{Math.min(page * PAGE_SIZE, totalItems)} of{" "}
              {totalItems}
            </span>
            <div className="flex items-center gap-1">
              <button
                type="button"
                disabled={page <= 1}
                onClick={() => setPage(page - 1)}
                aria-label="Previous page"
                title="Previous page"
                className="flex items-center justify-center size-7 rounded-md border border-border hover:bg-muted/50 disabled:opacity-40 disabled:cursor-not-allowed transition-colors"
              >
                <ChevronLeft className="size-3.5" />
              </button>
              <span className="px-2">
                {page} / {totalPages}
              </span>
              <button
                type="button"
                disabled={page >= totalPages}
                onClick={() => setPage(page + 1)}
                aria-label="Next page"
                title="Next page"
                className="flex items-center justify-center size-7 rounded-md border border-border hover:bg-muted/50 disabled:opacity-40 disabled:cursor-not-allowed transition-colors"
              >
                <ChevronRight className="size-3.5" />
              </button>
            </div>
          </div>
        )}
      </div>

      <NewSupportTicketModal open={showNew} onClose={() => setShowNew(false)} />
    </div>
  );
}
