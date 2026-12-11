"use client";

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertCircle, ArrowDown, ArrowUp, Loader2, Pencil, Plus, Trash2, Undo2 } from "lucide-react";

import { ConfirmDialog } from "@/components/shared/ConfirmDialog";
import { Modal } from "@/components/shared/Modal";
import { queryKeys } from "@/lib/query-keys";
import {
  STAGE_KIND_LABELS,
  createStage,
  deleteStage,
  fetchStages,
  reorderStages,
  updateStage,
  type CrmStage,
  type CrmStageKind,
} from "@/lib/crm";
import { cn } from "@/lib/utils";

function messageFor(err: unknown): string {
  return err instanceof Error ? err.message : "Something went wrong.";
}

const input =
  "w-full rounded-lg border border-border bg-background px-3 py-2 text-sm text-foreground placeholder:text-muted-foreground focus:outline-none focus:ring-1 focus:ring-primary";

function StageForm({ initial, nextSequence, onClose }: { initial: CrmStage | null; nextSequence: number; onClose: () => void }) {
  const qc = useQueryClient();
  const [name, setName] = useState(initial?.name ?? "");
  const [kind, setKind] = useState<CrmStageKind>(initial?.kind ?? "open");
  const [probability, setProbability] = useState(initial ? String(Math.round(Number(initial.probability))) : "10");
  const [fold, setFold] = useState(initial?.fold ?? false);
  const [onSent, setOnSent] = useState(initial?.on_quotation_sent ?? false);
  const [requirements, setRequirements] = useState(initial?.requirements ?? "");

  const save = useMutation({
    mutationFn: () => {
      const payload = {
        name: name.trim(),
        // A new stage joins the end of the board; the arrows move it from there.
        ...(initial ? {} : { sequence: nextSequence }),
        kind,
        probability: kind === "won" ? "100" : kind === "lost" ? "0" : probability || "0",
        fold,
        on_quotation_sent: kind === "open" ? onSent : false,
        requirements: requirements.trim() || null,
      };
      return initial ? updateStage(initial.id, payload) : createStage(payload);
    },
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: queryKeys.crm.all() });
      onClose();
    },
  });

  const probValid = probability !== "" && Number(probability) >= 0 && Number(probability) <= 100;

  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-col gap-1">
        <label htmlFor="stage-name" className="text-xs font-medium text-muted-foreground">
          Name <span className="text-destructive">*</span>
        </label>
        <input id="stage-name" autoFocus value={name} onChange={(e) => setName(e.target.value)} maxLength={64} placeholder="e.g. Proposal" className={input} />
      </div>
      <div className="grid grid-cols-2 gap-3">
        <div className="flex flex-col gap-1">
          <label htmlFor="stage-kind" className="text-xs font-medium text-muted-foreground">What landing here means</label>
          <select id="stage-kind" value={kind} onChange={(e) => setKind(e.target.value as CrmStageKind)} className={cn(input, "cursor-pointer")}>
            <option value="open">Still open</option>
            <option value="won">Won</option>
            <option value="lost">Lost (needs a reason)</option>
          </select>
        </div>
        <div className="flex flex-col gap-1">
          <label htmlFor="stage-prob" className="text-xs font-medium text-muted-foreground">Probability on entry %</label>
          <input
            id="stage-prob"
            type="number"
            min="0"
            max="100"
            step="1"
            value={kind === "won" ? "100" : kind === "lost" ? "0" : probability}
            disabled={kind !== "open"}
            onChange={(e) => setProbability(e.target.value)}
            className={cn(input, "disabled:opacity-60")}
          />
        </div>
      </div>
      <label className="flex items-center gap-2 text-sm text-foreground">
        <input type="checkbox" checked={fold} onChange={(e) => setFold(e.target.checked)} className="size-3.5 accent-primary" />
        Folded on the board (a narrow strip with a count)
      </label>
      {kind === "open" && (
        <label className="flex items-start gap-2 text-sm text-foreground">
          <input type="checkbox" checked={onSent} onChange={(e) => setOnSent(e.target.checked)} className="mt-0.5 size-3.5 accent-primary" />
          <span>
            Opportunities move here when their quotation is sent
            <span className="block text-xs text-muted-foreground">One stage per company carries this; ticking it here clears it elsewhere.</span>
          </span>
        </label>
      )}
      <div className="flex flex-col gap-1">
        <label htmlFor="stage-req" className="text-xs font-medium text-muted-foreground">Requirements (shown on the column)</label>
        <textarea id="stage-req" rows={2} value={requirements} onChange={(e) => setRequirements(e.target.value)} placeholder="e.g. Budget confirmed, decision maker identified" className={cn(input, "resize-none")} />
      </div>
      {save.error ? (
        <div className="flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-3 py-2 text-xs text-destructive">
          <AlertCircle className="size-3.5 shrink-0" />
          {messageFor(save.error)}
        </div>
      ) : null}
      <div className="flex justify-end gap-2">
        <button type="button" onClick={onClose} className="rounded-lg border border-border px-4 py-2 text-xs font-medium text-foreground hover:bg-muted/50">Cancel</button>
        <button
          type="button"
          disabled={!name.trim() || (kind === "open" && !probValid) || save.isPending}
          onClick={() => save.mutate()}
          className="flex items-center gap-1.5 rounded-lg bg-primary px-4 py-2 text-xs font-medium text-primary-foreground hover:bg-primary/90 disabled:opacity-50"
        >
          {save.isPending && <Loader2 className="size-3.5 animate-spin" />}
          {save.isPending ? "Saving…" : "Save"}
        </button>
      </div>
    </div>
  );
}

function StageModal({ open, initial, nextSequence, onClose }: { open: boolean; initial: CrmStage | null; nextSequence: number; onClose: () => void }) {
  if (!open) return null;
  return (
    <Modal open onClose={onClose} title={initial ? "Edit stage" : "New stage"}>
      <StageForm key={initial?.id ?? "new"} initial={initial} nextSequence={nextSequence} onClose={onClose} />
    </Modal>
  );
}

/** CRM → Configuration → Stages: the board's columns, in order. */
export function StagesConfig() {
  const qc = useQueryClient();
  const [showRetired, setShowRetired] = useState(false);
  const [creating, setCreating] = useState(false);
  const [editTarget, setEditTarget] = useState<CrmStage | null>(null);
  const [deleteTarget, setDeleteTarget] = useState<CrmStage | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);

  const { data: stages = [], isLoading, error } = useQuery({
    queryKey: queryKeys.crm.stages({ include_inactive: showRetired }),
    queryFn: () => fetchStages({ include_inactive: showRetired }),
  });

  const invalidate = () => qc.invalidateQueries({ queryKey: queryKeys.crm.all() });
  const reorder = useMutation({
    mutationFn: (ids: string[]) => reorderStages(ids),
    onSuccess: () => {
      invalidate();
      setActionError(null);
    },
    onError: (err) => setActionError(messageFor(err)),
  });
  const toggleActive = useMutation({
    mutationFn: (s: CrmStage) => updateStage(s.id, { is_active: !s.is_active }),
    onSuccess: () => {
      invalidate();
      setActionError(null);
    },
    onError: (err) => setActionError(messageFor(err)),
  });
  const remove = useMutation({
    mutationFn: (s: CrmStage) => deleteStage(s.id),
    onSuccess: () => {
      invalidate();
      setDeleteTarget(null);
    },
  });

  const moveBy = (index: number, delta: number) => {
    const ids = stages.map((s) => s.id);
    const target = index + delta;
    if (target < 0 || target >= ids.length) return;
    [ids[index], ids[target]] = [ids[target], ids[index]];
    reorder.mutate(ids);
  };

  return (
    <div className="flex h-full flex-col">
      <div className="flex shrink-0 items-center justify-between border-b border-border bg-card/50 px-5 py-3.5">
        <div>
          <p className="text-[11px] text-muted-foreground">CRM · Configuration</p>
          <h1 className="text-base font-semibold leading-tight text-foreground">Stages</h1>
        </div>
        <button
          type="button"
          onClick={() => setCreating(true)}
          className="flex items-center gap-1.5 rounded-lg bg-primary px-3 py-1.5 text-xs font-medium text-primary-foreground hover:bg-primary/90"
        >
          <Plus className="size-3.5" />
          New Stage
        </button>
      </div>
      <div className="flex shrink-0 items-center gap-3 border-b border-border bg-card/30 px-4 py-3">
        <label className="flex cursor-pointer items-center gap-2 text-xs text-muted-foreground">
          <input type="checkbox" checked={showRetired} onChange={(e) => setShowRetired(e.target.checked)} className="size-3.5 accent-primary" />
          Show retired
        </label>
        <p className="text-xs text-muted-foreground">The order here is the order of the columns on the board.</p>
      </div>

      {(error || actionError) && (
        <div className="mx-4 mt-4 flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
          <AlertCircle className="size-4 shrink-0" />
          {actionError ?? messageFor(error)}
        </div>
      )}

      <div className="flex-1 overflow-auto px-4 py-4">
        <div className="overflow-hidden rounded-xl border border-border bg-card">
          <table className="w-full text-sm">
            <thead>
              <tr className="border-b border-border bg-muted/30">
                <th className="w-16 px-4 py-2.5" />
                <th className="px-4 py-2.5 text-left text-xs font-medium uppercase tracking-wide text-muted-foreground">Stage</th>
                <th className="px-4 py-2.5 text-left text-xs font-medium uppercase tracking-wide text-muted-foreground">Means</th>
                <th className="px-4 py-2.5 text-right text-xs font-medium uppercase tracking-wide text-muted-foreground">Prob.</th>
                <th className="px-4 py-2.5 text-left text-xs font-medium uppercase tracking-wide text-muted-foreground">Board</th>
                <th className="whitespace-nowrap px-4 py-2.5 text-right text-xs font-medium uppercase tracking-wide text-muted-foreground">Open</th>
                <th className="px-4 py-2.5" />
              </tr>
            </thead>
            <tbody>
              {isLoading ? (
                <tr><td colSpan={7} className="px-4 py-6 text-sm text-muted-foreground">Loading…</td></tr>
              ) : stages.length === 0 ? (
                <tr><td colSpan={7} className="px-4 py-10 text-center text-sm text-muted-foreground">No stages yet — add the first with New Stage.</td></tr>
              ) : (
                stages.map((s, i) => (
                  <tr key={s.id} className="border-b border-border transition-colors last:border-0 hover:bg-muted/20">
                    <td className="px-2 py-2">
                      <div className="flex items-center">
                        <button type="button" aria-label={`Move ${s.name} up`} disabled={i === 0 || reorder.isPending} onClick={() => moveBy(i, -1)} className="rounded p-1 text-muted-foreground hover:text-foreground disabled:opacity-30">
                          <ArrowUp className="size-3.5" />
                        </button>
                        <button type="button" aria-label={`Move ${s.name} down`} disabled={i === stages.length - 1 || reorder.isPending} onClick={() => moveBy(i, 1)} className="rounded p-1 text-muted-foreground hover:text-foreground disabled:opacity-30">
                          <ArrowDown className="size-3.5" />
                        </button>
                      </div>
                    </td>
                    <td className={cn("px-4 py-3", s.is_active ? "text-foreground" : "text-muted-foreground line-through")}>
                      <span className="font-medium">{s.name}</span>
                      {s.on_quotation_sent && <span className="ml-2 rounded-full bg-primary/10 px-2 py-px text-[10px] font-medium text-primary">quotation sent</span>}
                      {s.requirements && <p className="text-xs text-muted-foreground">{s.requirements}</p>}
                    </td>
                    <td className="px-4 py-3">
                      <span
                        className={cn(
                          "rounded-full px-2.5 py-0.5 text-xs font-medium",
                          s.kind === "won"
                            ? "bg-emerald-50 text-emerald-700 dark:bg-emerald-950 dark:text-emerald-300"
                            : s.kind === "lost"
                              ? "bg-zinc-100 text-zinc-600 dark:bg-zinc-800 dark:text-zinc-300"
                              : "bg-sky-50 text-sky-700 dark:bg-sky-950 dark:text-sky-300",
                        )}
                      >
                        {STAGE_KIND_LABELS[s.kind]}
                      </span>
                    </td>
                    <td className="px-4 py-3 text-right font-mono tabular-nums text-muted-foreground">{Math.round(Number(s.probability))}%</td>
                    <td className="px-4 py-3 text-xs text-muted-foreground">{s.fold ? "Folded" : "Open column"}</td>
                    <td className="px-4 py-3 text-right font-mono tabular-nums text-muted-foreground">{s.opportunity_count}</td>
                    <td className="px-4 py-3">
                      <div className="flex items-center justify-end gap-1">
                        <button type="button" onClick={() => setEditTarget(s)} title="Edit" className="rounded p-1 text-muted-foreground hover:text-primary">
                          <Pencil className="size-4" />
                        </button>
                        <button
                          type="button"
                          onClick={() => toggleActive.mutate(s)}
                          disabled={toggleActive.isPending}
                          title={s.is_active ? "Retire — hides the column; refused while it holds open opportunities" : "Reactivate"}
                          className="rounded p-1 text-muted-foreground hover:text-foreground disabled:opacity-40"
                        >
                          {s.is_active ? <Undo2 className="size-4" /> : <Plus className="size-4" />}
                        </button>
                        <button
                          type="button"
                          onClick={() => setDeleteTarget(s)}
                          title="Delete — refused while any opportunity carries it"
                          className="rounded p-1 text-muted-foreground hover:text-destructive"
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

      <StageModal open={creating || editTarget !== null} initial={editTarget} nextSequence={stages.reduce((m, s) => Math.max(m, s.sequence), -1) + 1} onClose={() => { setCreating(false); setEditTarget(null); }} />
      <ConfirmDialog
        open={deleteTarget !== null}
        title="Delete stage"
        message={`Delete "${deleteTarget?.name ?? ""}"? This only works while no opportunity carries it — otherwise retire it.`}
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
