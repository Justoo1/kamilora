"use client";

/**
 * The two parts of the application fee on the family's status page that run
 * in the browser: the "Pay application fee" button, which starts a payment and
 * goes to the gateway's page, and, while a payment the family came back from
 * is still being confirmed, a quiet re-read of the page every few seconds.
 */

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";

import { startApplicationFee } from "@/lib/online-payments";

export function PayApplicationFee({ reference, token, label }: { reference: string; token: string; label: string }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [askEmail, setAskEmail] = useState(false);
  const [email, setEmail] = useState("");
  const [emailError, setEmailError] = useState<string | null>(null);

  const pay = async () => {
    if (askEmail && !email.trim()) {
      setEmailError("Enter an email address for the payment receipt.");
      return;
    }
    setBusy(true);
    setError(null);
    const result = await startApplicationFee({ ref: reference, token, email: askEmail ? email.trim() : null });
    if (result.ok) {
      window.location.assign(result.data.redirect_url);
      return;
    }
    setBusy(false);
    if (result.failure.fields.email) {
      setAskEmail(true);
      setEmailError(result.failure.fields.email);
    } else {
      setError(result.failure.message);
    }
  };

  return (
    <div style={{ display: "grid", gap: "0.75rem" }}>
      {askEmail && (
        <div className="ws-field">
          <label htmlFor="fee-email">
            Email for the receipt<span aria-hidden="true"> *</span>
          </label>
          <input
            id="fee-email"
            type="email"
            className="ws-input"
            maxLength={254}
            autoComplete="email"
            value={email}
            aria-invalid={emailError ? true : undefined}
            aria-describedby={emailError ? "fee-email-error" : undefined}
            onChange={(e) => {
              setEmail(e.target.value);
              setEmailError(null);
            }}
          />
          {emailError && (
            <p className="ws-error" id="fee-email-error">
              {emailError}
            </p>
          )}
        </div>
      )}
      {error && (
        <p className="ws-error" role="alert">
          {error}
        </p>
      )}
      <div className="ws-btn-row">
        <button type="button" className="ws-btn" onClick={pay} disabled={busy}>
          {busy ? "Opening the payment page…" : label}
        </button>
      </div>
    </div>
  );
}

/** Re-reads the page while a payment is being confirmed, for up to three minutes. */
export function RefreshWhilePending() {
  const router = useRouter();
  useEffect(() => {
    const started = Date.now();
    const timer = window.setInterval(() => {
      if (Date.now() - started > 180_000) window.clearInterval(timer);
      else router.refresh();
    }, 5000);
    return () => window.clearInterval(timer);
  }, [router]);
  return null;
}
