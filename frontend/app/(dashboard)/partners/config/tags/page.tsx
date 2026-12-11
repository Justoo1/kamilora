"use client";

import { useState, useEffect, useMemo } from "react";
import { Search, Plus, Pencil, Trash2, AlertCircle, Loader2, Tag } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Modal } from "@/components/shared/Modal";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { useAppPermissions } from "@/lib/use-app-permissions";
import { cn } from "@/lib/utils";
import {
  getTags,
  createTag,
  updateTag,
  deleteTag,
  type TagSummary,
  type TagCreate,
} from "@/lib/partners";

// ── Constants ─────────────────────────────────────────────────────────────────

const PRESET_COLORS = [
  "#ef4444", "#f97316", "#f59e0b", "#22c55e",
  "#14b8a6", "#3b82f6", "#8b5cf6", "#ec4899",
];

// ── Tag Modal ─────────────────────────────────────────────────────────────────

function TagModal({
  open,
  onClose,
  initial,
  onSaved,
}: {
  open: boolean;
  onClose: () => void;
  initial?: TagSummary | null;
  onSaved: (tag: TagSummary) => void;
}) {
  const [name, setName] = useState(initial?.name ?? "");
  const [color, setColor] = useState<string | null>(initial?.color ?? null);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (open) {
      setName(initial?.name ?? "");
      setColor(initial?.color ?? null);
      setError(null);
    }
  }, [open, initial]);

  async function handleSubmit() {
    if (!name.trim()) { setError("Tag name is required."); return; }
    setSubmitting(true);
    setError(null);
    const payload: TagCreate = { name: name.trim(), color: color ?? null };
    try {
      const tag = initial
        ? await updateTag(initial.id, payload)
        : await createTag(payload);
      onSaved(tag);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to save tag.");
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <Modal open={open} onClose={onClose} title={initial ? "Edit Tag" : "New Tag"}>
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
            placeholder="e.g. Key Account"
            disabled={submitting}
            autoFocus
          />
        </div>

        <div className="space-y-2">
          <label className="text-xs font-medium text-muted-foreground">Color</label>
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
              />
            ))}
            {color && (
              <button
                type="button"
                onClick={() => setColor(null)}
                className="text-xs text-muted-foreground hover:text-foreground underline"
              >
                Clear
              </button>
            )}
          </div>
          {color && (
            <div className="flex items-center gap-2 mt-1">
              <span className="text-xs text-muted-foreground">Preview:</span>
              <span
                className="inline-flex items-center rounded-full border px-2.5 py-0.5 text-xs font-medium"
                style={{ borderColor: color + "40", color }}
              >
                {name || "Tag name"}
              </span>
            </div>
          )}
        </div>

        <div className="flex justify-end gap-2 pt-1">
          <Button variant="outline" size="sm" onClick={onClose} disabled={submitting}>
            Cancel
          </Button>
          <Button size="sm" onClick={handleSubmit} disabled={submitting}>
            {submitting && <Loader2 className="size-3.5 mr-1.5 animate-spin" />}
            {initial ? "Save Changes" : "Create Tag"}
          </Button>
        </div>
      </div>
    </Modal>
  );
}

// ── Delete Modal ──────────────────────────────────────────────────────────────

function DeleteModal({
  open,
  onClose,
  item,
  onDeleted,
}: {
  open: boolean;
  onClose: () => void;
  item: TagSummary | null;
  onDeleted: (id: string) => void;
}) {
  const [deleting, setDeleting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => { if (open) setError(null); }, [open]);

  async function handleDelete() {
    if (!item) return;
    setDeleting(true);
    try {
      await deleteTag(item.id);
      onDeleted(item.id);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to delete tag.");
    } finally {
      setDeleting(false);
    }
  }

  return (
    <Modal open={open} onClose={onClose} title="Delete Tag">
      <div className="space-y-4">
        {error && (
          <div className="flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-3 py-2 text-xs text-destructive">
            <AlertCircle className="size-3.5 shrink-0" />
            {error}
          </div>
        )}
        <p className="text-sm text-muted-foreground">
          Delete tag <span className="font-semibold text-foreground">{item?.name}</span>? It will be
          removed from all partners. This cannot be undone.
        </p>
        <div className="flex justify-end gap-2">
          <Button variant="outline" size="sm" onClick={onClose} disabled={deleting}>Cancel</Button>
          <Button
            size="sm"
            className="bg-destructive hover:bg-destructive/90"
            onClick={handleDelete}
            disabled={deleting}
          >
            {deleting && <Loader2 className="size-3.5 mr-1.5 animate-spin" />}
            Delete
          </Button>
        </div>
      </div>
    </Modal>
  );
}

// ── Skeleton ──────────────────────────────────────────────────────────────────

function SkeletonRow({ withActions }: { withActions: boolean }) {
  return (
    <tr className="border-b border-border animate-pulse">
      <td className="px-4 py-3">
        <div className="flex items-center gap-2.5">
          <div className="size-7 rounded-lg bg-muted" />
          <div className="h-3.5 bg-muted rounded w-32" />
        </div>
      </td>
      <td className="px-4 py-3"><div className="size-5 rounded-full bg-muted" /></td>
      {withActions && (
        <td className="px-4 py-3"><div className="h-7 bg-muted rounded w-16 ml-auto" /></td>
      )}
    </tr>
  );
}

// ── Page ──────────────────────────────────────────────────────────────────────

export default function PartnerTagsPage() {
  // Row actions are gated per action, not by one combined "write" check: a
  // Partner Tag Manager holds update but not delete, so a single gate would
  // still offer them a Delete the API refuses (NAP-195, NAP-196). Resolved
  // here as well as at each button so the column itself can disappear — an
  // empty actions column reads as a broken table, not as a hidden feature.
  const tagPerms = useAppPermissions("partner_tags");
  const canActOnRows = tagPerms.canUpdate || tagPerms.canDelete;

  const [tags, setTags] = useState<TagSummary[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [search, setSearch] = useState("");

  const [showCreate, setShowCreate] = useState(false);
  const [editTarget, setEditTarget] = useState<TagSummary | null>(null);
  const [deleteTarget, setDeleteTarget] = useState<TagSummary | null>(null);

  useEffect(() => {
    let cancelled = false;
    async function load() {
      setLoading(true);
      setError(null);
      try {
        const items = await getTags();
        if (!cancelled) setTags(items);
      } catch (err) {
        if (!cancelled) setError(err instanceof Error ? err.message : "Failed to load tags.");
      } finally {
        if (!cancelled) setLoading(false);
      }
    }
    load();
    return () => { cancelled = true; };
  }, []);

  const filtered = useMemo(() => {
    const q = search.toLowerCase();
    if (!q) return tags;
    return tags.filter((t) => t.name.toLowerCase().includes(q));
  }, [tags, search]);

  function handleSaved(tag: TagSummary) {
    setTags((prev) => {
      const idx = prev.findIndex((t) => t.id === tag.id);
      if (idx >= 0) {
        const next = [...prev];
        next[idx] = tag;
        return next.sort((a, b) => a.name.localeCompare(b.name));
      }
      return [...prev, tag].sort((a, b) => a.name.localeCompare(b.name));
    });
    setShowCreate(false);
    setEditTarget(null);
  }

  function handleDeleted(id: string) {
    setTags((prev) => prev.filter((t) => t.id !== id));
    setDeleteTarget(null);
  }

  return (
    <div className="flex flex-col h-full">
      {/* Header */}
      <div className="flex items-center justify-between px-6 py-3 border-b border-border bg-card/50 shrink-0">
        <div className="flex items-center gap-1.5 text-xs text-muted-foreground">
          <span className="text-foreground font-medium">Configuration</span>
          <span>/</span>
          <span>Tags</span>
        </div>
        <PermissionGate appId="partner_tags" action="create">
          <Button size="sm" className="h-8 gap-1.5 text-xs" onClick={() => setShowCreate(true)}>
            <Plus className="size-3.5" />
            New Tag
          </Button>
        </PermissionGate>
      </div>

      {/* Body */}
      <div className="flex-1 overflow-auto px-6 py-5">
        {error && (
          <div className="flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 mb-5 text-sm text-destructive">
            <AlertCircle className="size-4 shrink-0" />
            {error}
          </div>
        )}

        <div className="flex items-center justify-between gap-4 mb-4">
          <div className="relative max-w-xs w-full">
            <Search className="absolute left-3 top-1/2 -translate-y-1/2 size-3.5 text-muted-foreground pointer-events-none" />
            <Input
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="Search tags…"
              className="pl-8 h-8 text-xs"
            />
          </div>
          {!loading && (
            <p className="text-xs text-muted-foreground shrink-0">
              {filtered.length} of {tags.length}
            </p>
          )}
        </div>

        <div className="rounded-xl border border-border overflow-hidden">
          <table className="w-full text-sm">
            <thead>
              <tr className="border-b border-border bg-muted/40">
                <th className="text-left px-4 py-2.5 text-xs font-semibold text-muted-foreground">Name</th>
                <th className="text-left px-4 py-2.5 text-xs font-semibold text-muted-foreground">Color</th>
                {canActOnRows && <th className="px-4 py-2.5" />}
              </tr>
            </thead>
            <tbody>
              {loading
                ? Array.from({ length: 5 }).map((_, i) => <SkeletonRow key={i} withActions={canActOnRows} />)
                : filtered.map((tag) => (
                    <tr
                      key={tag.id}
                      className="border-b border-border last:border-0 hover:bg-muted/30 transition-colors"
                    >
                      <td className="px-4 py-3">
                        <div className="flex items-center gap-2.5">
                          <div
                            className="flex items-center justify-center size-7 rounded-lg shrink-0"
                            style={tag.color ? { background: tag.color + "18" } : undefined}
                            // fallback bg applied via className when no color
                          >
                            <Tag
                              className="size-3.5"
                              style={tag.color ? { color: tag.color } : undefined}
                            />
                          </div>
                          <span
                            className="inline-flex items-center rounded-full border px-2.5 py-0.5 text-xs font-medium"
                            style={
                              tag.color
                                ? { borderColor: tag.color + "40", color: tag.color }
                                : undefined
                            }
                          >
                            {tag.name}
                          </span>
                        </div>
                      </td>
                      <td className="px-4 py-3">
                        {tag.color ? (
                          <div className="flex items-center gap-2">
                            <span
                              className="size-4 rounded-full border border-border/50"
                              style={{ background: tag.color }}
                            />
                            <span className="text-xs text-muted-foreground font-mono">
                              {tag.color}
                            </span>
                          </div>
                        ) : (
                          <span className="text-muted-foreground/40 text-xs">—</span>
                        )}
                      </td>
                      {canActOnRows && (
                        <td className="px-4 py-3">
                          <div className="flex items-center justify-end gap-1.5">
                            <PermissionGate appId="partner_tags" action="update">
                              <Button
                                variant="ghost" size="sm" className="h-7 w-7 p-0"
                                onClick={() => setEditTarget(tag)} title="Edit"
                              >
                                <Pencil className="size-3.5" />
                              </Button>
                            </PermissionGate>
                            <PermissionGate appId="partner_tags" action="delete">
                              <Button
                                variant="ghost" size="sm"
                                className="h-7 w-7 p-0 hover:text-destructive hover:bg-destructive/5"
                                onClick={() => setDeleteTarget(tag)} title="Delete"
                              >
                                <Trash2 className="size-3.5" />
                              </Button>
                            </PermissionGate>
                          </div>
                        </td>
                      )}
                    </tr>
                  ))
              }
            </tbody>
          </table>

          {!loading && filtered.length === 0 && (
            <div className="flex flex-col items-center justify-center py-16 gap-2 text-center">
              <Tag className="size-10 text-primary/20" />
              <p className="text-sm font-medium text-foreground">
                {search ? `No results for "${search}"` : "No tags yet."}
              </p>
              {!search && (
                <p className="text-xs text-muted-foreground">
                  Tags help you categorize and filter partners.
                </p>
              )}
            </div>
          )}
        </div>
      </div>

      <TagModal
        open={showCreate || editTarget !== null}
        onClose={() => { setShowCreate(false); setEditTarget(null); }}
        initial={editTarget}
        onSaved={handleSaved}
      />
      <DeleteModal
        open={deleteTarget !== null}
        onClose={() => setDeleteTarget(null)}
        item={deleteTarget}
        onDeleted={handleDeleted}
      />
    </div>
  );
}
