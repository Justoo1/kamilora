"use client";

import { Suspense } from "react";
import { useState, useEffect } from "react";
import { useSearchParams, useRouter } from "next/navigation";
import { Eye, EyeOff, KeyRound, ShieldAlert, CheckCircle2, XCircle } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { cn } from "@/lib/utils";
import { apiClient } from "@/lib/api-client";
import { PASSWORD_RULES } from "@/lib/password-rules";
import { PRODUCT_NAME } from "@/lib/product";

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

function PasswordRules({ password }: { password: string }) {
  if (!password) return null;
  return (
    <ul className="space-y-1 mt-1">
      {PASSWORD_RULES.map((rule) => {
        const ok = rule.test(password);
        return (
          <li key={rule.label} className="flex items-center gap-1.5 text-[11px]">
            {ok ? (
              <CheckCircle2 className="size-3 text-emerald-500 shrink-0" />
            ) : (
              <XCircle className="size-3 text-muted-foreground/50 shrink-0" />
            )}
            <span className={ok ? "text-emerald-600 dark:text-emerald-400" : "text-muted-foreground"}>
              {rule.label}
            </span>
          </li>
        );
      })}
    </ul>
  );
}

function ResetPasswordPage() {
  const searchParams = useSearchParams();
  const router = useRouter();
  const token = searchParams.get("token") ?? "";

  const [password, setPassword] = useState("");
  const [confirm, setConfirm] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [showConfirm, setShowConfirm] = useState(false);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [done, setDone] = useState(false);

  useEffect(() => {
    if (!token) {
      router.replace("/forgot-password");
    }
  }, [token, router]);

  const allRulesPassed = PASSWORD_RULES.every((r) => r.test(password));
  const passwordsMatch = password === confirm;
  const canSubmit = allRulesPassed && passwordsMatch && password.length > 0;

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    if (!canSubmit) return;
    setError(null);
    setLoading(true);

    try {
      await apiClient.post(
        "/users/reset-password",
        { token, new_password: password },
        { skipAuth: true }
      );
      setDone(true);
      // Redirect to login after 2 seconds
      setTimeout(() => router.replace("/login"), 2000);
    } catch (err) {
      setError(
        err instanceof Error ? err.message : "Failed to reset password. The link may have expired."
      );
    } finally {
      setLoading(false);
    }
  }

  return (
    <div className="w-full max-w-sm">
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
              Set New Password
            </h1>
            <p className="text-sm text-muted-foreground mt-0.5">
              Choose a strong password for your account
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

        {done ? (
          /* Success state */
          <div className="flex flex-col items-center gap-3 text-center py-2">
            <div className="flex items-center justify-center size-12 rounded-full bg-emerald-500/10">
              <CheckCircle2 className="size-6 text-emerald-500" />
            </div>
            <div>
              <p className="text-sm font-semibold text-foreground">Password updated</p>
              <p className="text-xs text-muted-foreground mt-1">
                Redirecting you to sign in…
              </p>
            </div>
          </div>
        ) : (
          /* Form */
          <form onSubmit={handleSubmit} className="flex flex-col gap-4">
            {/* New password */}
            <div className="flex flex-col gap-1.5">
              <label htmlFor="password" className="text-xs font-medium text-foreground">
                New password
              </label>
              <div className="relative">
                <Input
                  id="password"
                  type={showPassword ? "text" : "password"}
                  autoComplete="new-password"
                  placeholder="••••••••"
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  required
                  disabled={loading}
                  className="pr-9"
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
                  {showPassword ? <EyeOff className="size-4" /> : <Eye className="size-4" />}
                </button>
              </div>
              <PasswordRules password={password} />
            </div>

            {/* Confirm password */}
            <div className="flex flex-col gap-1.5">
              <label htmlFor="confirm" className="text-xs font-medium text-foreground">
                Confirm password
              </label>
              <div className="relative">
                <Input
                  id="confirm"
                  type={showConfirm ? "text" : "password"}
                  autoComplete="new-password"
                  placeholder="••••••••"
                  value={confirm}
                  onChange={(e) => setConfirm(e.target.value)}
                  required
                  disabled={loading}
                  className="pr-9"
                  aria-invalid={confirm.length > 0 && !passwordsMatch}
                />
                <button
                  type="button"
                  tabIndex={-1}
                  aria-label={showConfirm ? "Hide password" : "Show password"}
                  onClick={() => setShowConfirm((v) => !v)}
                  className={cn(
                    "absolute inset-y-0 right-0 flex items-center px-2.5",
                    "text-muted-foreground hover:text-foreground transition-colors"
                  )}
                >
                  {showConfirm ? <EyeOff className="size-4" /> : <Eye className="size-4" />}
                </button>
              </div>
              {confirm.length > 0 && !passwordsMatch && (
                <p className="text-[11px] text-destructive dark:text-red-400">
                  Passwords do not match
                </p>
              )}
            </div>

            {error && (
              <p role="alert" className="text-xs text-destructive dark:text-red-400 -mt-1">
                {error}
              </p>
            )}

            <Button
              type="submit"
              disabled={loading || !canSubmit}
              className="w-full h-10 mt-1 gap-2 text-sm font-semibold"
            >
              {loading ? (
                <>
                  <span className="size-4 rounded-full border-2 border-white/30 border-t-white animate-spin" />
                  Updating…
                </>
              ) : (
                <>
                  <KeyRound className="size-4" />
                  Update Password
                </>
              )}
            </Button>
          </form>
        )}
      </div>

      <p className="text-center text-[11px] text-muted-foreground/60 mt-6">
        © {new Date().getFullYear()} {PRODUCT_NAME}. All rights reserved.
      </p>
    </div>
  );
}

export default function ResetPasswordPageWrapper() {
  return (
    <Suspense>
      <ResetPasswordPage />
    </Suspense>
  );
}
