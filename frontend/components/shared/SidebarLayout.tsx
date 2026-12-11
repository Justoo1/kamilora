"use client";

import { useEffect, useState } from "react";
import { Menu, PanelLeftOpen } from "lucide-react";
import { AppSidebar } from "@/components/shared/AppSidebar";
import { AccessDenied } from "@/components/shared/AccessDenied";
import { NAV_CONFIGS } from "@/lib/nav-configs";
import { isAppEnabledForRegion } from "@/lib/apps-registry";
import { useAuth } from "@/context/auth-context";
import { cn } from "@/lib/utils";

const COLLAPSE_KEY = "sidebar-collapsed";

export function SidebarLayout({
  appId,
  children,
  // Opt-in: some deployments (e.g. the Kenya region) don't offer certain
  // modules at all — their backend router isn't even mounted there — so a
  // direct URL/deep link into the module must be blocked outright, not just
  // hidden from the App Launcher. Off by default so this doesn't change
  // behavior for modules that haven't opted in yet.
  enforceRegionGate = false,
}: {
  appId: string;
  children: React.ReactNode;
  enforceRegionGate?: boolean;
}) {
  const [sidebarOpen, setSidebarOpen] = useState(false);
  const [collapsed, setCollapsed] = useState(false);
  const config = NAV_CONFIGS[appId];
  const AppIcon = config.appIcon;
  const { state } = useAuth();
  // While auth is still resolving, don't block — the dashboard layout already
  // redirects unauthenticated visitors before this ever mounts.
  const regionEnabled =
    !enforceRegionGate ||
    state.status !== "authenticated" ||
    isAppEnabledForRegion(appId, state.user.enabled_apps);

  // Restore the desktop collapsed preference. Deferred to an effect (not a lazy
  // useState initializer) so server render and first client render match —
  // localStorage isn't available during SSR.
  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect
    setCollapsed(localStorage.getItem(COLLAPSE_KEY) === "1");
  }, []);

  const toggleCollapsed = () =>
    setCollapsed((v) => {
      const next = !v;
      localStorage.setItem(COLLAPSE_KEY, next ? "1" : "0");
      return next;
    });

  if (!regionEnabled) {
    return (
      <AccessDenied
        title="Not available in this region"
        message={`${config.appName} isn't offered in this deployment. Contact your administrator if you believe this is a mistake.`}
      />
    );
  }

  return (
    <div className="flex h-[calc(100vh-3.5rem)]">
      {/* Mobile backdrop */}
      {sidebarOpen && (
        <div
          className="fixed inset-0 top-14 z-30 bg-black/50 md:hidden"
          onClick={() => setSidebarOpen(false)}
          aria-hidden
        />
      )}

      {/* Collapsed desktop rail — expand button only */}
      {collapsed && (
        <div className="hidden md:flex flex-col items-center w-10 shrink-0 border-r border-border bg-card pt-3">
          <button
            onClick={toggleCollapsed}
            aria-label="Expand sidebar"
            title="Expand sidebar"
            className="flex items-center justify-center size-7 rounded-lg text-muted-foreground hover:text-primary hover:bg-primary/10 transition-colors"
          >
            <PanelLeftOpen className="size-4" />
          </button>
        </div>
      )}

      {/* Sidebar */}
      <AppSidebar
        appId={appId}
        mobileOpen={sidebarOpen}
        onMobileClose={() => setSidebarOpen(false)}
        collapsed={collapsed}
        onToggleCollapse={toggleCollapsed}
      />

      {/* Content area */}
      {/* `min-h-0` alongside `min-w-0`: a flex child otherwise refuses to
          shrink below its content's natural height, so `overflow-auto` here
          never actually engages once a page's own content (Projects'
          detail page, deliberately unbounded — see its own `min-h-full`
          comment) grows tall enough. The overflow then escapes to the
          document instead of scrolling inside this pane, which is what let
          the sticky sidebar and sticky tab bar appear to scroll away. */}
      <div className="flex-1 overflow-auto min-w-0 min-h-0 flex flex-col">
        {/* Mobile app bar — only visible below md */}
        <div className="flex items-center gap-3 px-3 h-10 border-b border-border bg-card/80 md:hidden shrink-0">
          <button
            onClick={() => setSidebarOpen(true)}
            aria-label="Open navigation"
            className={cn(
              "flex items-center justify-center size-7 rounded-lg",
              "text-muted-foreground hover:text-primary hover:bg-primary/10",
              "transition-colors duration-150"
            )}
          >
            <Menu className="size-4" />
          </button>
          <div className="flex items-center gap-1.5">
            <div className="flex items-center justify-center size-5 rounded-md bg-primary/10 dark:bg-primary/8">
              <AppIcon className="size-3 text-primary" />
            </div>
            <span className="text-sm font-semibold text-foreground">{config.appName}</span>
          </div>
        </div>

        {children}
      </div>
    </div>
  );
}
