"use client";

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertCircle, Loader2, Pencil, Plus, Trash2, Users } from "lucide-react";

import { ConfirmDialog } from "@/components/shared/ConfirmDialog";
import { Modal } from "@/components/shared/Modal";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { useSettings } from "@/context/settings-context";
import { queryKeys } from "@/lib/query-keys";
import { listUserDirectory } from "@/lib/user-directory";
import { createTeam, deleteTeam, fetchTeams, initials, money, updateTeam, userLabel, type CrmTeam } from "@/lib/crm";
import { cn } from "@/lib/utils";

function messageFor(err: unknown): string {
  return err instanceof Error ? err.message : "Something went wrong.";
}

const input =
  "w-full rounded-lg border border-border bg-background px-3 py-2 text-sm text-foreground placeholder:text-muted-foreground focus:outline-none focus:ring-1 focus:ring-primary";

function TeamForm({ initial, onClose }: { initial: CrmTeam | null; onClose: () => void }) {
  const qc = useQueryClient();
  const [name, setName] = useState(initial?.name ?? "");
  const [leaderId, setLeaderId] = useState(initial?.leader?.id ?? "");
  const [memberIds, setMemberIds] = useState<string[]>(initial?.members.map((m) => m.id) ?? []);
  const { data: users = [] } = useQuery({
    queryKey: queryKeys.users.directory(true),
    queryFn: () => listUserDirectory({ activeOnly: true }),
  });

  const save = useMutation({
    mutationFn: () =>
      initial
        ? updateTeam(initial.id, { name: name.trim(), leader_id: leaderId || null, member_ids: memberIds })
        : createTeam({ name: name.trim(), leader_id: leaderId || null, member_ids: memberIds }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: queryKeys.crm.all() });
      onClose();
    },
  });

  const toggle = (id: string) =>
    setMemberIds((prev) => (prev.includes(id) ? prev.filter((m) => m !== id) : [...prev, id]));

  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-col gap-1">
        <label htmlFor="team-name" className="text-xs font-medium text-muted-foreground">
          Name <span className="text-destructive">*</span>
        </label>
        <input id="team-name" autoFocus value={name} onChange={(e) => setName(e.target.value)} maxLength={64} placeholder="e.g. Sales" className={input} />
      </div>
      <div className="flex flex-col gap-1">
        <label htmlFor="team-leader" className="text-xs font-medium text-muted-foreground">Team leader</label>
        <select id="team-leader" value={leaderId} onChange={(e) => setLeaderId(e.target.value)} className={cn(input, "cursor-pointer")}>
          <option value="">None</option>
          {users.map((u) => (
            <option key={u.id} value={u.id}>{u.full_name ?? u.email}</option>
          ))}
        </select>
      </div>
      <div className="flex flex-col gap-1">
        <span className="text-xs font-medium text-muted-foreground">Members</span>
        <div className="max-h-56 overflow-auto rounded-lg border border-border">
          {users.length === 0 ? (
            <p className="px-3 py-2 text-xs text-muted-foreground">No active users.</p>
          ) : (
            users.map((u) => (
              <label key={u.id} className="flex cursor-pointer items-center gap-2 border-b border-border px-3 py-1.5 text-sm last:border-0 hover:bg-muted/40">
                <input type="checkbox" checked={memberIds.includes(u.id)} onChange={() => toggle(u.id)} className="size-3.5 accent-primary" />
                <span className="truncate">{u.full_name ?? u.email}</span>
              </label>
            ))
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
        <button type="button" onClick={onClose} className="rounded-lg border border-border px-4 py-2 text-xs font-medium text-foreground hover:bg-muted/50">Cancel</button>
        <button
          type="button"
          disabled={!name.trim() || save.isPending}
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

/** Mounts fresh on every open, so the form starts from the team being edited
 *  (or empty) without an effect. */
function TeamModal({ open, initial, onClose }: { open: boolean; initial: CrmTeam | null; onClose: () => void }) {
  if (!open) return null;
  return (
    <Modal open onClose={onClose} title={initial ? "Edit team" : "New team"}>
      <TeamForm key={initial?.id ?? "new"} initial={initial} onClose={onClose} />
    </Modal>
  );
}

/** Teams — Odoo's Sales Teams dashboard: each team's open pipeline and what it
 *  won this month. Managers create and edit teams here too; a separate
 *  configuration page would be a second place for one table. */
export function TeamsContent() {
  const qc = useQueryClient();
  const { decimalAccuracy, defaultCurrency } = useSettings();
  const currency = defaultCurrency || "USD";
  const [creating, setCreating] = useState(false);
  const [editTarget, setEditTarget] = useState<CrmTeam | null>(null);
  const [deleteTarget, setDeleteTarget] = useState<CrmTeam | null>(null);

  const { data: teams = [], isLoading, error } = useQuery({
    queryKey: queryKeys.crm.teams(),
    queryFn: () => fetchTeams(),
  });

  const remove = useMutation({
    mutationFn: (t: CrmTeam) => deleteTeam(t.id),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: queryKeys.crm.all() });
      setDeleteTarget(null);
    },
  });

  return (
    <div className="flex h-full flex-col">
      <div className="flex shrink-0 items-center justify-between border-b border-border bg-card/50 px-5 py-3.5">
        <div>
          <p className="text-[11px] text-muted-foreground">CRM · Sales</p>
          <h1 className="text-base font-semibold leading-tight text-foreground">Teams</h1>
        </div>
        <PermissionGate appId="crm" action="configure">
          <button
            type="button"
            onClick={() => setCreating(true)}
            className="flex items-center gap-1.5 rounded-lg bg-primary px-3 py-1.5 text-xs font-medium text-primary-foreground hover:bg-primary/90"
          >
            <Plus className="size-3.5" />
            New Team
          </button>
        </PermissionGate>
      </div>

      <div className="flex-1 overflow-auto px-5 py-4">
        {error ? (
          <div className="flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
            <AlertCircle className="size-4 shrink-0" />
            {messageFor(error)}
          </div>
        ) : isLoading ? (
          <p className="text-sm text-muted-foreground">Loading…</p>
        ) : teams.length === 0 ? (
          <div className="flex flex-col items-center gap-2 py-20 text-center">
            <Users className="size-10 text-primary/20" />
            <p className="text-sm font-medium text-foreground">No sales teams yet.</p>
            <p className="text-xs text-muted-foreground">A CRM Manager creates one with New Team.</p>
          </div>
        ) : (
          <div className="grid grid-cols-1 gap-4 md:grid-cols-2 xl:grid-cols-3">
            {teams.map((t) => (
              <article key={t.id} className="flex flex-col gap-3 rounded-xl border border-border bg-card p-5">
                <div className="flex items-start justify-between gap-2">
                  <div className="min-w-0">
                    <h2 className="truncate text-sm font-semibold text-foreground">{t.name}</h2>
                    <p className="text-xs text-muted-foreground">{t.leader ? `Led by ${userLabel(t.leader)}` : "No leader set"}</p>
                  </div>
                  <PermissionGate appId="crm" action="configure">
                    <div className="flex items-center gap-1">
                      <button type="button" onClick={() => setEditTarget(t)} title="Edit" className="rounded p-1 text-muted-foreground hover:text-primary">
                        <Pencil className="size-4" />
                      </button>
                      <button type="button" onClick={() => setDeleteTarget(t)} title="Delete" className="rounded p-1 text-muted-foreground hover:text-destructive">
                        <Trash2 className="size-4" />
                      </button>
                    </div>
                  </PermissionGate>
                </div>
                <dl className="grid grid-cols-2 gap-3 text-sm">
                  <div>
                    <dt className="text-[11px] uppercase tracking-wide text-muted-foreground">Open</dt>
                    <dd className="text-foreground">
                      {t.open_count} · <span className="font-mono tabular-nums">{money(t.open_expected_revenue, currency, decimalAccuracy)}</span>
                    </dd>
                  </div>
                  <div>
                    <dt className="text-[11px] uppercase tracking-wide text-muted-foreground">Won this month</dt>
                    <dd className="text-foreground">
                      {t.won_this_month_count} · <span className="font-mono tabular-nums">{money(t.won_this_month_revenue, currency, decimalAccuracy)}</span>
                    </dd>
                  </div>
                </dl>
                <div>
                  <p className="text-[11px] uppercase tracking-wide text-muted-foreground">Members · {t.members.length}</p>
                  {t.members.length === 0 ? (
                    <p className="text-xs text-muted-foreground">Nobody yet.</p>
                  ) : (
                    <div className="mt-1 flex flex-wrap gap-1.5">
                      {t.members.map((m) => (
                        <span key={m.id} title={userLabel(m)} className="flex items-center gap-1.5 rounded-full bg-muted px-2 py-0.5 text-xs text-foreground">
                          <span className="flex size-4 items-center justify-center rounded-full bg-background text-[9px] font-semibold text-muted-foreground">{initials(m)}</span>
                          {userLabel(m)}
                        </span>
                      ))}
                    </div>
                  )}
                </div>
              </article>
            ))}
          </div>
        )}
      </div>

      <TeamModal open={creating || editTarget !== null} initial={editTarget} onClose={() => { setCreating(false); setEditTarget(null); }} />
      <ConfirmDialog
        open={deleteTarget !== null}
        title="Delete team"
        message={`Delete "${deleteTarget?.name ?? ""}"? A team with opportunities is refused — retire it by editing instead.`}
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
