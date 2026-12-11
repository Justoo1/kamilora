"use client";

/**
 * Collects what a regulated transition needs before it can be committed.
 *
 * A transition can require a recorded reason (spec 9.1), an electronic
 * signature (21 CFR Part 11), or both — and which, is a property of the
 * transition table, not of the UI. So this dialog is driven entirely by the
 * `TransitionOption` the API returned rather than by a hard-coded list of
 * which moves are special.
 *
 * The password is held in component state for the length of one request and
 * never persisted: re-authentication only means something if the credential is
 * supplied at the moment of signing.
 */

import { useState } from "react";
import { AlertCircle, PenLine } from "lucide-react";
import { Modal } from "@/components/shared/Modal";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { STATE_LABELS, type TransitionOption } from "@/lib/study-radar";

export interface TransitionSubmission {
  reason?: string;
  password?: string;
}

export function TransitionDialog({
  option,
  studyTitle,
  pending,
  error,
  onCancel,
  onSubmit,
}: {
  /** `null` closes the dialog. */
  option: TransitionOption | null;
  studyTitle: string;
  pending: boolean;
  error: string | null;
  onCancel: () => void;
  onSubmit: (data: TransitionSubmission) => void;
}) {
  if (!option) return null;

  // Keyed on the target so React remounts the form — and therefore discards the
  // password — whenever a different transition is opened. Clearing it in an
  // effect instead would leave one render in which the previous credential is
  // still in state, and carrying a password between dialogs is exactly the
  // convenience that makes a signature meaningless.
  return (
    <TransitionForm
      key={option.target}
      option={option}
      studyTitle={studyTitle}
      pending={pending}
      error={error}
      onCancel={onCancel}
      onSubmit={onSubmit}
    />
  );
}

function TransitionForm({
  option,
  studyTitle,
  pending,
  error,
  onCancel,
  onSubmit,
}: {
  option: TransitionOption;
  studyTitle: string;
  pending: boolean;
  error: string | null;
  onCancel: () => void;
  onSubmit: (data: TransitionSubmission) => void;
}) {
  const [reason, setReason] = useState("");
  const [password, setPassword] = useState("");

  const needsReason = option.requires_reason;
  const needsSignature = option.requires_signature !== null;
  const ready =
    (!needsReason || reason.trim().length > 0) &&
    (!needsSignature || password.length > 0);

  return (
    <Modal
      open
      onClose={onCancel}
      title={`Move to ${STATE_LABELS[option.target]}`}
      maxWidth="max-w-lg"
    >
      <form
        className="space-y-4"
        onSubmit={(e) => {
          e.preventDefault();
          if (!ready || pending) return;
          onSubmit({
            reason: needsReason ? reason.trim() : undefined,
            password: needsSignature ? password : undefined,
          });
        }}
      >
        <p className="text-sm text-muted-foreground">
          <span className="text-foreground font-medium">{studyTitle}</span> will move
          to <span className="text-foreground font-medium">{STATE_LABELS[option.target]}</span>.
        </p>

        {needsReason && (
          <div className="space-y-1.5">
            <label
              htmlFor="sr-transition-reason"
              className="text-xs font-medium text-muted-foreground"
            >
              Reason for change <span className="text-destructive">*</span>
            </label>
            <textarea
              id="sr-transition-reason"
              value={reason}
              onChange={(e) => setReason(e.target.value)}
              rows={3}
              autoFocus
              className="w-full rounded-md border border-border bg-background px-3 py-2 text-sm"
              placeholder="Why is this study moving now?"
            />
            <p className="text-xs text-muted-foreground">
              Recorded permanently in the audit trail alongside your name and the
              time.
            </p>
          </div>
        )}

        {needsSignature && (
          <div className="space-y-1.5 rounded-md border border-border bg-muted/30 p-3">
            <div className="flex items-center gap-2 text-sm font-medium text-foreground">
              <PenLine className="h-4 w-4 text-primary" />
              Electronic signature required
            </div>
            <p className="text-xs text-muted-foreground">
              This is a signed act. Re-enter your password to confirm it is you —
              your session alone is not a signature.
            </p>
            <label htmlFor="sr-transition-password" className="sr-only">
              Password
            </label>
            <Input
              id="sr-transition-password"
              type="password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              autoComplete="current-password"
              placeholder="Your password"
              className="h-9"
            />
          </div>
        )}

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
          <Button type="submit" disabled={!ready || pending}>
            {pending ? "Working…" : needsSignature ? "Sign and move" : "Move study"}
          </Button>
        </div>
      </form>
    </Modal>
  );
}
