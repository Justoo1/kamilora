"use client";

import { useState, useEffect, useRef } from "react";
import { useRouter } from "next/navigation";
import Image from "next/image";
import { useTheme } from "next-themes";
import { Settings, Sun, Moon, LogOut, UserCircle2, Users } from "lucide-react";
import { useQuery } from "@tanstack/react-query";
import { cn } from "@/lib/utils";
import { useAuth } from "@/context/auth-context";
import { useAppPermissions } from "@/lib/use-app-permissions";
import { useBrand } from "@/context/brand-context";
import { useSettings } from "@/context/settings-context";
import { API_BASE } from "@/lib/api-client";
import { Modal } from "@/components/shared/Modal";
import { MessagingMenu } from "@/components/app-launcher/MessagingMenu";
import { NotificationsBell } from "@/components/app-launcher/NotificationsBell";
import { ReportIssueButton } from "@/components/app-launcher/ReportIssueButton";
import { OfflineStatusChip } from "@/components/offline/OfflineStatusChip";
import { SchoolStateChip } from "@/components/tenants/SchoolStateChip";
import { PRODUCT_NAME } from "@/lib/product";
import { fetchPortalMe } from "@/lib/portal";
import { queryKeys } from "@/lib/query-keys";

// ── Brand grid icon (3×3 squares in primary color) ───────────────────────────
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

function ThemeToggle() {
  const { resolvedTheme, setTheme } = useTheme();
  return (
    <button
      onClick={() => setTheme(resolvedTheme === "dark" ? "light" : "dark")}
      aria-label="Toggle theme"
      className={cn(
        "flex items-center justify-center size-8 rounded-full",
        "bg-primary/10 dark:bg-primary/20 hover:bg-primary/20",
        "text-primary transition-colors duration-150"
      )}
    >
      <Sun  className="size-4 hidden dark:block" aria-hidden />
      <Moon className="size-4 block  dark:hidden" aria-hidden />
    </button>
  );
}

function IconBtn({
  icon: Icon,
  label,
  onClick,
}: {
  icon: React.ElementType;
  label: string;
  onClick?: () => void;
}) {
  return (
    <button
      aria-label={label}
      onClick={onClick}
      className={cn(
        "flex items-center justify-center size-8 rounded-full",
        "bg-muted hover:bg-primary/20",
        "text-muted-foreground hover:text-primary",
        "transition-colors duration-150"
      )}
    >
      <Icon className="size-4" />
    </button>
  );
}

// ── Avatar dropdown ───────────────────────────────────────────────────────────
function AvatarDropdown({
  initials,
  displayName,
  email,
  picture,
}: {
  initials: string;
  displayName: string;
  email: string;
  picture: string | null;
}) {
  const router = useRouter();
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLDivElement>(null);
  const { state } = useAuth();
  // A staff member who is also a guardian at the school sees their children
  // through the family portal, with the same sign-in. Asked once the menu is
  // opened; off the office network the portal is not among the open apps.
  const staffUser = state.status === "authenticated" && !state.user.portal_kind ? state.user : null;
  const { data: portalMe } = useQuery({
    queryKey: queryKeys.portal.family.me(),
    queryFn: fetchPortalMe,
    enabled: open && Boolean(staffUser) && !staffUser?.off_network,
    staleTime: 5 * 60_000,
  });
  const hasChildren = (portalMe?.children.length ?? 0) > 0;

  // Close on outside click
  useEffect(() => {
    if (!open) return;
    function handleClick(e: MouseEvent) {
      if (ref.current && !ref.current.contains(e.target as Node)) {
        setOpen(false);
      }
    }
    document.addEventListener("mousedown", handleClick);
    return () => document.removeEventListener("mousedown", handleClick);
  }, [open]);

  return (
    <div className="relative" ref={ref}>
      <button
        onClick={() => setOpen((v) => !v)}
        aria-label="User menu"
        aria-expanded={open}
        className={cn(
          "flex items-center justify-center size-8 rounded-full shrink-0 overflow-hidden",
          "bg-primary text-primary-foreground text-xs font-bold",
          "hover:opacity-90 transition-opacity focus:outline-none",
          "focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-1"
        )}
      >
        {picture ? (
          <Image
            src={picture.startsWith("http") ? picture : `${API_BASE}${picture}`}
            alt={displayName || email}
            width={32}
            height={32}
            className="size-full object-cover"
            unoptimized
          />
        ) : (
          initials
        )}
      </button>

      {open && (
        <div className="absolute right-0 top-full mt-2 w-56 rounded-xl border border-border bg-card shadow-xl z-50 overflow-hidden">
          {/* User info header */}
          <div className="px-4 py-3 border-b border-border">
            <p className="text-sm font-semibold text-foreground truncate">
              {displayName || email}
            </p>
            <p className="text-xs text-muted-foreground truncate">{email}</p>
          </div>

          {/* My Profile */}
          <button
            onClick={() => {
              setOpen(false);
              router.push("/profile");
            }}
            className="w-full flex items-center gap-2.5 px-4 py-2.5 text-sm text-foreground hover:bg-muted/60 transition-colors"
          >
            <UserCircle2 className="size-4 text-muted-foreground shrink-0" />
            My Profile
          </button>

          {hasChildren && (
            <button
              onClick={() => {
                setOpen(false);
                router.push("/portal");
              }}
              className="w-full flex items-center gap-2.5 px-4 py-2.5 text-sm text-foreground hover:bg-muted/60 transition-colors"
            >
              <Users className="size-4 text-muted-foreground shrink-0" />
              My children
            </button>
          )}
        </div>
      )}
    </div>
  );
}

// ── Topbar ────────────────────────────────────────────────────────────────────
export function Topbar() {
  const { state, logout } = useAuth();
  const { logoUrl, companyName } = useBrand();
  const { formatTime, formatShortDate } = useSettings();
  const router = useRouter();
  const settingsPerms = useAppPermissions("settings");
  const canOpenSettings =
    settingsPerms.has("assign_groups") ||
    settingsPerms.has("reset_passwords") ||
    settingsPerms.has("resend_invitations");

  // Format current time + date — updates every minute
  const [sessionTime, setSessionTime] = useState("");
  const [sessionDate, setSessionDate] = useState("");
  const [logoutConfirmOpen, setLogoutConfirmOpen] = useState(false);

  useEffect(() => {
    function tick() {
      const now = new Date();
      setSessionTime(formatTime(now));
      setSessionDate(formatShortDate(now));
    }
    tick();
    const id = setInterval(tick, 60_000);
    return () => clearInterval(id);
  }, [formatTime, formatShortDate]);

  // Derive display values from auth state
  const user = state.status === "authenticated" ? state.user : null;
  const displayName = user?.full_name ?? "";
  const email = user?.email ?? "";
  const picture = user?.profile?.picture ?? null;
  const displayRole = user?.is_admin ? "Administrator" : (user?.groups?.[0]?.name ?? "");

  // Initials: try full name first, fall back to email initial
  const initials =
    displayName
      .split(" ")
      .slice(0, 2)
      .map((n) => n[0]?.toUpperCase() ?? "")
      .filter(Boolean)
      .join("") ||
    email[0]?.toUpperCase() ||
    "?";

  // Resolved logo URL (could be a relative path from the backend)
  const resolvedLogoUrl = logoUrl
    ? logoUrl.startsWith("http") ? logoUrl : `${API_BASE}${logoUrl}`
    : null;

  return (
    <header
      className={cn(
        "sticky top-0 z-50 h-14",
        "bg-card border-b border-border"
      )}
    >
      <div className="max-w-7xl mx-auto px-3 sm:px-4 h-full flex items-center gap-2 sm:gap-3">
        {/* ── Brand ─────────────────────────────────────────────────── */}
        {/* The name gives way (truncates) before the right section does. */}
        <div className="flex min-w-0 items-center gap-2.5">
          {resolvedLogoUrl ? (
            // eslint-disable-next-line @next/next/no-img-element
            <img
              src={resolvedLogoUrl}
              alt={companyName ?? "Company logo"}
              className="h-5 w-auto shrink-0 object-contain"
            />
          ) : (
            <GridIcon className="size-5 shrink-0" />
          )}
          <span
            className="truncate font-bold text-sm text-foreground tracking-wide"
            title={companyName ?? PRODUCT_NAME}
          >
            {companyName ?? PRODUCT_NAME}
          </span>
        </div>

        {/* ── Right section ─────────────────────────────────────────── */}
        <div className="flex shrink-0 items-center gap-1.5 sm:gap-3 ml-auto">
          {/* Current session */}
          {sessionTime && (
            <div className="hidden sm:flex flex-col items-end leading-none">
              <span className="text-[10px] font-semibold uppercase tracking-widest text-primary">
                Current Session
              </span>
              <span className="text-xs font-medium text-foreground mt-0.5">
                {sessionTime} • {sessionDate}
              </span>
            </div>
          )}

          {/* This device's offline status (nothing when it isn't set up) */}
          <OfflineStatusChip />

          {/* The school's trial, read-only state or a support session */}
          <SchoolStateChip />

          {/* Icon actions */}
          <MessagingMenu />
          <NotificationsBell />
          <ReportIssueButton />

          {/* Settings — admins, and User Access Managers (Users & Access only) */}
          {(user?.is_admin || canOpenSettings) && (
            <span className="hidden sm:contents">
              <IconBtn
                icon={Settings}
                label="Settings"
                onClick={() => router.push("/settings")}
              />
            </span>
          )}

          <ThemeToggle />

          {/* User pill */}
          <div className="flex items-center gap-2 pl-2 border-l border-border">
            <div className="hidden sm:flex flex-col items-end leading-none">
              <span className="text-xs font-semibold text-foreground">
                {displayName || email || "…"}
              </span>
              {displayRole && (
                <span className="text-[10px] text-muted-foreground">
                  {displayRole}
                </span>
              )}
            </div>

            {/* Avatar with dropdown */}
            <AvatarDropdown
              initials={initials}
              displayName={displayName}
              email={email}
              picture={picture}
            />

            {/* Logout */}
            <button
              onClick={() => setLogoutConfirmOpen(true)}
              aria-label="Sign out"
              className={cn(
                "flex items-center justify-center size-8 rounded-full",
                "bg-muted hover:bg-destructive/10 hover:text-destructive",
                "text-muted-foreground transition-colors duration-150"
              )}
            >
              <LogOut className="size-4" />
            </button>
          </div>
        </div>
      </div>

      <Modal
        open={logoutConfirmOpen}
        onClose={() => setLogoutConfirmOpen(false)}
        title="Sign Out"
      >
        <p className="text-sm text-muted-foreground">
          Are you sure you want to sign out?
        </p>
        <div className="mt-5 flex justify-end gap-2">
          <button
            onClick={() => setLogoutConfirmOpen(false)}
            className="rounded-lg border border-border px-3 py-1.5 text-xs font-medium text-foreground hover:bg-muted/50 transition-colors"
          >
            Cancel
          </button>
          <button
            onClick={() => logout()}
            className="flex items-center gap-1.5 rounded-lg border border-destructive/40 px-3 py-1.5 text-xs font-medium text-destructive hover:bg-destructive/5 transition-colors"
          >
            Sign Out
          </button>
        </div>
      </Modal>
    </header>
  );
}
