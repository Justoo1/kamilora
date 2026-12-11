"use client";

import Link from "next/link";
import { useQuery } from "@tanstack/react-query";
import {
  Activity,
  Baby,
  CalendarClock,
  ClipboardList,
  Droplet,
  FileText,
  FlaskConical,
  Gauge,
  HeartCrack,
  HeartPulse,
  Pill,
  Scale,
  Stethoscope,
  Syringe,
  type LucideIcon,
} from "lucide-react";

import { queryKeys } from "@/lib/query-keys";
import { getReports, type ReportInfo } from "@/lib/test-management";
import { ErrorState, PageHeader, TableSkeleton } from "./shared";

/**
 * The Reports page: a card per report, in three sections, each opening the
 * report on its own page (`ReportView`). Cards rather than a picker (Nii,
 * 2026-10-12): thirteen titles in a dropdown hid what each one held, and a
 * report with its own address can be bookmarked or sent.
 *
 * The server lists every report with whether this person may open it; Odoo's
 * two group reports show only to their groups.
 */

const SECTIONS: { id: ReportInfo["section"]; title: string; detail: string }[] = [
  { id: "colony", title: "Colony", detail: "The animals on hand, their weights, births and deaths." },
  { id: "health", title: "Health records", detail: "Every line of a record tab in the period." },
  { id: "group", title: "Group reports", detail: "Odoo's two reports, each for its own group." },
];

const ICONS: Record<string, LucideIcon> = {
  "body-weight": Scale,
  deaths: HeartCrack,
  births: Baby,
  census: ClipboardList,
  "blood-collection": Droplet,
  worming: Pill,
  "tb-testing": Syringe,
  fecal: FlaskConical,
  procedures: Activity,
  "veterinary-treatment": Stethoscope,
  physical: HeartPulse,
  "due-dates": CalendarClock,
  "pain-category": Gauge,
};

/** What the report asks for before it shows anything. */
function takes(report: ReportInfo): string {
  const parts = report.filters.species ? ["Species"] : [];
  if (report.filters.dates) parts.push("Period");
  else if (report.filters.window) parts.push("Look ahead");
  else parts.push("Today");
  if (report.group) parts.push(report.group);
  return parts.join(" · ");
}

function ReportCard({ report }: { report: ReportInfo }) {
  const Icon = ICONS[report.key] ?? FileText;
  return (
    <Link
      href={`/tests/reports/${report.key}`}
      className="flex flex-col gap-3 rounded-xl border border-border bg-card p-4 transition-colors hover:border-primary/40 hover:bg-muted/40 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
    >
      <div className="flex items-start gap-3">
        <span className="flex size-9 shrink-0 items-center justify-center rounded-lg bg-primary/10 text-primary">
          <Icon className="size-4" />
        </span>
        <div className="min-w-0">
          <h3 className="text-sm font-medium text-foreground">{report.title}</h3>
          <p className="mt-1 text-sm text-muted-foreground">{report.description}</p>
        </div>
      </div>
      <p className="mt-auto pl-12 text-xs text-muted-foreground">{takes(report)}</p>
    </Link>
  );
}

export function ReportsIndex() {
  const reports = useQuery({ queryKey: queryKeys.testManagement.reports(), queryFn: getReports });

  return (
    <div className="p-6">
      <PageHeader
        title="Reports"
        subtitle="Open a report to read it on screen, by species and dates where they apply, or take it away as CSV, Excel or PDF."
      />
      {reports.isPending ? (
        <TableSkeleton rows={6} />
      ) : reports.isError ? (
        <ErrorState message="The reports could not be loaded." />
      ) : (
        <div className="flex flex-col gap-8">
          {SECTIONS.map((section) => {
            const cards = reports.data.filter((r) => r.section === section.id && r.allowed);
            if (!cards.length) return null;
            return (
              <section key={section.id} aria-labelledby={`reports-${section.id}`}>
                <h2 id={`reports-${section.id}`} className="text-sm font-semibold text-foreground">
                  {section.title}
                </h2>
                <p className="mb-3 text-sm text-muted-foreground">{section.detail}</p>
                <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4">
                  {cards.map((report) => (
                    <ReportCard key={report.key} report={report} />
                  ))}
                </div>
              </section>
            );
          })}
        </div>
      )}
    </div>
  );
}
