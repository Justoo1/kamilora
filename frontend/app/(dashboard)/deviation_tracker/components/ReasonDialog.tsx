"use client";

import { useState } from "react";
import { AlertCircle, Loader2 } from "lucide-react";

import { DVT_TEXT_MAX } from "@/lib/deviation-tracker";
import { fieldErrorsFrom, formErrorFrom } from "@/lib/api-errors";

import { Modal } from "@/components/shared/Modal";

/**
 * Asks for the reason a GLP record is being cancelled (or another
 * state change that needs one) — replaces the native `window.prompt()`
 * (DEV-BUG-07, CB-28/CB-30). The reason is required, trimmed, and any API
 * error (including the server's own "reason is required") shows inside the
 * dialog. Mount it only while open so each opening starts empty (CB-20).
 */
export function ReasonDialog({
  title,
  message,
  confirmLabel = "Confirm",
  pending,
  error,
  onConfirm,
  onCancel,
}: {
  title: string;
  message: React.ReactNode;
  confirmLabel?: string;
  pending: boolean;
  error: unknown;
  onConfirm: (reason: string) => void;
  onCancel: () => void;
}) {
  const [reason, setReason] = useState("");
  const [localError, setLocalError] = useState<string | null>(null);
  const serverFieldError = fieldErrorsFrom(error).reason ?? null;
  const serverError = serverFieldError ? null : formErrorFrom(error, "Couldn't save the change.");

  function submit() {
    if (!reason.trim()) {
      setLocalError("Reason is required.");
      return;
    }
    setLocalError(null);
    onConfirm(reason.trim());
  }

  return (
    <Modal open onClose={pending ? () => {} : onCancel} title={title}>
      <div className="space-y-4">
        <div className="text-sm text-muted-foreground">{message}</div>
        <div className="flex flex-col gap-1">
          <label htmlFor="dvt-reason" className="text-xs font-medium text-muted-foreground">
            Reason<span className="text-destructive ml-0.5">*</span>
          </label>
          <textarea
            id="dvt-reason"
            autoFocus
            rows={3}
            maxLength={DVT_TEXT_MAX}
            value={reason}
            onChange={(e) => {
              setReason(e.target.value);
              setLocalError(null);
            }}
            className="w-full rounded-lg border border-border bg-background px-3 py-2 text-sm text-foreground focus:outline-none focus:ring-1 focus:ring-primary"
          />
          {(localError ?? serverFieldError) && (
            <p className="text-xs text-destructive">{localError ?? serverFieldError}</p>
          )}
        </div>
        {serverError && (
          <div className="flex items-start gap-2 rounded-md border border-destructive/40 bg-destructive/10 p-3 text-sm text-destructive">
            <AlertCircle className="mt-0.5 size-4 shrink-0" />
            <span>{serverError}</span>
          </div>
        )}
        <div className="flex justify-end gap-2 pt-2">
          <button
            type="button"
            onClick={onCancel}
            disabled={pending}
            className="rounded-lg border border-border px-3 py-1.5 text-xs font-medium text-foreground hover:bg-muted/50 disabled:opacity-60 transition-colors"
          >
            Back
          </button>
          <button
            type="button"
            onClick={submit}
            disabled={pending}
            className="flex items-center gap-1.5 rounded-lg border border-destructive/40 bg-destructive px-3 py-1.5 text-xs font-medium text-destructive-foreground hover:bg-destructive/90 disabled:opacity-60 transition-colors"
          >
            {pending && <Loader2 className="size-3.5 animate-spin" />}
            {confirmLabel}
          </button>
        </div>
      </div>
    </Modal>
  );
}
