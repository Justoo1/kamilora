"use client";

/**
 * The Pharmacy dashboard — the legacy system's landing tile, kept as a real
 * page rather than a redirect straight to the register. Each card opens the
 * same list, pre-filtered to its register; the register was never a separate
 * screen here (see `substances/page.tsx`), so these four cards are the one
 * place that distinction still shows.
 */

import Link from "next/link";
import { useQuery } from "@tanstack/react-query";
import { MoreHorizontal } from "lucide-react";
import { AccessDenied } from "@/components/shared/AccessDenied";
import { PermissionGate } from "@/components/shared/PermissionGate";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { queryKeys } from "@/lib/query-keys";
import {
  SUBSTANCE_KINDS,
  fetchSubstances,
  type SubstanceKind,
} from "@/lib/substance-tracker";

const CARD_ORDER: SubstanceKind[] = ["test_article", "reagent", "controlled", "veterinary"];

function kindHref(kind: SubstanceKind, extra?: Record<string, string>) {
  const params = new URLSearchParams({ kind, ...extra });
  return `/substance-tracker/substances?${params.toString()}`;
}

function DashboardCard({ kind, label }: { kind: SubstanceKind; label: string }) {
  // Not shown on the legacy tile either — just a live count of what the card
  // opens onto, cheap since the list endpoint already returns a total.
  const { data: page } = useQuery({
    queryKey: queryKeys.substanceTracker.substances.list({ kind, page: 1, size: 1 }),
    queryFn: () => fetchSubstances({ kind, page: 1, size: 1 }),
    staleTime: 60 * 1000,
  });

  return (
    <div className="flex flex-col items-center gap-3 rounded-xl border border-border bg-card p-6 text-center">
      <div className="flex w-full items-center justify-end">
        <DropdownMenu>
          <DropdownMenuTrigger asChild>
            <button
              aria-label={`More for ${label}`}
              className="flex size-7 items-center justify-center rounded-md text-muted-foreground hover:bg-muted hover:text-foreground"
            >
              <MoreHorizontal className="size-4" />
            </button>
          </DropdownMenuTrigger>
          <DropdownMenuContent align="end">
            <DropdownMenuItem asChild>
              <Link href={kindHref(kind, { include_inactive: "true" })}>
                Archived List
              </Link>
            </DropdownMenuItem>
            <DropdownMenuItem asChild>
              <Link href={kindHref(kind, { disposed: "true" })}>
                Substance Disposed List
              </Link>
            </DropdownMenuItem>
            {kind === "controlled" && (
              <PermissionGate appId="substance_tracker" action="manage_controlled">
                <DropdownMenuItem asChild>
                  <Link href="/substance-tracker/config/controlled-substance-names">
                    Add Controlled Substance Name
                  </Link>
                </DropdownMenuItem>
              </PermissionGate>
            )}
          </DropdownMenuContent>
        </DropdownMenu>
      </div>

      <h2 className="text-sm font-semibold text-foreground">{label}</h2>
      {page && (
        <p className="text-xs text-muted-foreground">
          {page.total} {page.total === 1 ? "substance" : "substances"}
        </p>
      )}

      <Link
        href={kindHref(kind)}
        className="mt-1 rounded-md bg-primary px-4 py-1.5 text-xs font-medium text-primary-foreground hover:bg-primary/90"
      >
        {label}
      </Link>
    </div>
  );
}

function SubstanceDashboardContent() {
  return (
    <div className="flex flex-col h-full overflow-auto p-6">
      <h1 className="mb-4 text-base font-semibold text-foreground">Pharmacy</h1>
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
        {CARD_ORDER.map((kind) => {
          const entry = SUBSTANCE_KINDS.find((e) => e.kind === kind)!;
          return <DashboardCard key={kind} kind={kind} label={entry.label} />;
        })}
      </div>
    </div>
  );
}

export default function SubstanceTrackerPage() {
  return (
    <PermissionGate appId="substance_tracker" action="read" fallback={<AccessDenied />}>
      <SubstanceDashboardContent />
    </PermissionGate>
  );
}
