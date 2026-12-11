"use client";

import { useEffect, useState } from "react";
import { Activity, Dna, GitBranch, MapPin, Package, Syringe, Tags, type LucideIcon } from "lucide-react";

import { cn } from "@/lib/utils";
import { ColonyStatusesContent } from "./ColonyStatusesContent";
import { LocationsContent } from "./LocationsContent";
import { ProcedureTypesContent } from "./ProcedureTypesContent";
import { VaccinesContent } from "./VaccinesContent";
import { SpeciesPoliciesContent } from "./SpeciesPoliciesContent";
import { StrainsContent } from "./StrainsContent";
import { TestSystemProductsContent } from "./TestSystemProductsContent";
import { useAppPermissions } from "@/lib/use-app-permissions";
import { EmptyState, PageHeader } from "./shared";

/**
 * The module's catalogues as a settings page: a list of them down the left,
 * the chosen one on the right. Odoo had none of these screens. Seven cards
 * stacked on one page was a long scroll; a strip of tabs across the top was
 * better but still read as seven pages. The catalogue is in the URL hash, so
 * the old per-catalogue links (`/tests/config#locations`) still open the right
 * one.
 */

const TABS: { id: string; label: string; icon: LucideIcon; render: () => React.ReactNode }[] = [
  { id: "species-policies", label: "Species Policies", icon: Dna, render: () => <SpeciesPoliciesContent /> },
  { id: "locations", label: "Locations", icon: MapPin, render: () => <LocationsContent embedded /> },
  { id: "colony-statuses", label: "Colony Statuses", icon: Tags, render: () => <ColonyStatusesContent embedded /> },
  { id: "strains", label: "Strains", icon: GitBranch, render: () => <StrainsContent /> },
  { id: "procedure-types", label: "Procedure Types", icon: Activity, render: () => <ProcedureTypesContent embedded /> },
  { id: "vaccines", label: "Vaccines", icon: Syringe, render: () => <VaccinesContent embedded /> },
  { id: "products", label: "Test System Products", icon: Package, render: () => <TestSystemProductsContent /> },
];

function tabFromHash(): string | null {
  if (typeof window === "undefined") return null;
  const hash = window.location.hash.replace(/^#/, "");
  return TABS.some((t) => t.id === hash) ? hash : null;
}

export function ConfigurationContent() {
  const [active, setActive] = useState<string>(TABS[0].id);
  // The menu hides Configuration from anyone without `configure`, but the
  // address still opened it, with Set up, Edit and Delete buttons the server
  // refuses (Nii's how-to dry run, 2026-10-12, signed in as a User).
  const canConfigure = useAppPermissions("test_management").has("configure");

  useEffect(() => {
    const sync = () => {
      const fromHash = tabFromHash();
      if (fromHash) setActive(fromHash);
    };
    sync();
    window.addEventListener("hashchange", sync);
    return () => window.removeEventListener("hashchange", sync);
  }, []);

  const select = (id: string) => {
    setActive(id);
    window.history.replaceState(null, "", `#${id}`);
  };

  const tab = TABS.find((t) => t.id === active) ?? TABS[0];

  if (!canConfigure) {
    return (
      <div className="p-6">
        <PageHeader title="Configuration" subtitle="The lists the colony's records are kept against." />
        <EmptyState
          title="Configuration is for Test System Super Users"
          detail="Ask one of them to change a species policy or a list."
        />
      </div>
    );
  }

  return (
    <div className="p-6">
      <PageHeader title="Configuration" subtitle="The lists the colony's records are kept against." />

      {/* A rail down the left only when there is room for it beside a wide
          table (2xl and up, with the app sidebar taking its share); narrower,
          the catalogues wrap as chips above the panel, so nothing scrolls
          sideways or squeezes. */}
      <div className="grid gap-6 2xl:grid-cols-[220px_minmax(0,1fr)]">
        <nav
          role="tablist"
          aria-label="Catalogues"
          aria-orientation="vertical"
          className="flex flex-wrap gap-1 2xl:sticky 2xl:top-4 2xl:flex-col 2xl:flex-nowrap 2xl:self-start"
        >
          {TABS.map((t) => {
            const Icon = t.icon;
            const selected = t.id === active;
            return (
              <button
                key={t.id}
                type="button"
                role="tab"
                id={`tab-${t.id}`}
                aria-selected={selected}
                aria-controls={t.id}
                onClick={() => select(t.id)}
                className={cn(
                  "flex shrink-0 items-center gap-2.5 rounded-lg px-3 py-2 text-left text-sm",
                  selected
                    ? "bg-muted font-medium text-foreground"
                    : "text-muted-foreground hover:bg-muted/60 hover:text-foreground",
                )}
              >
                <Icon className={cn("size-4 shrink-0", selected ? "text-primary" : "")} />
                <span className="whitespace-nowrap">{t.label}</span>
              </button>
            );
          })}
        </nav>

        <section
          key={tab.id}
          id={tab.id}
          role="tabpanel"
          aria-labelledby={`tab-${tab.id}`}
          className="min-w-0 rounded-xl border border-border bg-card p-5"
        >
          {tab.render()}
        </section>
      </div>
    </div>
  );
}
