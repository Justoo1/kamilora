"use client";

import { Suspense } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { cn } from "@/lib/utils";
import { useAppPermissions } from "@/lib/use-app-permissions";
import { ProductListContent } from "@/app/(dashboard)/products/components/ProductListContent";
import { InventoryOverview } from "./components/InventoryOverview";

type Tab = "products" | "overview";

function InventoryDashboard() {
  const router = useRouter();
  const searchParams = useSearchParams();
  // The shell hosts two backend apps. Products rights can come from the
  // `products` app or from an equivalent `inventory` one, so most users have
  // them — but not all, and the Products tab must not exist for someone who
  // doesn't, or the product fetch 403s on arrival (NAP-136).
  const canReadProducts = useAppPermissions("products").canRead;

  // No `?tab=` means Overview. The sidebar's own "Overview" entry links to bare
  // `/inventory` while Products links to `?tab=products`, so defaulting to the
  // catalogue made that entry land somewhere other than its label — invisible
  // while product rights were rare, wrong for everyone once they weren't.
  //
  // Derived from the URL every render, never held in state. The sidebar links
  // straight here — Overview to bare `/inventory`, Products to `?tab=products`
  // — and both land on this same route, so the component is never remounted.
  // Seeded state read the query once and then ignored it, which made those two
  // sidebar entries do nothing at all once you were already on the page.
  const requested = searchParams.get("tab");
  const tab: Tab =
    requested === "products" && canReadProducts ? "products" : "overview";

  const tabs: { key: Tab; label: string }[] = [
    { key: "overview", label: "Overview" },
    ...(canReadProducts
      ? [{ key: "products" as Tab, label: "Products" }]
      : []),
  ];

  // Overview goes to the bare path, matching the sidebar's own link, so the two
  // ways of reaching it produce the same URL and the same highlight.
  const select = (t: Tab) =>
    router.replace(t === "overview" ? "/inventory" : `/inventory?tab=${t}`, {
      scroll: false,
    });

  return (
    <div className="flex h-full min-h-0 flex-col">
      {/* Tab bar (the sidebar already brands this as Inventory) */}
      {tabs.length > 1 && (
        // A flush band, not a floating pill group with page padding: the
        // content below brings its own header, and two stacked headers with
        // different edges read as two different apps.
        <div
          role="tablist"
          className="flex shrink-0 gap-5 border-b border-border bg-card px-6"
        >
          {tabs.map((t) => (
            <button
              key={t.key}
              role="tab"
              aria-selected={tab === t.key}
              onClick={() => select(t.key)}
              className={cn(
                "shrink-0 border-b-2 py-2.5 text-sm transition-colors",
                tab === t.key
                  ? "border-foreground font-medium text-foreground"
                  : "border-transparent text-muted-foreground hover:text-foreground",
              )}
            >
              {t.label}
            </button>
          ))}
        </div>
      )}

      {tab === "products" && canReadProducts ? (
        <ProductListContent />
      ) : (
        <InventoryOverview />
      )}
    </div>
  );
}

export default function InventoryPage() {
  return (
    <Suspense fallback={null}>
      <InventoryDashboard />
    </Suspense>
  );
}
