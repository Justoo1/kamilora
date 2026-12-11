"use client";

import { useMemo, useState } from "react";
import { useRouter } from "next/navigation";
import { useQuery } from "@tanstack/react-query";

import {
  AlertCircle,
  FileText,
  FolderInput,
  FolderPlus,
  Search,
  Settings2,
  Tags,
  Trash2,
  Upload,
} from "lucide-react";

import {
  atLeast,
  fileKind,
  formatSize,
  listDocuments,
  personName,
  type DocumentListItem,
} from "@/lib/document-library";
import { queryKeys } from "@/lib/query-keys";
import { useUrlFilters } from "@/lib/use-url-filters";
import { nextSort, sortParam, type SortDir } from "@/lib/list-sort";
import { formErrorFrom } from "@/lib/api-errors";
import { useAppPermissions } from "@/lib/use-app-permissions";
import { useSettings } from "@/context/settings-context";

import {
  EmptyState,
  FilterCheck,
  FilterInput,
  GhostButton,
  ListTable,
  PageHeader,
  Pager,
  PrimaryButton,
  SortableTh,
  Td,
  Th,
  Tr,
  type Crumb,
} from "@/components/erp";
import { SearchableSelect } from "@/components/shared/SearchableSelect";

import { cn } from "@/lib/utils";

import { BulkTagDialog, MoveDialog, NewFolderDialog, TrashDialog, UploadDialog } from "./dialogs";
import { FolderTree } from "./FolderTree";
import {
  LevelBadge,
  LockedBadge,
  TagList,
  libraryCrumbs,
  plural,
  useFolderTree,
  useTagCategories,
} from "./library-ui";

const FILTER_DEFAULTS = {
  folder: "",
  q: "",
  tag: "",
  sub: false,
  page: 1,
  size: 50,
  sort: "",
  dir: "asc" as SortDir,
};

const PAGE_SIZES = [25, 50, 100];

export function LibraryContent() {
  const router = useRouter();
  const { formatDateTime } = useSettings();
  const perms = useAppPermissions("document_library");
  const { filters, setFilters } = useUrlFilters(FILTER_DEFAULTS);
  const tree = useFolderTree();
  const { data: categories = [] } = useTagCategories();

  const levels = useMemo(
    () => new Map(tree.folders.map((f) => [f.id, f.level])),
    [tree.folders],
  );
  const folder = tree.folders.find((f) => f.id === filters.folder) ?? null;
  const level = folder?.level ?? null;
  const canWrite = atLeast(level, "write");
  const canManage = atLeast(level, "manage");
  const searching = !!filters.q || !!filters.tag;
  const showFolderColumn = !folder || filters.sub;

  const params = {
    folder_id: filters.folder || undefined,
    recursive: filters.sub,
    q: filters.q || undefined,
    tag_id: filters.tag || undefined,
    sort: sortParam(filters.sort, filters.dir),
    page: filters.page,
    size: filters.size,
  };
  const list = useQuery({
    queryKey: queryKeys.documentLibrary.documents.list(params),
    queryFn: () => listDocuments(params),
    // The URL may name a folder the tree hasn't confirmed yet; wait for it.
    enabled: !filters.folder || tree.isSuccess,
  });
  const rows = list.data?.items ?? [];

  // ── Selection (bulk move / tag / trash) ────────────────────────────────────
  const [selected, setSelected] = useState<Set<string>>(() => new Set());
  const selectable = (row: DocumentListItem) =>
    atLeast(levels.get(row.folder_id) ?? null, "write") && !row.locked_by;
  const selectableIds = rows.filter(selectable).map((r) => r.id);
  const allOnPage = selectableIds.length > 0 && selectableIds.every((id) => selected.has(id));
  const anySelectable = selectableIds.length > 0;
  const ids = [...selected];
  const clearSelection = () => setSelected(new Set());

  const [dialog, setDialog] = useState<
    | { kind: "upload"; files?: File[] }
    | { kind: "folder"; parent: { id: string; name: string } | null }
    | { kind: "move" }
    | { kind: "tag" }
    | { kind: "trash" }
    | null
  >(null);
  const [dragOver, setDragOver] = useState(false);

  const openFolder = (id: string) => {
    clearSelection();
    setFilters({ folder: id, page: 1 });
  };

  // The path above the open folder; readable ones become links.
  const above: { id: string; name: string }[] = [];
  for (
    let current = tree.folders.find((f) => f.id === folder?.parent_id);
    current;
    current = tree.folders.find((f) => f.id === current?.parent_id)
  ) {
    above.unshift({ id: current.id, name: current.name });
  }
  const crumbs: Crumb[] = folder ? libraryCrumbs(above) : [{ label: "Document Library", href: "/document-library" }];

  const title = folder ? folder.name : searching ? "Search results" : "All documents";
  const uploadDisabledReason = !folder
    ? "Choose a folder to upload into."
    : !canWrite
      ? "You can only read this folder."
      : undefined;

  const readableOptions = tree.folders
    .filter((f) => f.level)
    .map((f) => ({ value: f.id, label: tree.paths.get(f.id) ?? f.name }))
    .sort((a, b) => a.label.localeCompare(b.label, undefined, { sensitivity: "base" }));
  const tagOptions = [
    { value: "", label: "All tags" },
    ...categories.flatMap((c) =>
      c.tags.map((t) => ({ value: t.id, label: `${c.name}: ${t.name}` })),
    ),
  ];

  const colCount = 7 + (showFolderColumn ? 1 : 0) + (anySelectable ? 1 : 0);

  return (
    <div className="flex h-full min-h-0 flex-col">
      <PageHeader
        crumbs={crumbs}
        title={title}
        status={<LevelBadge level={level} />}
        actions={
          <div className="flex flex-wrap items-center gap-2">
            {ids.length > 0 && (
              <>
                <GhostButton onClick={() => setDialog({ kind: "move" })}>
                  <FolderInput className="size-3.5" /> Move ({ids.length})
                </GhostButton>
                <GhostButton onClick={() => setDialog({ kind: "tag" })}>
                  <Tags className="size-3.5" /> Tag ({ids.length})
                </GhostButton>
                <GhostButton onClick={() => setDialog({ kind: "trash" })}>
                  <Trash2 className="size-3.5" /> Trash ({ids.length})
                </GhostButton>
              </>
            )}
            {folder && canManage && (
              <>
                <GhostButton
                  onClick={() => setDialog({ kind: "folder", parent: { id: folder.id, name: folder.name } })}
                >
                  <FolderPlus className="size-3.5" /> New sub-folder
                </GhostButton>
                <GhostButton
                  title="Folder settings and access"
                  onClick={() => router.push(`/document-library/folders/${folder.id}`)}
                >
                  <Settings2 className="size-3.5" /> Folder settings
                </GhostButton>
              </>
            )}
            <span title={uploadDisabledReason}>
              <PrimaryButton disabled={!!uploadDisabledReason} onClick={() => setDialog({ kind: "upload" })}>
                <Upload className="size-3.5" /> Upload
              </PrimaryButton>
            </span>
          </div>
        }
      />

      <div className="flex min-h-0 flex-1">
        <aside className="hidden w-64 shrink-0 flex-col border-r border-border bg-card md:flex">
          <div className="flex items-center justify-between border-b border-border px-3 py-2">
            <button
              type="button"
              onClick={() => {
                clearSelection();
                setFilters({ folder: "", sub: false, page: 1 });
              }}
              className={cn(
                "text-xs font-semibold uppercase tracking-wide",
                !filters.folder ? "text-foreground" : "text-muted-foreground hover:text-foreground",
              )}
            >
              All documents
            </button>
            {perms.has("configure") && (
              <button
                type="button"
                aria-label="New top-level folder"
                title="New top-level folder"
                onClick={() => setDialog({ kind: "folder", parent: null })}
                className="rounded p-1 text-muted-foreground hover:bg-muted hover:text-foreground"
              >
                <FolderPlus className="size-4" />
              </button>
            )}
          </div>
          <div className="min-h-0 flex-1 overflow-auto">
            <FolderTree
              folders={tree.folders}
              selectedId={filters.folder}
              onSelect={openFolder}
              loading={tree.isLoading}
            />
          </div>
        </aside>

        <section className="flex min-w-0 flex-1 flex-col">
          <div className="flex shrink-0 flex-wrap items-center gap-2 border-b border-border bg-card px-4 py-2.5">
            <div className="w-full md:hidden">
              <SearchableSelect
                value={filters.folder}
                onChange={(v) => openFolder(v)}
                options={[{ value: "", label: "All documents" }, ...readableOptions]}
                placeholder="Folder"
                searchPlaceholder="Search folders…"
              />
            </div>
            <div className="relative w-full sm:w-64">
              <Search
                aria-hidden="true"
                className="pointer-events-none absolute left-2.5 top-1/2 size-3.5 -translate-y-1/2 text-muted-foreground"
              />
              <FilterInput
                type="search"
                aria-label="Search documents"
                placeholder="Search name, file, tag…"
                value={filters.q}
                maxLength={200}
                onChange={(e) => setFilters({ q: e.target.value, page: 1 })}
                className="pl-8 sm:w-64"
              />
            </div>
            <div className="w-full sm:w-56">
              <SearchableSelect
                value={filters.tag}
                onChange={(v) => setFilters({ tag: v, page: 1 })}
                options={tagOptions}
                placeholder="All tags"
                searchPlaceholder="Search tags…"
              />
            </div>
            {folder && (
              <FilterCheck
                label="Include sub-folders"
                checked={filters.sub}
                onChange={(checked) => setFilters({ sub: checked, page: 1 })}
              />
            )}
          </div>

          <div
            className={cn(
              "relative min-h-0 flex-1 overflow-auto bg-card",
              dragOver && "ring-2 ring-inset ring-primary",
            )}
            onDragOver={(e) => {
              if (!canWrite || !e.dataTransfer.types.includes("Files")) return;
              e.preventDefault();
              setDragOver(true);
            }}
            onDragLeave={() => setDragOver(false)}
            onDrop={(e) => {
              if (!canWrite) return;
              e.preventDefault();
              setDragOver(false);
              const dropped = Array.from(e.dataTransfer.files);
              if (dropped.length) setDialog({ kind: "upload", files: dropped });
            }}
          >
            {list.error && (
              <div className="m-4 flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
                <AlertCircle className="size-4 shrink-0" />
                {formErrorFrom(list.error, "Couldn't load the documents.")}
              </div>
            )}

            {!list.isLoading && rows.length === 0 && !list.error ? (
              <EmptyState
                icon={<FileText className="size-12 text-primary/20" />}
                title={searching ? "No documents match" : folder ? "This folder is empty" : "No documents yet"}
                hint={
                  searching
                    ? "Try a different search or tag."
                    : canWrite
                      ? "Upload files, or drop them here."
                      : folder
                        ? "You can read this folder; someone with write access uploads into it."
                        : "Choose a folder on the left."
                }
              />
            ) : (
              <ListTable
                head={
                  <>
                    {anySelectable && (
                      <Th className="w-10">
                        <input
                          type="checkbox"
                          aria-label="Select all on this page"
                          checked={allOnPage}
                          onChange={() =>
                            setSelected((prev) => {
                              const next = new Set(prev);
                              for (const id of selectableIds) {
                                if (allOnPage) next.delete(id);
                                else next.add(id);
                              }
                              return next;
                            })
                          }
                          className="size-3.5 rounded-[3px] accent-[hsl(var(--foreground))]"
                        />
                      </Th>
                    )}
                    <SortableTh field="name" state={filters} onSort={(f) => setFilters({ ...nextSort(filters, f), page: 1 })}>
                      Name
                    </SortableTh>
                    {showFolderColumn && <Th>Folder</Th>}
                    <Th>Type</Th>
                    <Th>Tags</Th>
                    <Th align="right">Version</Th>
                    <SortableTh
                      field="size_bytes"
                      state={filters}
                      align="right"
                      onSort={(f) => setFilters({ ...nextSort(filters, f), page: 1 })}
                    >
                      Size
                    </SortableTh>
                    <Th>Owner</Th>
                    <SortableTh field="updated_at" state={filters} onSort={(f) => setFilters({ ...nextSort(filters, f), page: 1 })}>
                      Updated
                    </SortableTh>
                  </>
                }
              >
                {list.isLoading ? (
                  <Tr>
                    <Td colSpan={colCount} className="text-muted-foreground">
                      Loading…
                    </Td>
                  </Tr>
                ) : (
                  rows.map((row) => (
                    <Tr key={row.id} onClick={() => router.push(`/document-library/documents/${row.id}`)}>
                      {anySelectable && (
                        <Td className="w-10">
                          <input
                            type="checkbox"
                            aria-label={`Select ${row.name}`}
                            title={
                              selectable(row)
                                ? undefined
                                : row.locked_by
                                  ? `Locked by ${personName(row.locked_by)}`
                                  : "You can only read this folder"
                            }
                            checked={selected.has(row.id)}
                            disabled={!selectable(row)}
                            onClick={(e) => e.stopPropagation()}
                            onChange={() =>
                              setSelected((prev) => {
                                const next = new Set(prev);
                                if (next.has(row.id)) next.delete(row.id);
                                else next.add(row.id);
                                return next;
                              })
                            }
                            className="size-3.5 rounded-[3px] accent-[hsl(var(--foreground))] disabled:opacity-40"
                          />
                        </Td>
                      )}
                      <Td>
                        <span className="flex min-w-0 items-center gap-2">
                          <span className="truncate font-medium" title={row.name}>
                            {row.name}
                          </span>
                          {row.locked_by && <LockedBadge name={personName(row.locked_by)} />}
                        </span>
                      </Td>
                      {showFolderColumn && (
                        <Td className="max-w-[16rem]">
                          <span className="block truncate text-muted-foreground" title={tree.paths.get(row.folder_id) ?? row.folder_name}>
                            {tree.paths.get(row.folder_id) ?? row.folder_name}
                          </span>
                        </Td>
                      )}
                      <Td className="text-muted-foreground">{fileKind(row.mime_type)}</Td>
                      <Td>
                        <TagList tags={row.tags} />
                      </Td>
                      <Td align="right" className="tabular-nums">
                        {row.version_no ?? "—"}
                      </Td>
                      <Td align="right" className="whitespace-nowrap tabular-nums text-muted-foreground">
                        {formatSize(row.size_bytes)}
                      </Td>
                      <Td className="max-w-[10rem]">
                        <span className="block truncate" title={personName(row.owner)}>
                          {personName(row.owner)}
                        </span>
                      </Td>
                      <Td className="whitespace-nowrap text-muted-foreground">
                        {row.updated_at ? formatDateTime(row.updated_at) : "—"}
                      </Td>
                    </Tr>
                  ))
                )}
              </ListTable>
            )}
          </div>

          <div className="flex shrink-0 items-center justify-between gap-3 border-t border-border bg-card px-4 py-2.5">
            <Pager
              page={filters.page}
              pages={list.data?.pages ?? 1}
              size={filters.size}
              total={list.data?.total ?? 0}
              onPage={(page) => {
                clearSelection();
                setFilters({ page });
              }}
              sizes={PAGE_SIZES}
              onSize={(size) => {
                clearSelection();
                setFilters({ size, page: 1 });
              }}
              busy={list.isFetching}
              noun="documents"
            />
          </div>
        </section>
      </div>

      {dialog?.kind === "upload" && folder && (
        <UploadDialog
          open
          folder={{ id: folder.id, name: folder.name }}
          initialFiles={dialog.files}
          onClose={() => setDialog(null)}
        />
      )}
      {dialog?.kind === "folder" && (
        <NewFolderDialog
          open
          parent={dialog.parent}
          onClose={() => setDialog(null)}
          onCreated={(created) => {
            setDialog(null);
            openFolder(created.id);
          }}
        />
      )}
      <MoveDialog
        open={dialog?.kind === "move"}
        ids={ids}
        currentFolderId={filters.folder || undefined}
        folders={tree.folders}
        paths={tree.paths}
        onClose={() => setDialog(null)}
        onMoved={() => {
          setDialog(null);
          clearSelection();
        }}
      />
      <BulkTagDialog
        open={dialog?.kind === "tag"}
        ids={ids}
        onClose={() => setDialog(null)}
        onDone={() => {
          setDialog(null);
          clearSelection();
        }}
      />
      <TrashDialog
        open={dialog?.kind === "trash"}
        ids={ids}
        onClose={() => setDialog(null)}
        onTrashed={() => {
          setDialog(null);
          clearSelection();
        }}
      />
      {ids.length > 0 && (
        <span className="sr-only" aria-live="polite">
          {plural(ids.length, "document")} selected
        </span>
      )}
    </div>
  );
}
