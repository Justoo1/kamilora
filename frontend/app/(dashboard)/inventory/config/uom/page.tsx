"use client";

import { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import {
  AlertCircle,
  ChevronRight,
  Loader2,
  Ruler,
  type LucideIcon,
} from "lucide-react";

import { Toggle } from "@/components/shared/Toggle";
import { useAppPermissions } from "@/lib/use-app-permissions";
import {
  getProductSettings,
  updateProductSettings,
  type ProductSettings,
} from "@/lib/products";
import { Breadcrumbs } from "@/components/erp";
import { INVENTORY_CRUMB } from "@/lib/inventory-crumbs";

/**
 * Units of measure, in one place (NAP-216).
 *
 * Unit Categories and Units of Measure were two sidebar leaves under Products,
 * and the switch that decides whether either of them does anything was on a
 * third screen — Inventory Settings — two groups away. Somebody turning UoM on
 * had no way to know where they had just turned it on for.
 *
 * Same shape as the Reporting hub: one door, cards behind it. The toggle sits
 * ABOVE the cards because it governs them — turn it off and there is nothing
 * for the cards to do, which the page then says rather than leaving two live
 * links to screens that no longer matter.
 *
 * Inventory Settings is gone. The toggle was all it had, plus a sentence
 * pointing at Warehouse Management that the sidebar already says better.
 */

type ConfigCard = {
  href: string;
  title: string;
  description: string;
  icon: LucideIcon;
};

/* One card since categories and units became one screen: a category is created
   with its base unit and its units are added inside it, so there is no longer
   a separate categories screen to reach. */
const CARDS: ConfigCard[] = [
  {
    href: "/products/config/uom",
    title: "Units of Measure",
    description:
      "Each category — Weight, Volume, Unit — with its base unit, and what every other unit in it is worth in that base unit.",
    icon: Ruler,
  },
];

/* No PermissionGate, deliberately, and this is a change worth explaining
   because the obvious instinct is wrong.

   Everything on this page is products-owned: the toggle is a ProductSettings
   field and both cards lead to products screens. Gating it on
   `inventory:configure` would gate it on where the NAV puts it rather than on
   what it contains, and would lock out a products manager with no inventory
   grant — who is exactly the person these two screens are for.

   The page self-gates instead: no products read and it says so and shows
   nothing; read but no write and the switch is visible but disabled, with the
   reason. That is what the screen this replaces did, and the four permission
   tests that came with it still pass unchanged. */
export default function UomConfigPage() {
  const products = useAppPermissions("products");
  const inventory = useAppPermissions("inventory");
  /* The flag lives on ProductSettings, because UoM and UoMCategory are
     products-owned tables — this screen is only where the question gets asked.
     That makes the toggle a cross-app write, so read and write stay checked
     separately: a user gets a row whose state they can see, or no row at all,
     never a switch that 403s when they flip it (the D-11/D-12 trap).

     `canRead`/`canUpdate` rather than `has("read")`: those fold in the
     inventory-answers-for-products equivalence that mirrors
     `INVENTORY_EQUIVALENT` on the server, so an Inventory Manager with no
     products grant can still work this. Using the raw verb here would have
     quietly locked them out. */
  const canReadUom = products.canRead;
  /* `configure`, not `update` (NAP-218). This screen sits behind Configuration,
     which an Inventory User never sees — and the server now agrees: the
     settings write and the UoM writes both require it. Using `canUpdate` here
     would show an Inventory User a switch the API would refuse. */
  const canEditUom = inventory.has("configure");

  const [settings, setSettings] = useState<ProductSettings | null>(null);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    if (!canReadUom) {
      setLoading(false);
      return;
    }
    setLoading(true);
    try {
      setSettings(await getProductSettings());
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load settings.");
    } finally {
      setLoading(false);
    }
  }, [canReadUom]);

  useEffect(() => {
    void load();
  }, [load]);

  async function handleToggle(next: boolean) {
    if (!settings) return;
    const previous = settings;
    // Optimistic, then rolled back on failure — the switch has to move under
    // the finger or it reads as broken.
    setSettings({ ...settings, uom_enabled: next });
    setSaving(true);
    setError(null);
    try {
      setSettings(await updateProductSettings({ uom_enabled: next }));
    } catch (err) {
      setSettings(previous);
      setError(err instanceof Error ? err.message : "Could not save that.");
    } finally {
      setSaving(false);
    }
  }

  const enabled = settings?.uom_enabled ?? false;

  return (
    <div className="flex h-full flex-col">
      <div className="flex items-center px-4 py-2.5 border-b border-border bg-card/50 shrink-0 sm:px-6 sm:py-3">
        <Breadcrumbs className="text-xs" trail={[INVENTORY_CRUMB]} current="UoM" />
      </div>

      <div className="flex-1 overflow-auto px-4 py-5 sm:px-6">
        {error && (
          <div className="mb-4 flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-2.5 text-sm text-destructive">
            <AlertCircle className="size-4 shrink-0" />
            {error}
          </div>
        )}

        <h1 className="mb-1 text-lg font-bold text-foreground">
          Units of Measure
        </h1>

        {loading ? (
          <div className="flex items-center justify-center py-16 text-muted-foreground">
            <Loader2 className="size-5 animate-spin" />
          </div>
        ) : !canReadUom ? (
          <p className="max-w-2xl text-sm text-muted-foreground">
            Units of measure are a product setting, and you do not have product
            rights. Ask whoever manages the catalogue.
          </p>
        ) : (
          <>
            {/* Above the cards, because it governs them. */}
            <div className="mb-5 max-w-3xl rounded-xl border border-border bg-card">
              <div className="flex items-start justify-between gap-6 px-4 py-4">
                <div className="space-y-1">
                  <label
                    htmlFor="uom-enabled"
                    className="block text-sm font-medium text-foreground"
                  >
                    Units of measure
                  </label>
                  <p className="text-xs text-muted-foreground">
                    Off treats every product as simple units and hides unit
                    management everywhere.
                  </p>
                </div>
                <Toggle
                  id="uom-enabled"
                  checked={enabled}
                  onChange={handleToggle}
                  disabled={!canEditUom || saving}
                />
              </div>
              {!canEditUom && (
                <p className="border-t border-border px-4 py-2.5 text-xs text-muted-foreground">
                  You need product edit rights to change this.
                </p>
              )}
            </div>

            {/* Said plainly rather than leaving a live link to a screen that
                no longer governs anything. */}
            {!enabled && (
              <p className="mb-4 max-w-3xl text-xs text-muted-foreground">
                Units of measure are off, so nothing set below has any effect
                yet. The screens still open — turning the switch on is what
                makes them count.
              </p>
            )}

            <div className="grid max-w-3xl gap-3 sm:grid-cols-2">
              {CARDS.map((card) => {
                const Icon = card.icon;
                return (
                  <Link
                    key={card.href}
                    href={card.href}
                    className="group rounded-xl border border-border bg-card p-4 transition-all hover:border-primary/50 hover:shadow-sm"
                  >
                    <div className="flex items-start justify-between">
                      <div className="flex size-10 items-center justify-center rounded-xl bg-primary/10">
                        <Icon className="size-5 text-primary" />
                      </div>
                      <ChevronRight className="size-4 text-muted-foreground transition-colors group-hover:text-primary" />
                    </div>
                    <p className="mt-3 text-sm font-semibold text-foreground">
                      {card.title}
                    </p>
                    <p className="mt-1 text-xs text-muted-foreground">
                      {card.description}
                    </p>
                  </Link>
                );
              })}
            </div>
          </>
        )}
      </div>
    </div>
  );
}
