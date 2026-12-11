"use client";

import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { AlertCircle, Loader2 } from "lucide-react";

import { Modal } from "@/components/shared/Modal";
import { fetchLostReasons, type SaleOrderMarkLostPayload } from "@/lib/sales";
import { queryKeys } from "@/lib/query-keys";

function messageFor(err: unknown): string {
  if (err instanceof Error) return err.message;
  return "Something went wrong.";
}

function MarkLostForm({
  message,
  confirmLabel,
  pending,
  error,
  onConfirm,
  onCancel,
}: {
  message: React.ReactNode;
  confirmLabel: string;
  pending: boolean;
  error: unknown;
  onConfirm: (payload: SaleOrderMarkLostPayload) => void;
  onCancel: () => void;
}) {
  const [reasonId, setReasonId] = useState("");
  const [note, setNote] = useState("");

  const { data: reasons = [], isLoading, error: loadError } = useQuery({
    queryKey: queryKeys.sales.lostReasons({ active: true }),
    queryFn: () => fetchLostReasons(),
    staleTime: 5 * 60 * 1000,
  });

  const noReasons = !isLoading && !loadError && reasons.length === 0;

  return (
    <div className="flex flex-col gap-4">
      <div className="text-sm text-muted-foreground">{message}</div>

      <div className="flex flex-col gap-1">
        <label htmlFor="mark-lost-reason" className="text-xs font-medium text-muted-foreground">
          Reason <span className="text-destructive">*</span>
        </label>
        <select
          id="mark-lost-reason"
          value={reasonId}
          onChange={(e) => setReasonId(e.target.value)}
          disabled={pending || isLoading || noReasons}
          className="rounded-lg border border-border bg-background px-3 py-2 text-sm text-foreground focus:outline-none focus:ring-1 focus:ring-primary cursor-pointer disabled:opacity-60"
        >
          <option value="">{isLoading ? "Loading reasons…" : "— pick a reason —"}</option>
          {reasons.map((r) => (
            <option key={r.id} value={r.id}>{r.name}</option>
          ))}
        </select>
        {noReasons && (
          <p className="text-xs text-amber-700 dark:text-amber-400">
            No lost reasons are set up. A Sales Manager adds them under Sales → Configuration → Lost Reasons.
          </p>
        )}
        {loadError ? (
          <p className="text-xs text-destructive">{messageFor(loadError)}</p>
        ) : null}
      </div>

      <div className="flex flex-col gap-1">
        <label htmlFor="mark-lost-note" className="text-xs font-medium text-muted-foreground">
          Note <span className="text-muted-foreground/60">(optional, goes on the quotation&apos;s history)</span>
        </label>
        <textarea
          id="mark-lost-note"
          value={note}
          onChange={(e) => setNote(e.target.value)}
          rows={3}
          maxLength={2000}
          disabled={pending}
          placeholder="e.g. They went with another CRO on timing."
          className="w-full resize-none rounded-lg border border-border bg-background px-3 py-2 text-sm text-foreground placeholder:text-muted-foreground focus:outline-none focus:ring-1 focus:ring-primary"
        />
      </div>

      {error ? (
        <div className="flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-3 py-2 text-xs text-destructive">
          <AlertCircle className="size-3.5 shrink-0" />
          <span>{messageFor(error)}</span>
        </div>
      ) : null}

      <div className="flex justify-end gap-2 pt-1">
        <button
          type="button"
          onClick={onCancel}
          disabled={pending}
          className="rounded-lg border border-border px-4 py-2 text-xs font-medium text-foreground hover:bg-muted/50 disabled:opacity-60 transition-colors"
        >
          Cancel
        </button>
        <button
          type="button"
          disabled={!reasonId || pending}
          onClick={() => onConfirm({ lost_reason_id: reasonId, note: note.trim() || null })}
          className="flex items-center gap-1.5 rounded-lg bg-zinc-800 px-4 py-2 text-xs font-medium text-white hover:bg-zinc-900 disabled:opacity-50 disabled:cursor-not-allowed transition-colors dark:bg-zinc-200 dark:text-zinc-900 dark:hover:bg-white"
        >
          {pending && <Loader2 className="size-3.5 animate-spin" />}
          {pending ? "Marking…" : confirmLabel}
        </button>
      </div>
    </div>
  );
}

/**
 * Odoo's "Mark Lost" wizard: pick a reason, optionally say more, confirm.
 *
 * Shared by the quotation page (one quotation) and the list's bulk action
 * (several), so the reason list and the wording are the same in both. The
 * reason is required — a lost quotation without one is what made Odoo's
 * lost reporting useless — and the note goes onto the quotation's thread.
 *
 * The form mounts fresh each time the dialog opens (nothing renders while
 * it is closed), so the last reason picked never leaks into the next
 * quotation's dialog without an effect resetting it.
 */
export function MarkLostDialog({
  open,
  title = "Mark lost",
  message,
  confirmLabel = "Mark lost",
  pending = false,
  error,
  onConfirm,
  onCancel,
}: {
  open: boolean;
  title?: string;
  message: React.ReactNode;
  confirmLabel?: string;
  pending?: boolean;
  error?: unknown;
  onConfirm: (payload: SaleOrderMarkLostPayload) => void;
  onCancel: () => void;
}) {
  if (!open) return null;
  return (
    <Modal open onClose={onCancel} title={title} maxWidth="max-w-md">
      <MarkLostForm
        message={message}
        confirmLabel={confirmLabel}
        pending={pending}
        error={error}
        onConfirm={onConfirm}
        onCancel={onCancel}
      />
    </Modal>
  );
}
