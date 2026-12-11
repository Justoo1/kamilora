"use client";

import { useState } from "react";
import { Loader2, KeyRound } from "lucide-react";

import { Modal } from "@/components/shared/Modal";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { SignaturePad } from "@/components/hr/SignaturePad";
import { SignaturePinDialog } from "@/components/shared/SignaturePinDialog";
import { ApiError } from "@/lib/api-client";

/**
 * Collect an electronic signature (base64 PNG) + signature PIN and run the
 * supplied transition. Handles the two PIN failure modes from the backend:
 *  - 412 "no PIN set"  → offer to set one inline (SignaturePinDialog)
 *  - 401 "invalid PIN" → inline error, let the user retry
 */
export function SignAndPinModal({
  open,
  onClose,
  title,
  confirmLabel,
  onConfirm,
  pinOnly = false,
}: {
  open: boolean;
  onClose: () => void;
  title: string;
  confirmLabel: string;
  /** With `pinOnly` the signature argument is an empty string. */
  onConfirm: (signatureImage: string, pin: string) => Promise<void>;
  /** Confirm with the PIN alone, no drawn signature (a submitter who does
   *  not own the document: the owner's is the one author signature). */
  pinOnly?: boolean;
}) {
  const [signature, setSignature] = useState<string | null>(null);
  const [pin, setPin] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [needsPin, setNeedsPin] = useState(false);
  const [pinSetupOpen, setPinSetupOpen] = useState(false);

  function close() {
    setSignature(null);
    setPin("");
    setError(null);
    setNeedsPin(false);
    onClose();
  }

  async function confirm() {
    if (!pinOnly && !signature) {
      setError("Please sign in the box above.");
      return;
    }
    if (!/^\d{4,6}$/.test(pin)) {
      setError("Enter your 4–6 digit signature PIN.");
      return;
    }
    setBusy(true);
    setError(null);
    setNeedsPin(false);
    try {
      await onConfirm(signature ?? "", pin);
      close();
    } catch (err) {
      if (err instanceof ApiError && err.status === 412) {
        setNeedsPin(true);
        setError("You don't have a signature PIN yet. Set one to continue.");
      } else if (err instanceof ApiError && err.status === 401) {
        setError("Invalid signature PIN. Please try again.");
      } else {
        setError(err instanceof Error ? err.message : "Action failed.");
      }
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      <Modal open={open} onClose={close} title={title}>
        <div className="space-y-4">
          {!pinOnly && (
            <div className="space-y-1.5">
              <label className="text-xs font-medium text-foreground">Signature</label>
              <SignaturePad onChange={setSignature} />
            </div>
          )}

          <div className="space-y-1.5">
            <label className="text-xs font-medium text-foreground">Signature PIN</label>
            <Input
              type="password"
              inputMode="numeric"
              autoComplete="off"
              placeholder="4–6 digits"
              value={pin}
              onChange={(e) => setPin(e.target.value.replace(/\D/g, "").slice(0, 6))}
              disabled={busy}
              className="w-40 tracking-[0.3em]"
            />
          </div>

          {error && <p className="text-xs text-destructive">{error}</p>}

          <div className="flex items-center justify-between pt-1">
            {needsPin ? (
              <Button
                variant="outline"
                size="sm"
                onClick={() => setPinSetupOpen(true)}
                disabled={busy}
              >
                <KeyRound className="size-3.5 mr-1.5" />
                Set signature PIN
              </Button>
            ) : (
              <span />
            )}
            <div className="flex gap-2">
              <Button variant="outline" size="sm" onClick={close} disabled={busy}>
                Cancel
              </Button>
              <Button size="sm" onClick={confirm} disabled={busy}>
                {busy && <Loader2 className="size-3.5 mr-1.5 animate-spin" />}
                {confirmLabel}
              </Button>
            </div>
          </div>
        </div>
      </Modal>

      <SignaturePinDialog
        open={pinSetupOpen}
        onClose={() => setPinSetupOpen(false)}
        allowClear={false}
        onSaved={() => {
          setNeedsPin(false);
          setError("PIN set — you can sign now.");
        }}
      />
    </>
  );
}
