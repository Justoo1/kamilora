"use client";

/**
 * The site's pages. Search (title, address), a status filter and the sorted
 * column live in the URL. A page is opened in the editor by clicking its row;
 * "New page" starts from a ready-made layout or a copy of another page.
 */

import { useMemo, useState } from "react";
import { useRouter } from "next/navigation";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Home, Plus, Trash2 } from "lucide-react";

import { ConfirmDialog } from "@/components/shared/ConfirmDialog";
import { Modal } from "@/components/shared/Modal";
import { SearchableSelect } from "@/components/shared/SearchableSelect";
import {
  ErpInput,
  Field,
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
import { fieldErrorsFrom, formErrorFrom, type FieldErrors } from "@/lib/api-errors";
import { nextSort, sortParam, type SortDir } from "@/lib/list-sort";
import { queryKeys } from "@/lib/query-keys";
import { toast } from "@/lib/toast";
import { useAppPermissions } from "@/lib/use-app-permissions";
import { useUrlFilters } from "@/lib/use-url-filters";
import {
  PAGE_STATUS_LABELS,
  WEB_LIMITS,
  bulkDeletePages,
  createPage,
  fetchPageOptions,
  fetchPageTemplates,
  listPages,
  slugProblem,
  slugify,
  type BulkDeleteFailure,
  type PageListItem,
} from "@/lib/website";

const FILTER_DEFAULTS = { q: "", status: "", page: 1, sort: "", dir: "asc" as SortDir };
const PAGE_SIZE = 25;

const STATUS_OPTIONS = [
  { value: "", label: "All pages" },
  { value: "published", label: "Published" },
  { value: "draft", label: "Draft" },
  { value: "changed", label: "Published, with unpublished changes" },
];

export function pageStatus(page: Pick<PageListItem, "status" | "has_unpublished_changes">): {
  label: string;
  tone: "good" | "warn" | "neutral";
} {
  if (page.status === "published") {
    return page.has_unpublished_changes
      ? { label: "Published, changes not yet public", tone: "warn" }
      : { label: PAGE_STATUS_LABELS.published, tone: "good" };
  }
  return { label: PAGE_STATUS_LABELS.draft, tone: "neutral" };
}

// ── New page ──────────────────────────────────────────────────────────────────

function NewPageDialog({ onClose }: { onClose: () => void }) {
  const router = useRouter();
  const queryClient = useQueryClient();
  const [title, setTitle] = useState("");
  const [slug, setSlug] = useState("");
  const [slugTouched, setSlugTouched] = useState(false);
  const [start, setStart] = useState("template:blank");
  const [errors, setErrors] = useState<FieldErrors>({});

  const { data: templates } = useQuery({ queryKey: queryKeys.website.pages.templates(), queryFn: fetchPageTemplates });
  const { data: pages } = useQuery({ queryKey: queryKeys.website.pages.options(), queryFn: fetchPageOptions });

  const startOptions = useMemo(
    () => [
      ...(templates ?? [{ key: "blank", name: "Blank page", description: "" }]).map((t) => ({
        value: `template:${t.key}`,
        label: t.description ? `${t.name}: ${t.description}` : t.name,
      })),
      ...(pages ?? []).map((p) => ({ value: `copy:${p.id}`, label: `A copy of "${p.title}"` })),
    ],
    [templates, pages],
  );

  const create = useMutation({
    mutationFn: () =>
      createPage({
        title: title.trim(),
        slug: slug.trim() || null,
        template: start.startsWith("template:") ? start.slice(9) : null,
        copy_of: start.startsWith("copy:") ? start.slice(5) : null,
      }),
    onSuccess: async (page) => {
      await queryClient.invalidateQueries({ queryKey: queryKeys.website.pages.all() });
      queryClient.invalidateQueries({ queryKey: queryKeys.website.dashboard() });
      toast("Page created");
      router.push(`/website/pages/${page.id}`);
    },
    onError: (err) => setErrors(fieldErrorsFrom(err)),
  });

  function submit(e: React.FormEvent) {
    e.preventDefault();
    const found: FieldErrors = {};
    if (!title.trim()) found.title = "Title is required.";
    const problem = slugProblem(slug);
    if (problem) found.slug = problem;
    setErrors(found);
    if (Object.keys(found).length === 0) create.mutate();
  }

  const banner = create.error && Object.keys(errors).length === 0 ? formErrorFrom(create.error, "Couldn't create the page.") : null;

  return (
    <form onSubmit={submit} className="space-y-4" noValidate>
      <Field label="Title" required>
        <ErpInput
          autoFocus
          value={title}
          maxLength={WEB_LIMITS.title}
          aria-invalid={errors.title ? true : undefined}
          onChange={(e) => {
            setTitle(e.target.value);
            if (!slugTouched) setSlug(slugify(e.target.value));
            setErrors((x) => ({ ...x, title: "" }));
          }}
        />
        {errors.title && <p className="text-[13px] text-destructive">{errors.title}</p>}
      </Field>
      <Field label="Address" help={`The page will be at /${slug.trim() || "…"}. Lowercase letters, digits and hyphens.`}>
        <ErpInput
          value={slug}
          maxLength={WEB_LIMITS.slug}
          aria-invalid={errors.slug ? true : undefined}
          onChange={(e) => {
            setSlug(e.target.value);
            setSlugTouched(true);
            setErrors((x) => ({ ...x, slug: "" }));
          }}
        />
        {errors.slug && <p className="text-[13px] text-destructive">{errors.slug}</p>}
      </Field>
      <Field label="Start with">
        <SearchableSelect value={start} onChange={setStart} options={startOptions} searchPlaceholder="Search layouts and pages…" />
        {(errors.template || errors.copy_of) && <p className="text-[13px] text-destructive">{errors.template || errors.copy_of}</p>}
      </Field>
      {banner && (
        <p role="alert" className="text-sm text-destructive">
          {banner}
        </p>
      )}
      <div className="flex justify-end gap-2 pt-2">
        <GhostButton onClick={onClose}>Cancel</GhostButton>
        <PrimaryButton type="submit" disabled={create.isPending}>
          {create.isPending ? "Creating…" : "Create page"}
        </PrimaryButton>
      </div>
    </form>
  );
}

// ── The list ──────────────────────────────────────────────────────────────────

function PageListInner() {
  const router = useRouter();
  const queryClient = useQueryClient();
  const { formatDateTime } = useSettings();
  const { filters, setFilters } = useUrlFilters(FILTER_DEFAULTS);
  const perms = useAppPermissions("website");
  const [creating, setCreating] = useState(false);
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [confirming, setConfirming] = useState(false);
  const [failures, setFailures] = useState<BulkDeleteFailure[]>([]);

  const params = {
    q: filters.q.trim() || undefined,
    status: filters.status || undefined,
    sort: sortParam(filters.sort, filters.dir),
    page: filters.page,
    size: PAGE_SIZE,
  };
  const sortState = { sort: filters.sort, dir: filters.dir };
  const { data, isFetching, error } = useQuery({
    queryKey: queryKeys.website.pages.list(params),
    queryFn: () => listPages(params),
  });
  const rows = data?.items ?? [];
  const onSort = (field: string) => setFilters({ ...nextSort(sortState, field), page: 1 });
  const filtered = Boolean(filters.q || filters.status);

  const allOnPage = rows.length > 0 && rows.every((r) => selected.has(r.id));
  const toggleAll = () =>
    setSelected((prev) => {
      const next = new Set(prev);
      for (const r of rows) {
        if (allOnPage) next.delete(r.id);
        else next.add(r.id);
      }
      return next;
    });
  const toggleOne = (id: string) =>
    setSelected((prev) => {
      const next = new Set(prev);
      if (!next.delete(id)) next.add(id);
      return next;
    });

  const remove = useMutation({
    mutationFn: () => bulkDeletePages([...selected]),
    onSuccess: async (result) => {
      setConfirming(false);
      setSelected(new Set(result.failed.map((f) => f.id)));
      setFailures(result.failed);
      await queryClient.invalidateQueries({ queryKey: queryKeys.website.all() });
      if (result.deleted > 0) toast(result.deleted === 1 ? "1 page deleted" : `${result.deleted} pages deleted`);
    },
  });

  const colSpan = perms.canDelete ? 6 : 5;

  return (
    <ListPage
      title="Pages"
      crumbs={[{ label: "Website", href: "/website" }]}
      actions={
        <>
          {perms.canDelete && selected.size > 0 && (
            <GhostButton onClick={() => setConfirming(true)}>
              <Trash2 className="size-3.5" aria-hidden="true" />
              Delete ({selected.size})
            </GhostButton>
          )}
          {perms.canCreate && (
            <PrimaryButton onClick={() => setCreating(true)}>
              <Plus className="size-3.5" aria-hidden="true" />
              New page
            </PrimaryButton>
          )}
        </>
      }
      filters={
        <>
          <FilterInput
            type="search"
            placeholder="Search title or address…"
            aria-label="Search pages"
            maxLength={WEB_LIMITS.search}
            value={filters.q}
            onChange={(e) => setFilters({ q: e.target.value, page: 1 })}
          />
          <FilterSelect aria-label="Status" value={filters.status} onChange={(e) => setFilters({ status: e.target.value, page: 1 })}>
            {STATUS_OPTIONS.map((o) => (
              <option key={o.value} value={o.value}>
                {o.label}
              </option>
            ))}
          </FilterSelect>
        </>
      }
      footer={
        data ? (
          <Pager page={data.page} pages={data.pages} size={data.size} total={data.total} onPage={(page) => setFilters({ page })} busy={isFetching} noun="pages" />
        ) : undefined
      }
      scrollKey={filters.page}
    >
      {error && (
        <div className="border-b border-destructive/30 bg-destructive/5 px-6 py-3 text-sm text-destructive">
          {formErrorFrom(error, "Couldn't load the pages.")}
        </div>
      )}
      {failures.length > 0 && (
        <div role="alert" className="border-b border-amber-500/30 bg-amber-500/5 px-6 py-3 text-sm">
          <p className="font-medium">{failures.length === 1 ? "1 page was not deleted:" : `${failures.length} pages were not deleted:`}</p>
          <ul className="mt-1 list-disc pl-5">
            {failures.map((f) => (
              <li key={f.id}>
                {f.label}: {f.reason}
              </li>
            ))}
          </ul>
          <button type="button" className="mt-2 text-xs underline" onClick={() => setFailures([])}>
            Dismiss
          </button>
        </div>
      )}
      <ListTable
        minWidth="min-w-[860px]"
        head={
          <>
            {perms.canDelete && (
              <Th>
                <input type="checkbox" aria-label="Select every page on this screen" checked={allOnPage} onChange={toggleAll} />
              </Th>
            )}
            <SortableTh field="title" state={sortState} onSort={onSort}>Title</SortableTh>
            <SortableTh field="slug" state={sortState} onSort={onSort}>Address</SortableTh>
            <SortableTh field="status" state={sortState} onSort={onSort}>Status</SortableTh>
            <SortableTh field="published_at" state={sortState} onSort={onSort}>Published</SortableTh>
            <SortableTh field="updated_at" state={sortState} onSort={onSort}>Last changed</SortableTh>
          </>
        }
      >
        {rows.map((p) => {
          const status = pageStatus(p);
          return (
            <Tr key={p.id} highlight={selected.has(p.id)} onClick={() => router.push(`/website/pages/${p.id}`)}>
              {perms.canDelete && (
                <Td>
                  <input
                    type="checkbox"
                    aria-label={`Select ${p.title}`}
                    checked={selected.has(p.id)}
                    onClick={(e) => e.stopPropagation()}
                    onChange={() => toggleOne(p.id)}
                  />
                </Td>
              )}
              <Td className="max-w-[18rem]">
                <span className="flex items-center gap-1.5">
                  {p.is_home && (
                    <span title="Home page" className="shrink-0 text-muted-foreground">
                      <Home className="size-3.5" aria-label="Home page" />
                    </span>
                  )}
                  <span className="truncate font-medium" title={p.title}>
                    {p.title}
                  </span>
                </span>
                <span className="text-xs text-muted-foreground">
                  {p.block_count === 1 ? "1 block" : `${p.block_count} blocks`}
                </span>
              </Td>
              <Td className="max-w-[14rem] truncate font-mono text-xs" title={p.path}>
                {p.path}
              </Td>
              <Td>
                <StatusPill tone={status.tone}>{status.label}</StatusPill>
              </Td>
              <Td className="whitespace-nowrap">
                {p.published_at ? formatDateTime(p.published_at) : <span className="text-muted-foreground">Not published</span>}
              </Td>
              <Td className="whitespace-nowrap">
                {formatDateTime(p.updated_at)}
                {p.updated_by && <span className="block max-w-[12rem] truncate text-xs text-muted-foreground" title={p.updated_by.name}>{p.updated_by.name}</span>}
              </Td>
            </Tr>
          );
        })}
        {rows.length === 0 && (
          <Tr>
            <Td colSpan={colSpan} align="center">
              <span className="text-muted-foreground">
                {data === undefined && !error ? "Loading pages…" : filtered ? "No pages match these filters." : "No pages yet. Create the first one."}
              </span>
            </Td>
          </Tr>
        )}
      </ListTable>

      <Modal open={creating} onClose={() => setCreating(false)} title="New page">
        {creating && <NewPageDialog onClose={() => setCreating(false)} />}
      </Modal>
      <ConfirmDialog
        open={confirming}
        title={selected.size === 1 ? "Delete this page?" : `Delete ${selected.size} pages?`}
        message="Deleted pages leave the site at once, with their drafts and earlier versions. Links to them will stop working. This can't be undone."
        pending={remove.isPending}
        error={remove.error ? formErrorFrom(remove.error, "Couldn't delete.") : null}
        onConfirm={() => remove.mutate()}
        onCancel={() => {
          setConfirming(false);
          remove.reset();
        }}
      />
    </ListPage>
  );
}

export function PageListContent() {
  return <WebsiteGate>{() => <PageListInner />}</WebsiteGate>;
}
