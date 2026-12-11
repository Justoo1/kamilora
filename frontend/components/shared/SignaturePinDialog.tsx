"use client";

import { useState } from "react";
import { Loader2, ShieldCheck } from "lucide-react";

import { Modal } from "@/components/shared/Modal";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { ApiError } from "@/lib/api-client";
import { setSignaturePin, clearSignaturePin } from "@/lib/sop-tracker";

/**
 * Set / change / clear the account signature PIN (User.validation_pin), used to
 * e-sign across the system (SOP, HR documents, QADM, Deviation Tracker, …). Shared: opened inline from the sign dialog
 * (on a 412 "no PIN set") and from Settings.
 */
export function SignaturePinDialog({
  open,
  onClose,
  onSaved,
  allowClear = true,
}: {
  open: boolean;
  onClose: () => void;
  /** Called after a PIN is successfully set, so callers can retry signing. */
  onSaved?: () => void;
  /** Show the "Remove PIN" action (off when there is nothing to clear yet). */
  allowClear?: boolean;
}) {
  const [currentPassword, setCurrentPassword] = useState("");
  const [newPin, setNewPin] = useState("");
  const [confirmPin, setConfirmPin] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  function reset() {
    setCurrentPassword("");
    setNewPin("");
    setConfirmPin("");
    setError(null);
  }

  function close() {
    reset();
    onClose();
  }

  async function save() {
    if (!/^\d{4,6}$/.test(newPin)) {
      setError("PIN must be 4–6 digits.");
      return;
    }
    if (newPin !== confirmPin) {
      setError("PINs do not match.");
      return;
    }
    setBusy(true);
    setError(null);
    try {
      await setSignaturePin(currentPassword, newPin);
      reset();
      onSaved?.();
      onClose();
    } catch (err) {
      setError(
        err instanceof ApiError
          ? err.status === 401
            ? "Incorrect account password."
            : err.message
          : "Failed to set PIN.",
      );
    } finally {
      setBusy(false);
    }
  }

  async function remove() {
    setBusy(true);
    setError(null);
    try {
      await clearSignaturePin();
      close();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to remove PIN.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <Modal open={open} onClose={close} title="Signature PIN">
      <div className="space-y-4">
        <p className="flex items-start gap-2 text-xs text-muted-foreground">
          <ShieldCheck className="size-4 shrink-0 text-primary mt-px" />
          Your signature PIN authorizes your electronic signatures across the
          system. Confirm your account password to set it.
        </p>

        <div className="space-y-1.5">
          <label className="text-xs font-medium text-foreground">Account password</label>
          <Input
            type="password"
            autoComplete="current-password"
            value={currentPassword}
            onChange={(e) => setCurrentPassword(e.target.value)}
            disabled={busy}
          />
        </div>

        <div className="grid grid-cols-2 gap-3">
          <div className="space-y-1.5">
            <label className="text-xs font-medium text-foreground">New PIN</label>
            <Input
              type="password"
              inputMode="numeric"
              autoComplete="off"
              placeholder="4–6 digits"
              value={newPin}
              onChange={(e) => setNewPin(e.target.value.replace(/\D/g, "").slice(0, 6))}
              disabled={busy}
            />
          </div>
          <div className="space-y-1.5">
            <label className="text-xs font-medium text-foreground">Confirm PIN</label>
            <Input
              type="password"
              inputMode="numeric"
              autoComplete="off"
              value={confirmPin}
              onChange={(e) => setConfirmPin(e.target.value.replace(/\D/g, "").slice(0, 6))}
              disabled={busy}
            />
          </div>
        </div>

        {error && <p className="text-xs text-destructive">{error}</p>}

        <div className="flex items-center justify-between pt-1">
          {allowClear ? (
            <Button variant="ghost" size="sm" onClick={remove} disabled={busy}>
              Remove PIN
            </Button>
          ) : (
            <span />
          )}
          <div className="flex gap-2">
            <Button variant="outline" size="sm" onClick={close} disabled={busy}>
              Cancel
            </Button>
            <Button size="sm" onClick={save} disabled={busy || !currentPassword}>
              {busy && <Loader2 className="size-3.5 mr-1.5 animate-spin" />}
              Save PIN
            </Button>
          </div>
        </div>
      </div>
    </Modal>
  );
}
