"use client";

/**
 * One exam timetable (`/exams/timetables/[id]`): its sittings day by day,
 * each with its classes, rooms, invigilators and warnings, and the actions.
 *
 * - Anyone who can read Exams sees the page and prints its PDFs (whole
 *   timetable, by class, by room, by invigilator).
 * - Exams Managers (`schedule`) edit the timetable, add, change and remove
 *   sittings, create the assessments the classes are missing, publish (and
 *   publish again after a change) and take it back to draft with a reason.
 *   Only a draft can be deleted.
 * - Warnings (a room over its seats, a class with no room, an invigilator with
 *   a lesson then…) never stop a save or publishing; clashes are refused by
 *   the API when a sitting is saved.
 *
 * Every change refreshes the timetable and its audit trail.
 */

import { useState } from "react";
import { useParams, useRouter } from "next/navigation";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertTriangle, ChevronDown, FileText, Pencil, Plus, Trash2 } from "lucide-react";

import { GhostButton, ListTable, PageHeader, PrimaryButton, StatusPill, Td, Th, Tr } from "@/components/erp";
import { AccessDenied } from "@/components/shared/AccessDenied";
import { Chatter } from "@/components/shared/Chatter/Chatter";
import { ConfirmDialog } from "@/components/shared/ConfirmDialog";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { RecordNotFound } from "@/components/shared/RecordNotFound";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { useSettings } from "@/context/settings-context";
import { formErrorFrom, isNotFound } from "@/lib/api-errors";
import {
  TIMETABLE_PDF_LABELS,
  TIMETABLE_RES_MODEL,
  TIMETABLE_STATUS_LABELS,
  createMissingAssessments,
  deleteExamTimetable,
  deleteSitting,
  examTimetablePdf,
  fetchExamTimetable,
  sittingTimes,
  type AssessmentsCreated,
  type ExamTimetable,
  type Sitting,
  type TimetablePdfBy,
} from "@/lib/exams";
import { queryKeys } from "@/lib/query-keys";
import { refreshChatter } from "@/lib/school";
import { toast } from "@/lib/toast";

import { TIMETABLE_STATUS_TONE } from "./ExamTimetableList";
import { ExamTimetableForm } from "./ExamTimetableForm";
import { openPdf } from "./files";
import { SittingDialog } from "./SittingDialog";
import { PublishDialog, ToDraftDialog, publishSummary } from "./TimetablePublishDialogs";

/** The sittings by date, in order (the API sends them sorted). */
export function byDay(sittings: Sitting[]): [string, Sitting[]][] {
  const days = new Map<string, Sitting[]>();
  for (const s of sittings) days.set(s.date, [...(days.get(s.date) ?? []), s]);
  return [...days.entries()];
}

/** "Created 4 assessments and linked 2 classes." The classes skipped are
 *  listed on the page. */
export function assessmentsMessage(res: AssessmentsCreated): string {
  const parts: string[] = [];
  if (res.created > 0) parts.push(`created ${res.created} assessment${res.created === 1 ? "" : "s"}`);
  if (res.linked > 0) parts.push(`linked ${res.linked} class${res.linked === 1 ? "" : "es"}`);
  if (parts.length) return parts.join(" and ").replace(/^./, (c) => c.toUpperCase()) + ".";
  return res.skipped.length > 0 ? "No assessment was made." : "Every class already had its assessment.";
}

const WEEKDAY = new Intl.DateTimeFormat("en-GB", { weekday: "long", timeZone: "UTC" });
const weekday = (iso: string) => WEEKDAY.format(new Date(`${iso}T00:00:00Z`));

function ExamTimetableInner() {
  const { id } = useParams<{ id: string }>();
  const router = useRouter();
  const queryClient = useQueryClient();
  const { formatDate, formatDateTime } = useSettings();
  const [editOpen, setEditOpen] = useState(false);
  const [sittingOpen, setSittingOpen] = useState<{ sitting: Sitting | null } | null>(null);
  const [removing, setRemoving] = useState<Sitting | null>(null);
  const [publishOpen, setPublishOpen] = useState(false);
  const [draftOpen, setDraftOpen] = useState(false);
  const [deleteOpen, setDeleteOpen] = useState(false);
  const [assessOpen, setAssessOpen] = useState(false);
  const [banner, setBanner] = useState<string | null>(null);
  const [skipped, setSkipped] = useState<string[]>([]);
  const [pdfBusy, setPdfBusy] = useState(false);

  const detailKey = queryKeys.exams.timetables.detail(id);
  const { data: tt, error, isLoading } = useQuery({
    queryKey: detailKey,
    queryFn: () => fetchExamTimetable(id),
    retry: (count, err) => !isNotFound(err) && count < 2,
  });

  const refresh = (next?: ExamTimetable) => {
    if (next) queryClient.setQueryData(detailKey, next);
    queryClient.invalidateQueries({ queryKey: queryKeys.exams.timetables.all() });
    refreshChatter(TIMETABLE_RES_MODEL, id);
  };

  const removeSitting = useMutation({
    mutationFn: (s: Sitting) => deleteSitting(id, s.id),
    onSuccess: () => {
      setRemoving(null);
      refresh();
      toast("Sitting removed");
    },
  });

  const removeTimetable = useMutation({
    mutationFn: () => deleteExamTimetable(id),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: queryKeys.exams.timetables.all() });
      toast("Exam timetable deleted");
      router.push("/exams/timetables");
    },
  });

  const assessments = useMutation({
    mutationFn: () => createMissingAssessments(id),
    onSuccess: (res) => {
      setAssessOpen(false);
      setSkipped(res.skipped);
      refresh();
      // Assessments lists elsewhere in Exams now have the new ones.
      queryClient.invalidateQueries({ queryKey: queryKeys.exams.all() });
      toast(assessmentsMessage(res));
    },
  });

  const pdf = async (by: TimetablePdfBy) => {
    setPdfBusy(true);
    setBanner(null);
    try {
      await openPdf(() => examTimetablePdf(id, by));
    } catch (err) {
      setBanner(formErrorFrom(err, "Couldn't create the PDF."));
    } finally {
      setPdfBusy(false);
    }
  };

  if (isNotFound(error)) {
    return <RecordNotFound listHref="/exams/timetables" listLabel="Exam timetables" what="exam timetable" />;
  }
  if (error && !tt) {
    return (
      <div className="m-6 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
        {formErrorFrom(error, "Couldn't load the exam timetable.")}
      </div>
    );
  }
  if (isLoading || !tt) {
    return (
      <div className="p-6">
        <div className="h-8 w-64 animate-pulse rounded bg-muted/40" />
      </div>
    );
  }

  const published = tt.status === "published";
  const can = tt.can_schedule;
  const none = tt.sitting_list.length === 0;
  const missingAssessments = tt.sitting_list.some((s) => s.classes.some((c) => c.assessment === null));
  const assessTitle = !tt.assessment_type
    ? "Set the timetable's assessment type first (Edit)"
    : !missingAssessments
      ? "Every class has its assessment"
      : undefined;
  const days = byDay(tt.sitting_list);

  return (
    <div className="flex h-full min-h-0 flex-col">
      <PageHeader
        crumbs={[
          { label: "Exams", href: "/exams" },
          { label: "Exam timetables", href: "/exams/timetables" },
        ]}
        title={tt.name}
        status={
          <span className="flex shrink-0 items-center gap-1.5">
            <StatusPill tone={TIMETABLE_STATUS_TONE[tt.status]}>{TIMETABLE_STATUS_LABELS[tt.status]}</StatusPill>
            {tt.needs_publish && <StatusPill tone="warn">Changed since publishing</StatusPill>}
          </span>
        }
        actions={
          <div className="flex flex-wrap items-center gap-2">
            <DropdownMenu>
              <DropdownMenuTrigger asChild>
                <button
                  type="button"
                  disabled={pdfBusy || none}
                  title={none ? "There are no sittings to print" : undefined}
                  className="flex h-8 items-center gap-1.5 rounded-md bg-muted px-3 text-sm font-medium text-foreground hover:bg-muted/70 disabled:opacity-50"
                >
                  <FileText className="size-3.5" aria-hidden="true" />
                  {pdfBusy ? "Preparing…" : "PDF"}
                  <ChevronDown className="size-3.5" aria-hidden="true" />
                </button>
              </DropdownMenuTrigger>
              <DropdownMenuContent align="end">
                {(Object.keys(TIMETABLE_PDF_LABELS) as TimetablePdfBy[]).map((by) => (
                  <DropdownMenuItem key={by} onSelect={() => void pdf(by)}>
                    {TIMETABLE_PDF_LABELS[by]}
                  </DropdownMenuItem>
                ))}
              </DropdownMenuContent>
            </DropdownMenu>
            {can && (
              <>
                <GhostButton onClick={() => setEditOpen(true)}>
                  <Pencil className="size-3.5" aria-hidden="true" />
                  Edit
                </GhostButton>
                <GhostButton
                  onClick={() => {
                    assessments.reset();
                    setAssessOpen(true);
                  }}
                  disabled={assessTitle !== undefined}
                  title={assessTitle}
                >
                  Create missing assessments
                </GhostButton>
                {published && (
                  <GhostButton onClick={() => setDraftOpen(true)}>Back to draft</GhostButton>
                )}
                {!published && (
                  <GhostButton onClick={() => {
                    removeTimetable.reset();
                    setDeleteOpen(true);
                  }}>
                    <Trash2 className="size-3.5" aria-hidden="true" />
                    Delete
                  </GhostButton>
                )}
                {(!published || tt.needs_publish) && (
                  <PrimaryButton
                    onClick={() => setPublishOpen(true)}
                    disabled={none}
                    title={none ? "Add the sittings before publishing" : undefined}
                  >
                    {published ? "Publish again" : "Publish"}
                  </PrimaryButton>
                )}
              </>
            )}
          </div>
        }
      />

      <div className="min-h-0 flex-1 overflow-y-auto">
        <div className="flex flex-wrap gap-x-5 gap-y-1 border-b border-border px-6 py-3 text-sm text-muted-foreground">
          <span>
            {tt.term.name} · {tt.academic_year.name}
          </span>
          <span>
            {formatDate(tt.start_date)} to {formatDate(tt.end_date)}
          </span>
          <span>Marked under: {tt.assessment_type?.name ?? "—"}</span>
          <span>
            {tt.sittings} sitting{tt.sittings === 1 ? "" : "s"}, {tt.classes} class{tt.classes === 1 ? "" : "es"}
          </span>
          {published && tt.published_at && (
            <span>
              Published by {tt.published_by ?? "someone"} on {formatDateTime(tt.published_at)}
            </span>
          )}
        </div>

        {tt.notes && <p className="mx-6 mt-4 whitespace-pre-line text-sm">{tt.notes}</p>}
        {banner && (
          <div role="alert" className="mx-6 mt-4 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
            {banner}
          </div>
        )}
        {tt.needs_publish && (
          <div
            role="status"
            className="mx-6 mt-4 rounded-lg border border-amber-500/30 bg-amber-500/5 px-4 py-3 text-sm text-amber-800 dark:text-amber-300"
          >
            Sittings changed since publishing are off the invigilators&apos; calendars until the timetable
            is published again.{tt.portal_on ? " Families already see the changes on the portal." : ""}
          </div>
        )}
        {skipped.length > 0 && (
          <div
            role="status"
            data-testid="assessments-skipped"
            className="mx-6 mt-4 rounded-lg border border-amber-500/30 bg-amber-500/5 px-4 py-3 text-sm text-amber-800 dark:text-amber-300"
          >
            <p className="font-medium">No assessment was made for:</p>
            <ul className="mt-1 list-disc space-y-0.5 pl-5">
              {skipped.map((s) => (
                <li key={s}>{s}</li>
              ))}
            </ul>
          </div>
        )}
        {tt.warnings > 0 && (
          <p className="mx-6 mt-4 flex items-center gap-1.5 text-sm text-amber-700 dark:text-amber-300">
            <AlertTriangle className="size-4" aria-hidden="true" />
            {tt.warnings} warning{tt.warnings === 1 ? "" : "s"} on the sittings below.
          </p>
        )}

        <div className="space-y-6 px-6 py-4">
          {can && (
            <div className="flex justify-end">
              <GhostButton onClick={() => setSittingOpen({ sitting: null })}>
                <Plus className="size-3.5" aria-hidden="true" />
                Add sitting
              </GhostButton>
            </div>
          )}
          {none && (
            <div className="rounded-lg border border-dashed border-border px-6 py-10 text-center text-sm text-muted-foreground">
              No sittings yet.
              {can ? " Add each paper with its date, time, classes, rooms and invigilators." : ""}
            </div>
          )}
          {days.map(([day, sittings]) => (
            <section key={day} aria-labelledby={`day-${day}`} data-testid={`day-${day}`}>
              <h2 id={`day-${day}`} className="mb-2 text-sm font-semibold">
                {weekday(day)} {formatDate(day)}
              </h2>
              <div className="overflow-x-auto">
                <ListTable
                  minWidth="min-w-[900px]"
                  head={
                    <>
                      <Th>Time</Th>
                      <Th>Paper</Th>
                      <Th>Classes</Th>
                      <Th>Rooms</Th>
                      <Th>Invigilators</Th>
                      {can && (
                        <Th>
                          <span className="sr-only">Actions</span>
                        </Th>
                      )}
                    </>
                  }
                >
                  {sittings.map((s) => (
                    <Tr
                      key={s.id}
                      data-testid={`sitting-${s.id}`}
                      onClick={can ? () => setSittingOpen({ sitting: s }) : undefined}
                    >
                      <Td className="whitespace-nowrap tabular-nums">{sittingTimes(s)}</Td>
                      <Td className="max-w-[16rem]">
                        <span className="block truncate font-medium" title={s.label}>
                          {s.label}
                        </span>
                        {s.notes && (
                          <span className="block truncate text-xs text-muted-foreground" title={s.notes}>
                            {s.notes}
                          </span>
                        )}
                        {s.warnings.length > 0 && (
                          <ul className="mt-1 space-y-0.5 text-xs text-amber-700 dark:text-amber-300">
                            {s.warnings.map((w) => (
                              <li key={w} className="flex gap-1">
                                <AlertTriangle className="mt-px size-3 shrink-0" aria-hidden="true" />
                                <span>{w}</span>
                              </li>
                            ))}
                          </ul>
                        )}
                      </Td>
                      <Td className="max-w-[16rem]">
                        <ul className="space-y-0.5">
                          {s.classes.map((c) => (
                            <li key={c.school_class.id} className="truncate" title={c.assessment ? `Marked under ${c.assessment.name}` : "No assessment linked"}>
                              {c.school_class.name}{" "}
                              <span className="text-xs text-muted-foreground">
                                ({c.students}){c.assessment ? "" : " · no assessment"}
                              </span>
                            </li>
                          ))}
                        </ul>
                      </Td>
                      <Td className="max-w-[14rem]">
                        <ul className="space-y-0.5">
                          {s.rooms.map((r) => {
                            const over = r.room.seats !== null && r.students > r.room.seats;
                            return (
                              <li key={r.room.id} className="truncate">
                                {r.room.name}{" "}
                                <span className={over ? "text-xs text-amber-700 dark:text-amber-300" : "text-xs text-muted-foreground"}>
                                  {r.students}
                                  {r.room.seats !== null ? ` / ${r.room.seats} seats` : " students"}
                                </span>
                              </li>
                            );
                          })}
                          {s.rooms.length === 0 && <li className="text-muted-foreground">—</li>}
                        </ul>
                      </Td>
                      <Td className="max-w-[14rem]">
                        <ul className="space-y-0.5">
                          {s.invigilators.map((v) => (
                            <li key={v.teacher.id} className="truncate">
                              {v.teacher.name}
                              {v.room && <span className="text-xs text-muted-foreground"> · {v.room.name}</span>}
                            </li>
                          ))}
                          {s.invigilators.length === 0 && <li className="text-muted-foreground">—</li>}
                        </ul>
                      </Td>
                      {can && (
                        <Td align="right" className="whitespace-nowrap">
                          <button
                            type="button"
                            aria-label={`Edit ${s.label}`}
                            title="Edit the sitting"
                            onClick={(e) => {
                              e.stopPropagation();
                              setSittingOpen({ sitting: s });
                            }}
                            className="rounded p-1 text-muted-foreground hover:bg-muted hover:text-foreground"
                          >
                            <Pencil className="size-4" aria-hidden="true" />
                          </button>
                          <button
                            type="button"
                            aria-label={`Remove ${s.label}`}
                            title="Remove the sitting"
                            onClick={(e) => {
                              e.stopPropagation();
                              removeSitting.reset();
                              setRemoving(s);
                            }}
                            className="rounded p-1 text-muted-foreground hover:bg-muted hover:text-destructive"
                          >
                            <Trash2 className="size-4" aria-hidden="true" />
                          </button>
                        </Td>
                      )}
                    </Tr>
                  ))}
                </ListTable>
              </div>
            </section>
          ))}
        </div>

        <div className="border-t border-border px-6 py-5">
          <Chatter resModel={TIMETABLE_RES_MODEL} resId={tt.id} />
        </div>
      </div>

      {editOpen && (
        <ExamTimetableForm
          timetable={tt}
          onClose={() => setEditOpen(false)}
          onSaved={(next) => {
            setEditOpen(false);
            refresh(next);
            toast("Saved");
          }}
        />
      )}
      {sittingOpen && (
        <SittingDialog
          timetable={tt}
          sitting={sittingOpen.sitting}
          onClose={() => setSittingOpen(null)}
          onSaved={() => {
            const added = sittingOpen.sitting === null;
            setSittingOpen(null);
            refresh();
            toast(added ? "Sitting added" : "Saved");
          }}
        />
      )}
      {publishOpen && (
        <PublishDialog
          timetable={tt}
          onClose={() => setPublishOpen(false)}
          onPublished={(out) => {
            refresh(out.timetable);
            toast(publishSummary(out));
          }}
        />
      )}
      {draftOpen && (
        <ToDraftDialog
          timetable={tt}
          onClose={() => setDraftOpen(false)}
          onDone={(next) => {
            setDraftOpen(false);
            refresh(next);
            toast("Back to draft");
          }}
        />
      )}
      <ConfirmDialog
        open={removing !== null}
        title={removing ? `Remove ${removing.label}?` : ""}
        message={
          removing && (
            <>
              The sitting on {formatDate(removing.date)} at {sittingTimes(removing)} is taken off the timetable
              {published ? " and off the invigilators' calendars" : ""}. The classes&apos; assessments and their
              scores stay.
            </>
          )
        }
        confirmLabel="Remove"
        pending={removeSitting.isPending}
        error={removeSitting.error ?? undefined}
        onConfirm={() => removing && removeSitting.mutate(removing)}
        onCancel={() => setRemoving(null)}
      />
      <ConfirmDialog
        open={deleteOpen}
        title={`Delete ${tt.name}?`}
        message="The draft timetable and its sittings are deleted. The classes' assessments and their scores stay."
        confirmLabel="Delete"
        pending={removeTimetable.isPending}
        error={removeTimetable.error ?? undefined}
        onConfirm={() => removeTimetable.mutate()}
        onCancel={() => setDeleteOpen(false)}
      />
      <ConfirmDialog
        open={assessOpen}
        title="Create missing assessments?"
        message={
          <>
            Each class with no assessment linked is linked to its {tt.assessment_type?.name ?? ""} assessment for{" "}
            {tt.term.name}; where it has none, one is made (out of 100, dated its first sitting). A class whose
            term reports are published, or that has several such assessments, is left for you to link.
          </>
        }
        confirmLabel="Create"
        destructive={false}
        pending={assessments.isPending}
        error={assessments.error ?? undefined}
        onConfirm={() => assessments.mutate()}
        onCancel={() => setAssessOpen(false)}
      />
    </div>
  );
}

export function ExamTimetablePage() {
  return (
    <PermissionGate appId="exams" action="read" fallback={<AccessDenied />}>
      <ExamTimetableInner />
    </PermissionGate>
  );
}
