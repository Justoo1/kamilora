"use client";

import { useCallback, useEffect, useRef, useState } from "react";

import { ArrowLeft, Loader2, MailCheck, RotateCw, X } from "lucide-react";

import { useAuth } from "@/context/auth-context";

import { cn } from "@/lib/utils";

/** Second step of a password login: enter the 6-digit code emailed by
 *  /auth/token. Six boxes that accept typing, Backspace, arrow keys and a
 *  pasted code; the 6th digit submits on its own. A right code plays the
 *  "Verified" animation and then calls `onVerified`; a wrong one shakes the
 *  boxes and counts down the attempts the server allows.
 *
 *  Mount it once per challenge (`key={challengeId}`) — its state starts fresh
 *  for each code rather than being reset by an effect. */

const CODE_LENGTH = 6;
/** How long the "Verified" animation plays before leaving the page. */
const VERIFIED_HOLD_MS = 1400;

type Phase = "entry" | "verifying" | "verified" | "dead";

function formatClock(totalSeconds: number): string {
  const s = Math.max(0, totalSeconds);
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
}

function VerifiedCheck() {
  return (
    <div className="relative flex size-24 items-center justify-center">
      <span className="otp-verified-ripple absolute inset-0 rounded-full bg-emerald-500/25" />
      <div className="otp-verified-badge relative flex size-24 items-center justify-center rounded-full bg-emerald-500/10 dark:bg-emerald-500/15">
        <svg viewBox="0 0 52 52" className="size-20" aria-hidden>
          <circle
            className="otp-verified-ring"
            cx="26"
            cy="26"
            r="24"
            fill="none"
            stroke="currentColor"
            strokeWidth="2.5"
            style={{ color: "var(--color-emerald-500, #10b981)" }}
          />
          <path
            className="otp-verified-tick"
            d="M15 27 l7.5 7.5 l15 -16"
            fill="none"
            stroke="currentColor"
            strokeWidth="3.5"
            strokeLinecap="round"
            strokeLinejoin="round"
            style={{ color: "var(--color-emerald-500, #10b981)" }}
          />
        </svg>
      </div>
    </div>
  );
}

export function OtpVerifyModal({
  challengeId,
  emailHint,
  expiresIn,
  resendIn,
  onVerified,
  onCancel,
}: {
  challengeId: string;
  emailHint: string;
  /** Seconds until the code expires. */
  expiresIn: number;
  /** Seconds before another code may be requested. */
  resendIn: number;
  onVerified: () => void;
  /** Back to the password form (also used once the challenge is dead). */
  onCancel: () => void;
}) {
  const { confirmOtp, resendOtp } = useAuth();

  const [digits, setDigits] = useState<string[]>(() => Array(CODE_LENGTH).fill(""));
  const [phase, setPhase] = useState<Phase>("entry");
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [shakeKey, setShakeKey] = useState(0);
  const [expiresAt, setExpiresAt] = useState(() => Date.now() + expiresIn * 1000);
  const [resendAt, setResendAt] = useState(() => Date.now() + resendIn * 1000);
  const [now, setNow] = useState(() => Date.now());
  const [resending, setResending] = useState(false);
  // "Trust this browser": on by default; untick on shared lab computers.
  const [trustDevice, setTrustDevice] = useState(true);

  const inputsRef = useRef<Array<HTMLInputElement | null>>([]);

  const focusBox = useCallback((i: number) => {
    const el = inputsRef.current[Math.max(0, Math.min(CODE_LENGTH - 1, i))];
    el?.focus();
    el?.select();
  }, []);

  useEffect(() => {
    const t = setTimeout(() => focusBox(0), 50);
    return () => clearTimeout(t);
  }, [focusBox]);

  // One clock drives both countdowns.
  useEffect(() => {
    if (phase === "verified" || phase === "dead") return;
    const id = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(id);
  }, [phase]);

  const secondsLeft = Math.ceil((expiresAt - now) / 1000);
  const resendSecondsLeft = Math.ceil((resendAt - now) / 1000);
  // Running out of time ends the challenge just like the server saying so.
  const timedOut = phase === "entry" && secondsLeft <= 0;
  const dead = phase === "dead" || timedOut;
  const shownError = timedOut ? "This code has expired. Please sign in again." : error;

  const submit = useCallback(
    async (code: string) => {
      setPhase("verifying");
      setError(null);
      setNotice(null);
      const result = await confirmOtp(challengeId, code, trustDevice);
      if (result.type === "success") {
        setPhase("verified");
        setTimeout(onVerified, VERIFIED_HOLD_MS);
        return;
      }
      if (result.code === "otp_expired" || result.code === "otp_attempts_exceeded") {
        setPhase("dead");
        setError(result.message);
        return;
      }
      setPhase("entry");
      if (result.code === "otp_invalid") {
        const left = result.attemptsLeft;
        setError(
          left != null
            ? `Incorrect code — ${left} ${left === 1 ? "attempt" : "attempts"} left.`
            : "Incorrect code.",
        );
        setShakeKey((k) => k + 1);
        setDigits(Array(CODE_LENGTH).fill(""));
        setTimeout(() => focusBox(0), 0);
      } else {
        setError(result.message);
        setTimeout(() => focusBox(CODE_LENGTH - 1), 0);
      }
    },
    [challengeId, confirmOtp, focusBox, onVerified, trustDevice],
  );

  /** Put `chars` into the boxes starting at `start`; submit when full. */
  const fill = useCallback(
    (start: number, chars: string) => {
      const clean = chars.replace(/\D/g, "");
      if (!clean) return;
      const next = [...digits];
      let i = start;
      for (const ch of clean) {
        if (i >= CODE_LENGTH) break;
        next[i] = ch;
        i += 1;
      }
      setDigits(next);
      setError(null);
      if (next.every((d) => d !== "")) {
        void submit(next.join(""));
      } else {
        focusBox(i);
      }
    },
    [digits, focusBox, submit],
  );

  function handleKeyDown(i: number, e: React.KeyboardEvent<HTMLInputElement>) {
    if (e.key === "Backspace") {
      e.preventDefault();
      const next = [...digits];
      if (next[i]) {
        next[i] = "";
      } else if (i > 0) {
        next[i - 1] = "";
        focusBox(i - 1);
      }
      setDigits(next);
    } else if (e.key === "ArrowLeft") {
      e.preventDefault();
      focusBox(i - 1);
    } else if (e.key === "ArrowRight") {
      e.preventDefault();
      focusBox(i + 1);
    } else if (e.key === "Enter" && digits.every((d) => d !== "")) {
      e.preventDefault();
      void submit(digits.join(""));
    }
  }

  async function handleResend() {
    setResending(true);
    setError(null);
    setNotice(null);
    const result = await resendOtp(challengeId);
    setResending(false);
    if (result.type === "success") {
      setExpiresAt(Date.now() + result.expiresIn * 1000);
      setResendAt(Date.now() + result.resendIn * 1000);
      setNow(Date.now());
      setDigits(Array(CODE_LENGTH).fill(""));
      setNotice("A new code is on its way.");
      focusBox(0);
      return;
    }
    if (result.code === "otp_expired") {
      setPhase("dead");
      setError(result.message);
      return;
    }
    if (result.retryAfter != null) {
      setResendAt(Date.now() + result.retryAfter * 1000);
      setNow(Date.now());
    }
    setError(result.message);
  }

  // Escape backs out, except while a code is being checked or once verified.
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape" && (phase === "entry" || phase === "dead")) onCancel();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [phase, onCancel]);

  const busy = phase === "verifying";
  const locked = busy || dead;

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center p-4">
      <div className="absolute inset-0 bg-black/60 backdrop-blur-sm animate-in fade-in duration-200" />
      <div
        role="dialog"
        aria-modal="true"
        aria-labelledby="otp-title"
        aria-describedby="otp-description"
        className={cn(
          "relative z-10 w-full max-w-md rounded-2xl border border-border bg-card shadow-2xl",
          "px-6 pb-6 pt-8 sm:px-8",
          "animate-in fade-in zoom-in-95 duration-200",
        )}
      >
        {phase !== "verified" && (
          <button
            type="button"
            onClick={onCancel}
            disabled={busy}
            aria-label="Close"
            className="absolute right-4 top-4 flex size-7 items-center justify-center rounded-full text-muted-foreground transition-colors hover:bg-muted hover:text-foreground disabled:opacity-40"
          >
            <X className="size-4" />
          </button>
        )}

        {phase === "verified" ? (
          <div className="flex flex-col items-center gap-4 py-6 text-center" role="status">
            <VerifiedCheck />
            <div className="otp-verified-text">
              <h2 id="otp-title" className="text-lg font-semibold text-foreground">
                Verified
              </h2>
              <p id="otp-description" className="mt-1 text-sm text-muted-foreground">
                Signing you in…
              </p>
            </div>
          </div>
        ) : (
          <div className="flex flex-col items-center text-center">
            <div className="flex size-14 items-center justify-center rounded-2xl bg-primary/10 dark:bg-primary/20">
              <MailCheck className="size-7 text-primary" />
            </div>
            <h2 id="otp-title" className="mt-4 text-lg font-semibold text-foreground">
              Check your email
            </h2>
            <p id="otp-description" className="mt-1 text-sm text-muted-foreground">
              We sent a 6-digit sign-in code to{" "}
              <span className="font-medium text-foreground">{emailHint}</span>
            </p>

            {/* Digit boxes */}
            <div
              key={shakeKey}
              role="group"
              aria-label="Sign-in code"
              className={cn(
                "mt-6 flex justify-center gap-2 sm:gap-2.5",
                shakeKey > 0 && "animate-otp-shake",
              )}
            >
              {digits.map((d, i) => (
                <input
                  key={i}
                  ref={(el) => {
                    inputsRef.current[i] = el;
                  }}
                  value={d}
                  inputMode="numeric"
                  autoComplete={i === 0 ? "one-time-code" : "off"}
                  pattern="[0-9]*"
                  maxLength={CODE_LENGTH}
                  aria-label={`Digit ${i + 1} of ${CODE_LENGTH}`}
                  disabled={locked}
                  onFocus={(e) => e.currentTarget.select()}
                  onChange={(e) => fill(i, e.target.value.slice(-CODE_LENGTH))}
                  onPaste={(e) => {
                    e.preventDefault();
                    fill(0, e.clipboardData.getData("text"));
                  }}
                  onKeyDown={(e) => handleKeyDown(i, e)}
                  className={cn(
                    "h-14 w-11 rounded-xl border bg-background text-center font-mono text-2xl font-semibold tabular-nums text-foreground sm:w-12",
                    "transition-all duration-150 outline-none",
                    "focus:border-primary focus:ring-4 focus:ring-primary/15",
                    d ? "border-primary/60" : "border-border",
                    shownError && phase === "entry" && "border-destructive/60",
                    locked && "opacity-60",
                  )}
                />
              ))}
            </div>

            {/* Status line */}
            <div className="mt-4 min-h-10 text-sm" aria-live="polite">
              {busy ? (
                <span className="inline-flex items-center gap-2 text-muted-foreground">
                  <Loader2 className="size-4 animate-spin" /> Verifying…
                </span>
              ) : shownError ? (
                <span role="alert" className="text-destructive">
                  {shownError}
                </span>
              ) : notice ? (
                <span className="text-emerald-600 dark:text-emerald-400">{notice}</span>
              ) : (
                <span className="text-muted-foreground">
                  Code expires in{" "}
                  <span className="font-mono tabular-nums text-foreground">
                    {formatClock(secondsLeft)}
                  </span>
                </span>
              )}
            </div>

            {!dead && (
              <label className="mb-3 flex w-full cursor-pointer items-start gap-2.5 rounded-lg border border-border bg-muted/30 px-3 py-2.5 text-left">
                <input
                  type="checkbox"
                  checked={trustDevice}
                  onChange={(e) => setTrustDevice(e.target.checked)}
                  disabled={busy}
                  className="mt-0.5 size-4 shrink-0 accent-primary"
                />
                <span className="text-xs leading-snug">
                  <span className="font-medium text-foreground">
                    Trust this browser for 30 days
                  </span>
                  <span className="block text-muted-foreground">
                    Skip the code next time. Untick on shared computers.
                  </span>
                </span>
              </label>
            )}

            {dead ? (
              <button
                type="button"
                onClick={onCancel}
                className="mt-2 inline-flex w-full items-center justify-center gap-2 rounded-lg bg-primary px-4 py-2.5 text-sm font-medium text-primary-foreground transition-colors hover:bg-primary/90"
              >
                <ArrowLeft className="size-4" /> Back to sign in
              </button>
            ) : (
              <div className="mt-2 flex w-full items-center justify-between text-xs">
                <button
                  type="button"
                  onClick={onCancel}
                  disabled={busy}
                  className="inline-flex items-center gap-1 text-muted-foreground transition-colors hover:text-foreground disabled:opacity-40"
                >
                  <ArrowLeft className="size-3.5" /> Use a different account
                </button>
                <button
                  type="button"
                  onClick={handleResend}
                  disabled={busy || resending || resendSecondsLeft > 0}
                  className="inline-flex items-center gap-1 font-medium text-primary transition-colors hover:underline disabled:cursor-not-allowed disabled:text-muted-foreground disabled:no-underline"
                >
                  {resending ? (
                    <Loader2 className="size-3.5 animate-spin" />
                  ) : (
                    <RotateCw className="size-3.5" />
                  )}
                  {resendSecondsLeft > 0 ? `Resend in ${resendSecondsLeft}s` : "Resend code"}
                </button>
              </div>
            )}
          </div>
        )}
      </div>
    </div>
  );
}
