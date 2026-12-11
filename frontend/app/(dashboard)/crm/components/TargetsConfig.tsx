"use client";

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertCircle, Loader2, Pencil, Plus, Target, Trash2 } from "lucide-react";

import { ConfirmDialog } from "@/components/shared/ConfirmDialog";
import { Modal } from "@/components/shared/Modal";
import { useSettings } from "@/context/settings-context";
import { queryKeys } from "@/lib/query-keys";
import { listUserDirectory } from "@/lib/user-directory";
import { createTarget, deleteTarget, fetchTargets, money, updateTarget, userLabel, type CrmTarget } from "@/lib/crm";
import { cn } from "@/lib/utils";

function messageFor(err: unknown): string {
  return err instanceof Error ? err.message : "Something went wrong.";
}

const input =
  "w-full rounded-lg border border-border bg-background px-3 py-2 text-sm text-foreground placeholder:text-muted-foreground focus:outline-none focus:ring-1 focus:ring-primary";

function thisMonth() {
  const d = new Date();
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}`;
}

function TargetForm({ month, initial, onClose }: { month: string; initial: CrmTarget | null; onClose: () => void }) {
  const qc = useQueryClient();
  const [userId, setUserId] = useState(initial?.user.id ?? "");
  const [amount, setAmount] = useState(initial?.amount ?? "");
  const { data: users = [] } = useQuery({
    queryKey: queryKeys.users.directory(true),
    queryFn: () => listUserDirectory({ activeOnly: true }),
  });
  const save = useMutation({
    mutationFn: () =>
      initial ? updateTarget(initial.id, { amount }) : createTarget({ user_id: userId, month: `${month}-01`, amount }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: queryKeys.crm.all() });
      onClose();
    },
  });
  const valid = (initial || userId) && amount.trim() !== "" && Number(amount) >= 0;
  return (
    <div className="flex flex-col gap-4">
      {!initial && (
        <div className="flex flex-col gap-1">
          <label htmlFor="target-user" className="text-xs font-medium text-muted-foreground">Salesperson</label>
          <select id="target-user" value={userId} onChange={(e) => setUserId(e.target.value)} className={cn(input, "cursor-pointer")}>
            <option value="">— pick —</option>
            {users.map((u) => (
              <option key={u.id} value={u.id}>{u.full_name ?? u.email}</option>
            ))}
          </select>
        </div>
      )}
      <div className="flex flex-col gap-1">
        <label htmlFor="target-amount" className="text-xs font-medium text-muted-foreground">Won revenue target for the month</label>
        <input id="target-amount" type="number" min="0" step="0.01" autoFocus value={amount} onChange={(e) => setAmount(e.target.value)} className={input} />
      </div>
      {save.error ? (
        <div className="flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-3 py-2 text-xs text-destructive">
          <AlertCircle className="size-3.5 shrink-0" />
          {messageFor(save.error)}
        </div>
      ) : null}
      <div className="flex justify-end gap-2">
        <button type="button" onClick={onClose} className="rounded-lg border border-border px-4 py-2 text-xs font-medium text-foreground hover:bg-muted/50">Cancel</button>
        <button type="button" disabled={!valid || save.isPending} onClick={() => save.mutate()} className="flex items-center gap-1.5 rounded-lg bg-primary px-4 py-2 text-xs font-medium text-primary-foreground hover:bg-primary/90 disabled:opacity-50">
          {save.isPending && <Loader2 className="size-3.5 animate-spin" />}
          {save.isPending ? "Saving…" : "Save"}
        </button>
      </div>
    </div>
  );
}

function TargetModal({ open, month, initial, onClose }: { open: boolean; month: string; initial: CrmTarget | null; onClose: () => void }) {
  if (!open) return null;
  return (
    <Modal open onClose={onClose} title={initial ? `Edit target · ${userLabel(initial.user)}` : "New target"}>
      <TargetForm key={initial?.id ?? "new"} month={month} initial={initial} onClose={onClose} />
    </Modal>
  );
}

/** CRM → Configuration → Targets: one won-revenue target per salesperson per
 *  month (decision 6). The dashboard shows a target card only when one is set. */
export function TargetsConfig() {
  const qc = useQueryClient();
  const { decimalAccuracy, defaultCurrency } = useSettings();
  const currency = defaultCurrency || "USD";
  const [month, setMonth] = useState(thisMonth());
  const [creating, setCreating] = useState(false);
  const [editTarget, setEditTarget] = useState<CrmTarget | null>(null);
  const [deleteTarget_, setDeleteTarget] = useState<CrmTarget | null>(null);

  const { data: targets = [], isLoading, error } = useQuery({
    queryKey: queryKeys.crm.targets({ month }),
    queryFn: () => fetchTargets({ month: `${month}-01` }),
  });
  const remove = useMutation({
    mutationFn: (t: CrmTarget) => deleteTarget(t.id),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: queryKeys.crm.all() });
      setDeleteTarget(null);
    },
  });

  return (
    <div className="flex h-full flex-col">
      <div className="flex shrink-0 items-center justify-between border-b border-border bg-card/50 px-5 py-3.5">
        <div>
          <p className="text-[11px] text-muted-foreground">CRM · Configuration</p>
          <h1 className="text-base font-semibold leading-tight text-foreground">Targets</h1>
        </div>
        <button type="button" onClick={() => setCreating(true)} className="flex items-center gap-1.5 rounded-lg bg-primary px-3 py-1.5 text-xs font-medium text-primary-foreground hover:bg-primary/90">
          <Plus className="size-3.5" />
          New Target
        </button>
      </div>
      <div className="flex shrink-0 flex-wrap items-center gap-3 border-b border-border bg-card/30 px-4 py-3">
        <label className="flex items-center gap-2 text-xs text-muted-foreground">
          Month
          <input type="month" aria-label="Month" value={month} onChange={(e) => setMonth(e.target.value)} className="rounded-lg border border-border bg-card px-2 py-1 text-xs text-foreground" />
        </label>
        <p className="text-xs text-muted-foreground">A target is the won revenue a salesperson aims for in the month. The dashboard compares it with what they won.</p>
      </div>

      {error ? (
        <div className="mx-4 mt-4 flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
          <AlertCircle className="size-4 shrink-0" />
          {messageFor(error)}
        </div>
      ) : null}

      <div className="flex-1 overflow-auto px-4 py-4">
        <div className="overflow-hidden rounded-xl border border-border bg-card">
          <table className="w-full text-sm">
            <thead>
              <tr className="border-b border-border bg-muted/30">
                <th className="px-4 py-2.5 text-left text-xs font-medium uppercase tracking-wide text-muted-foreground">Salesperson</th>
                <th className="px-4 py-2.5 text-right text-xs font-medium uppercase tracking-wide text-muted-foreground">Target</th>
                <th className="px-4 py-2.5 text-right text-xs font-medium uppercase tracking-wide text-muted-foreground">Won</th>
                <th className="px-4 py-2.5 text-left text-xs font-medium uppercase tracking-wide text-muted-foreground">Attainment</th>
                <th className="px-4 py-2.5" />
              </tr>
            </thead>
            <tbody>
              {isLoading ? (
                <tr><td colSpan={5} className="px-4 py-6 text-sm text-muted-foreground">Loading…</td></tr>
              ) : targets.length === 0 ? (
                <tr>
                  <td colSpan={5}>
                    <div className="flex flex-col items-center justify-center gap-2 py-16 text-center">
                      <Target className="size-10 text-primary/20" />
                      <p className="text-sm font-medium text-foreground">No targets for this month.</p>
                      <p className="text-xs text-muted-foreground">Without one the dashboard simply shows no target card.</p>
                    </div>
                  </td>
                </tr>
              ) : (
                targets.map((t) => {
                  const pct = Number(t.amount) > 0 ? Math.round((Number(t.won_revenue) / Number(t.amount)) * 100) : null;
                  return (
                    <tr key={t.id} className="border-b border-border last:border-0 hover:bg-muted/20">
                      <td className="px-4 py-3 text-foreground">{userLabel(t.user)}</td>
                      <td className="px-4 py-3 text-right font-mono tabular-nums">{money(t.amount, currency, decimalAccuracy)}</td>
                      <td className="px-4 py-3 text-right font-mono tabular-nums">{money(t.won_revenue, currency, decimalAccuracy)}</td>
                      <td className="px-4 py-3">
                        <div className="flex items-center gap-2">
                          <span className="h-1.5 w-32 overflow-hidden rounded-full bg-muted">
                            <span className={cn("block h-full rounded-full", pct !== null && pct >= 100 ? "bg-emerald-500" : "bg-primary")} style={{ width: `${Math.min(100, pct ?? 0)}%` }} />
                          </span>
                          <span className="text-xs tabular-nums text-muted-foreground">{pct === null ? "—" : `${pct}%`}</span>
                        </div>
                      </td>
                      <td className="px-4 py-3">
                        <div className="flex items-center justify-end gap-1">
                          <button type="button" onClick={() => setEditTarget(t)} title="Edit" className="rounded p-1 text-muted-foreground hover:text-primary"><Pencil className="size-4" /></button>
                          <button type="button" onClick={() => setDeleteTarget(t)} title="Delete" className="rounded p-1 text-muted-foreground hover:text-destructive"><Trash2 className="size-4" /></button>
                        </div>
                      </td>
                    </tr>
                  );
                })
              )}
            </tbody>
          </table>
        </div>
      </div>

      <TargetModal open={creating || editTarget !== null} month={month} initial={editTarget} onClose={() => { setCreating(false); setEditTarget(null); }} />
      <ConfirmDialog
        open={deleteTarget_ !== null}
        title="Delete target"
        message={`Remove ${deleteTarget_ ? userLabel(deleteTarget_.user) : ""}'s target for this month? The dashboard stops comparing against it.`}
        confirmLabel="Delete"
        destructive
        pending={remove.isPending}
        error={remove.error}
        onCancel={() => { setDeleteTarget(null); remove.reset(); }}
        onConfirm={() => { if (deleteTarget_) remove.mutate(deleteTarget_); }}
      />
    </div>
  );
}
