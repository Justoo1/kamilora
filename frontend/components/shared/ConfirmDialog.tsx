"use client";

import type { ReactNode } from "react";
import { AlertCircle, Loader2 } from "lucide-react";
import { Modal } from "@/components/shared/Modal";
import { Button } from "@/components/ui/button";

function messageFor(err: unknown): string {
  // Some callers pre-format their own ApiError into a string before handing
  // it to `error` (e.g. `error={deleteError ? messageFor(deleteError) : null}`
  // with their own local `messageFor`). Without this branch that string isn't
  // an `Error`, so it fell through to the generic fallback below and silently
  // swallowed the real backend message (CB-18).
  if (typeof err === "string") return err;
  if (err instanceof Error) return err.message;
  return "Something went wrong. Please try again.";
}

/**
 * The one confirmation dialog for a destructive or irreversible action.
 *
 * Replaces the browser's native `confirm()`/`window.confirm()`, which cannot
 * be styled, reads as if it came from the browser rather than the app, and
 * in some browsers is suppressed entirely by pop-up blockers — silently
 * skipping the confirmation rather than asking it.
 */
export function ConfirmDialog({
  open,
  title,
  message,
  confirmLabel = "Delete",
  cancelLabel = "Cancel",
  destructive = true,
  pending = false,
  error,
  onConfirm,
  onCancel,
}: {
  open: boolean;
  title: string;
  message: ReactNode;
  confirmLabel?: string;
  cancelLabel?: string;
  /** Red confirm button for a delete; the neutral primary colour for an
   * irreversible-but-not-destructive action like validating a statement. */
  destructive?: boolean;
  pending?: boolean;
  error?: unknown;
  onConfirm: () => void;
  onCancel: () => void;
}) {
  if (!open) return null;
  return (
    <Modal open onClose={onCancel} title={title} maxWidth="max-w-md">
      <div className="space-y-4">
        <div className="text-sm text-muted-foreground">{message}</div>

        {error != null && (
          <div className="flex items-start gap-2 rounded-md border border-destructive/40 bg-destructive/10 p-3 text-sm text-destructive">
            <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" />
            <span>{messageFor(error)}</span>
          </div>
        )}

        <div className="flex justify-end gap-2 pt-2">
          <Button
            type="button"
            variant="outline"
            onClick={onCancel}
            disabled={pending}
          >
            {cancelLabel}
          </Button>
          <Button
            type="button"
            variant={destructive ? "destructive" : "default"}
            onClick={onConfirm}
            disabled={pending}
          >
            {pending && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
            {pending ? "Working…" : confirmLabel}
          </Button>
        </div>
      </div>
    </Modal>
  );
}
