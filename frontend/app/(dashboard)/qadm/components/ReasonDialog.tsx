"use client";

import { useState } from "react";
import { AlertCircle } from "lucide-react";

import { Modal } from "@/components/shared/Modal";
import { Button } from "@/components/ui/button";

/**
 * Captures the reason for a signed GLP lifecycle change (a state transition or
 * a waived checklist item). The reason is written into the audit trail, so it
 * is required — there is no honest placeholder for it, which is why this is a
 * real dialog rather than a fixed string (see CLAUDE.md "Capturing a value").
 *
 * Mount it from the page component with the target held in page state; it
 * renders nothing while `open` is false, and its text resets on every open.
 */
export function ReasonDialog(props: {
  open: boolean;
  title: string;
  label?: string;
  confirmLabel?: string;
  pending?: boolean;
  error?: string | null;
  onSubmit: (reason: string) => void;
  onCancel: () => void;
}) {
  if (!props.open) return null;
  return <ReasonDialogInner {...props} />;
}

function ReasonDialogInner({
  title,
  label = "Reason for this change",
  confirmLabel = "Confirm",
  pending = false,
  error,
  onSubmit,
  onCancel,
}: {
  title: string;
  label?: string;
  confirmLabel?: string;
  pending?: boolean;
  error?: string | null;
  onSubmit: (reason: string) => void;
  onCancel: () => void;
}) {
  const [reason, setReason] = useState("");
  const trimmed = reason.trim();

  return (
    <Modal open onClose={pending ? () => {} : onCancel} title={title} maxWidth="max-w-md">
      <form
        className="space-y-4"
        onSubmit={(e) => {
          e.preventDefault();
          if (!trimmed || pending) return;
          onSubmit(trimmed);
        }}
      >
        <div>
          <label
            htmlFor="qadm-reason"
            className="block text-xs font-medium text-muted-foreground mb-1"
          >
            {label} <span className="text-destructive">*</span>
          </label>
          <textarea
            id="qadm-reason"
            value={reason}
            onChange={(e) => setReason(e.target.value)}
            rows={4}
            maxLength={2000}
            autoFocus
            className="w-full rounded-md border border-border bg-background px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-primary/30"
          />
        </div>

        {error && (
          <div className="flex items-start gap-2 rounded-md border border-destructive/40 bg-destructive/10 p-3 text-sm text-destructive">
            <AlertCircle className="h-4 w-4 mt-0.5 shrink-0" />
            <span>{error}</span>
          </div>
        )}

        <div className="flex justify-end gap-2 pt-2">
          <Button type="button" variant="outline" onClick={onCancel} disabled={pending}>
            Cancel
          </Button>
          <Button type="submit" disabled={!trimmed || pending}>
            {pending ? "Saving…" : confirmLabel}
          </Button>
        </div>
      </form>
    </Modal>
  );
}
