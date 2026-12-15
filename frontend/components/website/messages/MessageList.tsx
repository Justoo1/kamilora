"use client";

/**
 * Messages: what visitors sent through the site's forms. Four boxes (Inbox,
 * Spam, Archived, All); the box, search, the form and status filters, the
 * sorted column and the page live in the URL (CB-16). Ticked messages can be
 * filed together (read, replied, archived, spam, not spam) or deleted.
 */

import { useMemo, useState } from "react";
import { useRouter } from "next/navigation";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { ConfirmDialog } from "@/components/shared/ConfirmDialog";
import { SearchableSelect } from "@/components/shared/SearchableSelect";
import {
  FilterInput,
  FilterSelect,
  GhostButton,
  ListPage,
  ListTable,
  Pager,
  SortableTh,
  StatusPill,
  TabRow,
  Td,
  Th,
  Tr,
} from "@/components/erp";
import { WebsiteGate } from "@/components/website/WebsiteGate";
import { useSettings } from "@/context/settings-context";
import { formErrorFrom } from "@/lib/api-errors";
import { nextSort, sortParam, type SortDir } from "@/lib/list-sort";
import { queryKeys } from "@/lib/query-keys";
import { toast } from "@/lib/toast";
import { useAppPermissions } from "@/lib/use-app-permissions";
import { useUrlFilters } from "@/lib/use-url-filters";
import {
  SUBMISSION_STATUS_LABELS,
  SUBMISSION_STATUS_TONE,
  WEB_LIMITS,
  bulkDeleteSubmissions,
  bulkStatusSubmissions,
  fetchFormOptions,
  listSubmissions,
  type SubmissionStatus,
} from "@/lib/website";

const PAGE_SIZE = 25;

const FILTER_DEFAULTS = {
  q: "",
  box: "",
  form_id: "",
  status: "",
  page: 1,
  sort: "",
  dir: "asc" as SortDir,
};

/** "" is the inbox: the server's default when no `box` is sent. */
type Box = "" | "spam" | "archived" | "all";

const BOX_TABS: { key: Box | "inbox"; label: string }[] = [
  { key: "inbox", label: "Inbox" },
  { key: "spam", label: "Spam" },
  { key: "archived", label: "Archived" },
  { key: "all", label: "All" },
];

/** The statuses a box can hold, so the status filter never offers rows the
 *  box would not show. Spam and Archived hold one status each: no filter. */
const BOX_STATUSES: Record<Box, SubmissionStatus[]> = {
  "": ["new", "read", "replied"],
  spam: [],
  archived: [],
  all: ["new", "read", "replied", "spam", "archived"],
};

interface BulkAction {
  status: SubmissionStatus;
  label: string;
  /** What the toast says was done to the messages. */
  done: string;
  title?: string;
}

const ACTIONS: Record<string, BulkAction> = {
  read: { status: "read", label: "Mark read", done: "marked read" },
  replied: { status: "replied", label: "Mark replied", done: "marked replied" },
  archive: { status: "archived", label: "Archive", done: "archived" },
  spam: { status: "spam", label: "Mark as spam", done: "marked as spam" },
  notSpam: { status: "read", label: "Not spam", done: "moved back to the inbox", title: "Moves them back to the inbox as read" },
  toInbox: { status: "read", label: "Move to inbox", done: "moved back to the inbox", title: "Moves them back to the inbox as read" },
};

const BOX_ACTIONS: Record<Box, BulkAction[]> = {
  "": [ACTIONS.read, ACTIONS.replied, ACTIONS.archive, ACTIONS.spam],
  spam: [ACTIONS.notSpam],
  archived: [ACTIONS.toInbox, ACTIONS.spam],
  all: [ACTIONS.read, ACTIONS.replied, ACTIONS.archive, ACTIONS.spam, ACTIONS.notSpam],
};

const plural = (n: number) => `${n} message${n === 1 ? "" : "s"}`;

function MessageListInner() {
  const router = useRouter();
  const queryClient = useQueryClient();
  const { formatDateTime } = useSettings();
  const perms = useAppPermissions("website");
  const { filters, setFilters } = useUrlFilters(FILTER_DEFAULTS);

  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [deleteOpen, setDeleteOpen] = useState(false);
  const [actionError, setActionError] = useState<string | null>(null);

  const box: Box = filters.box === "spam" || filters.box === "archived" || filters.box === "all" ? filters.box : "";
  const statuses = BOX_STATUSES[box];
  // A status from another box's link is dropped, never sent: the server lets
  // `status` win over `box`, which would show rows the tab does not name.
  const status = statuses.includes(filters.status as SubmissionStatus) ? (filters.status as SubmissionStatus) : undefined;

  const { data: forms } = useQuery({
    queryKey: queryKeys.website.forms.options(),
    queryFn: fetchFormOptions,
  });
  const formOptions = useMemo(
    () => [
      { value: "", label: "All forms" },
      ...(forms ?? []).map((f) => ({ value: f.id, label: f.is_active ? f.name : `${f.name} (switched off)` })),
    ],
    [forms],
  );

  const params = {
    q: filters.q.trim() || undefined,
    form_id: filters.form_id || undefined,
    status,
    box: box || undefined,
    sort: sortParam(filters.sort, filters.dir),
    page: filters.page,
    size: PAGE_SIZE,
  };
  const sortState = { sort: filters.sort, dir: filters.dir };

  const { data, isFetching, error } = useQuery({
    queryKey: queryKeys.website.submissions.list(params),
    queryFn: () => listSubmissions(params),
    placeholderData: (prev) => prev,
  });
  const rows = data?.items ?? [];

  const invalidate = () => {
    queryClient.invalidateQueries({ queryKey: queryKeys.website.submissions.all() });
    queryClient.invalidateQueries({ queryKey: queryKeys.website.dashboard() });
    queryClient.invalidateQueries({ queryKey: [...queryKeys.website.forms.all(), "list"] });
  };

  const statusMutation = useMutation({
    mutationFn: (action: BulkAction) => bulkStatusSubmissions([...selected], action.status),
    onMutate: () => setActionError(null),
    onSuccess: (result, action) => {
      setSelected(new Set());
      toast(result.updated > 0 ? `${plural(result.updated)} ${action.done}` : "Nothing needed changing", result.updated > 0 ? "success" : "info");
      invalidate();
    },
    onError: (err) => setActionError(formErrorFrom(err, "Couldn't change the messages.")),
  });

  const deleteMutation = useMutation({
    mutationFn: () => bulkDeleteSubmissions([...selected]),
    onSuccess: (result) => {
      setSelected(new Set());
      setDeleteOpen(false);
      toast(`Deleted ${plural(result.deleted)}`);
      invalidate();
    },
  });

  const changeFilters = (patch: Partial<typeof FILTER_DEFAULTS>) => {
    setSelected(new Set());
    setActionError(null);
    setFilters({ page: 1, ...patch });
  };
  const onSort = (field: string) => changeFilters(nextSort(sortState, field));

  const canSelect = perms.canUpdate || perms.canDelete;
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

  const filtered = Boolean(filters.q || filters.form_id || status);
  const colCount = canSelect ? 7 : 6;
  const boxNoun = box === "spam" ? "spam messages" : box === "archived" ? "archived messages" : "messages";
  const busy = statusMutation.isPending || deleteMutation.isPending;

  return (
    <>
      <ListPage
        title="Messages"
        crumbs={[{ label: "Website", href: "/website" }]}
        scrollKey={`${box}-${filters.page}`}
        actions={
          selected.size > 0 ? (
            <div className="flex flex-wrap items-center justify-end gap-2">
              <span className="text-[13px] text-muted-foreground">{selected.size} ticked</span>
              {perms.canUpdate &&
                BOX_ACTIONS[box].map((action) => (
                  <GhostButton
                    key={action.label}
                    title={action.title}
                    disabled={busy}
                    onClick={() => statusMutation.mutate(action)}
                  >
                    {action.label}
                  </GhostButton>
                ))}
              {perms.canDelete && (
                <GhostButton
                  disabled={busy}
                  onClick={() => {
                    deleteMutation.reset();
                    setDeleteOpen(true);
                  }}
                >
                  Delete ({selected.size})
                </GhostButton>
              )}
            </div>
          ) : undefined
        }
        filters={
          <>
            <FilterInput
              type="search"
              placeholder="Search name, email or message…"
              aria-label="Search messages"
              maxLength={WEB_LIMITS.search}
              value={filters.q}
              onChange={(e) => changeFilters({ q: e.target.value })}
            />
            <SearchableSelect
              className="sm:w-56"
              value={filters.form_id}
              onChange={(v) => changeFilters({ form_id: v })}
              options={formOptions}
              placeholder="All forms"
              searchPlaceholder="Search forms…"
            />
            {statuses.length > 0 && (
              <FilterSelect
                aria-label="Status"
                value={status ?? ""}
                onChange={(e) => changeFilters({ status: e.target.value })}
              >
                <option value="">Every status</option>
                {statuses.map((s) => (
                  <option key={s} value={s}>
                    {SUBMISSION_STATUS_LABELS[s]}
                  </option>
                ))}
              </FilterSelect>
            )}
          </>
        }
        footer={
          <Pager
            page={data?.page ?? filters.page}
            pages={data?.pages ?? 1}
            size={data?.size ?? PAGE_SIZE}
            total={data?.total ?? 0}
            busy={isFetching}
            noun={filtered ? `matching ${boxNoun}` : boxNoun}
            onPage={(page) => {
              setSelected(new Set());
              setFilters({ page });
            }}
          />
        }
      >
        <TabRow
          tabs={BOX_TABS}
          value={box || "inbox"}
          onChange={(key) => changeFilters({ box: key === "inbox" ? "" : key, status: "" })}
        />
        {box === "spam" && (
          <p className="border-b border-border px-6 py-2.5 text-[13px] text-muted-foreground">
            Messages that look like they were sent by a program land here. Spam is deleted automatically after 30
            days. If one is real, tick it and choose Not spam.
          </p>
        )}
        {error && (
          <div role="alert" className="border-b border-destructive/30 bg-destructive/5 px-6 py-3 text-sm text-destructive">
            {formErrorFrom(error, "Couldn't load the messages.")}
          </div>
        )}
        {actionError && (
          <div role="alert" className="border-b border-destructive/30 bg-destructive/5 px-6 py-3 text-sm text-destructive">
            {actionError}
          </div>
        )}
        <ListTable
          minWidth="min-w-[1000px]"
          head={
            <>
              {canSelect && (
                <Th className="w-0">
                  <input
                    type="checkbox"
                    aria-label="Select every message on this page"
                    checked={allOnPageSelected}
                    onChange={toggleAll}
                    className="size-3.5"
                  />
                </Th>
              )}
              <SortableTh field="submitter_name" state={sortState} onSort={onSort}>Name</SortableTh>
              <SortableTh field="submitter_email" state={sortState} onSort={onSort}>Email</SortableTh>
              <Th>Message</Th>
              <Th>Form</Th>
              <SortableTh field="created_at" state={sortState} onSort={onSort}>Received</SortableTh>
              <SortableTh field="status" state={sortState} onSort={onSort}>Status</SortableTh>
            </>
          }
        >
          {rows.map((m) => {
            const isNew = m.status === "new";
            const who = m.submitter_name ?? m.submitter_email ?? "a visitor";
            return (
              <Tr
                key={m.id}
                highlight={selected.has(m.id)}
                data-new={isNew ? "true" : undefined}
                onClick={() => router.push(`/website/messages/${m.id}`)}
              >
                {canSelect && (
                  <Td>
                    <input
                      type="checkbox"
                      aria-label={`Select the message from ${who}`}
                      checked={selected.has(m.id)}
                      onClick={(e) => e.stopPropagation()}
                      onChange={() => toggleOne(m.id)}
                      className="size-3.5"
                    />
                  </Td>
                )}
                <Td className="max-w-[12rem]">
                  <span className="flex items-center gap-2">
                    {isNew && <span className="size-2 shrink-0 rounded-full bg-blue-500" aria-hidden="true" />}
                    <span
                      className={`block truncate ${isNew ? "font-semibold text-foreground" : ""}`}
                      title={m.submitter_name ?? undefined}
                    >
                      {m.submitter_name ?? <span className="font-normal text-muted-foreground">No name</span>}
                    </span>
                  </span>
                </Td>
                <Td className="max-w-[14rem] truncate" title={m.submitter_email ?? undefined}>
                  {m.submitter_email ?? <span className="text-muted-foreground">No email</span>}
                </Td>
                <Td className="max-w-[22rem]">
                  <span className={`block truncate ${isNew ? "font-medium text-foreground" : "text-muted-foreground"}`} title={m.preview}>
                    {m.preview || "No text"}
                  </span>
                  {m.status === "spam" && m.spam_reason && (
                    <span className="block truncate text-xs text-muted-foreground" title={m.spam_reason}>
                      Why: {m.spam_reason}
                    </span>
                  )}
                </Td>
                <Td className="max-w-[12rem] truncate" title={m.form.name}>
                  {m.form.name}
                </Td>
                <Td className="whitespace-nowrap">{formatDateTime(m.created_at)}</Td>
                <Td>
                  <StatusPill tone={SUBMISSION_STATUS_TONE[m.status]}>{SUBMISSION_STATUS_LABELS[m.status]}</StatusPill>
                </Td>
              </Tr>
            );
          })}
          {rows.length === 0 && (
            <Tr>
              <Td colSpan={colCount} align="center">
                <span className="text-muted-foreground">
                  {data === undefined && !error
                    ? "Loading messages…"
                    : filtered
                      ? "No message matches these filters."
                      : box === "spam"
                        ? "No spam."
                        : box === "archived"
                          ? "Nothing archived."
                          : box === "all"
                            ? "No messages yet."
                            : "The inbox is empty."}
                </span>
              </Td>
            </Tr>
          )}
        </ListTable>
      </ListPage>

      <ConfirmDialog
        open={deleteOpen}
        title={`Delete ${plural(selected.size)}?`}
        message="They are gone for good. To keep a message out of the inbox without losing it, archive it."
        confirmLabel="Delete"
        destructive
        pending={deleteMutation.isPending}
        error={deleteMutation.error ?? undefined}
        onConfirm={() => deleteMutation.mutate()}
        onCancel={() => setDeleteOpen(false)}
      />
    </>
  );
}

export function MessageList() {
  return <WebsiteGate>{() => <MessageListInner />}</WebsiteGate>;
}
