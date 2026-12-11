"use client";

/**
 * The re-authentication e-signature dialog, shared across every module that
 * signs a regulated action (21 CFR Part 11 style — re-auth, signed meaning,
 * tamper-evident hash chain on the backend).
 *
 * `credential="pin"` re-authenticates with the signer's signature PIN — the
 * platform's signing credential (QADM, Deviation Tracker). When the signer
 * has no PIN yet (412), it offers to set one inline (`SignaturePinDialog`).
 * Without it the dialog asks for the account password, which Projects
 * still uses until its owner moves it to the PIN.
 *
 * Extracted from `components/study-radar/PpsPanel.tsx`'s inline
 * `ConfirmDialog` — Projects had one or two signature touchpoints; QADM
 * has many (finding disposition, audit completion, report production
 * approval, CAPA closure, deviation disposition), so this is built once and
 * shared rather than duplicated per module. Behavior is unchanged from the
 * original: a password field (required) and an optional reason/note field.
 *
 * `requireSignatureImage` is opt-in (default off) — deviation_tracker's
 * signed transitions additionally capture a drawn/typed signature image via
 * the shared `components/hr/SignaturePad.tsx` canvas widget (same reuse
 * sop_tracker's own `SignAndPinModal` already does), stored alongside the
 * password-reauth + hash chain, not replacing it. QADM turns it on for audit
 * completion, document format completion and finding closure; other signing
 * steps leave it off.
 */

import { useState } from "react";
import { AlertCircle, KeyRound } from "lucide-react";
import { Modal } from "@/components/shared/Modal";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { SignaturePad } from "@/components/hr/SignaturePad";
import { SignaturePinDialog } from "@/components/shared/SignaturePinDialog";
import { ApiError } from "@/lib/api-client";
import { PreSignCheck } from "@/components/shared/PreSignCheck";

function messageFor(err: unknown): string {
  if (err instanceof ApiError) return err.message;
  if (err instanceof Error) return err.message;
  return "Something went wrong. Please try again.";
}

type SignatureExtras = { reason?: string; signatureImage?: string };

type CommonProps = {
  title: string;
  /** Shown above the credential field — what the signer is attesting to. */
  attestationText: string;
  reasonLabel?: string;
  reasonRequired?: boolean;
  /** Hide the reason/note box where a signature carries none (default shown). */
  showReason?: boolean;
  submitLabel?: string;
  /** Opt-in: also require a drawn/typed signature image (see file header). */
  requireSignatureImage?: boolean;
  pending: boolean;
  error: unknown;
  onCancel: () => void;
  /** Offer the AI Assistant's "Check for gaps" on the record being signed
   *  (advisory; hidden for users without the assistant). */
  checkRecord?: { module: string; entity: string; recordId: string };
};

type PasswordProps = CommonProps & {
  credential?: "password";
  onSubmit: (data: { password: string } & SignatureExtras) => void;
};

type PinProps = CommonProps & {
  credential: "pin";
  onSubmit: (data: { pin: string } & SignatureExtras) => void;
};

const PIN_PATTERN = /^\d{4,6}$/;

export function SignatureConfirmDialog(props: PasswordProps | PinProps) {
  const {
    title,
    attestationText,
    reasonLabel = "Note",
    reasonRequired = false,
    showReason = true,
    submitLabel = "Sign and confirm",
    requireSignatureImage = false,
    pending,
    error,
    onCancel,
    checkRecord,
  } = props;
  const usePin = props.credential === "pin";

  const [secret, setSecret] = useState("");
  const [reason, setReason] = useState("");
  const [signatureImage, setSignatureImage] = useState<string | null>(null);
  const [pinSetupOpen, setPinSetupOpen] = useState(false);
  // The parent's error is the last submit's; once a PIN has been set inline,
  // its "no PIN set" message no longer applies until the next submit.
  const [pinJustSet, setPinJustSet] = useState(false);

  const secretOk = usePin ? PIN_PATTERN.test(secret) : secret.length > 0;
  const reasonOk = !reasonRequired || reason.trim().length > 0;
  const signatureOk = !requireSignatureImage || signatureImage != null;
  const needsPin = usePin && error instanceof ApiError && error.status === 412;
  const shownError = pinJustSet ? null : error;

  function submit() {
    if (!secretOk || !reasonOk || !signatureOk || pending) return;
    setPinJustSet(false);
    const extras: SignatureExtras = {
      reason: reason.trim() || undefined,
      signatureImage: signatureImage ?? undefined,
    };
    if (props.credential === "pin") props.onSubmit({ pin: secret, ...extras });
    else props.onSubmit({ password: secret, ...extras });
  }

  return (
    <>
      <Modal open onClose={onCancel} title={title} maxWidth="max-w-md">
        <form
          className="space-y-4"
          onSubmit={(e) => {
            e.preventDefault();
            submit();
          }}
        >
          <p className="text-sm text-muted-foreground">{attestationText}</p>

          {checkRecord && <PreSignCheck record={checkRecord} />}

          <div className="space-y-1.5">
            <label
              htmlFor="signature-confirm-secret"
              className="text-xs font-medium text-muted-foreground"
            >
              {usePin ? "Signature PIN" : "Password"} <span className="text-destructive">*</span>
            </label>
            {usePin ? (
              <Input
                id="signature-confirm-secret"
                type="password"
                inputMode="numeric"
                autoComplete="off"
                placeholder="4–6 digits"
                maxLength={6}
                value={secret}
                onChange={(e) => setSecret(e.target.value.replace(/\D/g, "").slice(0, 6))}
                className="h-9"
              />
            ) : (
              <Input
                id="signature-confirm-secret"
                type="password"
                value={secret}
                onChange={(e) => setSecret(e.target.value)}
                autoComplete="current-password"
                className="h-9"
              />
            )}
          </div>

          {showReason && (
          <div className="space-y-1.5">
            <label
              htmlFor="signature-confirm-reason"
              className="text-xs font-medium text-muted-foreground"
            >
              {reasonLabel}
              {reasonRequired && <span className="text-destructive ml-0.5">*</span>}
            </label>
            <textarea
              id="signature-confirm-reason"
              value={reason}
              onChange={(e) => setReason(e.target.value)}
              rows={2}
              className="w-full rounded-md border border-border bg-background px-3 py-2 text-sm"
            />
          </div>
          )}

          {requireSignatureImage && (
            <div className="space-y-1.5">
              <label className="text-xs font-medium text-muted-foreground">
                Signature <span className="text-destructive">*</span>
              </label>
              <SignaturePad onChange={setSignatureImage} height={120} />
            </div>
          )}

          {pinJustSet && (
            <p className="rounded-md border border-emerald-300/60 bg-emerald-50 p-3 text-sm text-emerald-800 dark:border-emerald-800/60 dark:bg-emerald-950 dark:text-emerald-200">
              PIN set — enter it above and sign.
            </p>
          )}

          {shownError != null && (
            <div className="flex items-start gap-2 rounded-md border border-destructive/40 bg-destructive/10 p-3 text-sm text-destructive">
              <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" />
              <div className="space-y-2">
                <span>{messageFor(shownError)}</span>
                {needsPin && (
                  <Button
                    type="button"
                    size="sm"
                    variant="outline"
                    className="flex gap-1.5"
                    onClick={() => setPinSetupOpen(true)}
                  >
                    <KeyRound className="size-3.5" />
                    Set your PIN
                  </Button>
                )}
              </div>
            </div>
          )}

          <div className="flex justify-end gap-2 pt-2">
            <Button type="button" variant="outline" onClick={onCancel} disabled={pending}>
              Cancel
            </Button>
            <Button
              type="submit"
              disabled={!secretOk || !reasonOk || !signatureOk || pending}
              title={
                !secretOk
                  ? usePin
                    ? "Enter your 4–6 digit signature PIN"
                    : "Enter your password"
                  : undefined
              }
            >
              {pending ? "Signing…" : submitLabel}
            </Button>
          </div>
        </form>
      </Modal>

      {usePin && (
        <SignaturePinDialog
          open={pinSetupOpen}
          onClose={() => setPinSetupOpen(false)}
          allowClear={false}
          onSaved={() => setPinJustSet(true)}
        />
      )}
    </>
  );
}
