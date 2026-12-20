"use client";

import { useEffect, useMemo, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { LayoutGrid, Loader2, Save, Search } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { SettingsSection, SettingsSwitch } from "@/components/settings/SettingsSection";
import { useAuth } from "@/context/auth-context";
import { fieldErrorsFrom, formErrorFrom } from "@/lib/api-errors";
import { ALL_APPS, CATEGORIES, type AppCategory, type AppModule } from "@/lib/apps-registry";
import { getCompanyApps, updateCompanyApps, type CompanyApps } from "@/lib/company";
import { queryKeys } from "@/lib/query-keys";
import { toast } from "@/lib/toast";
import { useUnsavedChanges } from "@/lib/use-unsaved-changes";

const CATEGORY_ORDER: AppCategory[] = ["core", "education", "operations", "research", "compliance"];

/** Whether this deployment offers the app at all (ENABLED_APPS). */
function offered(server: CompanyApps, id: string): boolean {
  return server.offered_apps === null || server.offered_apps.includes(id);
}

/** What the company has installed now: its own list, or (never chosen) every
 *  app the deployment offers. Core apps are always in. */
function installedFrom(server: CompanyApps): Set<string> {
  const ids = server.installed_apps ?? ALL_APPS.filter((a) => offered(server, a.id)).map((a) => a.id);
  return new Set([...ids, ...server.core_apps]);
}

function sameSet(a: Set<string>, b: Set<string>): boolean {
  return a.size === b.size && [...a].every((id) => b.has(id));
}

function matches(app: AppModule, q: string): boolean {
  if (!q) return true;
  const needle = q.toLowerCase();
  return [app.name, app.description, ...app.tags].some((t) => t.toLowerCase().includes(needle));
}

export default function AppsSettingsPage() {
  const router = useRouter();
  const qc = useQueryClient();
  const { state, refreshUser } = useAuth();
  const isAdmin = state.status === "authenticated" && state.user.is_admin;

  useEffect(() => {
    if (state.status === "authenticated" && !state.user.is_admin) router.replace("/apps");
  }, [state, router]);

  const { data: server, isLoading } = useQuery({
    queryKey: queryKeys.settings.companyApps(),
    queryFn: getCompanyApps,
    enabled: isAdmin,
  });

  const [selected, setSelected] = useState<Set<string> | null>(null);
  const [query, setQuery] = useState("");
  const [saving, setSaving] = useState(false);
  const [formError, setFormError] = useState<string | null>(null);

  // The form starts from what the server holds, and again after each save.
  useEffect(() => {
    if (server) setSelected(installedFrom(server));
  }, [server]);

  const dirty = useMemo(
    () => (server && selected ? !sameSet(selected, installedFrom(server)) : false),
    [server, selected],
  );
  const { dialog } = useUnsavedChanges(dirty);

  if (!isAdmin || isLoading || !server || !selected) {
    return (
      <div className="flex h-full items-center justify-center text-muted-foreground">
        <Loader2 className="size-5 animate-spin" aria-label="Loading" />
      </div>
    );
  }

  const core = new Set(server.core_apps);
  const toggle = (id: string, on: boolean) => {
    const next = new Set(selected);
    if (on) next.add(id);
    else next.delete(id);
    setSelected(next);
    setFormError(null);
  };

  const handleSave = async () => {
    setSaving(true);
    setFormError(null);
    try {
      // Only ids this deployment offers: anything else would be hidden anyway.
      const ids = [...selected].filter((id) => offered(server, id));
      const saved = await updateCompanyApps(ids);
      qc.setQueryData(queryKeys.settings.companyApps(), saved);
      setSelected(installedFrom(saved));
      toast("Saved");
      // The launcher, sidebar and widgets read enabled_apps from /users/me.
      void refreshUser();
    } catch (err) {
      setFormError(fieldErrorsFrom(err).installed_apps ?? formErrorFrom(err));
    } finally {
      setSaving(false);
    }
  };

  const offeredCount = ALL_APPS.filter((a) => offered(server, a.id)).length;
  const installedCount = ALL_APPS.filter((a) => offered(server, a.id) && selected.has(a.id)).length;

  return (
    <div className="flex flex-col h-full">
      <div className="flex flex-wrap items-center justify-between gap-3 px-6 py-3 border-b border-border bg-card/50 shrink-0">
        <nav aria-label="Breadcrumb" className="flex items-center gap-1.5 text-xs text-muted-foreground">
          <span className="text-foreground font-medium">Settings</span>
          <span>/</span>
          <span>Apps</span>
        </nav>
        <div className="flex items-center gap-2">
          {formError && <p className="text-xs text-destructive">{formError}</p>}
          <Button
            size="sm"
            onClick={handleSave}
            disabled={!dirty || saving}
            title={dirty ? undefined : "Nothing to save"}
            className="h-8 gap-1.5 text-xs bg-primary hover:bg-primary/85 text-white"
          >
            {saving ? <Loader2 className="size-3.5 animate-spin" /> : <Save className="size-3.5" />}
            Save Changes
          </Button>
        </div>
      </div>

      <div className="flex-1 overflow-auto px-4 sm:px-6 py-5 space-y-3 max-w-3xl">
        <div className="space-y-1 px-1">
          <p className="text-sm text-foreground">
            Choose the apps your organisation uses. {installedCount} of {offeredCount} installed.
          </p>
          <p className="text-xs text-muted-foreground">
            Uninstalling an app hides it from everyone. Nothing is deleted: install it again and its
            records are all still there. Dashboard and Settings are always installed.
          </p>
          {server.plan_limits_apps && (
            <p className="text-xs text-muted-foreground">
              Your plan decides which apps can be installed. To use one it leaves out, change plan in{" "}
              <Link href="/settings/subscription" className="font-medium text-primary hover:underline">
                Settings → Subscription
              </Link>
              .
            </p>
          )}
        </div>

        <div className="relative px-1">
          <Search className="pointer-events-none absolute left-3.5 top-1/2 size-3.5 -translate-y-1/2 text-muted-foreground" aria-hidden="true" />
          <Input
            type="search"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="Search apps"
            aria-label="Search apps"
            maxLength={100}
            className="h-9 pl-8 text-sm bg-muted/30"
          />
        </div>

        {CATEGORY_ORDER.map((category) => {
          const apps = ALL_APPS.filter((a) => a.category === category && matches(a, query.trim()));
          if (apps.length === 0) return null;
          return (
            <SettingsSection key={category} icon={LayoutGrid} title={CATEGORIES[category].label}>
              {apps.map((app) => {
                const isCore = core.has(app.id);
                const isOffered = offered(server, app.id);
                const why = isCore
                  ? "Always installed"
                  : !isOffered
                    ? server.plan_limits_apps
                      ? "Not in your plan"
                      : "Not offered on this server"
                    : undefined;
                const Icon = app.icon;
                return (
                  <div key={app.id} className="flex items-center justify-between gap-4 py-3">
                    <div className="flex min-w-0 items-center gap-3">
                      <Icon className="size-4 shrink-0 text-muted-foreground" aria-hidden="true" />
                      <div className="min-w-0">
                        <p className="truncate text-sm font-medium text-foreground" title={app.name}>
                          {app.name}
                        </p>
                        <p className="truncate text-xs text-muted-foreground" title={why ?? app.description}>
                          {why ?? app.description}
                        </p>
                      </div>
                    </div>
                    <span title={why}>
                      <SettingsSwitch
                        checked={isOffered && selected.has(app.id)}
                        onChange={(on) => toggle(app.id, on)}
                        disabled={isCore || !isOffered}
                        aria-label={`${app.name} installed`}
                      />
                    </span>
                  </div>
                );
              })}
            </SettingsSection>
          );
        })}
      </div>
      {dialog}
    </div>
  );
}
