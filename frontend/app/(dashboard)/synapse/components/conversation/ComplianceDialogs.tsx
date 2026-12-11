"use client";

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { AlertCircle, Loader2 } from "lucide-react";

import { useSettings } from "@/context/settings-context";
import {
  type ChannelDetail,
  type ChannelMessage,
  HOLD_ACTION_LABELS,
  LEGAL_HOLD_REASON_MAX,
  REVISION_KIND_LABELS,
  fetchHoldEvents,
  fetchRevisions,
  placeLegalHold,
  releaseLegalHold,
} from "@/lib/synapse";
import { queryKeys } from "@/lib/query-keys";
import { type FieldErrors, clearField, fieldErrorsFrom, formErrorFrom } from "@/lib/api-errors";
import { toast } from "@/lib/toast";

import { Modal } from "@/components/shared/Modal";

/**
 * Place or release a channel's legal hold (ADR 0001 D1). Both need a reason;
 * the log below shows every past change. Shown only to holders of the Synapse
 * ``audit`` verb — the API enforces the same.
 */
export function LegalHoldDialog({
  channel,
  onClose,
  onChanged,
}: {
  channel: ChannelDetail;
  onClose: () => void;
  onChanged: () => void;
}) {
  const qc = useQueryClient();
  const { formatDateTime } = useSettings();
  const held = channel.legal_hold != null;
  const [reason, setReason] = useState("");
  const [fieldErrors, setFieldErrors] = useState<FieldErrors>({});

  const { data: events = [], isLoading: eventsLoading } = useQuery({
    queryKey: queryKeys.synapse.holdEvents(channel.id),
    queryFn: () => fetchHoldEvents(channel.id),
    staleTime: 0,
  });

  const mutation = useMutation({
    mutationFn: async (r: string): Promise<void> => {
      if (held) await releaseLegalHold(channel.id, r);
      else await placeLegalHold(channel.id, r);
    },
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: queryKeys.synapse.holdEvents(channel.id) });
      qc.invalidateQueries({ queryKey: queryKeys.settings.synapseLegalHolds() });
      toast(held ? "Legal hold released" : "Legal hold placed");
      onChanged();
      onClose();
    },
    onError: (err) => setFieldErrors(fieldErrorsFrom(err)),
  });

  const submit = () => {
    if (!reason.trim()) {
      setFieldErrors({ reason: "Reason is required." });
      return;
    }
    mutation.mutate(reason.trim());
  };

  const formError = mutation.error ? formErrorFrom(mutation.error) : null;

  return (
    <Modal open onClose={onClose} title={held ? "Release legal hold" : "Place legal hold"}>
      <p className="text-sm text-muted-foreground">
        {held
          ? "Releasing the hold puts this channel back under the company's auto-delete period, and it can be deleted again."
          : "A channel on legal hold is kept: auto-delete skips its messages and it can't be deleted until the hold is released."}
      </p>
      {held && channel.legal_hold && (
        <p className="mt-2 text-xs text-muted-foreground">
          Held since {formatDateTime(channel.legal_hold.placed_at)}
          {channel.legal_hold.placed_by ? ` by ${channel.legal_hold.placed_by.full_name}` : ""}:{" "}
          <span className="text-foreground">{channel.legal_hold.reason}</span>
        </p>
      )}

      <label className="mt-4 block text-xs font-medium text-muted-foreground" htmlFor="hold-reason">
        Reason<span className="ml-0.5 text-destructive">*</span>
      </label>
      <textarea
        id="hold-reason"
        value={reason}
        maxLength={LEGAL_HOLD_REASON_MAX}
        rows={3}
        autoFocus
        onChange={(e) => {
          setReason(e.target.value);
          setFieldErrors(clearField(fieldErrors, "reason"));
        }}
        placeholder={held ? "Why the hold can end" : "e.g. Study 2026-014 inspection"}
        className="mt-1 w-full resize-none rounded-lg border border-border bg-background px-3 py-2 text-sm outline-none focus:border-primary"
      />
      {fieldErrors.reason && (
        <p role="alert" className="mt-1 text-xs text-destructive">
          {fieldErrors.reason}
        </p>
      )}
      {formError && (
        <div className="mt-3 flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-3 py-2 text-sm text-destructive">
          <AlertCircle className="size-4 shrink-0" /> {formError}
        </div>
      )}

      <div className="mt-4 flex justify-end gap-2">
        <button
          onClick={onClose}
          className="rounded-lg border border-border px-3 py-1.5 text-xs font-medium text-foreground hover:bg-muted/50"
        >
          Cancel
        </button>
        <button
          onClick={submit}
          disabled={mutation.isPending}
          className="flex items-center gap-1.5 rounded-lg bg-primary px-3 py-1.5 text-xs font-medium text-primary-foreground hover:bg-primary/90 disabled:opacity-60"
        >
          {mutation.isPending && <Loader2 className="size-3.5 animate-spin" />}
          {held ? "Release hold" : "Place hold"}
        </button>
      </div>

      <div className="mt-5 border-t border-border pt-3">
        <h3 className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">
          Hold history
        </h3>
        {eventsLoading ? (
          <div className="flex justify-center py-3 text-muted-foreground">
            <Loader2 className="size-4 animate-spin" />
          </div>
        ) : events.length === 0 ? (
          <p className="py-2 text-xs text-muted-foreground">This channel has never been held.</p>
        ) : (
          <ul className="mt-2 max-h-40 space-y-2 overflow-y-auto">
            {events.map((e) => (
              <li key={e.id} className="text-xs">
                <span className="font-medium text-foreground">{HOLD_ACTION_LABELS[e.action]}</span>
                <span className="text-muted-foreground">
                  {" "}
                  · {formatDateTime(e.created_at)}
                  {e.actor ? ` · ${e.actor.full_name}` : ""}
                </span>
                <p className="break-words text-muted-foreground">{e.reason}</p>
              </li>
            ))}
          </ul>
        )}
      </div>
    </Modal>
  );
}

/** Read-only history of a message's text, for Synapse auditors (D1). */
export function RevisionHistoryDialog({
  channelId,
  message,
  onClose,
}: {
  channelId: string;
  message: ChannelMessage;
  onClose: () => void;
}) {
  const { formatDateTime } = useSettings();
  const { data: revisions = [], isLoading, error } = useQuery({
    queryKey: queryKeys.synapse.revisions(channelId, message.id),
    queryFn: () => fetchRevisions(channelId, message.id),
    staleTime: 0,
  });
  const deleted = message.deleted_at != null;

  return (
    <Modal open onClose={onClose} title="Message history" maxWidth="max-w-lg">
      {isLoading ? (
        <div className="flex justify-center py-6 text-muted-foreground">
          <Loader2 className="size-5 animate-spin" />
        </div>
      ) : error ? (
        <div className="flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-3 py-2 text-sm text-destructive">
          <AlertCircle className="size-4 shrink-0" />
          {formErrorFrom(error, "Couldn't load the history.")}
        </div>
      ) : (
        <ol className="max-h-96 space-y-3 overflow-y-auto">
          {revisions.map((r) => (
            <li key={r.id} className="rounded-lg border border-border px-3 py-2">
              <p className="text-[11px] text-muted-foreground">
                <span className="font-medium text-foreground">{REVISION_KIND_LABELS[r.kind]}</span>
                {" · "}
                {formatDateTime(r.created_at)}
                {r.actor ? ` · changed by ${r.actor.full_name}` : ""}
              </p>
              {r.subject && (
                <p className="mt-1 break-words text-sm font-semibold text-foreground">
                  {r.subject}
                </p>
              )}
              <p className="mt-1 whitespace-pre-wrap break-words text-sm text-foreground">
                {r.body}
              </p>
            </li>
          ))}
          <li className="rounded-lg border border-primary/30 bg-primary/5 px-3 py-2">
            <p className="text-[11px] font-medium text-foreground">
              {deleted ? "Now: deleted" : "Current text"}
            </p>
            {!deleted && message.subject && (
              <p className="mt-1 break-words text-sm font-semibold text-foreground">
                {message.subject}
              </p>
            )}
            {!deleted && (
              <p className="mt-1 whitespace-pre-wrap break-words text-sm text-foreground">
                {message.body}
              </p>
            )}
          </li>
        </ol>
      )}
    </Modal>
  );
}
