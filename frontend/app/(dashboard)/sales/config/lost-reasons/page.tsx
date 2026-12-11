"use client";

import { useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertCircle, Loader2, Pencil, Plus, Search, ThumbsDown, Trash2, Undo2 } from "lucide-react";

import { Modal } from "@/components/shared/Modal";
import { ConfirmDialog } from "@/components/shared/ConfirmDialog";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { AccessDenied } from "@/components/shared/AccessDenied";
import { queryKeys } from "@/lib/query-keys";
import {
  createLostReason,
  deleteLostReason,
  fetchLostReasons,
  updateLostReason,
  type SaleLostReason,
} from "@/lib/sales";
import { cn } from "@/lib/utils";

function messageFor(err: unknown): string {
  return err instanceof Error ? err.message : "Something went wrong.";
}

function ReasonForm({ initial, onClose }: { initial: SaleLostReason | null; onClose: () => void }) {
  const qc = useQueryClient();
  const [name, setName] = useState(initial?.name ?? "");

  const save = useMutation({
    mutationFn: () =>
      initial ? updateLostReason(initial.id, { name: name.trim() }) : createLostReason({ name: name.trim() }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["sales", "lost-reasons"] });
      onClose();
    },
  });

  return (
      <div className="flex flex-col gap-4">
        <div className="flex flex-col gap-1">
          <label htmlFor="lost-reason-name" className="text-xs font-medium text-muted-foreground">
            Reason <span className="text-destructive">*</span>
          </label>
          <input
            id="lost-reason-name"
            autoFocus
            maxLength={255}
            value={name}
            onChange={(e) => setName(e.target.value)}
            onKeyDown={(e) => { if (e.key === "Enter" && name.trim()) save.mutate(); }}
            placeholder="e.g. Client Not Responding to Us"
            className="rounded-lg border border-border bg-background px-3 py-2 text-sm text-foreground placeholder:text-muted-foreground focus:outline-none focus:ring-1 focus:ring-primary"
          />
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
 * starts from the row being edited (or empty) without an effect. */
function ReasonModal({
  open,
  initial,
  onClose,
}: {
  open: boolean;
  initial: SaleLostReason | null;
  onClose: () => void;
}) {
  if (!open) return null;
  return (
    <Modal open onClose={onClose} title={initial ? "Rename lost reason" : "New lost reason"}>
      <ReasonForm key={initial?.id ?? "new"} initial={initial} onClose={onClose} />
    </Modal>
  );
}

function LostReasonsPage() {
  const qc = useQueryClient();
  const [search, setSearch] = useState("");
  const [showRetired, setShowRetired] = useState(false);
  const [creating, setCreating] = useState(false);
  const [editTarget, setEditTarget] = useState<SaleLostReason | null>(null);
  const [deleteTarget, setDeleteTarget] = useState<SaleLostReason | null>(null);

  const { data: reasons = [], isLoading, error } = useQuery({
    queryKey: queryKeys.sales.lostReasons({ include_inactive: showRetired }),
    queryFn: () => fetchLostReasons({ include_inactive: showRetired }),
  });

  const invalidate = () => qc.invalidateQueries({ queryKey: ["sales", "lost-reasons"] });

  const toggleActive = useMutation({
    mutationFn: (r: SaleLostReason) => updateLostReason(r.id, { is_active: !r.is_active }),
    onSuccess: invalidate,
  });

  const remove = useMutation({
    mutationFn: (r: SaleLostReason) => deleteLostReason(r.id),
    onSuccess: () => { invalidate(); setDeleteTarget(null); },
  });

  const filtered = useMemo(() => {
    const q = search.trim().toLowerCase();
    return q ? reasons.filter((r) => r.name.toLowerCase().includes(q)) : reasons;
  }, [reasons, search]);

  return (
    <div className="flex flex-col h-full">
      <div className="flex items-center justify-between px-5 py-3.5 border-b border-border bg-card/50 shrink-0">
        <div>
          <p className="text-[11px] text-muted-foreground">Sales · Configuration</p>
          <h1 className="text-base font-semibold text-foreground leading-tight">Lost Reasons</h1>
        </div>
        <button
          onClick={() => setCreating(true)}
          className="flex items-center gap-1.5 rounded-lg bg-primary px-3 py-1.5 text-xs font-medium text-primary-foreground hover:bg-primary/90 transition-colors"
        >
          <Plus className="size-3.5" />
          New Reason
        </button>
      </div>

      <div className="flex flex-col gap-3 sm:flex-row sm:items-center px-4 py-3 border-b border-border bg-card/30 shrink-0">
        <div className="relative flex-1 min-w-[180px]">
          <Search className="absolute left-2.5 top-1/2 -translate-y-1/2 size-3.5 text-muted-foreground" />
          <input
            type="text"
            placeholder="Search reasons…"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            className="w-full rounded-lg border border-border bg-card pl-8 pr-3 py-1.5 text-xs text-foreground placeholder:text-muted-foreground focus:outline-none focus:ring-1 focus:ring-primary"
          />
        </div>
        <label className="flex items-center gap-2 text-xs text-muted-foreground cursor-pointer">
          <input
            type="checkbox"
            checked={showRetired}
            onChange={(e) => setShowRetired(e.target.checked)}
            className="size-3.5 accent-primary"
          />
          Show retired
        </label>
      </div>

      {error && (
        <div className="mx-4 mt-4 flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
          <AlertCircle className="size-4 shrink-0" />
          {messageFor(error)}
        </div>
      )}
      {toggleActive.error ? (
        <div className="mx-4 mt-4 flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
          <AlertCircle className="size-4 shrink-0" />
          {messageFor(toggleActive.error)}
        </div>
      ) : null}

      <div className="flex-1 overflow-auto px-4 py-4">
        <div className="rounded-xl border border-border bg-card overflow-hidden">
          <table className="w-full text-sm">
            <thead>
              <tr className="border-b border-border bg-muted/30">
                <th className="px-4 py-2.5 text-left text-xs font-medium text-muted-foreground uppercase tracking-wide">Reason</th>
                <th className="px-4 py-2.5 text-left text-xs font-medium text-muted-foreground uppercase tracking-wide">Status</th>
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
                      <ThumbsDown className="size-10 text-primary/20" />
                      <p className="text-sm font-medium text-foreground">
                        {search ? `No reasons match "${search}"` : "No lost reasons yet."}
                      </p>
                      {!search && (
                        <p className="text-xs text-muted-foreground">
                          These are what a salesperson picks from when marking a quotation lost.
                        </p>
                      )}
                    </div>
                  </td>
                </tr>
              ) : (
                filtered.map((r) => (
                  <tr key={r.id} className="border-b border-border last:border-0 hover:bg-muted/20 transition-colors">
                    <td className={cn("px-4 py-3", r.is_active ? "text-foreground" : "text-muted-foreground line-through")}>
                      {r.name}
                    </td>
                    <td className="px-4 py-3">
                      <span
                        className={cn(
                          "rounded-full px-2.5 py-0.5 text-xs font-medium",
                          r.is_active
                            ? "bg-emerald-50 text-emerald-700 dark:bg-emerald-950 dark:text-emerald-300"
                            : "bg-zinc-100 text-zinc-600 dark:bg-zinc-800 dark:text-zinc-300",
                        )}
                      >
                        {r.is_active ? "Active" : "Retired"}
                      </span>
                    </td>
                    <td className="px-4 py-3 text-right font-mono tabular-nums text-muted-foreground">{r.usage_count}</td>
                    <td className="px-4 py-3">
                      <div className="flex items-center justify-end gap-1">
                        <button
                          onClick={() => setEditTarget(r)}
                          title="Rename"
                          className="rounded p-1 text-muted-foreground hover:text-primary transition-colors"
                        >
                          <Pencil className="size-4" />
                        </button>
                        <button
                          onClick={() => toggleActive.mutate(r)}
                          disabled={toggleActive.isPending}
                          title={r.is_active ? "Retire — keeps it on the quotations that carry it" : "Reactivate"}
                          className="rounded p-1 text-muted-foreground hover:text-foreground disabled:opacity-40 transition-colors"
                        >
                          {r.is_active ? <Undo2 className="size-4" /> : <Plus className="size-4" />}
                        </button>
                        <button
                          onClick={() => setDeleteTarget(r)}
                          disabled={r.usage_count > 0}
                          title={
                            r.usage_count > 0
                              ? `${r.usage_count} quotation${r.usage_count === 1 ? "" : "s"} carr${r.usage_count === 1 ? "ies" : "y"} this reason — retire it instead`
                              : "Delete"
                          }
                          className="rounded p-1 text-muted-foreground hover:text-destructive disabled:opacity-30 disabled:cursor-not-allowed transition-colors"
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

      <ReasonModal
        open={creating || editTarget !== null}
        initial={editTarget}
        onClose={() => { setCreating(false); setEditTarget(null); }}
      />
      <ConfirmDialog
        open={deleteTarget !== null}
        title="Delete lost reason"
        message={`Delete "${deleteTarget?.name ?? ""}"? No quotation carries it, so nothing else changes.`}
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
      fallback={<AccessDenied message="Lost reasons are managed by Sales Managers. Ask one to add or change a reason." />}
    >
      <LostReasonsPage />
    </PermissionGate>
  );
}
