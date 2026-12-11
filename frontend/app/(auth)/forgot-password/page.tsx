"use client";

import { useState } from "react";
import Link from "next/link";
import { Mail, ShieldAlert, ArrowLeft } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { cn } from "@/lib/utils";
import { apiClient } from "@/lib/api-client";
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

export default function ForgotPasswordPage() {
  const [email, setEmail] = useState("");
  const [loading, setLoading] = useState(false);
  const [sent, setSent] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    setError(null);
    setLoading(true);

    try {
      await apiClient.post("/users/send-password-reset", { email }, { skipAuth: true });
      setSent(true);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Something went wrong. Please try again.");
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
              Reset Password
            </h1>
            <p className="text-sm text-muted-foreground mt-0.5">
              Enter your email to receive a reset link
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

        {sent ? (
          /* Success state */
          <div className="flex flex-col items-center gap-4 text-center py-2">
            <div className="flex items-center justify-center size-12 rounded-full bg-emerald-500/10">
              <Mail className="size-6 text-emerald-500" />
            </div>
            <div>
              <p className="text-sm font-semibold text-foreground">Check your inbox</p>
              <p className="text-xs text-muted-foreground mt-1">
                If <span className="font-medium text-foreground">{email}</span> is
                registered, you&apos;ll receive a password reset link shortly.
              </p>
            </div>
            <Link
              href="/login"
              className="text-xs text-primary hover:underline mt-1"
            >
              Back to sign in
            </Link>
          </div>
        ) : (
          /* Form */
          <form onSubmit={handleSubmit} className="flex flex-col gap-4">
            <div className="flex flex-col gap-1.5">
              <label htmlFor="email" className="text-xs font-medium text-foreground">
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

            {error && (
              <p role="alert" className="text-xs text-destructive dark:text-red-400 -mt-1">
                {error}
              </p>
            )}

            <Button
              type="submit"
              disabled={loading || !email}
              className="w-full h-10 mt-1 gap-2 text-sm font-semibold"
            >
              {loading ? (
                <>
                  <span className="size-4 rounded-full border-2 border-white/30 border-t-white animate-spin" />
                  Sending…
                </>
              ) : (
                <>
                  <Mail className="size-4" />
                  Send Reset Link
                </>
              )}
            </Button>
          </form>
        )}

        {!sent && (
          <Link
            href="/login"
            className="flex items-center justify-center gap-1.5 text-xs text-muted-foreground hover:text-foreground transition-colors"
          >
            <ArrowLeft className="size-3" />
            Back to sign in
          </Link>
        )}
      </div>

      <p className="text-center text-[11px] text-muted-foreground/60 mt-6">
        © {new Date().getFullYear()} {PRODUCT_NAME}. All rights reserved.
      </p>
    </div>
  );
}
