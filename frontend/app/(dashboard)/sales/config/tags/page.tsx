"use client";

import { useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertCircle, Loader2, Pencil, Plus, Search, Tag, Trash2 } from "lucide-react";

import { Modal } from "@/components/shared/Modal";
import { ConfirmDialog } from "@/components/shared/ConfirmDialog";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { AccessDenied } from "@/components/shared/AccessDenied";
import { queryKeys } from "@/lib/query-keys";
import { createSaleTag, deleteSaleTag, fetchSaleTags, updateSaleTag, type SaleTag } from "@/lib/sales";
import { cn } from "@/lib/utils";

const PRESET_COLORS = [
  "#ef4444", "#f97316", "#f59e0b", "#22c55e",
  "#14b8a6", "#3b82f6", "#8b5cf6", "#ec4899",
];

function messageFor(err: unknown): string {
  return err instanceof Error ? err.message : "Something went wrong.";
}

function TagForm({ initial, onClose }: { initial: SaleTag | null; onClose: () => void }) {
  const qc = useQueryClient();
  const [name, setName] = useState(initial?.name ?? "");
  const [color, setColor] = useState<string | null>(initial?.color ?? null);

  const save = useMutation({
    mutationFn: () =>
      initial
        ? updateSaleTag(initial.id, { name: name.trim(), color })
        : createSaleTag({ name: name.trim(), color }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: queryKeys.sales.tags() });
      onClose();
    },
  });

  return (
      <div className="flex flex-col gap-4">
        <div className="flex flex-col gap-1">
          <label htmlFor="sale-tag-name" className="text-xs font-medium text-muted-foreground">
            Name <span className="text-destructive">*</span>
          </label>
          <input
            id="sale-tag-name"
            autoFocus
            maxLength={64}
            value={name}
            onChange={(e) => setName(e.target.value)}
            onKeyDown={(e) => { if (e.key === "Enter" && name.trim()) save.mutate(); }}
            placeholder="e.g. GRANT"
            className="rounded-lg border border-border bg-background px-3 py-2 text-sm text-foreground placeholder:text-muted-foreground focus:outline-none focus:ring-1 focus:ring-primary"
          />
        </div>
        <div className="flex flex-col gap-2">
          <span className="text-xs font-medium text-muted-foreground">Colour</span>
          <div className="flex items-center gap-2 flex-wrap">
            {PRESET_COLORS.map((c) => (
              <button
                key={c}
                type="button"
                onClick={() => setColor(color === c ? null : c)}
                className={cn(
                  "size-6 rounded-full border-2 transition-transform hover:scale-110",
                  color === c ? "border-foreground scale-110" : "border-transparent",
                )}
                style={{ background: c }}
                aria-label={c}
                aria-pressed={color === c}
              />
            ))}
            {color && (
              <button type="button" onClick={() => setColor(null)} className="text-xs text-muted-foreground hover:text-foreground underline">
                Clear
              </button>
            )}
          </div>
        </div>
        {save.error ? (
          <div className="flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-3 py-2 text-xs text-destructive">
            <AlertCircle className="size-3.5 shrink-0" />
            {messageFor(save.error)}
          </div>
        ) : null}
        <div className="flex justify-end gap-2">
          <button
            type="button"
            onClick={onClose}
            className="rounded-lg border border-border px-4 py-2 text-xs font-medium text-foreground hover:bg-muted/50 transition-colors"
          >
            Cancel
          </button>
          <button
            type="button"
            disabled={!name.trim() || save.isPending}
            onClick={() => save.mutate()}
            className="flex items-center gap-1.5 rounded-lg bg-primary px-4 py-2 text-xs font-medium text-primary-foreground hover:bg-primary/90 disabled:opacity-50 transition-colors"
          >
            {save.isPending && <Loader2 className="size-3.5 animate-spin" />}
            {save.isPending ? "Saving…" : "Save"}
          </button>
        </div>
      </div>
  );
}

/** Nothing renders while closed, so the form mounts fresh on every open and
 * starts from the tag being edited (or empty) without an effect. */
function TagModal({ open, initial, onClose }: { open: boolean; initial: SaleTag | null; onClose: () => void }) {
  if (!open) return null;
  return (
    <Modal open onClose={onClose} title={initial ? "Edit tag" : "New tag"}>
      <TagForm key={initial?.id ?? "new"} initial={initial} onClose={onClose} />
    </Modal>
  );
}

function TagsPage() {
  const qc = useQueryClient();
  const [search, setSearch] = useState("");
  const [creating, setCreating] = useState(false);
  const [editTarget, setEditTarget] = useState<SaleTag | null>(null);
  const [deleteTarget, setDeleteTarget] = useState<SaleTag | null>(null);

  const { data: tags = [], isLoading, error } = useQuery({
    queryKey: queryKeys.sales.tags(),
    queryFn: fetchSaleTags,
  });

  const remove = useMutation({
    mutationFn: (t: SaleTag) => deleteSaleTag(t.id),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: queryKeys.sales.tags() });
      qc.invalidateQueries({ queryKey: queryKeys.sales.all() });
      setDeleteTarget(null);
    },
  });

  const filtered = useMemo(() => {
    const q = search.trim().toLowerCase();
    return q ? tags.filter((t) => t.name.toLowerCase().includes(q)) : tags;
  }, [tags, search]);

  return (
    <div className="flex flex-col h-full">
      <div className="flex items-center justify-between px-5 py-3.5 border-b border-border bg-card/50 shrink-0">
        <div>
          <p className="text-[11px] text-muted-foreground">Sales · Configuration</p>
          <h1 className="text-base font-semibold text-foreground leading-tight">Tags</h1>
        </div>
        <button
          onClick={() => setCreating(true)}
          className="flex items-center gap-1.5 rounded-lg bg-primary px-3 py-1.5 text-xs font-medium text-primary-foreground hover:bg-primary/90 transition-colors"
        >
          <Plus className="size-3.5" />
          New Tag
        </button>
      </div>

      <div className="flex flex-col gap-3 sm:flex-row sm:items-center px-4 py-3 border-b border-border bg-card/30 shrink-0">
        <div className="relative flex-1 min-w-[180px]">
          <Search className="absolute left-2.5 top-1/2 -translate-y-1/2 size-3.5 text-muted-foreground" />
          <input
            type="text"
            placeholder="Search tags…"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            className="w-full rounded-lg border border-border bg-card pl-8 pr-3 py-1.5 text-xs text-foreground placeholder:text-muted-foreground focus:outline-none focus:ring-1 focus:ring-primary"
          />
        </div>
      </div>

      {error && (
        <div className="mx-4 mt-4 flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
          <AlertCircle className="size-4 shrink-0" />
          {messageFor(error)}
        </div>
      )}

      <div className="flex-1 overflow-auto px-4 py-4">
        <div className="rounded-xl border border-border bg-card overflow-hidden">
          <table className="w-full text-sm">
            <thead>
              <tr className="border-b border-border bg-muted/30">
                <th className="px-4 py-2.5 text-left text-xs font-medium text-muted-foreground uppercase tracking-wide">Tag</th>
                <th className="px-4 py-2.5 text-left text-xs font-medium text-muted-foreground uppercase tracking-wide">Colour</th>
                <th className="px-4 py-2.5 text-right text-xs font-medium text-muted-foreground uppercase tracking-wide whitespace-nowrap">Quotations</th>
                <th className="px-4 py-2.5" />
              </tr>
            </thead>
            <tbody>
              {isLoading ? (
                <tr><td colSpan={4} className="px-4 py-6 text-sm text-muted-foreground">Loading…</td></tr>
              ) : filtered.length === 0 ? (
                <tr>
                  <td colSpan={4}>
                    <div className="flex flex-col items-center justify-center py-16 gap-2 text-center">
                      <Tag className="size-10 text-primary/20" />
                      <p className="text-sm font-medium text-foreground">
                        {search ? `No tags match "${search}"` : "No tags yet."}
                      </p>
                      {!search && (
                        <p className="text-xs text-muted-foreground">
                          Tags label quotations — &ldquo;GRANT&rdquo; is what the Hide grants filter looks for.
                        </p>
                      )}
                    </div>
                  </td>
                </tr>
              ) : (
                filtered.map((t) => (
                  <tr key={t.id} className="border-b border-border last:border-0 hover:bg-muted/20 transition-colors">
                    <td className="px-4 py-3">
                      <span
                        className="inline-flex items-center rounded-full border px-2.5 py-0.5 text-xs font-medium text-foreground"
                        style={t.color ? { borderColor: t.color + "66", color: t.color } : undefined}
                      >
                        {t.name}
                      </span>
                    </td>
                    <td className="px-4 py-3">
                      {t.color ? (
                        <div className="flex items-center gap-2">
                          <span className="size-4 rounded-full border border-border/50" style={{ background: t.color }} />
                          <span className="text-xs text-muted-foreground font-mono">{t.color}</span>
                        </div>
                      ) : (
                        <span className="text-muted-foreground/40 text-xs">—</span>
                      )}
                    </td>
                    <td className="px-4 py-3 text-right font-mono tabular-nums text-muted-foreground">{t.usage_count}</td>
                    <td className="px-4 py-3">
                      <div className="flex items-center justify-end gap-1">
                        <button
                          onClick={() => setEditTarget(t)}
                          title="Edit"
                          className="rounded p-1 text-muted-foreground hover:text-primary transition-colors"
                        >
                          <Pencil className="size-4" />
                        </button>
                        <button
                          onClick={() => setDeleteTarget(t)}
                          title="Delete"
                          className="rounded p-1 text-muted-foreground hover:text-destructive transition-colors"
                        >
                          <Trash2 className="size-4" />
                        </button>
                      </div>
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      </div>

      <TagModal
        open={creating || editTarget !== null}
        initial={editTarget}
        onClose={() => { setCreating(false); setEditTarget(null); }}
      />
      <ConfirmDialog
        open={deleteTarget !== null}
        title="Delete tag"
        message={
          deleteTarget && deleteTarget.usage_count > 0
            ? `Delete "${deleteTarget.name}"? It comes off the ${deleteTarget.usage_count} quotation${deleteTarget.usage_count === 1 ? "" : "s"} that carry it.`
            : `Delete "${deleteTarget?.name ?? ""}"? No quotation carries it.`
        }
        confirmLabel="Delete"
        destructive
        pending={remove.isPending}
        error={remove.error}
        onCancel={() => { setDeleteTarget(null); remove.reset(); }}
        onConfirm={() => { if (deleteTarget) remove.mutate(deleteTarget); }}
      />
    </div>
  );
}

export default function Page() {
  return (
    <PermissionGate
      appId="sales"
      action="configure"
      fallback={<AccessDenied message="Quotation tags are managed by Sales Managers. Ask one to add or change a tag." />}
    >
      <TagsPage />
    </PermissionGate>
  );
}
