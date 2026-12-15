"use client";

/**
 * News and announcements. Search (title, summary, address), the status and
 * type filters, the sorted column and the page live in the URL (CB-16).
 * Rows open the post; ticked rows can be deleted together.
 */

import { useState } from "react";
import { useRouter } from "next/navigation";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Pin, Plus } from "lucide-react";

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
import { useSettings } from "@/context/settings-context";
import { formErrorFrom } from "@/lib/api-errors";
import { nextSort, sortParam, type SortDir } from "@/lib/list-sort";
import { queryKeys } from "@/lib/query-keys";
import { toast } from "@/lib/toast";
import { useAppPermissions } from "@/lib/use-app-permissions";
import { useUrlFilters } from "@/lib/use-url-filters";
import {
  POST_KIND_LABELS,
  POST_STATUS_LABELS,
  WEB_LIMITS,
  bulkDeletePosts,
  listPosts,
  type BulkDeleteFailure,
  type PostKind,
  type PostStatus,
} from "@/lib/website";

import { BulkFailures } from "./shared";

const PAGE_SIZE = 25;

const FILTER_DEFAULTS = {
  q: "",
  status: "",
  kind: "",
  page: 1,
  sort: "",
  dir: "asc" as SortDir,
};

export const POST_STATUS_TONE: Record<PostStatus, "neutral" | "info" | "good"> = {
  draft: "neutral",
  scheduled: "info",
  published: "good",
};

const STATUSES = Object.keys(POST_STATUS_LABELS) as PostStatus[];
const KINDS = Object.keys(POST_KIND_LABELS) as PostKind[];

const plural = (n: number) => `${n} post${n === 1 ? "" : "s"}`;

function PostListInner() {
  const router = useRouter();
  const queryClient = useQueryClient();
  const { formatDateTime } = useSettings();
  const { filters, setFilters } = useUrlFilters(FILTER_DEFAULTS);
  const perms = useAppPermissions("website");

  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [confirmOpen, setConfirmOpen] = useState(false);
  const [failures, setFailures] = useState<BulkDeleteFailure[]>([]);

  // A value typed into the URL by hand that is not a real choice is ignored.
  const status = STATUSES.includes(filters.status as PostStatus) ? (filters.status as PostStatus) : undefined;
  const kind = KINDS.includes(filters.kind as PostKind) ? (filters.kind as PostKind) : undefined;
  const params = {
    q: filters.q.trim() || undefined,
    status,
    kind,
    sort: sortParam(filters.sort, filters.dir),
    page: filters.page,
    size: PAGE_SIZE,
  };
  const sortState = { sort: filters.sort, dir: filters.dir };

  const { data, isFetching, error } = useQuery({
    queryKey: queryKeys.website.posts.list(params),
    queryFn: () => listPosts(params),
    placeholderData: (prev) => prev,
  });
  const rows = data?.items ?? [];

  const bulk = useMutation({
    mutationFn: () => bulkDeletePosts([...selected]),
    onSuccess: (result) => {
      setSelected(new Set());
      setConfirmOpen(false);
      setFailures(result.failed ?? []);
      if (result.deleted > 0) toast(`Deleted ${plural(result.deleted)}`);
      queryClient.invalidateQueries({ queryKey: queryKeys.website.posts.all() });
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

  const filtered = Boolean(params.q || status || kind);
  const colCount = perms.canDelete ? 9 : 8;

  return (
    <>
      <ListPage
        title="News"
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
              <PrimaryButton onClick={() => router.push("/website/posts/new")}>
                <Plus className="size-3.5" aria-hidden="true" />
                New post
              </PrimaryButton>
            )}
          </div>
        }
        filters={
          <>
            <FilterInput
              type="search"
              placeholder="Search by title, summary or address…"
              aria-label="Search posts"
              maxLength={WEB_LIMITS.search}
              value={filters.q}
              onChange={(e) => changeFilters({ q: e.target.value })}
            />
            <FilterSelect
              aria-label="Status"
              value={status ?? ""}
              onChange={(e) => changeFilters({ status: e.target.value })}
            >
              <option value="">Any status</option>
              {STATUSES.map((s) => (
                <option key={s} value={s}>
                  {POST_STATUS_LABELS[s]}
                </option>
              ))}
            </FilterSelect>
            <FilterSelect
              aria-label="Type"
              value={kind ?? ""}
              onChange={(e) => changeFilters({ kind: e.target.value })}
            >
              <option value="">News and announcements</option>
              {KINDS.map((k) => (
                <option key={k} value={k}>
                  {POST_KIND_LABELS[k]}
                </option>
              ))}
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
            noun={filtered ? "matching posts" : "posts"}
            onPage={(page) => {
              setSelected(new Set());
              setFilters({ page });
            }}
          />
        }
      >
        {error && (
          <div role="alert" className="border-b border-destructive/30 bg-destructive/5 px-6 py-3 text-sm text-destructive">
            {formErrorFrom(error, "Couldn't load the posts.")}
          </div>
        )}
        <BulkFailures noun="post" failures={failures} onDismiss={() => setFailures([])} />
        <ListTable
          minWidth="min-w-[1080px]"
          head={
            <>
              {perms.canDelete && (
                <Th className="w-10">
                  <input
                    type="checkbox"
                    aria-label="Select every post on this page"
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
              <SortableTh field="kind" state={sortState} onSort={onSort}>Type</SortableTh>
              <SortableTh field="status" state={sortState} onSort={onSort}>Status</SortableTh>
              <SortableTh field="published_at" state={sortState} onSort={onSort}>Published</SortableTh>
              <SortableTh field="publish_at" state={sortState} onSort={onSort}>Goes out</SortableTh>
              <Th>Author</Th>
              <SortableTh field="updated_at" state={sortState} onSort={onSort}>Last changed</SortableTh>
            </>
          }
        >
          {rows.map((post) => (
            <Tr
              key={post.id}
              highlight={selected.has(post.id)}
              onClick={() => router.push(`/website/posts/${post.id}`)}
            >
              {perms.canDelete && (
                <Td>
                  {/* Ticking a row must not open it. */}
                  <span onClick={(e) => e.stopPropagation()} className="flex">
                    <input
                      type="checkbox"
                      aria-label={`Select ${post.title}`}
                      checked={selected.has(post.id)}
                      onChange={() => toggleOne(post.id)}
                      className="size-3.5 cursor-pointer"
                    />
                  </span>
                </Td>
              )}
              <Td>
                {post.cover ? (
                  <MediaThumb file={post.cover} className="size-10" />
                ) : (
                  <span className="block size-10 rounded-md border border-dashed border-border" aria-hidden="true" />
                )}
              </Td>
              <Td className="max-w-[22rem]">
                <span className="flex items-center gap-1.5">
                  <span className="truncate font-medium" title={post.title}>
                    {post.title}
                  </span>
                  {post.is_pinned && (
                    <span
                      className="inline-flex shrink-0 items-center gap-1 rounded bg-muted px-1.5 py-0.5 text-[11px] text-muted-foreground"
                      title="Pinned: stays at the top of the news"
                    >
                      <Pin className="size-3" aria-hidden="true" />
                      Pinned
                    </span>
                  )}
                </span>
                <span className="block truncate font-mono text-xs text-muted-foreground" title={post.path}>
                  {post.path}
                </span>
              </Td>
              <Td className="whitespace-nowrap">{POST_KIND_LABELS[post.kind] ?? post.kind}</Td>
              <Td>
                <StatusPill tone={POST_STATUS_TONE[post.status] ?? "neutral"}>
                  {POST_STATUS_LABELS[post.status] ?? post.status}
                </StatusPill>
              </Td>
              <Td className="whitespace-nowrap">
                {post.published_at ? formatDateTime(post.published_at) : <span className="text-muted-foreground">Not yet</span>}
              </Td>
              <Td className="whitespace-nowrap">
                {post.status === "scheduled" && post.publish_at ? formatDateTime(post.publish_at) : ""}
              </Td>
              <Td className="max-w-[10rem] truncate" title={post.author?.name}>
                {post.author?.name ?? ""}
              </Td>
              <Td className="whitespace-nowrap text-muted-foreground">{formatDateTime(post.updated_at)}</Td>
            </Tr>
          ))}
          {rows.length === 0 && (
            <Tr>
              <Td colSpan={colCount} align="center">
                <span className="text-muted-foreground">
                  {data === undefined && !error
                    ? "Loading posts…"
                    : filtered
                      ? "No posts match these filters."
                      : "No posts yet. Write the first piece of news."}
                </span>
              </Td>
            </Tr>
          )}
        </ListTable>
      </ListPage>

      <ConfirmDialog
        open={confirmOpen}
        title={`Delete ${plural(selected.size)}?`}
        message="They are deleted for good. Any that are public come off the site straight away."
        confirmLabel="Delete permanently"
        destructive
        pending={bulk.isPending}
        error={bulk.error ? formErrorFrom(bulk.error, "Couldn't delete the posts.") : undefined}
        onConfirm={() => bulk.mutate()}
        onCancel={() => setConfirmOpen(false)}
      />
    </>
  );
}

export function PostListContent() {
  return <WebsiteGate>{() => <PostListInner />}</WebsiteGate>;
}
