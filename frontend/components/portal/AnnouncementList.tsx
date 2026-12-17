"use client";

/**
 * School announcements to families (School → Portal → Announcements).
 * Search, status, sorted column and page in the URL; drafts can be deleted
 * together (published and withdrawn ones stay, for the record).
 */

import { useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Mail, Pin, Plus, X } from "lucide-react";

import { AccessDenied } from "@/components/shared/AccessDenied";
import { ConfirmDialog } from "@/components/shared/ConfirmDialog";
import { PermissionGate } from "@/components/shared/PermissionGate";
import {
  FilterBar,
  FilterInput,
  FilterSelect,
  GhostButton,
  ListTable,
  PageHeader,
  Pager,
  PrimaryButton,
  SortableTh,
  Td,
  Th,
  Tr,
} from "@/components/erp";
import { useSettings } from "@/context/settings-context";
import { formErrorFrom } from "@/lib/api-errors";
import { nextSort, sortParam, type SortDir } from "@/lib/list-sort";
import {
  ANNOUNCEMENT_STATUSES,
  ANNOUNCEMENT_STATUS_LABELS,
  PORTAL_APP,
  PORTAL_LIMITS,
  bulkDeleteAnnouncements,
  fetchAnnouncements,
  type AnnouncementStatus,
} from "@/lib/portal";
import { queryKeys } from "@/lib/query-keys";
import { toast } from "@/lib/toast";
import { useAppPermissions } from "@/lib/use-app-permissions";
import { useUrlFilters } from "@/lib/use-url-filters";

import { AnnouncementStatusBadge, plural } from "./shared";

export const ANNOUNCEMENTS_HREF = "/school/portal/announcements";
const PAGE_SIZE = 25;

const FILTER_DEFAULTS = {
  q: "",
  status: "",
  page: 1,
  sort: "",
  dir: "asc" as SortDir,
};

function AnnouncementListInner() {
  const router = useRouter();
  const queryClient = useQueryClient();
  const { formatDateTime } = useSettings();
  const { filters, setFilters } = useUrlFilters(FILTER_DEFAULTS);
  const perms = useAppPermissions(PORTAL_APP);

  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [confirmOpen, setConfirmOpen] = useState(false);
  const [skipped, setSkipped] = useState<string[]>([]);

  const status = (ANNOUNCEMENT_STATUSES as string[]).includes(filters.status)
    ? (filters.status as AnnouncementStatus)
    : undefined;
  const params = {
    q: filters.q.trim() || undefined,
    status,
    sort: sortParam(filters.sort, filters.dir),
    page: filters.page,
    size: PAGE_SIZE,
  };
  const filtered = Boolean(params.q || status);
  const sortState = { sort: filters.sort, dir: filters.dir };

  const { data, isFetching, error } = useQuery({
    queryKey: queryKeys.portal.announcements.list(params),
    queryFn: () => fetchAnnouncements(params),
    placeholderData: (prev) => prev,
  });
  const rows = data?.items ?? [];

  const remove = useMutation({
    mutationFn: () => bulkDeleteAnnouncements([...selected]),
    onSuccess: (result) => {
      setSelected(new Set());
      setConfirmOpen(false);
      setSkipped(result.skipped);
      if (result.done > 0) toast(`${plural(result.done, "announcement")} deleted`);
      queryClient.invalidateQueries({ queryKey: queryKeys.portal.announcements.all() });
    },
  });

  const changeFilters = (patch: Partial<typeof FILTER_DEFAULTS>) => {
    setSelected(new Set());
    setFilters({ page: 1, ...patch });
  };
  const onSort = (field: string) => changeFilters(nextSort(sortState, field));

  const allOnPageSelected = rows.length > 0 && rows.every((row) => selected.has(row.id));
  const toggleAll = () =>
    setSelected((prev) => {
      const next = new Set(prev);
      if (allOnPageSelected) rows.forEach((row) => next.delete(row.id));
      else rows.forEach((row) => next.add(row.id));
      return next;
    });
  const toggleOne = (id: string) =>
    setSelected((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });

  const selectable = perms.canDelete;
  const colCount = selectable ? 7 : 6;

  return (
    <>
      <div className="flex h-full min-h-0 min-w-0 flex-col">
        <PageHeader
          title="Announcements"
          crumbs={[{ label: "School", href: "/school" }]}
          actions={
            perms.canCreate ? (
              <PrimaryButton onClick={() => router.push(`${ANNOUNCEMENTS_HREF}/new`)}>
                <Plus className="size-3.5" aria-hidden="true" />
                New announcement
              </PrimaryButton>
            ) : undefined
          }
        />

        <FilterBar>
          <FilterInput
            type="search"
            className="sm:w-72"
            placeholder="Search by title"
            aria-label="Search announcements"
            maxLength={PORTAL_LIMITS.search}
            value={filters.q}
            onChange={(e) => changeFilters({ q: e.target.value })}
          />
          <FilterSelect aria-label="Status" value={status ?? ""} onChange={(e) => changeFilters({ status: e.target.value })}>
            <option value="">Any status</option>
            {ANNOUNCEMENT_STATUSES.map((s) => (
              <option key={s} value={s}>
                {ANNOUNCEMENT_STATUS_LABELS[s]}
              </option>
            ))}
          </FilterSelect>
        </FilterBar>

        {selectable && selected.size > 0 && (
          <div
            role="group"
            aria-label="Selected announcements"
            className="flex shrink-0 flex-wrap items-center gap-2 border-b border-border bg-primary/5 px-4 py-2 text-[13px]"
          >
            <span className="font-medium text-foreground">{selected.size} selected</span>
            <GhostButton
              onClick={() => {
                remove.reset();
                setConfirmOpen(true);
              }}
            >
              Delete ({selected.size})
            </GhostButton>
            <button
              type="button"
              onClick={() => setSelected(new Set())}
              className="ml-auto flex items-center gap-1 text-muted-foreground hover:text-foreground"
            >
              <X className="size-3.5" aria-hidden="true" />
              Clear selection
            </button>
          </div>
        )}

        <div className="min-h-0 min-w-0 flex-1 overflow-auto bg-card">
          {skipped.length > 0 && (
            <div role="status" className="flex items-start gap-3 border-b border-amber-500/30 bg-amber-500/5 px-6 py-3 text-sm">
              <ul className="flex-1 list-disc pl-4 text-foreground">
                {skipped.map((reason, i) => (
                  <li key={i}>{reason}</li>
                ))}
              </ul>
              <button
                type="button"
                aria-label="Dismiss"
                title="Dismiss"
                onClick={() => setSkipped([])}
                className="text-muted-foreground hover:text-foreground"
              >
                <X className="size-4" aria-hidden="true" />
              </button>
            </div>
          )}
          {error && (
            <div role="alert" className="border-b border-destructive/30 bg-destructive/5 px-6 py-3 text-sm text-destructive">
              {formErrorFrom(error, "Couldn't load the announcements.")}
            </div>
          )}
          <ListTable
            minWidth="min-w-[960px]"
            head={
              <>
                {selectable && (
                  <Th className="w-10">
                    <input
                      type="checkbox"
                      aria-label="Select every announcement on this page"
                      checked={allOnPageSelected}
                      onChange={toggleAll}
                      className="size-3.5 cursor-pointer"
                    />
                  </Th>
                )}
                <SortableTh field="title" state={sortState} onSort={onSort}>Title</SortableTh>
                <SortableTh field="audience" state={sortState} onSort={onSort}>For</SortableTh>
                <SortableTh field="status" state={sortState} onSort={onSort}>Status</SortableTh>
                <SortableTh field="published_at" state={sortState} onSort={onSort}>Published</SortableTh>
                <Th>Emailed</Th>
                <SortableTh field="updated_at" state={sortState} onSort={onSort}>Last changed</SortableTh>
              </>
            }
          >
            {rows.map((row) => {
              // The server's text names the readers too ("Whole school — guardians").
              const audience = row.audience_text;
              return (
                <Tr key={row.id} highlight={selected.has(row.id)}>
                  {selectable && (
                    <Td>
                      <input
                        type="checkbox"
                        aria-label={`Select ${row.title}`}
                        checked={selected.has(row.id)}
                        onChange={() => toggleOne(row.id)}
                        className="size-3.5 cursor-pointer"
                      />
                    </Td>
                  )}
                  <Td className="max-w-[20rem]">
                    <span className="flex items-center gap-1.5">
                      {row.pinned && (
                        <Pin className="size-3.5 shrink-0 text-primary" aria-label="Pinned">
                          <title>Pinned</title>
                        </Pin>
                      )}
                      <Link
                        href={`${ANNOUNCEMENTS_HREF}/${row.id}`}
                        title={row.title}
                        className="truncate font-medium text-primary underline-offset-2 hover:underline"
                      >
                        {row.title}
                      </Link>
                    </span>
                  </Td>
                  <Td className="max-w-[16rem] truncate" title={audience}>
                    {audience}
                  </Td>
                  <Td>
                    <AnnouncementStatusBadge status={row.status} />
                  </Td>
                  <Td className="whitespace-nowrap text-muted-foreground">
                    {row.published_at ? formatDateTime(row.published_at) : "—"}
                  </Td>
                  <Td className="whitespace-nowrap text-muted-foreground">
                    {row.emailed_at ? (
                      <span className="inline-flex items-center gap-1" title={formatDateTime(row.emailed_at)}>
                        <Mail className="size-3.5" aria-hidden="true" />
                        {plural(row.emailed_count ?? 0, "address", "addresses")}
                      </span>
                    ) : (
                      "Not emailed"
                    )}
                  </Td>
                  <Td className="whitespace-nowrap text-muted-foreground">
                    {row.updated_at ? formatDateTime(row.updated_at) : "—"}
                  </Td>
                </Tr>
              );
            })}
            {rows.length === 0 && (
              <Tr>
                <Td colSpan={colCount} align="center">
                  <span className="text-muted-foreground">
                    {error
                      ? "Nothing to show."
                      : data === undefined
                        ? "Loading announcements…"
                        : filtered
                          ? "No announcements match these filters."
                          : "No announcements yet."}
                  </span>
                </Td>
              </Tr>
            )}
          </ListTable>
        </div>

        <div className="flex shrink-0 items-center justify-between gap-3 border-t border-border bg-card px-4 py-2.5">
          <Pager
            page={data?.page ?? filters.page}
            pages={data?.pages ?? 1}
            size={data?.size ?? PAGE_SIZE}
            total={data?.total ?? 0}
            busy={isFetching}
            noun={filtered ? "matching announcements" : "announcements"}
            onPage={(page) => {
              setSelected(new Set());
              setFilters({ page });
            }}
          />
        </div>
      </div>

      <ConfirmDialog
        open={confirmOpen}
        title={`Delete ${plural(selected.size, "announcement")}?`}
        message="Only drafts are deleted. Published and withdrawn announcements are kept for the record and are listed here if any were chosen."
        confirmLabel="Delete drafts"
        destructive
        pending={remove.isPending}
        error={remove.error ? formErrorFrom(remove.error, "Couldn't delete the announcements.") : undefined}
        onConfirm={() => remove.mutate()}
        onCancel={() => setConfirmOpen(false)}
      />
    </>
  );
}

export function AnnouncementList() {
  return (
    <PermissionGate appId={PORTAL_APP} action="read" fallback={<AccessDenied />}>
      <AnnouncementListInner />
    </PermissionGate>
  );
}
