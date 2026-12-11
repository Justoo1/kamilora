"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { AlertCircle, RotateCcw, Search, Trash2, XCircle } from "lucide-react";

import {
  atLeast,
  listDocuments,
  personName,
  purgeDocument,
  restoreDocument,
  type DocumentListItem,
} from "@/lib/document-library";
import { queryKeys } from "@/lib/query-keys";
import { useUrlFilters } from "@/lib/use-url-filters";
import { nextSort, sortParam, type SortDir } from "@/lib/list-sort";
import { formErrorFrom } from "@/lib/api-errors";
import { toast } from "@/lib/toast";
import { useAppPermissions } from "@/lib/use-app-permissions";
import { useSettings } from "@/context/settings-context";

import {
  EmptyState,
  FilterInput,
  GhostButton,
  ListPage,
  ListTable,
  Pager,
  SortableTh,
  Td,
  Th,
  Tr,
} from "@/components/erp";
import { Modal } from "@/components/shared/Modal";
import { ConfirmDialog } from "@/components/shared/ConfirmDialog";
import { Button } from "@/components/ui/button";

import { plural, useFolderTree } from "./library-ui";

const FILTER_DEFAULTS = { q: "", page: 1, size: 50, sort: "", dir: "asc" as SortDir };

type Outcome = { name: string; error?: string };

export function TrashContent() {
  const router = useRouter();
  const qc = useQueryClient();
  const { formatDateTime } = useSettings();
  const perms = useAppPermissions("document_library");
  const canPurge = perms.has("purge");
  const { filters, setFilters } = useUrlFilters(FILTER_DEFAULTS);
  const tree = useFolderTree();
  const levels = new Map(tree.folders.map((f) => [f.id, f.level]));

  const params = {
    state: "trashed" as const,
    q: filters.q || undefined,
    sort: sortParam(filters.sort, filters.dir),
    page: filters.page,
    size: filters.size,
  };
  const list = useQuery({
    queryKey: queryKeys.documentLibrary.documents.list(params),
    queryFn: () => listDocuments(params),
  });
  const rows = list.data?.items ?? [];

  const now = new Date();
  const canRestore = (r: DocumentListItem) => atLeast(levels.get(r.folder_id) ?? null, "manage");
  const purgeDue = (r: DocumentListItem) => !!r.purgeable_at && new Date(r.purgeable_at) <= now;

  const [selected, setSelected] = useState<Set<string>>(() => new Set());
  const selectedRows = rows.filter((r) => selected.has(r.id));
  const restorable = selectedRows.filter(canRestore);
  const purgeable = canPurge ? selectedRows.filter(purgeDue) : [];
  const [confirm, setConfirm] = useState<"restore" | "purge" | null>(null);
  const [outcomes, setOutcomes] = useState<Outcome[] | null>(null);

  const run = useMutation({
    mutationFn: async (kind: "restore" | "purge") => {
      const targets = kind === "restore" ? restorable : purgeable;
      const out: Outcome[] = [];
      for (const row of targets) {
        try {
          if (kind === "restore") await restoreDocument(row.id);
          else await purgeDocument(row.id);
          out.push({ name: row.name });
        } catch (err) {
          out.push({ name: row.name, error: formErrorFrom(err) ?? "Failed." });
        }
      }
      return { kind, out };
    },
    onSuccess: ({ kind, out }) => {
      void qc.invalidateQueries({ queryKey: queryKeys.documentLibrary.documents.all() });
      const done = out.filter((o) => !o.error).length;
      if (done) toast(`${plural(done, "document")} ${kind === "restore" ? "restored" : "purged"}`);
      setSelected(new Set());
      setConfirm(null);
      if (out.some((o) => o.error)) setOutcomes(out);
    },
  });

  const onSort = (field: string) => setFilters({ ...nextSort(filters, field), page: 1 });
  const selectableIds = rows.filter((r) => canRestore(r) || (canPurge && purgeDue(r))).map((r) => r.id);
  const allOnPage = selectableIds.length > 0 && selectableIds.every((id) => selected.has(id));

  return (
    <>
      <ListPage
        title="Trash"
        crumbs={[{ label: "Document Library", href: "/document-library" }]}
        scrollKey={filters.page}
        actions={
          <>
            {restorable.length > 0 && (
              <GhostButton onClick={() => setConfirm("restore")}>
                <RotateCcw className="size-3.5" /> Restore ({restorable.length})
              </GhostButton>
            )}
            {purgeable.length > 0 && (
              <GhostButton onClick={() => setConfirm("purge")}>
                <XCircle className="size-3.5" /> Purge ({purgeable.length})
              </GhostButton>
            )}
          </>
        }
        filters={
          <div className="relative w-full sm:w-64">
            <Search
              aria-hidden="true"
              className="pointer-events-none absolute left-2.5 top-1/2 size-3.5 -translate-y-1/2 text-muted-foreground"
            />
            <FilterInput
              type="search"
              aria-label="Search the trash"
              placeholder="Search name, file, tag…"
              value={filters.q}
              maxLength={200}
              onChange={(e) => setFilters({ q: e.target.value, page: 1 })}
              className="pl-8 sm:w-64"
            />
          </div>
        }
        footer={
          <Pager
            page={filters.page}
            pages={list.data?.pages ?? 1}
            size={filters.size}
            total={list.data?.total ?? 0}
            onPage={(page) => {
              setSelected(new Set());
              setFilters({ page });
            }}
            sizes={[25, 50, 100]}
            onSize={(size) => setFilters({ size, page: 1 })}
            busy={list.isFetching}
            noun="documents"
          />
        }
      >
        {list.error && (
          <div className="m-4 flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
            <AlertCircle className="size-4 shrink-0" /> {formErrorFrom(list.error, "Couldn't load the trash.")}
          </div>
        )}
        {!list.isLoading && rows.length === 0 && !list.error ? (
          <EmptyState
            icon={<Trash2 className="size-12 text-primary/20" />}
            title={filters.q ? "Nothing in the trash matches" : "The trash is empty"}
            hint="Trashed documents stay here, with the reason, until their retention ends."
          />
        ) : (
          <ListTable
            head={
              <>
                <Th className="w-10">
                  <input
                    type="checkbox"
                    aria-label="Select all on this page"
                    checked={allOnPage}
                    disabled={selectableIds.length === 0}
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
                <SortableTh field="name" state={filters} onSort={onSort}>
                  Name
                </SortableTh>
                <Th>Folder</Th>
                <Th>Trashed by</Th>
                <SortableTh field="trashed_at" state={filters} onSort={onSort}>
                  Trashed
                </SortableTh>
                <Th>Reason</Th>
                <Th>Purgeable</Th>
              </>
            }
          >
            {list.isLoading ? (
              <Tr>
                <Td colSpan={7} className="text-muted-foreground">
                  Loading…
                </Td>
              </Tr>
            ) : (
              rows.map((row) => {
                const selectable = canRestore(row) || (canPurge && purgeDue(row));
                return (
                  <Tr key={row.id} onClick={() => router.push(`/document-library/documents/${row.id}`)}>
                    <Td className="w-10">
                      <input
                        type="checkbox"
                        aria-label={`Select ${row.name}`}
                        title={selectable ? undefined : "Only a folder manager can restore it, and it can't be purged yet."}
                        checked={selected.has(row.id)}
                        disabled={!selectable}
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
                    <Td className="max-w-[16rem]">
                      <span className="block truncate font-medium" title={row.name}>
                        {row.name}
                      </span>
                    </Td>
                    <Td className="max-w-[14rem]">
                      <span className="block truncate text-muted-foreground" title={tree.paths.get(row.folder_id) ?? row.folder_name}>
                        {tree.paths.get(row.folder_id) ?? row.folder_name}
                      </span>
                    </Td>
                    <Td>{personName(row.trashed_by)}</Td>
                    <Td className="whitespace-nowrap text-muted-foreground">
                      {row.trashed_at ? formatDateTime(row.trashed_at) : "—"}
                    </Td>
                    <Td className="max-w-[16rem]">
                      <span className="block truncate" title={row.trash_reason ?? ""}>
                        {row.trash_reason ?? "—"}
                      </span>
                    </Td>
                    <Td className="whitespace-nowrap">
                      {row.purgeable_at ? (
                        purgeDue(row) ? (
                          <span className="text-foreground">Now</span>
                        ) : (
                          <span className="text-muted-foreground">{formatDateTime(row.purgeable_at)}</span>
                        )
                      ) : (
                        <span className="text-muted-foreground" title={row.retention_rule}>
                          Study record
                        </span>
                      )}
                    </Td>
                  </Tr>
                );
              })
            )}
          </ListTable>
        )}
      </ListPage>

      <ConfirmDialog
        open={confirm === "restore"}
        title={`Restore ${plural(restorable.length, "document")}?`}
        message="They go back into their folders as they were."
        confirmLabel="Restore"
        destructive={false}
        pending={run.isPending}
        onConfirm={() => run.mutate("restore")}
        onCancel={() => setConfirm(null)}
      />
      <ConfirmDialog
        open={confirm === "purge"}
        title={`Purge ${plural(purgeable.length, "document")}?`}
        message="Their files are removed for good and can't be recovered. The records and their history are kept."
        confirmLabel="Purge"
        pending={run.isPending}
        onConfirm={() => run.mutate("purge")}
        onCancel={() => setConfirm(null)}
      />
      {outcomes && (
        <Modal open onClose={() => setOutcomes(null)} title="Some documents were not changed" maxWidth="max-w-lg">
          <ul className="max-h-64 space-y-1.5 overflow-auto text-sm">
            {outcomes
              .filter((o) => o.error)
              .map((o) => (
                <li key={o.name}>
                  <span className="font-medium text-foreground">{o.name}</span>
                  <span className="text-muted-foreground"> — {o.error}</span>
                </li>
              ))}
          </ul>
          <div className="flex justify-end pt-4">
            <Button type="button" onClick={() => setOutcomes(null)}>
              Close
            </Button>
          </div>
        </Modal>
      )}
    </>
  );
}
