"use client";

import Link from "next/link";
import {
  ArrowLeftRight,
  ChevronRight,
  Coins,
  Scale,
  type LucideIcon,
} from "lucide-react";

import { PermissionGate } from "@/components/shared/PermissionGate";
import { AccessDenied } from "@/components/shared/AccessDenied";
import { useAppPermissions } from "@/lib/use-app-permissions";
import { Breadcrumbs } from "@/components/erp";
import { INVENTORY_CRUMB } from "@/lib/inventory-crumbs";

/**
 * One door to every inventory report (NAP-214).
 *
 * The three reports used to be three sidebar entries. They are now one —
 * Reporting opens here and the cards lead on. Same shape as the SOP module's
 * Reports page, deliberately: a person who has learned one of these screens
 * has learned both, and three near-identical leaves in a sidebar is the kind
 * of list that grows until nobody reads it.
 *
 * The routes underneath are untouched, so every existing link and bookmark
 * still lands.
 */

type ReportCard = {
  href: string;
  title: string;
  description: string;
  icon: LucideIcon;
  /** Every inventory report is a read. NAP-136 pinned "every /inventory GET
   *  needs only `read`" with two RBAC tests — none of these may want more. */
  action: string;
};

const REPORTS: ReportCard[] = [
  {
    href: "/inventory/valuation",
    title: "Inventory Valuation",
    description: "What the stock on hand is worth, by product and shelf.",
    icon: Coins,
    action: "read",
  },
  {
    href: "/inventory/reconciliation",
    title: "Stock Reconciliation",
    description:
      "Goods moved but not yet invoiced, and whether the ledger agrees.",
    icon: Scale,
    action: "read",
  },
  {
    href: "/inventory/moves",
    title: "Product Moves",
    description: "Every movement of every product, with who and when.",
    icon: ArrowLeftRight,
    action: "read",
  },
];

export default function InventoryReportsPage() {
  return (
    <PermissionGate appId="inventory" action="read" fallback={<AccessDenied />}>
      <ReportsIndex />
    </PermissionGate>
  );
}

function ReportsIndex() {
  return (
    <div className="flex flex-col h-full">
      <div className="flex items-center px-4 py-2.5 border-b border-border bg-card/50 shrink-0 sm:px-6 sm:py-3">
        <Breadcrumbs className="text-xs" trail={[INVENTORY_CRUMB]} current="Reporting" />
      </div>

      <div className="flex-1 overflow-auto px-4 py-5 sm:px-6">
        <h1 className="text-lg font-bold text-foreground mb-1">Reporting</h1>
        <p className="text-xs text-muted-foreground mb-5">
          What stock is worth, what has moved, and what is still waiting on
          paperwork.
        </p>

        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3 max-w-4xl">
          {REPORTS.map((r) => (
            <ReportLink key={r.href} report={r} />
          ))}
        </div>
      </div>
    </div>
  );
}

function ReportLink({ report }: { report: ReportCard }) {
  const perms = useAppPermissions("inventory");
  if (!perms.has(report.action)) return null;
  const Icon = report.icon;
  return (
    <Link
      href={report.href}
      className="group rounded-xl border border-border bg-card p-4 hover:border-primary/50 hover:shadow-sm transition-all"
    >
      <div className="flex items-start justify-between">
        <div className="flex items-center justify-center size-10 rounded-xl bg-primary/10">
          <Icon className="size-5 text-primary" />
        </div>
        <ChevronRight className="size-4 text-muted-foreground group-hover:text-primary transition-colors" />
      </div>
      <p className="mt-3 text-sm font-semibold text-foreground">{report.title}</p>
      <p className="mt-1 text-xs text-muted-foreground">{report.description}</p>
    </Link>
  );
}
