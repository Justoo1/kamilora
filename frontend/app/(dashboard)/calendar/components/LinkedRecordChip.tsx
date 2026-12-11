"use client";

import { Building2, ClipboardList, Link2 } from "lucide-react";

/** Maps a backend `res_model` value to a human label and a link back to the
 * originating record. Extend as more modules attach events to the calendar. */
const RES_MODEL_LABELS: Record<string, string> = {
  sop_documents: "SOP Document",
  sop_versions: "SOP Version",
  hr_employees: "Employee",
  partners: "Partner",
  sale_orders: "Quotation",
  crm_opportunities: "Opportunity",
  facility_reservation: "Facility Reservation",
  facility_task: "Facility Task",
  facility_child_task: "Child Task",
};

const RES_MODEL_ICONS: Record<string, typeof Link2> = {
  facility_reservation: Building2,
  facility_task: ClipboardList,
  facility_child_task: ClipboardList,
};

function hrefFor(resModel: string, resId: string): string | null {
  switch (resModel) {
    case "sop_documents":
      return `/sop-tracker/documents/${resId}`;
    case "hr_employees":
      return `/hr/employees/${resId}`;
    case "sale_orders":
      return `/sales/${resId}`;
    case "partners":
      return `/partners/${resId}`;
    case "facility_reservation":
      return `/facility/reservations/${resId}`;
    case "facility_task":
      // There's no standalone task detail page — tasks are viewed in the
      // scheduler board, narrowed to this one via `task_id` (same deep-link
      // pattern as the reservation's own "View on Scheduler" link).
      return `/facility/scheduler?task_id=${resId}`;
    default:
      // facility_child_task has no dedicated page of its own — it only ever
      // lives within its reservation's schedule-detail card, so its href (if
      // any) has to be supplied by the caller once it knows the reservation
      // id, via `href` below, rather than derived from resId alone here.
      return null;
  }
}

/** Read-only pill shown on an event that was created by another module via
 * the generic (res_model, res_id) link — never editable from the calendar.
 * `label` overrides the static map lookup (e.g. once a caller has fetched the
 * linked record's own summary and knows its real display title). `href`
 * likewise overrides the static `hrefFor` lookup — needed for a record whose
 * own id can't build a working link (e.g. a child task, which lives on its
 * reservation's page, not one of its own) once the caller has resolved the
 * right target. */
export function LinkedRecordChip({
  resModel,
  resId,
  label,
  href: hrefOverride,
}: {
  resModel: string | null | undefined;
  resId: string | null | undefined;
  label?: string;
  href?: string;
}) {
  if (!resModel || !resId) return null;

  const displayLabel = label ?? RES_MODEL_LABELS[resModel] ?? resModel;
  const href = hrefOverride ?? hrefFor(resModel, resId);
  const Icon = RES_MODEL_ICONS[resModel] ?? Link2;

  const content = (
    <span className="inline-flex items-center gap-1 rounded-full border border-border bg-muted/40 px-2 py-0.5 text-xs text-muted-foreground">
      <Icon className="size-3" />
      {displayLabel}
    </span>
  );

  if (!href) return content;

  return (
    <a href={href} className="hover:opacity-80 transition-opacity">
      {content}
    </a>
  );
}
