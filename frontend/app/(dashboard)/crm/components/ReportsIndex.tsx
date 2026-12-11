"use client";

import Link from "next/link";
import { useQuery } from "@tanstack/react-query";
import {
  BarChart3,
  CalendarClock,
  CalendarRange,
  FileText,
  Layers,
  Target,
  ThumbsDown,
  Trophy,
  Users,
  type LucideIcon,
} from "lucide-react";

import { queryKeys } from "@/lib/query-keys";
import { getCrmReports, type CrmReportInfo } from "@/lib/crm";
import { ErrorState, PageHeader, TableSkeleton } from "./shared";

/**
 * The Reports page: a card per report, in three sections, each opening on
 * its own page (`ReportView`) — the Test Management pattern. Odoo's
 * Reporting menu offered pivots the user shaped by hand; these are fixed,
 * named questions the sales team actually asked of their pipeline.
 */

const SECTIONS: { id: CrmReportInfo["section"]; title: string; detail: string }[] = [
  { id: "pipeline", title: "Pipeline", detail: "What is open now — by stage, by closing month, by salesperson." },
  { id: "outcomes", title: "Outcomes", detail: "What was won and lost in a period, why, and against which target." },
  { id: "data", title: "Data", detail: "Every opportunity as a sheet, for a pivot of your own." },
];

const ICONS: Record<string, LucideIcon> = {
  "pipeline-by-stage": Layers,
  forecast: CalendarRange,
  "pipeline-by-salesperson": Users,
  "won-lost-by-month": Trophy,
  "lost-reasons": ThumbsDown,
  targets: Target,
  activities: CalendarClock,
  opportunities: FileText,
};

/** What the report asks for before it shows anything. */
function takes(report: CrmReportInfo): string {
  const parts = report.filters.dates ? ["Period"] : ["Now"];
  if (report.filters.salesperson) parts.push("Salesperson");
  if (report.filters.team) parts.push("Team");
  return parts.join(" · ");
}

function ReportCard({ report }: { report: CrmReportInfo }) {
  const Icon = ICONS[report.key] ?? BarChart3;
  return (
    <Link
      href={`/crm/reports/${report.key}`}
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
  const reports = useQuery({ queryKey: queryKeys.crm.reports(), queryFn: getCrmReports });

  return (
    <div className="p-6">
      <PageHeader
        title="Reports"
        subtitle="Open a report to read it on screen, narrowed by period, salesperson or team where they apply, or take it away as CSV, Excel or PDF. Each report shows what the pipeline shows you."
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
