"use client";

/**
 * The app with no connection: a plain header, the offline pages, and for
 * every other page a "Needs a connection" notice instead of a spinner.
 */

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useAuth } from "@/context/auth-context";
import { loginPathForCurrentPage } from "@/lib/login-redirect";
import { useOfflineState } from "@/lib/offline/use-offline";
import { PRODUCT_NAME } from "@/lib/product";

export const OFFLINE_NAV = [
  { href: "/offline", label: "Offline home" },
  { href: "/offline/registers", label: "Registers" },
  { href: "/offline/scores", label: "Score sheets" },
  { href: "/offline/students", label: "Students" },
];

export function isOfflineRoute(pathname: string | null): boolean {
  return !!pathname && (pathname === "/offline" || pathname.startsWith("/offline/"));
}

function navActive(pathname: string, href: string): boolean {
  if (href === "/offline") return pathname === "/offline";
  return pathname === href || pathname.startsWith(`${href}/`);
}

export function NeedsConnection() {
  return (
    <div className="mx-auto max-w-lg px-4 py-16 text-center">
      <h1 className="text-lg font-semibold text-foreground">Needs a connection</h1>
      <p className="mt-2 text-sm text-muted-foreground">
        This page isn&apos;t kept on this device. With no connection you can take registers,
        enter scores and look up students and classes.
      </p>
      <Link
        href="/offline"
        className="mt-5 inline-flex rounded-lg bg-primary px-4 py-2 text-sm font-medium text-primary-foreground hover:bg-primary/90"
      >
        Go to offline home
      </Link>
    </div>
  );
}

export function OfflineShell({ children }: { children: React.ReactNode }) {
  const { state, offlineSignInNeeded, lockOffline } = useAuth();
  const pathname = usePathname();
  const router = useRouter();
  const offline = useOfflineState();
  const name = state.status === "offline" ? state.user.name : "";

  return (
    <div className="min-h-screen bg-background">
      <header className="border-b border-border bg-card">
        <div className="mx-auto flex max-w-6xl flex-wrap items-center gap-x-4 gap-y-2 px-4 py-3">
          <span className="truncate text-sm font-semibold text-foreground" title={PRODUCT_NAME}>
            {PRODUCT_NAME}
          </span>
          <span className="rounded-full bg-amber-100 px-2.5 py-0.5 text-xs font-medium text-amber-800 dark:bg-amber-900/40 dark:text-amber-300">
            Offline
          </span>
          {offline.waiting > 0 && (
            <span className="text-xs text-muted-foreground">
              {offline.waiting} waiting to sync
            </span>
          )}
          {offline.attention > 0 && (
            <span className="text-xs font-medium text-destructive">
              {offline.attention} need{offline.attention === 1 ? "s" : ""} attention
            </span>
          )}
          <div className="ml-auto flex min-w-0 items-center gap-3">
            <span className="truncate text-sm text-muted-foreground" title={name}>
              {name}
            </span>
            <button
              type="button"
              onClick={lockOffline}
              className="rounded-lg border border-border px-3 py-1.5 text-sm font-medium text-foreground hover:bg-muted"
            >
              Lock
            </button>
          </div>
        </div>
        <nav aria-label="Offline" className="mx-auto flex max-w-6xl flex-wrap gap-1 px-4 pb-2">
          {OFFLINE_NAV.map((item) => {
            const active = !!pathname && navActive(pathname, item.href);
            return (
              <Link
                key={item.href}
                href={item.href}
                aria-current={active ? "page" : undefined}
                className={
                  active
                    ? "rounded-md bg-primary/10 px-3 py-1.5 text-sm font-medium text-primary"
                    : "rounded-md px-3 py-1.5 text-sm text-muted-foreground hover:bg-muted hover:text-foreground"
                }
              >
                {item.label}
              </Link>
            );
          })}
        </nav>
      </header>
      {offlineSignInNeeded && (
        <div
          role="status"
          className="border-b border-border bg-primary/5 px-4 py-2 text-center text-sm text-foreground"
        >
          You&apos;re connected again.{" "}
          <button
            type="button"
            className="font-medium text-primary underline"
            onClick={() => router.push(loginPathForCurrentPage())}
          >
            Sign in
          </button>{" "}
          to send what&apos;s waiting on this device.
        </div>
      )}
      <main>{isOfflineRoute(pathname) ? children : <NeedsConnection />}</main>
    </div>
  );
}
