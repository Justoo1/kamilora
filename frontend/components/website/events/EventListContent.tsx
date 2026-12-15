"use client";

/**
 * The site's events. Search (title, location, summary), the upcoming/past and
 * on-the-site filters, the sorted column and the page live in the URL
 * (CB-16). Events that are over are marked. Rows open the event; ticked rows
 * can be deleted together.
 */

import { useState } from "react";
import { useRouter } from "next/navigation";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Plus } from "lucide-react";

import { ConfirmDialog } from "@/components/shared/ConfirmDialog";
import {
  FilterInput,
  FilterSelect,
  GhostButton,
  ListPage,
  ListTable,
  Pager,
  PrimaryButton,
  SortableTh,
  StatusPill,
  Td,
  Th,
  Tr,
} from "@/components/erp";
import { MediaThumb } from "@/components/website/MediaPicker";
import { WebsiteGate } from "@/components/website/WebsiteGate";
import { BulkFailures } from "@/components/website/posts/shared";
import { useSettings } from "@/context/settings-context";
import { formErrorFrom } from "@/lib/api-errors";
import { nextSort, sortParam, type SortDir } from "@/lib/list-sort";
import { queryKeys } from "@/lib/query-keys";
import { toast } from "@/lib/toast";
import { useAppPermissions } from "@/lib/use-app-permissions";
import { useUrlFilters } from "@/lib/use-url-filters";
import { WEB_LIMITS, bulkDeleteEvents, listEvents, type BulkDeleteFailure } from "@/lib/website";

import {
  EVENT_PUBLISHED_LABELS,
  EVENT_WHEN_LABELS,
  eventWhenText,
  publishedLabel,
  type EventWhen,
} from "./event-labels";

const PAGE_SIZE = 25;

const FILTER_DEFAULTS = {
  q: "",
  when: "",
  published: "",
  page: 1,
  sort: "",
  dir: "asc" as SortDir,
};

const WHENS = Object.keys(EVENT_WHEN_LABELS) as EventWhen[];

const plural = (n: number) => `${n} event${n === 1 ? "" : "s"}`;

function EventListInner() {
  const router = useRouter();
  const queryClient = useQueryClient();
  const { formatDate, formatDateTime } = useSettings();
  const { filters, setFilters } = useUrlFilters(FILTER_DEFAULTS);
  const perms = useAppPermissions("website");

  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [confirmOpen, setConfirmOpen] = useState(false);
  const [failures, setFailures] = useState<BulkDeleteFailure[]>([]);

  // A value typed into the URL by hand that is not a real choice is ignored.
  const when = WHENS.includes(filters.when as EventWhen) ? (filters.when as EventWhen) : undefined;
  const published = filters.published === "yes" ? true : filters.published === "no" ? false : undefined;
  const params = {
    q: filters.q.trim() || undefined,
    when,
    published,
    sort: sortParam(filters.sort, filters.dir),
    page: filters.page,
    size: PAGE_SIZE,
  };
  const sortState = { sort: filters.sort, dir: filters.dir };

  const { data, isFetching, error } = useQuery({
    queryKey: queryKeys.website.events.list(params),
    queryFn: () => listEvents(params),
    placeholderData: (prev) => prev,
  });
  const rows = data?.items ?? [];

  const bulk = useMutation({
    mutationFn: () => bulkDeleteEvents([...selected]),
    onSuccess: (result) => {
      setSelected(new Set());
      setConfirmOpen(false);
      setFailures(result.failed ?? []);
      if (result.deleted > 0) toast(`Deleted ${plural(result.deleted)}`);
      queryClient.invalidateQueries({ queryKey: queryKeys.website.events.all() });
      queryClient.invalidateQueries({ queryKey: queryKeys.website.dashboard() });
      queryClient.invalidateQueries({ queryKey: queryKeys.website.preview() });
    },
  });

  const changeFilters = (patch: Partial<typeof FILTER_DEFAULTS>) => {
    setSelected(new Set());
    setFilters({ page: 1, ...patch });
  };
  const onSort = (field: string) => changeFilters(nextSort(sortState, field));

  const allOnPageSelected = rows.length > 0 && rows.every((r) => selected.has(r.id));
  const toggleAll = () =>
    setSelected((prev) => {
      const next = new Set(prev);
      if (allOnPageSelected) rows.forEach((r) => next.delete(r.id));
      else rows.forEach((r) => next.add(r.id));
      return next;
    });
  const toggleOne = (id: string) =>
    setSelected((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });

  const filtered = Boolean(params.q || when || published !== undefined);
  const colCount = perms.canDelete ? 7 : 6;

  return (
    <>
      <ListPage
        title="Events"
        crumbs={[{ label: "Website", href: "/website" }]}
        scrollKey={filters.page}
        actions={
          <div className="flex flex-wrap items-center gap-2">
            {perms.canDelete && selected.size > 0 && (
              <GhostButton
                onClick={() => {
                  bulk.reset();
                  setConfirmOpen(true);
                }}
              >
                Delete ({selected.size})
              </GhostButton>
            )}
            {perms.canCreate && (
              <PrimaryButton onClick={() => router.push("/website/events/new")}>
                <Plus className="size-3.5" aria-hidden="true" />
                New event
              </PrimaryButton>
            )}
          </div>
        }
        filters={
          <>
            <FilterInput
              type="search"
              placeholder="Search by title, location or summary…"
              aria-label="Search events"
              maxLength={WEB_LIMITS.search}
              value={filters.q}
              onChange={(e) => changeFilters({ q: e.target.value })}
            />
            <FilterSelect
              aria-label="When"
              value={when ?? ""}
              onChange={(e) => changeFilters({ when: e.target.value })}
            >
              <option value="">Upcoming and past</option>
              {WHENS.map((w) => (
                <option key={w} value={w}>
                  {EVENT_WHEN_LABELS[w]}
                </option>
              ))}
            </FilterSelect>
            <FilterSelect
              aria-label="On the site"
              value={published === undefined ? "" : published ? "yes" : "no"}
              onChange={(e) => changeFilters({ published: e.target.value })}
            >
              <option value="">On the site or not</option>
              <option value="yes">{EVENT_PUBLISHED_LABELS.yes}</option>
              <option value="no">{EVENT_PUBLISHED_LABELS.no}</option>
            </FilterSelect>
          </>
        }
        footer={
          <Pager
            page={data?.page ?? filters.page}
            pages={data?.pages ?? 1}
            size={data?.size ?? PAGE_SIZE}
            total={data?.total ?? 0}
            busy={isFetching}
            noun={filtered ? "matching events" : "events"}
            onPage={(page) => {
              setSelected(new Set());
              setFilters({ page });
            }}
          />
        }
      >
        {error && (
          <div role="alert" className="border-b border-destructive/30 bg-destructive/5 px-6 py-3 text-sm text-destructive">
            {formErrorFrom(error, "Couldn't load the events.")}
          </div>
        )}
        <BulkFailures noun="event" failures={failures} onDismiss={() => setFailures([])} />
        <ListTable
          minWidth="min-w-[960px]"
          head={
            <>
              {perms.canDelete && (
                <Th className="w-10">
                  <input
                    type="checkbox"
                    aria-label="Select every event on this page"
                    checked={allOnPageSelected}
                    onChange={toggleAll}
                    className="size-3.5 cursor-pointer"
                  />
                </Th>
              )}
              <Th className="w-14">
                <span className="sr-only">Cover picture</span>
              </Th>
              <SortableTh field="title" state={sortState} onSort={onSort}>Title</SortableTh>
              <SortableTh field="start_date" state={sortState} onSort={onSort}>When</SortableTh>
              <SortableTh field="location" state={sortState} onSort={onSort}>Location</SortableTh>
              <SortableTh field="is_published" state={sortState} onSort={onSort}>On the site</SortableTh>
              <SortableTh field="updated_at" state={sortState} onSort={onSort}>Last changed</SortableTh>
            </>
          }
        >
          {rows.map((event) => (
            <Tr
              key={event.id}
              highlight={selected.has(event.id)}
              onClick={() => router.push(`/website/events/${event.id}`)}
            >
              {perms.canDelete && (
                <Td>
                  {/* Ticking a row must not open it. */}
                  <span onClick={(e) => e.stopPropagation()} className="flex">
                    <input
                      type="checkbox"
                      aria-label={`Select ${event.title}`}
                      checked={selected.has(event.id)}
                      onChange={() => toggleOne(event.id)}
                      className="size-3.5 cursor-pointer"
                    />
                  </span>
                </Td>
              )}
              <Td>
                {event.cover ? (
                  <MediaThumb file={event.cover} className="size-10" />
                ) : (
                  <span className="block size-10 rounded-md border border-dashed border-border" aria-hidden="true" />
                )}
              </Td>
              <Td className="max-w-[22rem]">
                <span className="flex items-center gap-1.5">
                  <span
                    className={`truncate font-medium ${event.is_past ? "text-muted-foreground" : ""}`}
                    title={event.title}
                  >
                    {event.title}
                  </span>
                  {event.is_past && <StatusPill tone="neutral">Past</StatusPill>}
                </span>
                <span className="block truncate font-mono text-xs text-muted-foreground" title={event.path}>
                  {event.path}
                </span>
              </Td>
              <Td className="whitespace-nowrap">{eventWhenText(event, formatDate)}</Td>
              <Td className="max-w-[14rem] truncate" title={event.location ?? undefined}>
                {event.location ?? ""}
              </Td>
              <Td>
                <StatusPill tone={event.is_published ? "good" : "neutral"}>
                  {publishedLabel(event.is_published)}
                </StatusPill>
              </Td>
              <Td className="whitespace-nowrap text-muted-foreground">{formatDateTime(event.updated_at)}</Td>
            </Tr>
          ))}
          {rows.length === 0 && (
            <Tr>
              <Td colSpan={colCount} align="center">
                <span className="text-muted-foreground">
                  {data === undefined && !error
                    ? "Loading events…"
                    : filtered
                      ? "No events match these filters."
                      : "No events yet. Add the first one."}
                </span>
              </Td>
            </Tr>
          )}
        </ListTable>
      </ListPage>

      <ConfirmDialog
        open={confirmOpen}
        title={`Delete ${plural(selected.size)}?`}
        message="They are deleted for good. Any that are on the site come off it straight away."
        confirmLabel="Delete permanently"
        destructive
        pending={bulk.isPending}
        error={bulk.error ? formErrorFrom(bulk.error, "Couldn't delete the events.") : undefined}
        onConfirm={() => bulk.mutate()}
        onCancel={() => setConfirmOpen(false)}
      />
    </>
  );
}

export function EventListContent() {
  return <WebsiteGate>{() => <EventListInner />}</WebsiteGate>;
}
