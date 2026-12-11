"use client";

import { Suspense, useEffect } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { authStore } from "@/store/auth-store";
import { nextAfterSso } from "@/lib/login-redirect";

function SSOCallbackPage() {
  const router = useRouter();
  const searchParams = useSearchParams();

  // Only the access_token arrives in the URL — the backend set the HttpOnly
  // refresh token cookie during the SSO redirect, so it never touches the URL.
  const accessToken = searchParams.get("access_token");

  const error = !accessToken
    ? "Authentication failed. No token received from the provider."
    : null;

  useEffect(() => {
    if (!accessToken) return;

    // Store access token in memory (Zustand) — never in localStorage.
    // Calling authStore.getState() directly avoids a helper that would need
    // to be wrapped in useCallback to keep this effect's deps stable.
    authStore.getState().setAccessToken(accessToken);

    // Set the session presence cookie so Next.js middleware allows protected routes.
    document.cookie = "kamilora_session=1; path=/; SameSite=Lax; max-age=604800";

    // AuthProvider will pick up the token from the Zustand store on the next render.
    router.replace(nextAfterSso());
  }, [accessToken, router]);

  if (error) {
    return (
      <div className="flex min-h-screen items-center justify-center bg-background">
        <div className="max-w-sm text-center space-y-3">
          <p className="text-sm font-medium text-destructive">{error}</p>
          <a
            href="/login"
            className="text-xs text-muted-foreground underline underline-offset-2"
          >
            Back to sign in
          </a>
        </div>
      </div>
    );
  }

  return (
    <div className="flex min-h-screen items-center justify-center bg-background">
      <div className="flex flex-col items-center gap-3">
        <span
          className="size-6 rounded-full border-2 border-primary/30 border-t-primary animate-spin"
          aria-hidden
        />
        <p className="text-sm text-muted-foreground">Signing you in…</p>
      </div>
    </div>
  );
}

export default function SSOCallbackPageWrapper() {
  return (
    <Suspense>
      <SSOCallbackPage />
    </Suspense>
  );
}
