"use client";

/**
 * One class's term reports (`/exams/reports/[id]`): each student's average,
 * position and comments, and the actions on the set.
 *
 * - Publish freezes the figures and locks the class's scores for the term.
 *   It is disabled, with the reasons listed, while `publish_problems` has
 *   any (scores not entered, a subject with no assessments…).
 * - Reopen needs a reason, which goes on the audit trail.
 * - Email report cards sends each published card to the student's guardians
 *   (once per report) when that email is switched on.
 * - Fill comments puts a comment-bank sentence matching each student's
 *   average on every report missing one (or on all, if asked).
 *
 * Every mutation refreshes the set and its audit trail.
 */

import { useState } from "react";
import { useParams } from "next/navigation";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ChevronDown, FileText, Mail, Pencil } from "lucide-react";

import { AccessDenied } from "@/components/shared/AccessDenied";
import { Chatter } from "@/components/shared/Chatter/Chatter";
import { ConfirmDialog } from "@/components/shared/ConfirmDialog";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { RecordNotFound } from "@/components/shared/RecordNotFound";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { GhostButton, ListTable, PageHeader, PrimaryButton, StatusPill, Td, Th, Tr } from "@/components/erp";
import { useSettings } from "@/context/settings-context";
import { formErrorFrom, isNotFound } from "@/lib/api-errors";
import {
  COMMENT_KIND_LABELS,
  REPORT_SET_RES_MODEL,
  REPORT_STATUS_LABELS,
  REPORT_STATUS_TONE,
  emailReportCards,
  fillComments,
  formatMark,
  getReportSet,
  ordinal,
  publishReportSet,
  reportSetPdf,
  studentReportPdf,
  type CommentKind,
  type ReportSet,
  type StudentReportRow,
} from "@/lib/exams";
import { queryKeys } from "@/lib/query-keys";
import { refreshChatter } from "@/lib/school";
import { toast } from "@/lib/toast";
import { cn } from "@/lib/utils";

import { openPdf } from "./files";
import { ReopenDialog } from "./ReopenDialog";
import { StudentReportDialog } from "./StudentReportDialog";

/** "Filled 24 comments. 2 reports had no matching template." */
export function fillMessage(kind: CommentKind, filled: number, noTemplate: number): string {
  const what = `${COMMENT_KIND_LABELS[kind].toLowerCase()} comment${filled === 1 ? "" : "s"}`;
  const first = filled === 0 ? `No ${COMMENT_KIND_LABELS[kind].toLowerCase()} comments to fill.` : `Filled ${filled} ${what}.`;
  if (noTemplate === 0) return first;
  return `${first} ${noTemplate} report${noTemplate === 1 ? " has" : "s have"} no template for its average.`;
}

function ReportSetInner() {
  const { id } = useParams<{ id: string }>();
  const queryClient = useQueryClient();
  const { formatDate, formatDateTime } = useSettings();
  const [editing, setEditing] = useState<StudentReportRow | null>(null);
  const [publishOpen, setPublishOpen] = useState(false);
  const [reopenOpen, setReopenOpen] = useState(false);
  const [banner, setBanner] = useState<string | null>(null);
  const [pdfBusy, setPdfBusy] = useState<string | null>(null);

  const { data: set, error, isLoading } = useQuery({
    queryKey: queryKeys.exams.reportSets.detail(id),
    queryFn: () => getReportSet(id),
    retry: (count, err) => !isNotFound(err) && count < 2,
  });

  const refresh = (next?: ReportSet) => {
    if (next) queryClient.setQueryData(queryKeys.exams.reportSets.detail(id), next);
    queryClient.invalidateQueries({
      queryKey: queryKeys.exams.all(),
      predicate: (q) => !(q.queryKey[1] === "report-sets" && q.queryKey[2] === "detail" && next),
    });
    refreshChatter(REPORT_SET_RES_MODEL, id);
  };

  const publish = useMutation({
    mutationFn: () => publishReportSet(id),
    onSuccess: (next) => {
      setPublishOpen(false);
      refresh(next);
      toast(
        next.emails_enabled
          ? "Published. Report cards are being emailed to guardians."
          : "Published",
      );
    },
  });

  const email = useMutation({
    mutationFn: () => emailReportCards(id),
    onSuccess: (res) => {
      setBanner(null);
      refresh();
      toast(
        res.queued === 0 && res.no_address === 0
          ? "Every report card has already been emailed"
          : `${res.queued} report card${res.queued === 1 ? "" : "s"} queued for emailing` +
              (res.no_address > 0
                ? `; ${res.no_address} student${res.no_address === 1 ? " has" : "s have"} no guardian email address`
                : ""),
      );
    },
    onError: (err) => setBanner(formErrorFrom(err, "Couldn't email the report cards.")),
  });

  const fill = useMutation({
    mutationFn: ({ kind, overwrite }: { kind: CommentKind; overwrite: boolean }) => fillComments(id, kind, overwrite),
    onSuccess: (res, { kind }) => {
      setBanner(null);
      refresh(res.report_set);
      toast(fillMessage(kind, res.filled, res.no_template));
    },
    onError: (err) => setBanner(formErrorFrom(err, "Couldn't fill the comments.")),
  });

  const pdf = async (key: string, fetchPdf: () => Promise<Blob>) => {
    setPdfBusy(key);
    setBanner(null);
    try {
      await openPdf(fetchPdf);
    } catch (err) {
      setBanner(formErrorFrom(err, "Couldn't create the PDF."));
    } finally {
      setPdfBusy(null);
    }
  };

  if (isNotFound(error)) {
    return <RecordNotFound listHref="/exams/reports" listLabel="Term reports" what="term reports" />;
  }
  if (error && !set) {
    return (
      <div className="m-6 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
        {formErrorFrom(error, "Couldn't load the term reports.")}
      </div>
    );
  }
  if (isLoading || !set) {
    return (
      <div className="p-6">
        <div className="h-8 w-64 animate-pulse rounded bg-muted/40" />
      </div>
    );
  }

  const published = set.status === "published";
  const draft = !published;
  const inClass = set.reports.filter((r) => r.in_class);
  const problems = set.publish_problems;
  const publishTitle = problems.length > 0 ? `Can't publish yet: ${problems.join(" ")}` : undefined;
  const canFillClassTeacher = draft && set.can_edit_comments;
  const canFillHead = draft && set.can_edit_head_comment;
  const showAggregate = set.reports.some((r) => r.aggregate !== null);

  return (
    <div className="flex h-full min-h-0 flex-col">
      <PageHeader
        crumbs={[
          { label: "Exams", href: "/exams" },
          { label: "Term reports", href: "/exams/reports" },
        ]}
        title={`${set.school_class.name} · ${set.term.name}`}
        status={<StatusPill tone={REPORT_STATUS_TONE[set.status]}>{REPORT_STATUS_LABELS[set.status]}</StatusPill>}
        actions={
          <div className="flex flex-wrap items-center gap-2">
            <GhostButton
              onClick={() => void pdf("class", () => reportSetPdf(id))}
              disabled={pdfBusy !== null || set.reports.length === 0}
              title={set.reports.length === 0 ? "There are no students on these reports" : undefined}
            >
              <FileText className="size-3.5" aria-hidden="true" />
              {pdfBusy === "class" ? "Preparing…" : "Class PDF"}
            </GhostButton>
            {(canFillClassTeacher || canFillHead) && (
              <DropdownMenu>
                <DropdownMenuTrigger asChild>
                  <button
                    type="button"
                    disabled={fill.isPending}
                    className="flex h-8 items-center gap-1.5 rounded-md bg-muted px-3 text-sm font-medium text-foreground hover:bg-muted/70 disabled:opacity-50"
                  >
                    {fill.isPending ? "Filling…" : "Fill comments"}
                    <ChevronDown className="size-3.5" aria-hidden="true" />
                  </button>
                </DropdownMenuTrigger>
                <DropdownMenuContent align="end">
                  {canFillClassTeacher && (
                    <>
                      <DropdownMenuItem onSelect={() => fill.mutate({ kind: "class_teacher", overwrite: false })}>
                        Class teacher: empty ones
                      </DropdownMenuItem>
                      <DropdownMenuItem onSelect={() => fill.mutate({ kind: "class_teacher", overwrite: true })}>
                        Class teacher: replace existing too
                      </DropdownMenuItem>
                    </>
                  )}
                  {canFillClassTeacher && canFillHead && <DropdownMenuSeparator />}
                  {canFillHead && (
                    <>
                      <DropdownMenuItem onSelect={() => fill.mutate({ kind: "head", overwrite: false })}>
                        Head teacher: empty ones
                      </DropdownMenuItem>
                      <DropdownMenuItem onSelect={() => fill.mutate({ kind: "head", overwrite: true })}>
                        Head teacher: replace existing too
                      </DropdownMenuItem>
                    </>
                  )}
                </DropdownMenuContent>
              </DropdownMenu>
            )}
            {published && set.can_publish && set.emails_enabled && (
              <GhostButton onClick={() => email.mutate()} disabled={email.isPending}>
                <Mail className="size-3.5" aria-hidden="true" />
                {email.isPending ? "Sending…" : "Email report cards"}
              </GhostButton>
            )}
            {published && set.can_publish && (
              <GhostButton onClick={() => setReopenOpen(true)}>Reopen</GhostButton>
            )}
            {draft && set.can_publish && (
              <PrimaryButton
                onClick={() => {
                  publish.reset();
                  setPublishOpen(true);
                }}
                disabled={problems.length > 0}
                title={publishTitle}
              >
                Publish
              </PrimaryButton>
            )}
          </div>
        }
      />

      <div className="min-h-0 flex-1 overflow-y-auto">
        <div className="flex flex-wrap gap-x-5 gap-y-1 border-b border-border px-6 py-3 text-sm text-muted-foreground">
          <span>{set.academic_year.name}</span>
          <span>Class teacher: {set.class_teacher?.name ?? "—"}</span>
          <span>{inClass.length} student{inClass.length === 1 ? "" : "s"}</span>
          {set.next_term_begins && <span>Next term begins {formatDate(set.next_term_begins)}</span>}
          {published && set.published_at && (
            <span>
              Published by {set.published_by?.name ?? "someone"} on {formatDateTime(set.published_at)}
            </span>
          )}
          {set.is_last_term && <span>Last term of the year: report cards show the promotion outcome.</span>}
        </div>

        {banner && (
          <div role="alert" className="mx-6 mt-4 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
            {banner}
          </div>
        )}
        {draft && problems.length > 0 && (
          <div
            role="status"
            data-testid="publish-problems"
            className="mx-6 mt-4 rounded-lg border border-amber-500/30 bg-amber-500/5 px-4 py-3 text-sm text-amber-800 dark:text-amber-300"
          >
            <p className="font-medium">Before these reports can be published:</p>
            <ul className="mt-1 list-disc space-y-0.5 pl-5">
              {problems.map((p) => (
                <li key={p}>{p}</li>
              ))}
            </ul>
          </div>
        )}
        {published && (
          <p className="mx-6 mt-4 text-sm text-muted-foreground">
            The figures are frozen as published and the class&apos;s scores for {set.term.name} are locked.
            {set.can_publish ? " Reopen to change them." : ""}
          </p>
        )}
        {draft && !set.emails_enabled && set.can_publish && (
          <p className="mx-6 mt-4 text-xs text-muted-foreground">
            Report cards are not emailed to guardians: the &quot;Report cards to guardians&quot; email is
            switched off in Settings → Technical → Email Configuration.
          </p>
        )}

        <div className="overflow-x-auto px-6 py-4">
          <ListTable
            minWidth="min-w-[1000px]"
            head={
              <>
                <Th>Student no.</Th>
                <Th>Name</Th>
                <Th align="right">Total</Th>
                <Th align="right">Average</Th>
                <Th align="right">Position</Th>
                {showAggregate && <Th align="right">Aggregate</Th>}
                <Th>Conduct</Th>
                <Th>Class teacher&apos;s comment</Th>
                <Th>Head&apos;s comment</Th>
                <Th>
                  <span className="sr-only">Actions</span>
                </Th>
              </>
            }
          >
            {set.reports.map((r) => (
              <Tr key={r.id} className={cn(!r.in_class && "text-muted-foreground")} data-testid={`report-${r.id}`}>
                <Td className="font-mono text-xs">{r.student_number}</Td>
                <Td className="max-w-[14rem]">
                  <span className="block truncate font-medium" title={r.student.name}>
                    {r.student.name}
                  </span>
                  {!r.in_class && <span className="text-xs">No longer in the class</span>}
                  {r.emailed_at && (
                    <span className="block text-xs text-muted-foreground" title={formatDateTime(r.emailed_at)}>
                      Emailed {formatDate(r.emailed_at)}
                    </span>
                  )}
                </Td>
                <Td align="right" className="tabular-nums">{formatMark(r.total)}</Td>
                <Td align="right" className="tabular-nums font-medium">{formatMark(r.average)}</Td>
                <Td align="right" className="tabular-nums">{ordinal(r.position)}</Td>
                {showAggregate && (
                  <Td align="right" className="tabular-nums">{r.aggregate ?? "—"}</Td>
                )}
                <Td className="max-w-[8rem] truncate" title={r.conduct ?? undefined}>
                  {r.conduct ?? <span className="text-muted-foreground">—</span>}
                </Td>
                <Td className="max-w-[16rem] truncate" title={r.class_teacher_comment ?? undefined}>
                  {r.class_teacher_comment ?? <span className="text-muted-foreground">—</span>}
                </Td>
                <Td className="max-w-[14rem] truncate" title={r.head_comment ?? undefined}>
                  {r.head_comment ?? <span className="text-muted-foreground">—</span>}
                </Td>
                <Td align="right" className="whitespace-nowrap">
                  <button
                    type="button"
                    aria-label={`Report card PDF for ${r.student.name}`}
                    title="Report card PDF"
                    disabled={pdfBusy !== null}
                    onClick={() => void pdf(r.id, () => studentReportPdf(id, r.id))}
                    className="rounded p-1 text-muted-foreground hover:bg-muted hover:text-foreground disabled:opacity-50"
                  >
                    <FileText className="size-4" aria-hidden="true" />
                  </button>
                  <button
                    type="button"
                    aria-label={`${draft && (set.can_edit_comments || set.can_edit_head_comment) ? "Edit" : "View"} the report of ${r.student.name}`}
                    title={draft && (set.can_edit_comments || set.can_edit_head_comment) ? "Edit report" : "View report"}
                    onClick={() => setEditing(r)}
                    className="rounded p-1 text-muted-foreground hover:bg-muted hover:text-foreground"
                  >
                    <Pencil className="size-4" aria-hidden="true" />
                  </button>
                </Td>
              </Tr>
            ))}
            {set.reports.length === 0 && (
              <Tr>
                <Td colSpan={showAggregate ? 10 : 9} align="center">
                  <span className="text-muted-foreground">
                    There are no students in {set.school_class.name} this term.
                  </span>
                </Td>
              </Tr>
            )}
          </ListTable>
        </div>

        <div className="border-t border-border px-6 py-5">
          <Chatter resModel={REPORT_SET_RES_MODEL} resId={set.id} />
        </div>
      </div>

      {editing && (
        <StudentReportDialog
          reportSet={set}
          report={editing}
          onClose={() => setEditing(null)}
          onSaved={(row) => {
            setEditing(null);
            queryClient.setQueryData<ReportSet>(queryKeys.exams.reportSets.detail(id), (prev) =>
              prev ? { ...prev, reports: prev.reports.map((x) => (x.id === row.id ? row : x)) } : prev,
            );
            refresh();
          }}
        />
      )}
      <ConfirmDialog
        open={publishOpen}
        title={`Publish ${set.school_class.name}'s term reports?`}
        message={
          <>
            The results of {inClass.length} student{inClass.length === 1 ? "" : "s"}{" "}are frozen as they stand,
            and the class&apos;s scores for {set.term.name} are locked until the reports are reopened.
            {set.emails_enabled && " Each student's report card is emailed to their guardians."}
          </>
        }
        confirmLabel="Publish"
        destructive={false}
        pending={publish.isPending}
        error={publish.error ?? undefined}
        onConfirm={() => publish.mutate()}
        onCancel={() => setPublishOpen(false)}
      />
      {reopenOpen && (
        <ReopenDialog
          reportSet={set}
          onClose={() => setReopenOpen(false)}
          onReopened={(next) => {
            setReopenOpen(false);
            refresh(next);
            toast("Reopened");
          }}
        />
      )}
    </div>
  );
}

export function ReportSetPage() {
  return (
    <PermissionGate appId="exams" action="read" fallback={<AccessDenied />}>
      <ReportSetInner />
    </PermissionGate>
  );
}
