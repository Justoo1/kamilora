"use client";

/**
 * Templates — Odoo's "upload template" list.
 *
 * Odoo's tree view columns — Name, Document, Model, Change Order Template —
 * plus Record: a document may have one template per study or deviation and a
 * default for every other (Nii, 2026-10-17), so the list says which is which.
 * Odoo's Study Type column is left out: no export read it. The file's tag
 * check is on the record. **Create** opens a blank form and a row opens its
 * record, as in Odoo.
 */

import { useMemo, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Download, Plus, Trash2 } from "lucide-react";
import { ConfirmDialog } from "@/components/shared/ConfirmDialog";
import {
  EmptyState,
  FilterSelect,
  GhostButton,
  ListPage,
  ListTable,
  Pager,
  Td,
  Th,
  Tr,
} from "@/components/erp";
import { ApiError } from "@/lib/api-client";
import { queryKeys } from "@/lib/query-keys";
import { useAppPermissions } from "@/lib/use-app-permissions";
import {
  bulkDeleteTemplates,
  fetchTemplateFile,
  fetchTemplates,
  formatBytes,
  MODEL_LABELS,
  saveBlob,
  type DocumentTemplate,
  type TemplateEntity,
} from "@/lib/document-management";

const PAGE_SIZES = [25, 50, 100];
const CRUMBS = [{ label: "Documents", href: "/documents/templates" }];

function messageFor(err: unknown): string {
  if (err instanceof ApiError) return err.message;
  if (err instanceof Error) return err.message;
  return "Something went wrong. Please try again.";
}

/** Odoo draws a boolean column as a read-only checkbox. */
function Tick({ checked, label }: { checked: boolean; label: string }) {
  return <input type="checkbox" checked={checked} readOnly disabled aria-label={label} />;
}

export function TemplatesContent() {
  const router = useRouter();
  const queryClient = useQueryClient();
  const perms = useAppPermissions("document_management");
  const canConfigure = perms.has("configure");
  // Deleting is the Manager's, as in Odoo: it stops a document from being exported.
  const canDelete = perms.has("delete");

  const [model, setModel] = useState<"" | TemplateEntity>("");
  const [page, setPage] = useState(1);
  const [size, setSize] = useState(PAGE_SIZES[0]);
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [pendingDelete, setPendingDelete] = useState<string[] | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const params = useMemo(() => ({ entity: model, page, size }), [model, page, size]);
  const templates = useQuery({
    queryKey: queryKeys.documentManagement.templates(params),
    queryFn: () => fetchTemplates(params),
  });
  const rows = useMemo(() => templates.data?.items ?? [], [templates.data]);

  const deleting = useMutation({
    mutationFn: bulkDeleteTemplates,
    onSuccess: (result) => {
      setPendingDelete(null);
      setSelected(new Set());
      setNotice(
        result.skipped.length
          ? `Deleted ${result.done} · skipped ${result.skipped.length}`
          : `Deleted ${result.done}.`,
      );
      queryClient.invalidateQueries({ queryKey: queryKeys.documentManagement.all() });
    },
  });

  async function download(template: DocumentTemplate) {
    try {
      saveBlob(await fetchTemplateFile(template.id), template.file_name);
    } catch (err) {
      setNotice(messageFor(err));
    }
  }

  function toggle(id: string) {
    setSelected((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  }

  const allSelected = rows.length > 0 && rows.every((t) => selected.has(t.id));

  return (
    <ListPage
      title="Templates"
      crumbs={CRUMBS}
      scrollKey={page}
      actions={
        (canConfigure || canDelete) && (
          <>
            {canDelete && selected.size > 0 && (
              <GhostButton onClick={() => setPendingDelete([...selected])}>
                <Trash2 className="h-3.5 w-3.5" /> Delete ({selected.size})
              </GhostButton>
            )}
            {canConfigure && (
            <Link
              href="/documents/templates/new"
              className="flex h-8 items-center gap-1.5 rounded-md bg-primary px-4 text-sm font-medium text-primary-foreground hover:opacity-90"
            >
              <Plus className="h-3.5 w-3.5" /> Create
            </Link>
            )}
          </>
        )
      }
      filters={
        <FilterSelect
          aria-label="Model"
          value={model}
          onChange={(e) => {
            setModel(e.target.value as "" | TemplateEntity);
            setPage(1);
          }}
        >
          <option value="">All models</option>
          <option value="study">{MODEL_LABELS.study}</option>
          <option value="deviation">{MODEL_LABELS.deviation}</option>
        </FilterSelect>
      }
      footer={
        <Pager
          page={page}
          pages={templates.data?.pages ?? 1}
          size={size}
          total={templates.data?.total ?? 0}
          onPage={setPage}
          busy={templates.isFetching}
          sizes={PAGE_SIZES}
          onSize={(s) => {
            setSize(s);
            setPage(1);
          }}
          noun="templates"
        />
      }
    >
      {notice && (
        <p className="border-b border-border bg-muted/30 px-4 py-2 text-[13px]" role="status">
          {notice}
        </p>
      )}
      {templates.isError && (
        <p className="px-4 py-3 text-[13px] text-destructive">{messageFor(templates.error)}</p>
      )}
      {templates.data && rows.length === 0 ? (
        <EmptyState
          title="No templates yet"
          hint={
            canConfigure
              ? "Press Create to upload the Word file for a document."
              : "A Document Management Manager uploads the Word files the documents are made from."
          }
        />
      ) : (
        <ListTable
          head={
            <>
              {canDelete && (
                <Th className="w-8">
                  <input
                    type="checkbox"
                    aria-label="Select all"
                    checked={allSelected}
                    onChange={() => setSelected(allSelected ? new Set() : new Set(rows.map((t) => t.id)))}
                  />
                </Th>
              )}
              <Th>Name</Th>
              <Th>Document</Th>
              <Th>Model</Th>
              <Th>Record</Th>
              <Th align="center">Change Order Template</Th>
            </>
          }
        >
          {rows.map((template) => (
            <Tr
              key={template.id}
              highlight={selected.has(template.id)}
              onClick={() => router.push(`/documents/templates/${template.id}`)}
            >
              {canDelete && (
                <Td>
                  <input
                    type="checkbox"
                    aria-label={`Select ${template.name}`}
                    checked={selected.has(template.id)}
                    onClick={(e) => e.stopPropagation()}
                    onChange={() => toggle(template.id)}
                  />
                </Td>
              )}
              <Td className="font-medium">{template.name}</Td>
              <Td>
                <button
                  type="button"
                  title={`Download ${template.file_name}`}
                  className="inline-flex items-center gap-1.5 text-left hover:underline"
                  onClick={(e) => {
                    e.stopPropagation();
                    void download(template);
                  }}
                >
                  <Download className="h-3.5 w-3.5 shrink-0 text-muted-foreground" />
                  {template.file_name}
                </button>
                <span className="ml-2 text-xs text-muted-foreground">{formatBytes(template.size_bytes)}</span>
              </Td>
              <Td>{MODEL_LABELS[template.entity]}</Td>
              <Td>
                {template.sample_record ? (
                  template.sample_record.label
                ) : template.sample_record_id ? (
                  "—"
                ) : (
                  <span className="text-muted-foreground">Default</span>
                )}
              </Td>
              <Td align="center">
                <Tick checked={template.discriminator === "change_order"} label={`${template.name}: Change Order Template`} />
              </Td>
            </Tr>
          ))}
        </ListTable>
      )}

      <ConfirmDialog
        open={pendingDelete !== null}
        title={pendingDelete && pendingDelete.length > 1 ? `Delete ${pendingDelete.length} templates?` : "Delete this template?"}
        message={
          pendingDelete && pendingDelete.length > 1
            ? "The documents that use them cannot be exported until new ones are created."
            : "The document that uses it cannot be exported until a new one is created."
        }
        confirmLabel="Delete"
        pending={deleting.isPending}
        error={deleting.error ? messageFor(deleting.error) : undefined}
        onConfirm={() => pendingDelete && deleting.mutate(pendingDelete)}
        onCancel={() => setPendingDelete(null)}
      />
    </ListPage>
  );
}
