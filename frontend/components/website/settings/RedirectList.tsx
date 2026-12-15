"use client";

/**
 * Redirects: old addresses that send visitors on to new ones. The site adds
 * one itself when a published page, post or event changes address (shown as
 * "Automatic"); people add their own here. Search, sort and page live in the
 * URL; the list is paged and sorted on the server.
 */

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Pencil, Plus, Trash2 } from "lucide-react";

import { ConfirmDialog } from "@/components/shared/ConfirmDialog";
import { Modal } from "@/components/shared/Modal";
import { WebsiteGate } from "@/components/website/WebsiteGate";
import {
  ErpInput,
  Field,
  FilterInput,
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
import { useSettings } from "@/context/settings-context";
import { clearField, fieldErrorsFrom, formErrorFrom, type FieldErrors } from "@/lib/api-errors";
import { nextSort, sortParam, type SortDir } from "@/lib/list-sort";
import { queryKeys } from "@/lib/query-keys";
import { toast } from "@/lib/toast";
import { useUnsavedChanges } from "@/lib/use-unsaved-changes";
import { useUrlFilters } from "@/lib/use-url-filters";
import {
  WEB_LIMITS,
  bulkDeleteRedirects,
  createRedirect,
  deleteRedirect,
  listRedirects,
  updateRedirect,
  type BulkDeleteFailure,
  type Redirect,
} from "@/lib/website";

import { CRUMBS, FieldError } from "./shared";

const PAGE_SIZE = 25;
const FILTER_DEFAULTS = { q: "", page: 1, sort: "", dir: "asc" as SortDir };

const plural = (n: number) => `${n} redirect${n === 1 ? "" : "s"}`;

const isPath = (value: string) => value.startsWith("/") && !value.startsWith("//") && !/\s/.test(value);
const isFullAddress = (value: string) => /^https?:\/\/\S+$/.test(value);
/** A path as the server stores it (`clean_path`): no query, lower case, no trailing slash. */
const cleanPath = (value: string) => value.split("?")[0].split("#")[0].toLowerCase().replace(/\/+$/, "") || "/";

/** Every problem the server would refuse (`RedirectIn`), by field. */
export function redirectProblems(from: string, to: string): FieldErrors {
  const errors: FieldErrors = {};
  const a = from.trim();
  const b = to.trim();
  if (!a) errors.from_path = "Old address is required.";
  else if (!isPath(a)) errors.from_path = "Old address must start with / and have no spaces.";
  if (!b) errors.to_path = "New address is required.";
  else if (!isFullAddress(b) && !isPath(b)) {
    errors.to_path = "New address must start with / and have no spaces, or be a full address starting with http:// or https://.";
  }
  if (!errors.from_path && !errors.to_path && !isFullAddress(b) && cleanPath(a) === cleanPath(b)) {
    errors.to_path = "New address must differ from the old address.";
  }
  return errors;
}

function RedirectDialog({
  redirect,
  onClose,
  onSaved,
}: {
  /** The redirect being changed; null for a new one. */
  redirect: Redirect | null;
  onClose: () => void;
  onSaved: () => void;
}) {
  const [from, setFrom] = useState(redirect?.from_path ?? "");
  const [to, setTo] = useState(redirect?.to_path ?? "");
  const [errors, setErrors] = useState<FieldErrors>({});
  const [formError, setFormError] = useState<string | null>(null);

  const dirty = redirect
    ? from.trim() !== redirect.from_path || to.trim() !== redirect.to_path
    : Boolean(from.trim() || to.trim());

  const mutation = useMutation({
    mutationFn: () => {
      const body = { from_path: from.trim(), to_path: to.trim() };
      return redirect ? updateRedirect(redirect.id, body) : createRedirect(body);
    },
    onSuccess: () => {
      toast("Saved");
      onSaved();
    },
    onError: (err) => {
      setErrors(fieldErrorsFrom(err));
      setFormError(formErrorFrom(err, "Couldn't save the redirect."));
    },
  });

  const { guard, dialog } = useUnsavedChanges(dirty && !mutation.isPending && !mutation.isSuccess);
  const close = () => guard(onClose);

  const submit = (e: React.FormEvent) => {
    e.preventDefault();
    const problems = redirectProblems(from, to);
    setErrors(problems);
    setFormError(null);
    if (Object.keys(problems).length === 0) mutation.mutate();
  };

  const unchanged = redirect !== null && !dirty;

  return (
    <>
      <Modal open onClose={close} title={redirect ? "Change redirect" : "Add a redirect"} maxWidth="max-w-lg">
        <form onSubmit={submit} noValidate className="space-y-4">
          <Field label="Old address" required help="The address on this site that no longer has a page, such as /admissions-2024.">
            <ErpInput
              autoFocus
              value={from}
              maxLength={WEB_LIMITS.path}
              spellCheck={false}
              autoComplete="off"
              placeholder="/old-page"
              aria-invalid={errors.from_path ? true : undefined}
              onChange={(e) => {
                setFrom(e.target.value);
                setErrors((prev) => clearField(prev, "from_path"));
                setFormError(null);
              }}
            />
            <FieldError message={errors.from_path} />
          </Field>
          <Field label="New address" required help="Where visitors are sent instead: a page on this site such as /admissions, or a full address on another site.">
            <ErpInput
              value={to}
              maxLength={WEB_LIMITS.url}
              spellCheck={false}
              autoComplete="off"
              placeholder="/new-page"
              aria-invalid={errors.to_path ? true : undefined}
              onChange={(e) => {
                setTo(e.target.value);
                setErrors((prev) => clearField(prev, "to_path"));
                setFormError(null);
              }}
            />
            <FieldError message={errors.to_path} />
          </Field>

          {redirect?.is_automatic && (
            <p className="rounded-md border border-border bg-muted/40 px-3 py-2 text-[13px] text-muted-foreground">
              The site added this redirect when a published address changed. Once you change it, it is no longer
              marked automatic.
            </p>
          )}
          {formError && (
            <p role="alert" className="text-sm text-destructive">
              {formError}
            </p>
          )}

          <div className="flex justify-end gap-2 pt-1">
            <GhostButton onClick={close} disabled={mutation.isPending}>
              Cancel
            </GhostButton>
            <PrimaryButton
              type="submit"
              disabled={mutation.isPending || unchanged}
              title={unchanged ? "Nothing has changed yet" : undefined}
            >
              {mutation.isPending ? "Saving…" : "Save"}
            </PrimaryButton>
          </div>
        </form>
      </Modal>
      {dialog}
    </>
  );
}

function RedirectListInner() {
  const queryClient = useQueryClient();
  const { formatDate } = useSettings();
  const { filters, setFilters } = useUrlFilters(FILTER_DEFAULTS);

  /** `undefined` = closed, `null` = adding, a redirect = changing it. */
  const [editing, setEditing] = useState<Redirect | null | undefined>(undefined);
  const [toDelete, setToDelete] = useState<Redirect | null>(null);
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [bulkOpen, setBulkOpen] = useState(false);
  const [failed, setFailed] = useState<BulkDeleteFailure[]>([]);

  const params = {
    q: filters.q.trim() || undefined,
    sort: sortParam(filters.sort, filters.dir),
    page: filters.page,
    size: PAGE_SIZE,
  };
  const sortState = { sort: filters.sort, dir: filters.dir };

  const { data, isFetching, error } = useQuery({
    queryKey: queryKeys.website.redirects.list(params),
    queryFn: () => listRedirects(params),
    placeholderData: (prev) => prev,
  });
  const rows = data?.items ?? [];

  const invalidate = () => queryClient.invalidateQueries({ queryKey: queryKeys.website.redirects.all() });

  const deleteMutation = useMutation({
    mutationFn: (id: string) => deleteRedirect(id),
    onSuccess: (_, id) => {
      setToDelete(null);
      setSelected((prev) => {
        const next = new Set(prev);
        next.delete(id);
        return next;
      });
      invalidate();
      toast("Deleted");
    },
  });

  const bulkMutation = useMutation({
    mutationFn: () => bulkDeleteRedirects([...selected]),
    onSuccess: (result) => {
      setSelected(new Set());
      setBulkOpen(false);
      setFailed(result.failed ?? []);
      if (result.deleted > 0) toast(`Deleted ${plural(result.deleted)}`);
      invalidate();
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

  const filtered = Boolean(filters.q.trim());
  const iconButton =
    "flex size-7 items-center justify-center rounded-md text-muted-foreground hover:bg-muted";

  return (
    <>
      <ListPage
        title="Redirects"
        crumbs={CRUMBS}
        scrollKey={filters.page}
        actions={
          <div className="flex flex-wrap items-center gap-2">
            {selected.size > 0 && (
              <GhostButton
                onClick={() => {
                  bulkMutation.reset();
                  setBulkOpen(true);
                }}
              >
                Delete ({selected.size})
              </GhostButton>
            )}
            <PrimaryButton onClick={() => setEditing(null)}>
              <Plus className="size-3.5" aria-hidden="true" />
              Add a redirect
            </PrimaryButton>
          </div>
        }
        filters={
          <FilterInput
            type="search"
            placeholder="Search old or new address…"
            aria-label="Search redirects"
            className="sm:w-64"
            maxLength={WEB_LIMITS.search}
            value={filters.q}
            onChange={(e) => changeFilters({ q: e.target.value })}
          />
        }
        footer={
          <Pager
            page={filters.page}
            pages={data?.pages ?? 1}
            size={PAGE_SIZE}
            total={data?.total ?? 0}
            busy={isFetching}
            noun={filtered ? "matching redirects" : "redirects"}
            onPage={(page) => {
              setSelected(new Set());
              setFilters({ page });
            }}
          />
        }
      >
        {error && (
          <div role="alert" className="border-b border-destructive/30 bg-destructive/5 px-6 py-3 text-sm text-destructive">
            {formErrorFrom(error, "Couldn't load the redirects.")}
          </div>
        )}
        {failed.length > 0 && (
          <div role="alert" className="border-b border-destructive/30 bg-destructive/5 px-6 py-3 text-sm text-destructive">
            <p className="font-medium">{failed.length} could not be deleted:</p>
            <ul className="mt-1 list-disc pl-5">
              {failed.map((f) => (
                <li key={f.id}>
                  {f.label}: {f.reason}
                </li>
              ))}
            </ul>
          </div>
        )}
        <p className="border-b border-border px-6 py-2.5 text-[13px] text-muted-foreground">
          Old addresses that send visitors on to new ones, so links other sites hold keep working. The site adds
          one itself when a published address changes.
        </p>
        <ListTable
          minWidth="min-w-[820px]"
          head={
            <>
              <Th className="w-0">
                <input
                  type="checkbox"
                  aria-label="Select every redirect on this page"
                  checked={allOnPageSelected}
                  onChange={toggleAll}
                  className="size-3.5"
                />
              </Th>
              <SortableTh field="from_path" state={sortState} onSort={onSort}>Old address</SortableTh>
              <SortableTh field="to_path" state={sortState} onSort={onSort}>New address</SortableTh>
              <SortableTh field="is_automatic" state={sortState} onSort={onSort}>Added by</SortableTh>
              <SortableTh field="created_at" state={sortState} onSort={onSort}>Added</SortableTh>
              <Th className="w-0"><span className="sr-only">Actions</span></Th>
            </>
          }
        >
          {rows.map((r) => (
            <Tr key={r.id} highlight={selected.has(r.id)}>
              <Td>
                <input
                  type="checkbox"
                  aria-label={`Select the redirect from ${r.from_path}`}
                  checked={selected.has(r.id)}
                  onChange={() => toggleOne(r.id)}
                  className="size-3.5"
                />
              </Td>
              <Td className="max-w-[18rem] truncate font-mono text-xs" title={r.from_path}>{r.from_path}</Td>
              <Td className="max-w-[20rem] truncate font-mono text-xs" title={r.to_path}>{r.to_path}</Td>
              <Td>
                {r.is_automatic ? (
                  <StatusPill tone="info">Automatic</StatusPill>
                ) : (
                  <StatusPill tone="neutral">By hand</StatusPill>
                )}
              </Td>
              <Td className="whitespace-nowrap">{formatDate(r.created_at)}</Td>
              <Td>
                <div className="flex items-center justify-end gap-1">
                  <button
                    type="button"
                    aria-label={`Change the redirect from ${r.from_path}`}
                    title="Change"
                    onClick={() => setEditing(r)}
                    className={`${iconButton} hover:text-foreground`}
                  >
                    <Pencil className="size-3.5" />
                  </button>
                  <button
                    type="button"
                    aria-label={`Delete the redirect from ${r.from_path}`}
                    title="Delete"
                    onClick={() => {
                      deleteMutation.reset();
                      setToDelete(r);
                    }}
                    className={`${iconButton} hover:text-destructive`}
                  >
                    <Trash2 className="size-3.5" />
                  </button>
                </div>
              </Td>
            </Tr>
          ))}
          {rows.length === 0 && (
            <Tr>
              <Td colSpan={6} align="center">
                <span className="text-muted-foreground">
                  {data === undefined && !error
                    ? "Loading redirects…"
                    : filtered
                      ? "No redirect matches this search."
                      : "No redirects yet."}
                </span>
              </Td>
            </Tr>
          )}
        </ListTable>
      </ListPage>

      {/* Mounted only while open, and keyed, so it starts fresh each time (CB-20). */}
      {editing !== undefined && (
        <RedirectDialog
          key={editing?.id ?? "new"}
          redirect={editing}
          onClose={() => setEditing(undefined)}
          onSaved={() => {
            setEditing(undefined);
            invalidate();
          }}
        />
      )}

      <ConfirmDialog
        open={toDelete !== null}
        title="Delete this redirect?"
        message={
          toDelete
            ? `Visitors who open ${toDelete.from_path} will no longer be sent to ${toDelete.to_path}. They will see "page not found" unless a page has that address.`
            : ""
        }
        confirmLabel="Delete"
        destructive
        pending={deleteMutation.isPending}
        error={deleteMutation.error ?? undefined}
        onConfirm={() => toDelete && deleteMutation.mutate(toDelete.id)}
        onCancel={() => setToDelete(null)}
      />
      <ConfirmDialog
        open={bulkOpen}
        title={`Delete ${plural(selected.size)}?`}
        message="Visitors who open these old addresses will no longer be sent on."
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

export function RedirectList() {
  return <WebsiteGate action="configure">{() => <RedirectListInner />}</WebsiteGate>;
}
