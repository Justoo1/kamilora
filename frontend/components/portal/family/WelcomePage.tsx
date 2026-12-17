"use client";

/**
 * A family accepting their portal invitation: `/portal/welcome?token=…`.
 * The token is checked first (name, email and school shown back), then the
 * family chooses a password and is signed in. Opening the emailed link
 * proved the address, so no sign-in code is asked this first time.
 */

import { useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { useMutation, useQuery } from "@tanstack/react-query";

import { useAuth } from "@/context/auth-context";
import { clearField, fieldErrorsFrom, formErrorFrom } from "@/lib/api-errors";
import { KIND_LABELS, acceptWelcome, checkWelcome } from "@/lib/portal";

type Errors = Record<string, string>;

function Frame({ children }: { children: React.ReactNode }) {
  return (
    <div className="flex min-h-screen items-center justify-center bg-background px-4 py-10">
      <div className="w-full max-w-sm space-y-5 rounded-2xl border border-border bg-card p-6 shadow-sm">{children}</div>
    </div>
  );
}

export function WelcomePage() {
  const router = useRouter();
  const token = useSearchParams().get("token") ?? "";
  const { startSession } = useAuth();

  const [password, setPassword] = useState("");
  const [confirm, setConfirm] = useState("");
  const [errors, setErrors] = useState<Errors>({});
  const [formError, setFormError] = useState<string | null>(null);

  const check = useQuery({
    queryKey: ["portal", "welcome", token],
    queryFn: () => checkWelcome(token),
    enabled: token.length >= 10,
    retry: false,
    staleTime: Infinity,
  });

  const accept = useMutation({
    mutationFn: () => acceptWelcome(token, password, confirm),
    onSuccess: async (data) => {
      const ok = await startSession(data);
      router.replace(ok ? "/portal" : "/login");
    },
    onError: (err) => {
      const fields = fieldErrorsFrom(err);
      setErrors(fields);
      setFormError(Object.keys(fields).length > 0 ? null : formErrorFrom(err, "That didn't work. Please try again."));
    },
  });

  if (token.length < 10) {
    return (
      <Frame>
        <h1 className="text-lg font-semibold">Invitation link incomplete</h1>
        <p className="text-sm text-muted-foreground">
          Open the link from your invitation email again. If it still doesn&apos;t work, ask the school to send a new one.
        </p>
      </Frame>
    );
  }
  if (check.isLoading) {
    return (
      <Frame>
        <p className="text-sm text-muted-foreground">Checking your invitation…</p>
      </Frame>
    );
  }
  if (check.error || !check.data) {
    return (
      <Frame>
        <h1 className="text-lg font-semibold">This invitation can&apos;t be used</h1>
        <p role="alert" className="text-sm text-muted-foreground">
          {formErrorFrom(check.error, "This invitation link isn't valid.")}
        </p>
        <a href="/login" className="block text-sm text-primary hover:underline">
          Already set up? Sign in
        </a>
      </Frame>
    );
  }

  const info = check.data;
  const submit = (e: React.FormEvent) => {
    e.preventDefault();
    const problems: Errors = {};
    if (!password) problems.password = "Password is required.";
    if (!confirm) problems.password_confirm = "Type the password again.";
    else if (password && password !== confirm) problems.password_confirm = "The two passwords don't match.";
    setErrors(problems);
    setFormError(null);
    if (Object.keys(problems).length === 0) accept.mutate();
  };

  const field = (key: string, label: string, value: string, set: (v: string) => void) => (
    <div className="space-y-1">
      <label className="block space-y-1">
      <span className="text-[13px] text-foreground">{label}</span>
      <input
        type="password"
        value={value}
        maxLength={128}
        autoComplete="new-password"
        aria-invalid={errors[key] ? true : undefined}
        aria-describedby={errors[key] ? `${key}-error` : undefined}
        onChange={(e) => {
          set(e.target.value);
          setErrors((prev) => clearField(prev, key));
        }}
        className="h-10 w-full rounded-md border border-border bg-background px-3 text-sm"
      />
      </label>
      {errors[key] && (
        <span id={`${key}-error`} role="alert" className="block text-xs text-destructive">
          {errors[key]}
        </span>
      )}
    </div>
  );

  return (
    <Frame>
      <div className="space-y-1">
        <p className="text-[13px] text-muted-foreground">{info.school}</p>
        <h1 className="text-lg font-semibold">Welcome{info.name ? `, ${info.name.split(" ")[0]}` : ""}</h1>
        <p className="text-sm text-muted-foreground">
          Choose a password for your {KIND_LABELS[info.kind].toLowerCase()} account. You&apos;ll sign in with{" "}
          <span className="break-all font-medium text-foreground">{info.email}</span>.
        </p>
      </div>
      <form onSubmit={submit} className="space-y-3">
        {formError && (
          <p role="alert" className="rounded-md border border-destructive/40 bg-destructive/10 p-3 text-sm text-destructive">
            {formError}
          </p>
        )}
        {field("password", "Password", password, setPassword)}
        {field("password_confirm", "Password again", confirm, setConfirm)}
        <p className="text-xs text-muted-foreground">
          At least 12 characters, with upper and lower case letters, a number and a symbol.
        </p>
        <button
          type="submit"
          disabled={accept.isPending}
          className="h-10 w-full rounded-md bg-primary text-sm font-medium text-primary-foreground disabled:opacity-60"
        >
          {accept.isPending ? "Setting up…" : "Set password and sign in"}
        </button>
      </form>
    </Frame>
  );
}
