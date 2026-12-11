"use client";

import { useState } from "react";
import { Loader2 } from "lucide-react";

import { Modal } from "@/components/shared/Modal";
import { Button } from "@/components/ui/button";

/** A confirm-with-mandatory-reason modal. Defaults match the original
 * version-reject use — pass title/label/confirmLabel/confirmVariant to reuse
 * it for other reason-requiring actions (archive, unarchive, etc.). */
export function RejectModal({
  open,
  onClose,
  onConfirm,
  title = "Reject version",
  label = "Reason for rejection",
  placeholder = "Explain what needs to change…",
  confirmLabel = "Reject",
  confirmVariant = "destructive",
  errorFallback = "Failed to reject.",
}: {
  open: boolean;
  onClose: () => void;
  onConfirm: (reason: string) => Promise<void>;
  title?: string;
  label?: string;
  placeholder?: string;
  confirmLabel?: string;
  confirmVariant?: "default" | "destructive" | "outline";
  errorFallback?: string;
}) {
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  function close() {
    setReason("");
    setError(null);
    onClose();
  }

  async function confirm() {
    if (!reason.trim()) {
      setError("A reason is required.");
      return;
    }
    setBusy(true);
    setError(null);
    try {
      await onConfirm(reason.trim());
      close();
    } catch (err) {
      setError(err instanceof Error ? err.message : errorFallback);
    } finally {
      setBusy(false);
    }
  }

  return (
    <Modal open={open} onClose={close} title={title}>
      <div className="space-y-4">
        <div className="space-y-1.5">
          <label className="text-xs font-medium text-foreground">{label}</label>
          <textarea
            value={reason}
            onChange={(e) => setReason(e.target.value.slice(0, 2000))}
            disabled={busy}
            rows={4}
            placeholder={placeholder}
            className="w-full rounded-md border border-input bg-background px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-ring disabled:opacity-50"
          />
        </div>

        {error && <p className="text-xs text-destructive">{error}</p>}

        <div className="flex justify-end gap-2 pt-1">
          <Button variant="outline" size="sm" onClick={close} disabled={busy}>
            Cancel
          </Button>
          <Button variant={confirmVariant} size="sm" onClick={confirm} disabled={busy}>
            {busy && <Loader2 className="size-3.5 mr-1.5 animate-spin" />}
            {confirmLabel}
          </Button>
        </div>
      </div>
    </Modal>
  );
}
