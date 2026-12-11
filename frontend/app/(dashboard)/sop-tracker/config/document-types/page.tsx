"use client";

import { useEffect, useState } from "react";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { queryKeys } from "@/lib/query-keys";
import {
  AlertCircle,
  Hash,
  Loader2,
  Pencil,
  Plus,
  Tags,
  Trash2,
} from "lucide-react";

import { PermissionGate } from "@/components/shared/PermissionGate";
import { AccessDenied } from "@/components/shared/AccessDenied";
import { Modal } from "@/components/shared/Modal";
import { ConfirmDialog } from "@/components/shared/ConfirmDialog";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { useAppPermissions } from "@/lib/use-app-permissions";
import {
  createDocumentType,
  deleteDocumentType,
  getDocumentTypes,
  recomputeCodes,
  updateDocumentType,
  type DocumentTypeListItem,
} from "@/lib/sop-tracker";

export default function DocumentTypesPage() {
  return (
    <PermissionGate appId="sop_tracker" action="configure" fallback={<AccessDenied />}>
      <DocumentTypesContent />
    </PermissionGate>
  );
}

function DocumentTypesContent() {
  // Document-type create/update/delete are ALL gated on `configure`
  // (require_sop_configure). A standalone SOP Configuration Admin holds
  // `configure` and none of the CRUD verbs, so reading those hid every button.
  const { has } = useAppPermissions("sop_tracker");
  const canConfigure = has("configure");
  const qc = useQueryClient();

  const [modalOpen, setModalOpen] = useState(false);
  const [editing, setEditing] = useState<DocumentTypeListItem | null>(null);
  const [deleteTarget, setDeleteTarget] = useState<DocumentTypeListItem | null>(null);
  const [deleteError, setDeleteError] = useState<string | null>(null);

  const { data, isLoading: loading, error } = useQuery({
    queryKey: queryKeys.sopTracker.documentTypes(),
    queryFn: () => getDocumentTypes(),
  });
  const types = data?.items ?? [];

  const { mutateAsync: remove, variables: deletingId, isPending: isDeleting } = useMutation({
    mutationFn: (id: string) => deleteDocumentType(id),
  });

  async function handleDeleteConfirm() {
    if (!deleteTarget) return;
    setDeleteError(null);
    try {
      await remove(deleteTarget.id);
      setDeleteTarget(null);
      qc.invalidateQueries({ queryKey: queryKeys.sopTracker.documentTypes() });
    } catch (err) {
      setDeleteError(err instanceof Error ? err.message : "Failed to delete document type.");
    }
  }

  return (
    <div className="flex flex-col h-full">
      <div className="flex items-center justify-between px-4 py-2.5 border-b border-border bg-card/50 shrink-0 sm:px-6 sm:py-3">
        <div className="flex items-center gap-1.5 text-xs text-muted-foreground">
          <span className="text-foreground font-medium">Procedures</span>
          <span>/</span>
          <span>Configuration</span>
          <span>/</span>
          <span>Document Types</span>
        </div>
        {canConfigure && (
          <Button size="sm" className="h-8 gap-1.5 text-xs" onClick={() => { setEditing(null); setModalOpen(true); }}>
            <Plus className="size-3.5" />
            New Type
          </Button>
        )}
      </div>

      <div className="flex-1 overflow-auto px-4 py-5 sm:px-6">
        {error && (
          <div className="flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 mb-4 text-sm text-destructive">
            <AlertCircle className="size-4 shrink-0" />
            {error.message}
          </div>
        )}

        <div className="flex items-center gap-3 mb-5">
          <div className="flex items-center justify-center size-10 rounded-xl bg-primary/10">
            <Tags className="size-5 text-primary" />
          </div>
          <div>
            <p className="text-lg font-bold text-foreground">
              {loading ? "—" : `${types.length} Document Type${types.length !== 1 ? "s" : ""}`}
            </p>
            <p className="text-xs text-muted-foreground">
              Categories and code prefixes for SOPs (e.g. AC, AE, AG)
            </p>
          </div>
        </div>

        {loading ? (
          <div className="flex items-center justify-center py-20">
            <Loader2 className="size-6 text-muted-foreground animate-spin" />
          </div>
        ) : types.length === 0 ? (
          <div className="flex flex-col items-center justify-center py-20 gap-3 text-center">
            <Tags className="size-12 text-primary/20" />
            <p className="text-sm font-semibold text-foreground">No document types yet</p>
            <p className="text-xs text-muted-foreground max-w-sm">
              Create a type (e.g. &quot;Animal Care / Veterinary&quot; with prefix AC) before
              adding SOPs — every SOP belongs to a type.
            </p>
            {canConfigure && (
              <Button size="sm" onClick={() => { setEditing(null); setModalOpen(true); }}>
                <Plus className="size-3.5 mr-1.5" />
                New Type
              </Button>
            )}
          </div>
        ) : (
          <div className="rounded-xl border border-border bg-card overflow-x-auto">
            <table className="w-full text-left text-sm">
              <thead>
                <tr className="border-b border-border bg-muted/30 text-xs text-muted-foreground">
                  <th className="px-4 py-2.5 font-semibold">Prefix</th>
                  <th className="px-4 py-2.5 font-semibold">Name</th>
                  <th className="px-4 py-2.5 font-semibold">Business Proc.</th>
                  <th className="px-4 py-2.5 font-semibold">Excl. index</th>
                  <th className="px-4 py-2.5 font-semibold text-right">Next #</th>
                  {canConfigure && <th className="px-4 py-2.5" />}
                </tr>
              </thead>
              <tbody>
                {types.map((t) => (
                  <tr key={t.id} className="border-b border-border last:border-0">
                    <td className="px-4 py-2.5">
                      <span className="inline-flex items-center gap-1 font-mono text-xs font-semibold text-primary">
                        <Hash className="size-3" />
                        {t.code_prefix}
                      </span>
                    </td>
                    <td className="px-4 py-2.5 font-medium text-foreground">{t.name}</td>
                    <td className="px-4 py-2.5 text-muted-foreground">
                      {t.is_internal ? "Yes" : "No"}
                    </td>
                    <td className="px-4 py-2.5 text-muted-foreground">
                      {t.excluded_index ? "Yes" : "No"}
                    </td>
                    <td className="px-4 py-2.5 text-right text-muted-foreground">
                      {t.last_type_count + 1}
                    </td>
                    {canConfigure && (
                      <td className="px-4 py-2.5">
                        <div className="flex items-center justify-end gap-1">
                          {canConfigure && (
                            <button
                              onClick={() => { setEditing(t); setModalOpen(true); }}
                              className="flex items-center justify-center size-7 rounded-md text-muted-foreground hover:bg-muted hover:text-foreground transition-colors"
                              aria-label="Edit"
                            >
                              <Pencil className="size-3.5" />
                            </button>
                          )}
                          {canConfigure && (
                            <button
                              onClick={() => { setDeleteTarget(t); setDeleteError(null); }}
                              disabled={isDeleting && deletingId === t.id}
                              className="flex items-center justify-center size-7 rounded-md text-muted-foreground hover:bg-destructive/10 hover:text-destructive transition-colors"
                              aria-label="Delete"
                            >
                              {isDeleting && deletingId === t.id ? (
                                <Loader2 className="size-3.5 animate-spin" />
                              ) : (
                                <Trash2 className="size-3.5" />
                              )}
                            </button>
                          )}
                        </div>
                      </td>
                    )}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}

        <RecomputeCodesCard />
      </div>

      <DocumentTypeModal
        open={modalOpen}
        initial={editing}
        onClose={() => setModalOpen(false)}
        onSaved={() => {
          qc.invalidateQueries({ queryKey: queryKeys.sopTracker.documentTypes() });
          setModalOpen(false);
        }}
      />

      <Modal
        open={!!deleteTarget}
        onClose={() => { setDeleteTarget(null); setDeleteError(null); }}
        title="Delete Document Type"
      >
        <p className="text-sm text-muted-foreground">
          Are you sure you want to delete <strong>{deleteTarget?.name}</strong>? This cannot
          be undone. Types with documents attached must be reassigned or have those
          documents deleted first.
        </p>
        {deleteError && (
          <div className="mt-3 flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-3 py-2 text-sm text-destructive">
            <AlertCircle className="size-4 shrink-0" />
            {deleteError}
          </div>
        )}
        <div className="mt-5 flex justify-end gap-2">
          <button
            onClick={() => { setDeleteTarget(null); setDeleteError(null); }}
            disabled={isDeleting}
            className="rounded-lg border border-border px-3 py-1.5 text-xs font-medium text-foreground hover:bg-muted/50 transition-colors"
          >
            Cancel
          </button>
          <button
            onClick={handleDeleteConfirm}
            disabled={isDeleting}
            className="flex items-center gap-1.5 rounded-lg border border-destructive/40 px-3 py-1.5 text-xs font-medium text-destructive hover:bg-destructive/5 disabled:opacity-60 transition-colors"
          >
            {isDeleting && <Loader2 className="size-3.5 animate-spin" />}
            Delete
          </button>
        </div>
      </Modal>
    </div>
  );
}

// ── Admin: recompute document codes ───────────────────────────────────────────

function RecomputeCodesCard() {
  const { canDelete } = useAppPermissions("sop_tracker");
  const [running, setRunning] = useState(false);
  const [result, setResult] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [confirming, setConfirming] = useState(false);

  if (!canDelete) return null;

  async function run() {
    setRunning(true);
    setResult(null);
    setError(null);
    try {
      await recomputeCodes();
      setResult("Document codes recomputed successfully.");
      setConfirming(false);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to recompute codes.");
    } finally {
      setRunning(false);
    }
  }

  return (
    <div className="mt-8 rounded-xl border border-border bg-card p-4 max-w-xl">
      <p className="text-sm font-semibold text-foreground">Maintenance</p>
      <p className="mt-1 text-xs text-muted-foreground">
        Resequence per-type document numbers so codes are gap-free. Use after bulk
        archiving or data migration.
      </p>
      {result && <p className="mt-2 text-xs text-emerald-600 dark:text-emerald-400">{result}</p>}
      {error && <p className="mt-2 text-xs text-destructive">{error}</p>}
      <Button variant="outline" size="sm" className="mt-3" onClick={() => setConfirming(true)} disabled={running}>
        {running && <Loader2 className="size-3.5 mr-1.5 animate-spin" />}
        Recompute codes
      </Button>

      <ConfirmDialog
        open={confirming}
        title="Recompute document codes"
        message="Recompute and resequence every document code? Codes may change. This is safe but irreversible."
        confirmLabel="Recompute"
        destructive={false}
        pending={running}
        onCancel={() => setConfirming(false)}
        onConfirm={run}
      />
    </div>
  );
}

// ── Create / Edit modal ───────────────────────────────────────────────────────

function DocumentTypeModal({
  open,
  initial,
  onClose,
  onSaved,
}: {
  open: boolean;
  initial: DocumentTypeListItem | null;
  onClose: () => void;
  onSaved: () => void;
}) {
  const [name, setName] = useState("");
  const [prefix, setPrefix] = useState("");
  const [isInternal, setIsInternal] = useState(false);
  const [excludedIndex, setExcludedIndex] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (open) {
      setName(initial?.name ?? "");
      setPrefix(initial?.code_prefix ?? "");
      setIsInternal(initial?.is_internal ?? false);
      setExcludedIndex(initial?.excluded_index ?? false);
      setError(null);
    }
  }, [open, initial]);

  async function submit() {
    if (!name.trim()) {
      setError("Name is required.");
      return;
    }
    if (!prefix.trim()) {
      setError("Code prefix is required.");
      return;
    }
    setSubmitting(true);
    setError(null);
    try {
      const data = {
        name: name.trim(),
        code_prefix: prefix.trim().toUpperCase(),
        is_internal: isInternal,
        excluded_index: excludedIndex,
      };
      if (initial) {
        await updateDocumentType(initial.id, data);
      } else {
        await createDocumentType(data);
      }
      onSaved();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to save type.");
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <Modal open={open} onClose={onClose} title={initial ? "Edit Document Type" : "New Document Type"}>
      <div className="space-y-4">
        {error && (
          <div className="flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-3 py-2 text-xs text-destructive">
            <AlertCircle className="size-3.5 shrink-0" />
            {error}
          </div>
        )}

        <div className="space-y-1.5">
          <label className="text-xs font-medium text-muted-foreground">
            Name <span className="text-destructive">*</span>
          </label>
          <Input
            value={name}
            onChange={(e) => setName(e.target.value)}
            placeholder="e.g. Animal Care / Veterinary"
            disabled={submitting}
            autoFocus
          />
        </div>

        <div className="space-y-1.5">
          <label className="text-xs font-medium text-muted-foreground">
            Code prefix <span className="text-destructive">*</span>
          </label>
          <Input
            value={prefix}
            onChange={(e) => setPrefix(e.target.value.toUpperCase().slice(0, 32))}
            placeholder="e.g. AC"
            disabled={submitting}
            className="font-mono w-40"
          />
          <p className="text-[11px] text-muted-foreground">
            Used in SOP codes like <span className="font-mono">{(prefix || "AC").toUpperCase()}:001:01</span>
          </p>
        </div>

        <label className="flex items-center gap-2 text-sm text-foreground">
          <input
            type="checkbox"
            checked={isInternal}
            onChange={(e) => setIsInternal(e.target.checked)}
            disabled={submitting}
            className="size-4 rounded border-input"
          />
          Business Procedure
          <span className="text-xs text-muted-foreground">(internal — excluded from external readers &amp; default reports)</span>
        </label>

        <label className="flex items-center gap-2 text-sm text-foreground">
          <input
            type="checkbox"
            checked={excludedIndex}
            onChange={(e) => setExcludedIndex(e.target.checked)}
            disabled={submitting}
            className="size-4 rounded border-input"
          />
          Exclude from SOP index
        </label>

        <div className="flex justify-end gap-2 pt-1">
          <Button variant="outline" size="sm" onClick={onClose} disabled={submitting}>
            Cancel
          </Button>
          <Button size="sm" onClick={submit} disabled={submitting}>
            {submitting && <Loader2 className="size-3.5 mr-1.5 animate-spin" />}
            {initial ? "Save" : "Create"}
          </Button>
        </div>
      </div>
    </Modal>
  );
}
