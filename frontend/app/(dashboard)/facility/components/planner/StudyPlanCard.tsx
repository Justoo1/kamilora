"use client";

import Link from "next/link";
import { useQuery } from "@tanstack/react-query";

import { ClipboardList } from "lucide-react";

import { DESIGN_SOURCE_LABELS, PLAN_STATUS_LABELS, getStudyPlan } from "@/lib/facility-planner";
import { queryKeys } from "@/lib/query-keys";

import { BUTTON_SECONDARY, Pill, SectionCard } from "./parts";

/** The reservation page's summary of its study plan, with the way in. */
export function StudyPlanCard({ reservationId }: { reservationId: string }) {
  const { data: plan, isLoading } = useQuery({
    queryKey: queryKeys.facility.plan.detail(reservationId),
    queryFn: () => getStudyPlan(reservationId),
  });
  const a = plan?.analysis ?? null;
  const open = a ? a.open_errors + a.open_decisions : 0;

  return (
    <SectionCard
      title="Study plan"
      action={
        <Link href={`/facility/reservations/${reservationId}/plan`} className={BUTTON_SECONDARY}>
          <ClipboardList className="size-3.5" />
          {plan?.design ? "Open the study plan" : "Plan from the study design"}
        </Link>
      }
    >
      {isLoading ? (
        <div className="h-3 w-48 animate-pulse rounded bg-muted" />
      ) : !plan?.design || !a ? (
        <p className="text-sm text-muted-foreground">
          No study design yet. Import the design (a file or the study&apos;s sales order) and the planner reads its
          groups, dosing and procedures, and asks about anything it had to assume.
        </p>
      ) : (
        <div className="flex flex-wrap items-center gap-x-6 gap-y-2 text-sm">
          <span className="flex items-center gap-2">
            <Pill tone={a.status === "approved" ? "emerald" : "amber"}>{PLAN_STATUS_LABELS[a.status]}</Pill>
            <span className="text-muted-foreground">version {a.version}</span>
          </span>
          <span>
            <span className="text-muted-foreground">Questions open </span>
            {open}
          </span>
          <span>
            <span className="text-muted-foreground">Groups </span>
            {a.view.groups.length}
          </span>
          <span>
            <span className="text-muted-foreground">Procedures </span>
            {a.view.procedures.length}
          </span>
          {plan.applied ? (
            <span>
              <span className="text-muted-foreground">Applied </span>
              {plan.applied.tasks} tasks
              {plan.applied.outdated ? (
                <span className="ml-2">
                  <Pill tone="amber">model changed: apply again</Pill>
                </span>
              ) : null}
            </span>
          ) : a.status === "approved" ? (
            <Pill tone="blue">Ready to plan dates</Pill>
          ) : null}
          <span className="text-xs text-muted-foreground truncate max-w-full">
            {DESIGN_SOURCE_LABELS[plan.design.source_kind]}:{" "}
            {plan.design.source_kind === "file" ? plan.design.filename : plan.design.sale_order_name ?? "—"}
          </span>
        </div>
      )}
    </SectionCard>
  );
}
