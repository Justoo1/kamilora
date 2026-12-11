"use client";

import Link from "next/link";
import {
  BookCheck,
  CalendarClock,
  ChevronRight,
  FileStack,
  GitCompare,
  ListChecks,
  UserSquare,
  type LucideIcon,
} from "lucide-react";

import { PermissionGate } from "@/components/shared/PermissionGate";
import { AccessDenied } from "@/components/shared/AccessDenied";
import { useAppPermissions } from "@/lib/use-app-permissions";

type ReportCard = {
  href: string;
  title: string;
  description: string;
  icon: LucideIcon;
  /** The verb this report needs. One app now, so the verb is what separates
   *  the tenant-wide compliance report from the everyday ones. */
  action: string;
};

const REPORTS: ReportCard[] = [
  {
    href: "/sop-tracker/reports/reading-compliance",
    title: "Reading compliance",
    description: "Who hasn't acknowledged an effective SOP they're assigned.",
    icon: BookCheck,
    // Tenant-wide and unscoped by row rules — an administration report.
    action: "manage_readings",
  },
  {
    href: "/sop-tracker/reports/version-expiration",
    title: "Due for Expiration",
    description: "Approved versions due (or overdue) for their biennial review.",
    icon: CalendarClock,
    action: "read",
  },
  {
    href: "/sop-tracker/reports/latest-approved",
    title: "Latest approved",
    description: "The current approved version of every document.",
    icon: ListChecks,
    action: "read",
  },
  {
    href: "/sop-tracker/reports/compare-versions",
    title: "Compare versions",
    description: "See what changed between any two versions of a document.",
    icon: GitCompare,
    action: "read",
  },
  {
    href: "/sop-tracker/reports/sop-index",
    title: "SOP index",
    description: "All documents grouped by category.",
    icon: FileStack,
    action: "read",
  },
  {
    href: "/sop-tracker/reports/employee-record",
    title: "Employee record",
    description: "An employee's read SOPs and full reading history.",
    icon: UserSquare,
    // Self-scoped in the service: anyone sees their own record, and
    // manage_readings widens it to other employees.
    action: "read",
  },
];

export default function ReportsIndexPage() {
  return (
    <PermissionGate appId="sop_tracker" action="read" fallback={<AccessDenied />}>
      <ReportsIndex />
    </PermissionGate>
  );
}

function ReportsIndex() {
  return (
    <div className="flex flex-col h-full">
      <div className="flex items-center px-4 py-2.5 border-b border-border bg-card/50 shrink-0 sm:px-6 sm:py-3">
        <div className="flex items-center gap-1.5 text-xs text-muted-foreground">
          <span className="text-foreground font-medium">Procedures</span>
          <span>/</span>
          <span>Reports</span>
        </div>
      </div>

      <div className="flex-1 overflow-auto px-4 py-5 sm:px-6">
        <h1 className="text-lg font-bold text-foreground mb-1">Reports</h1>
        <p className="text-xs text-muted-foreground mb-5">
          Compliance and document-status reports for the SOP module.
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
  const perms = useAppPermissions("sop_tracker");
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
