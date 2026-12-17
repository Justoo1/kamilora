"use client";

/**
 * The family portal's frame: the school's name and logo, a short menu, and
 * sign-out. No launcher, assistant or chat: a guardian or student sees only
 * their own pages. Staff who are also guardians reach it from their user
 * menu ("My children") and get a link back to the app.
 *
 * Mobile first: most families open it on a phone.
 */

import { useEffect, useState } from "react";
import Image from "next/image";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useQuery } from "@tanstack/react-query";
import { ArrowLeft, LogOut } from "lucide-react";

import { Toaster } from "@/components/shared/Toaster";
import { useAuth } from "@/context/auth-context";
import { useBrand } from "@/context/brand-context";
import { formErrorFrom } from "@/lib/api-errors";
import { loginPathForCurrentPage } from "@/lib/login-redirect";
import { fetchPortalMe, type PortalMe } from "@/lib/portal";
import { PRODUCT_NAME } from "@/lib/product";
import { queryKeys } from "@/lib/query-keys";
import { cn } from "@/lib/utils";

const PUBLIC = ["/portal/welcome"];

function Spinner() {
  return (
    <div className="flex min-h-screen items-center justify-center bg-background">
      <span
        className="size-7 animate-spin rounded-full border-2 border-primary/30 border-t-primary"
        aria-label="Loading"
      />
    </div>
  );
}

export function usePortalMe() {
  return useQuery({ queryKey: queryKeys.portal.family.me(), queryFn: fetchPortalMe, staleTime: 60_000 });
}

const NAV = [
  { href: "/portal", label: "Home" },
  { href: "/portal/announcements", label: "Announcements" },
  { href: "/portal/term-dates", label: "Term dates" },
  { href: "/portal/account", label: "My account" },
];

function Header({ me }: { me: PortalMe | undefined }) {
  const pathname = usePathname();
  const { logoUrl } = useBrand();
  const { logout } = useAuth();
  const [signingOut, setSigningOut] = useState(false);
  const school = me?.school ?? "";

  const active = (href: string) =>
    href === "/portal"
      ? pathname === "/portal" || pathname.startsWith("/portal/students")
      : pathname.startsWith(href);

  return (
    <header className="sticky top-0 z-30 border-b border-border bg-card/95 backdrop-blur">
      <div className="mx-auto flex max-w-4xl items-center gap-3 px-4 py-3">
        <Link href="/portal" className="flex min-w-0 flex-1 items-center gap-2.5">
          {logoUrl ? (
            <Image
              src={logoUrl}
              alt=""
              width={32}
              height={32}
              className="size-8 shrink-0 rounded object-contain"
              unoptimized
            />
          ) : null}
          <span className="truncate text-[15px] font-semibold text-foreground" title={school}>
            {school || "School portal"}
          </span>
        </Link>
        {me?.kind === "staff" && (
          <Link
            href="/apps"
            className="hidden shrink-0 items-center gap-1 text-[13px] text-muted-foreground hover:text-foreground sm:flex"
          >
            <ArrowLeft className="size-3.5" aria-hidden="true" />
            Back to {PRODUCT_NAME}
          </Link>
        )}
        <button
          type="button"
          onClick={async () => {
            setSigningOut(true);
            await logout();
          }}
          disabled={signingOut}
          aria-label="Sign out"
          title="Sign out"
          className="flex shrink-0 items-center gap-1.5 rounded-md px-2 py-1.5 text-[13px] text-muted-foreground hover:bg-muted hover:text-foreground disabled:opacity-60"
        >
          <LogOut className="size-4" aria-hidden="true" />
          <span className="hidden sm:inline">Sign out</span>
        </button>
      </div>
      <nav aria-label="Portal" className="mx-auto flex max-w-4xl gap-1 overflow-x-auto px-3 pb-2">
        {NAV.map((item) => (
          <Link
            key={item.href}
            href={item.href}
            aria-current={active(item.href) ? "page" : undefined}
            className={cn(
              "shrink-0 rounded-full px-3 py-1 text-[13px] transition-colors",
              active(item.href) ? "bg-foreground text-background" : "text-muted-foreground hover:bg-muted hover:text-foreground",
            )}
          >
            {item.label}
          </Link>
        ))}
        {me?.kind === "staff" && (
          <Link
            href="/apps"
            className="shrink-0 rounded-full px-3 py-1 text-[13px] text-muted-foreground hover:bg-muted hover:text-foreground sm:hidden"
          >
            Back to {PRODUCT_NAME}
          </Link>
        )}
      </nav>
    </header>
  );
}

function SignedIn({ children }: { children: React.ReactNode }) {
  const { data: me, error, isLoading } = usePortalMe();
  const pathname = usePathname();
  // The tab says the school's name on every portal page (a client-side
  // navigation would otherwise put the product's name back).
  useEffect(() => {
    if (me?.school) document.title = me.school;
  }, [me?.school, pathname]);

  let body: React.ReactNode = children;
  if (isLoading) {
    body = <p className="text-sm text-muted-foreground">Loading…</p>;
  } else if (error || !me) {
    body = (
      <p role="alert" className="text-sm text-destructive">
        {formErrorFrom(error, "Couldn't load the portal. Please try again.")}
      </p>
    );
  }

  return (
    <div className="min-h-screen bg-background">
      <Header me={me} />
      <main className="mx-auto max-w-4xl px-4 py-5">{body}</main>
      <Toaster />
    </div>
  );
}

export function PortalShell({ children }: { children: React.ReactNode }) {
  const { state } = useAuth();
  const router = useRouter();
  const pathname = usePathname();
  const isPublic = PUBLIC.some((p) => pathname.startsWith(p));

  useEffect(() => {
    if (!isPublic && state.status === "unauthenticated") router.replace(loginPathForCurrentPage());
  }, [isPublic, state.status, router]);

  if (isPublic) {
    return (
      <>
        {children}
        <Toaster />
      </>
    );
  }
  if (state.status === "loading" || state.status === "unauthenticated") return <Spinner />;
  if (state.status === "offline") {
    return (
      <div className="flex min-h-screen items-center justify-center p-6 text-center text-sm text-muted-foreground">
        The portal needs an internet connection. Please try again once you are back online.
      </div>
    );
  }
  return <SignedIn>{children}</SignedIn>;
}
