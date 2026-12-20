"use client";

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import Link from "next/link";
import { Clock, Eye, EyeOff, LogIn, ShieldAlert } from "lucide-react";
import { signedOutMessage, takeSignedOutNote } from "@/lib/idle-tracker";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { cn } from "@/lib/utils";
import { useAuth } from "@/context/auth-context";
import { OtpVerifyModal } from "@/components/auth/OtpVerifyModal";
import { afterLoginPath, rememberNextForSso } from "@/lib/login-redirect";
import { PRODUCT_NAME } from "@/lib/product";
import { getSignupInfo } from "@/lib/tenants";

type OtpChallenge = {
  challengeId: string;
  emailHint: string;
  expiresIn: number;
  resendIn: number;
};

// ── Brand grid icon ───────────────────────────────────────────────────────────
function GridIcon({ className }: { className?: string }) {
  return (
    <svg viewBox="0 0 20 20" fill="none" className={className} aria-hidden>
      {[0, 7, 14].map((x) =>
        [0, 7, 14].map((y) => (
          <rect
            key={`${x}-${y}`}
            x={x}
            y={y}
            width="5"
            height="5"
            rx="1"
            className="fill-primary"
          />
        ))
      )}
    </svg>
  );
}

// ── Microsoft logo ────────────────────────────────────────────────────────────
function MicrosoftIcon({ className }: { className?: string }) {
  return (
    <svg viewBox="0 0 21 21" className={className} aria-hidden>
      <rect x="1" y="1" width="9" height="9" fill="#f25022" />
      <rect x="11" y="1" width="9" height="9" fill="#7fba00" />
      <rect x="1" y="11" width="9" height="9" fill="#00a4ef" />
      <rect x="11" y="11" width="9" height="9" fill="#ffb900" />
    </svg>
  );
}

export default function LoginPage() {
  const router = useRouter();
  const { login, loginWithSSO } = useAuth();
  // "Start your school" only where this server takes new schools online.
  const [signupOpen, setSignupOpen] = useState(false);
  useEffect(() => {
    let live = true;
    getSignupInfo()
      .then((info) => live && setSignupOpen(info.open))
      .catch(() => undefined);
    return () => {
      live = false;
    };
  }, []);

  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [loading, setLoading] = useState(false);
  const [ssoLoading, setSsoLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  // Set once the password is accepted and a code was emailed.
  const [otp, setOtp] = useState<OtpChallenge | null>(null);
  // Why the last session ended, when a session limit ended it (idle timeout
  // or the maximum since sign-in). Read once, after mount: it lives in
  // localStorage, which the server render cannot see.
  const [signedOut, setSignedOut] = useState<string | null>(null);
  useEffect(() => {
    const note = takeSignedOutNote();
    // eslint-disable-next-line react-hooks/set-state-in-effect -- localStorage exists only after mount
    if (note) setSignedOut(signedOutMessage(note));
  }, []);

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    setError(null);
    setLoading(true);

    const result = await login(email, password);

    if (result.type === "success") {
      router.replace(afterLoginPath());
    } else if (result.type === "otp_required") {
      setOtp({
        challengeId: result.challengeId,
        emailHint: result.emailHint,
        expiresIn: result.expiresIn,
        resendIn: result.resendIn,
      });
    } else {
      setError(result.message);
      setLoading(false);
    }
  }

  // Leaving the code step means signing in again from the start.
  function handleOtpCancel() {
    setOtp(null);
    setPassword("");
    setLoading(false);
  }

  function handleSSO() {
    setSsoLoading(true);
    rememberNextForSso();
    loginWithSSO(); // navigates away — no need to reset loading
  }

  return (
    <div className="w-full max-w-sm">
      {/* Card */}
      <div
        className={cn(
          "rounded-xl border border-border bg-card shadow-xl",
          "px-8 py-10 flex flex-col gap-6"
        )}
      >
        {/* Brand */}
        <div className="flex flex-col items-center gap-3 text-center">
          <div
            className={cn(
              "flex items-center justify-center size-14 rounded-2xl",
              "bg-primary/10 dark:bg-primary/20"
            )}
          >
            <GridIcon className="size-8" />
          </div>
          <div>
            <h1 className="text-xl font-bold tracking-wide text-foreground">
              {PRODUCT_NAME}
            </h1>
            <p className="text-sm text-muted-foreground mt-0.5">
              Sign in to your account
            </p>
          </div>
        </div>

        {/* Internal system notice */}
        <div
          className={cn(
            "flex items-center gap-2 rounded-lg px-3 py-2",
            "bg-primary/8 dark:bg-primary/10 border border-primary/20",
            "text-[11px] text-muted-foreground"
          )}
        >
          <ShieldAlert className="size-3.5 text-primary shrink-0" />
          <span>
            Internal system — authorized personnel only. Unauthorized access is
            prohibited.
          </span>
        </div>

        {signedOut && (
          <div
            role="status"
            className="flex items-center gap-2 rounded-lg border border-border bg-muted/50 px-3 py-2 text-sm text-foreground"
          >
            <Clock className="size-4 shrink-0 text-muted-foreground" />
            <span>{signedOut}</span>
          </div>
        )}

        {/* Credential form */}
        <form onSubmit={handleSubmit} className="flex flex-col gap-4">
          {/* Email */}
          <div className="flex flex-col gap-1.5">
            <label
              htmlFor="email"
              className="text-xs font-medium text-foreground"
            >
              Email address
            </label>
            <Input
              id="email"
              type="email"
              autoComplete="email"
              placeholder="you@example.com"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              required
              disabled={loading}
              aria-invalid={!!error}
            />
          </div>

          {/* Password */}
          <div className="flex flex-col gap-1.5">
            <div className="flex items-center justify-between">
              <label
                htmlFor="password"
                className="text-xs font-medium text-foreground"
              >
                Password
              </label>
              <Link
                href="/forgot-password"
                className="text-xs text-primary hover:underline"
              >
                Forgot password?
              </Link>
            </div>
            <div className="relative">
              <Input
                id="password"
                type={showPassword ? "text" : "password"}
                autoComplete="current-password"
                placeholder="••••••••"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                required
                disabled={loading}
                className="pr-9"
                aria-invalid={!!error}
              />
              <button
                type="button"
                tabIndex={-1}
                aria-label={showPassword ? "Hide password" : "Show password"}
                onClick={() => setShowPassword((v) => !v)}
                className={cn(
                  "absolute inset-y-0 right-0 flex items-center px-2.5",
                  "text-muted-foreground hover:text-foreground transition-colors"
                )}
              >
                {showPassword ? (
                  <EyeOff className="size-4" />
                ) : (
                  <Eye className="size-4" />
                )}
              </button>
            </div>
          </div>

          {/* Error */}
          {error && (
            <p
              role="alert"
              className="text-xs text-destructive dark:text-red-400 -mt-1"
            >
              {error}
            </p>
          )}

          {/* Submit */}
          <Button
            type="submit"
            disabled={loading || !email || !password}
            className="w-full h-10 mt-1 gap-2 text-sm font-semibold"
          >
            {loading ? (
              <>
                <span className="size-4 rounded-full border-2 border-white/30 border-t-white animate-spin" />
                Signing in…
              </>
            ) : (
              <>
                <LogIn className="size-4" />
                Sign In
              </>
            )}
          </Button>
        </form>

        {/* Divider */}
        <div className="hidden items-center gap-3">
          <div className="flex-1 h-px bg-border" />
          <span className="text-[11px] text-muted-foreground">or</span>
          <div className="flex-1 h-px bg-border" />
        </div>

        {/* SSO */}
        <Button
          type="button"
          variant="outline"
          onClick={handleSSO}
          disabled={ssoLoading || loading}
          className="w-full h-10 gap-2.5 text-sm font-medium hidden"
        >
          {ssoLoading ? (
            <>
              <span className="size-4 rounded-full border-2 border-muted-foreground/30 border-t-muted-foreground animate-spin" />
              Redirecting…
            </>
          ) : (
            <>
              <MicrosoftIcon className="size-4 shrink-0" />
              Sign in with Microsoft
            </>
          )}
        </Button>
      </div>

      {otp && (
        <OtpVerifyModal
          key={otp.challengeId}
          challengeId={otp.challengeId}
          emailHint={otp.emailHint}
          expiresIn={otp.expiresIn}
          resendIn={otp.resendIn}
          onVerified={() => router.replace(afterLoginPath())}
          onCancel={handleOtpCancel}
        />
      )}

      {signupOpen && (
        <p className="mt-4 text-center text-xs text-muted-foreground">
          New school?{" "}
          <Link href="/start" className="text-primary hover:underline">
            Start your school
          </Link>
        </p>
      )}

      {/* Footer */}
      <p className="text-center text-[11px] text-muted-foreground/60 mt-6">
        © {new Date().getFullYear()} {PRODUCT_NAME}. All rights reserved.
      </p>
    </div>
  );
}
