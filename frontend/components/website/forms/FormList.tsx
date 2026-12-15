"use client";

/**
 * Forms: what visitors fill in on the site. Search, the active filter, the
 * sorted column and the page live in the URL (CB-16). A form that is on a
 * page can't be deleted; the reasons come back from the server and are shown.
 */

import { useState } from "react";
import Link from "next/link";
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
import { WebsiteGate } from "@/components/website/WebsiteGate";
import { useSettings } from "@/context/settings-context";
import { formErrorFrom } from "@/lib/api-errors";
import { nextSort, sortParam, type SortDir } from "@/lib/list-sort";
import { queryKeys } from "@/lib/query-keys";
import { toast } from "@/lib/toast";
import { useAppPermissions } from "@/lib/use-app-permissions";
import { useUrlFilters } from "@/lib/use-url-filters";
import { WEB_LIMITS, bulkDeleteForms, listForms, type BulkDeleteResult } from "@/lib/website";

const PAGE_SIZE = 25;

const FILTER_DEFAULTS = {
  q: "",
  active: "",
  page: 1,
  sort: "",
  dir: "asc" as SortDir,
};

const ACTIVE_LABELS: Record<string, string> = {
  "": "Active and switched off",
  yes: "Active",
  no: "Switched off",
};

const plural = (n: number) => `${n} form${n === 1 ? "" : "s"}`;

function FormListInner() {
  const router = useRouter();
  const queryClient = useQueryClient();
  const { formatDateTime } = useSettings();
  const perms = useAppPermissions("website");
  const { filters, setFilters } = useUrlFilters(FILTER_DEFAULTS);

  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [bulkOpen, setBulkOpen] = useState(false);
  const [deleteResult, setDeleteResult] = useState<BulkDeleteResult | null>(null);

  const active = filters.active === "yes" ? true : filters.active === "no" ? false : undefined;
  const params = {
    q: filters.q.trim() || undefined,
    active,
    sort: sortParam(filters.sort, filters.dir),
    page: filters.page,
    size: PAGE_SIZE,
  };
  const sortState = { sort: filters.sort, dir: filters.dir };

  const { data, isFetching, error } = useQuery({
    queryKey: queryKeys.website.forms.list(params),
    queryFn: () => listForms(params),
    placeholderData: (prev) => prev,
  });
  const rows = data?.items ?? [];

  const bulkMutation = useMutation({
    mutationFn: () => bulkDeleteForms([...selected]),
    onSuccess: (result) => {
      setBulkOpen(false);
      // What could not be deleted stays ticked, so it is easy to see which.
      setSelected(new Set(result.failed.map((f) => f.id)));
      setDeleteResult(result);
      if (result.deleted > 0) toast(`Deleted ${plural(result.deleted)}`);
      queryClient.invalidateQueries({ queryKey: queryKeys.website.forms.all() });
      queryClient.invalidateQueries({ queryKey: queryKeys.website.submissions.all() });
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

  const filtered = Boolean(filters.q || filters.active);
  const colCount = perms.canDelete ? 7 : 6;

  return (
    <>
      <ListPage
        title="Forms"
        crumbs={[{ label: "Website", href: "/website" }]}
        scrollKey={filters.page}
        actions={
          <div className="flex flex-wrap items-center gap-2">
            {perms.canDelete && selected.size > 0 && (
              <GhostButton
                onClick={() => {
                  bulkMutation.reset();
                  setBulkOpen(true);
                }}
              >
                Delete ({selected.size})
              </GhostButton>
            )}
            {perms.canCreate && (
              <PrimaryButton onClick={() => router.push("/website/forms/new")}>
                <Plus className="size-3.5" aria-hidden="true" />
                New form
              </PrimaryButton>
            )}
          </div>
        }
        filters={
          <>
            <FilterInput
              type="search"
              placeholder="Search by name…"
              aria-label="Search forms"
              maxLength={WEB_LIMITS.search}
              value={filters.q}
              onChange={(e) => changeFilters({ q: e.target.value })}
            />
            <FilterSelect
              aria-label="Active or switched off"
              value={filters.active in ACTIVE_LABELS ? filters.active : ""}
              onChange={(e) => changeFilters({ active: e.target.value })}
            >
              {Object.entries(ACTIVE_LABELS).map(([value, label]) => (
                <option key={value} value={value}>
                  {label}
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
            noun={filtered ? "matching forms" : "forms"}
            onPage={(page) => {
              setSelected(new Set());
              setFilters({ page });
            }}
          />
        }
      >
        {error && (
          <div role="alert" className="border-b border-destructive/30 bg-destructive/5 px-6 py-3 text-sm text-destructive">
            {formErrorFrom(error, "Couldn't load the forms.")}
          </div>
        )}
        {deleteResult && (
          <div
            role="status"
            className="flex items-start justify-between gap-4 border-b border-border bg-muted/40 px-6 py-3 text-sm"
          >
            <div className="min-w-0">
              <p className="font-medium text-foreground">
                {plural(deleteResult.deleted)} deleted.
                {deleteResult.failed.length > 0 && ` ${deleteResult.failed.length} could not be deleted:`}
              </p>
              {deleteResult.failed.length > 0 && (
                <ul className="mt-1 list-disc space-y-0.5 pl-5 text-muted-foreground">
                  {deleteResult.failed.map((f) => (
                    <li key={f.id} className="break-words">
                      <span className="font-medium text-foreground">{f.label}</span>: {f.reason}
                    </li>
                  ))}
                </ul>
              )}
            </div>
            <button
              type="button"
              onClick={() => setDeleteResult(null)}
              className="shrink-0 text-xs text-muted-foreground hover:text-foreground"
            >
              Dismiss
            </button>
          </div>
        )}
        <ListTable
          minWidth="min-w-[900px]"
          head={
            <>
              {perms.canDelete && (
                <Th className="w-0">
                  <input
                    type="checkbox"
                    aria-label="Select every form on this page"
                    checked={allOnPageSelected}
                    onChange={toggleAll}
                    className="size-3.5"
                  />
                </Th>
              )}
              <SortableTh field="name" state={sortState} onSort={onSort}>Name</SortableTh>
              <Th align="right">Questions</Th>
              <Th>Messages</Th>
              <Th>Used on</Th>
              <SortableTh field="is_active" state={sortState} onSort={onSort}>Active</SortableTh>
              <SortableTh field="updated_at" state={sortState} onSort={onSort}>Last changed</SortableTh>
            </>
          }
        >
          {rows.map((form) => {
            const usedOn = form.used_on.join(", ");
            return (
              <Tr
                key={form.id}
                highlight={selected.has(form.id)}
                onClick={() => router.push(`/website/forms/${form.id}`)}
              >
                {perms.canDelete && (
                  <Td>
                    <input
                      type="checkbox"
                      aria-label={`Select ${form.name}`}
                      checked={selected.has(form.id)}
                      onClick={(e) => e.stopPropagation()}
                      onChange={() => toggleOne(form.id)}
                      className="size-3.5"
                    />
                  </Td>
                )}
                <Td className="max-w-[18rem]">
                  <span className="block truncate font-medium" title={form.name}>
                    {form.name}
                  </span>
                </Td>
                <Td align="right" className="tabular-nums">{form.field_count}</Td>
                <Td className="whitespace-nowrap">
                  <Link
                    href={`/website/messages?form_id=${form.id}`}
                    onClick={(e) => e.stopPropagation()}
                    className="tabular-nums text-primary hover:underline"
                    title={`Open the messages sent through ${form.name}`}
                  >
                    {form.submission_count}
                  </Link>
                  {form.new_count > 0 && (
                    <span className="ml-2">
                      <StatusPill tone="info">{form.new_count} new</StatusPill>
                    </span>
                  )}
                </Td>
                <Td className="max-w-[16rem] truncate" title={usedOn || undefined}>
                  {usedOn || <span className="text-muted-foreground">Not on a page</span>}
                </Td>
                <Td>
                  <StatusPill tone={form.is_active ? "good" : "neutral"}>
                    {form.is_active ? "Active" : "Switched off"}
                  </StatusPill>
                </Td>
                <Td className="whitespace-nowrap text-muted-foreground">{formatDateTime(form.updated_at)}</Td>
              </Tr>
            );
          })}
          {rows.length === 0 && (
            <Tr>
              <Td colSpan={colCount} align="center">
                <span className="text-muted-foreground">
                  {data === undefined && !error
                    ? "Loading forms…"
                    : filtered
                      ? "No form matches these filters."
                      : "No forms yet. A form lets visitors write to you from a page."}
                </span>
              </Td>
            </Tr>
          )}
        </ListTable>
      </ListPage>

      <ConfirmDialog
        open={bulkOpen}
        title={`Delete ${plural(selected.size)}?`}
        message="The messages sent through them are deleted too. A form that is on a page is kept: take it off the page first."
        confirmLabel="Delete"
        destructive
        pending={bulkMutation.isPending}
        error={bulkMutation.error ?? undefined}
        onConfirm={() => bulkMutation.mutate()}
        onCancel={() => setBulkOpen(false)}
      />
    </>
  );
}

export function FormList() {
  return <WebsiteGate>{() => <FormListInner />}</WebsiteGate>;
}
