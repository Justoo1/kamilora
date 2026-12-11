"use client";

/**
 * Reports: queue one, watch it run, download what it produced.
 *
 * The legacy reports were built inside the request. The Master Study Schedule
 * timed out often enough that people stopped running it — which is also why
 * nobody noticed it had been broken for months. Here a run is a row first, so a
 * failure is visible with its reason rather than being a blank screen.
 *
 * The as-of date is a required field rather than a defaulted one, and the form
 * says why: without it the same report can disagree with itself across a period
 * end, which is exactly when finance runs these.
 */

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  AlertCircle,
  Download,
  FileSpreadsheet,
  Play,
  RotateCcw,
  Trash2,
} from "lucide-react";
import { Modal } from "@/components/shared/Modal";
import { ConfirmDialog } from "@/components/shared/ConfirmDialog";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { ApiError } from "@/lib/api-client";
import { queryKeys } from "@/lib/query-keys";
import {
  REPORT_EXTRA_PARAMS,
  REPORT_LABELS,
  deleteReportRun,
  downloadReportArtifact,
  executeReportRun,
  fetchReportRuns,
  fetchStudies,
  queueReportRun,
  type ReportRun,
  type ReportType,
} from "@/lib/study-radar";
import { useAppPermissions } from "@/lib/use-app-permissions";
import { cn } from "@/lib/utils";

function messageFor(err: unknown): string {
  if (err instanceof ApiError) return err.message;
  if (err instanceof Error) return err.message;
  return "Something went wrong. Please try again.";
}

function today(): string {
  return new Date().toISOString().slice(0, 10);
}

const STATUS_STYLES: Record<ReportRun["status"], string> = {
  pending: "bg-muted text-muted-foreground border-border",
  running: "bg-sky-500/10 text-sky-700 dark:text-sky-400 border-sky-500/30",
  succeeded:
    "bg-emerald-500/10 text-emerald-700 dark:text-emerald-400 border-emerald-500/30",
  failed: "bg-destructive/10 text-destructive border-destructive/30",
};

const REPORT_TYPES = Object.keys(REPORT_LABELS) as ReportType[];

function RequestDialog({
  pending,
  error,
  onCancel,
  onSubmit,
}: {
  pending: boolean;
  error: unknown;
  onCancel: () => void;
  onSubmit: (data: {
    report_type: ReportType;
    params: Record<string, unknown>;
    run_now: boolean;
  }) => void;
}) {
  const [reportType, setReportType] = useState<ReportType>(
    "wip_deferred_revenue",
  );
  const [asOf, setAsOf] = useState(today());
  const [windowStart, setWindowStart] = useState(today());
  const [windowEnd, setWindowEnd] = useState(today());
  const [archivedOnly, setArchivedOnly] = useState(false);
  const [studyId, setStudyId] = useState("");
  const [runNow, setRunNow] = useState(false);

  const needs = REPORT_EXTRA_PARAMS[reportType];

  // Only fetched when a report actually needs a study, so the picker does not
  // pull the whole study list on every visit.
  const { data: studies = [] } = useQuery({
    queryKey: queryKeys.studyRadar.studies.list({ forReport: true }),
    queryFn: () => fetchStudies({}),
    enabled: needs.includes("study"),
  });

  const ready = asOf !== "" && (!needs.includes("study") || studyId !== "");

  return (
    <Modal open onClose={onCancel} title="Run a report" maxWidth="max-w-lg">
      <form
        className="space-y-4"
        onSubmit={(e) => {
          e.preventDefault();
          if (!ready || pending) return;
          const params: Record<string, unknown> = { as_of_date: asOf };
          if (needs.includes("window")) {
            params.window_start = windowStart;
            params.window_end = windowEnd;
          }
          if (needs.includes("archived_only")) params.archived_only = archivedOnly;
          if (needs.includes("study")) params.study_id = studyId;
          onSubmit({ report_type: reportType, params, run_now: runNow });
        }}
      >
        <div className="space-y-1.5">
          <label
            htmlFor="sr-report-type"
            className="text-xs font-medium text-muted-foreground"
          >
            Report <span className="text-destructive">*</span>
          </label>
          <select
            id="sr-report-type"
            value={reportType}
            onChange={(e) => setReportType(e.target.value as ReportType)}
            className="h-9 w-full rounded-md border border-border bg-background px-2 text-sm"
          >
            {REPORT_TYPES.map((type) => (
              <option key={type} value={type}>
                {REPORT_LABELS[type]}
              </option>
            ))}
          </select>
        </div>

        <div className="space-y-1.5">
          <label
            htmlFor="sr-report-asof"
            className="text-xs font-medium text-muted-foreground"
          >
            As of <span className="text-destructive">*</span>
          </label>
          <Input
            id="sr-report-asof"
            type="date"
            value={asOf}
            onChange={(e) => setAsOf(e.target.value)}
            className="h-9"
          />
          <p className="text-xs text-muted-foreground">
            Recorded with the result. Every figure is computed as of this date,
            so the same report run twice gives the same answer — including after
            a period end.
          </p>
        </div>

        {needs.includes("window") && (
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <div className="space-y-1.5">
              <label
                htmlFor="sr-report-from"
                className="text-xs font-medium text-muted-foreground"
              >
                Window start
              </label>
              <Input
                id="sr-report-from"
                type="date"
                value={windowStart}
                onChange={(e) => setWindowStart(e.target.value)}
                className="h-9"
              />
            </div>
            <div className="space-y-1.5">
              <label
                htmlFor="sr-report-to"
                className="text-xs font-medium text-muted-foreground"
              >
                Window end
              </label>
              <Input
                id="sr-report-to"
                type="date"
                value={windowEnd}
                onChange={(e) => setWindowEnd(e.target.value)}
                className="h-9"
              />
            </div>
          </div>
        )}

        {needs.includes("study") && (
          <div className="space-y-1.5">
            <label
              htmlFor="sr-report-study"
              className="text-xs font-medium text-muted-foreground"
            >
              Study <span className="text-destructive">*</span>
            </label>
            <select
              id="sr-report-study"
              value={studyId}
              onChange={(e) => setStudyId(e.target.value)}
              className="h-9 w-full rounded-md border border-border bg-background px-2 text-sm"
            >
              <option value="">Choose…</option>
              {studies.map((study) => (
                <option key={study.id} value={study.id}>
                  {study.study_number ?? "Unnumbered"} — {study.title}
                </option>
              ))}
            </select>
          </div>
        )}

        {needs.includes("archived_only") && (
          <label className="flex items-start gap-2 text-sm">
            <input
              type="checkbox"
              checked={archivedOnly}
              onChange={(e) => setArchivedOnly(e.target.checked)}
              className="mt-0.5"
            />
            <span className="text-muted-foreground">
              Archived studies only. The same report with a different filter, not
              a separate one.
            </span>
          </label>
        )}

        <label className="flex items-start gap-2 text-sm">
          <input
            type="checkbox"
            checked={runNow}
            onChange={(e) => setRunNow(e.target.checked)}
            className="mt-0.5"
          />
          <span className="text-muted-foreground">
            Run it now instead of queueing. Holds this page until it finishes —
            fine for a small report, less so for the whole schedule.
          </span>
        </label>

        {error != null && (
          <div className="flex items-start gap-2 rounded-md border border-destructive/40 bg-destructive/10 p-3 text-sm text-destructive">
            <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" />
            <span>{messageFor(error)}</span>
          </div>
        )}

        <div className="flex justify-end gap-2 pt-2">
          <Button
            type="button"
            variant="outline"
            onClick={onCancel}
            disabled={pending}
          >
            Cancel
          </Button>
          <Button type="submit" disabled={!ready || pending}>
            {pending ? "Working…" : runNow ? "Run now" : "Queue it"}
          </Button>
        </div>
      </form>
    </Modal>
  );
}

export default function ReportsPage() {
  const queryClient = useQueryClient();
  const permissions = useAppPermissions("study_radar");
  const [requesting, setRequesting] = useState(false);
  const [banner, setBanner] = useState<string | null>(null);
  const [deleteTarget, setDeleteTarget] = useState<ReportRun | null>(null);

  const { data: runs = [], isLoading } = useQuery({
    queryKey: queryKeys.studyRadar.reportRuns({}),
    queryFn: () => fetchReportRuns({ limit: 50 }),
    // A queued run finishes on a worker, so the list has to notice on its own.
    // Polls only while something is actually in flight.
    refetchInterval: (query) =>
      (query.state.data ?? []).some(
        (r: ReportRun) => r.status === "pending" || r.status === "running",
      )
        ? 4000
        : false,
  });

  function invalidate() {
    queryClient.invalidateQueries({
      queryKey: queryKeys.studyRadar.reportRuns({}),
    });
  }

  const queue = useMutation({
    mutationFn: queueReportRun,
    onSuccess: (run) => {
      setRequesting(false);
      setBanner(
        run.status === "succeeded"
          ? `${REPORT_LABELS[run.report_type]} finished — ${run.row_count} row(s).`
          : `${REPORT_LABELS[run.report_type]} queued.`,
      );
      invalidate();
    },
  });

  const rerun = useMutation({
    mutationFn: executeReportRun,
    onSuccess: invalidate,
    onError: (err) => setBanner(messageFor(err)),
  });

  const remove = useMutation({
    mutationFn: deleteReportRun,
    onSuccess: () => {
      setDeleteTarget(null);
      invalidate();
    },
    onError: (err) => setBanner(messageFor(err)),
  });

  const download = useMutation({
    mutationFn: async (run: ReportRun) => {
      const blob = await downloadReportArtifact(run.id);
      // An anchor carries no bearer token, so the file is fetched through the
      // API client and handed to the browser from memory.
      const url = URL.createObjectURL(blob);
      const anchor = document.createElement("a");
      anchor.href = url;
      anchor.download = run.output_filename ?? `${run.report_type}.xlsx`;
      anchor.click();
      URL.revokeObjectURL(url);
    },
    onError: (err) => setBanner(messageFor(err)),
  });

  const canManage = permissions.has("manage_report_runs");

  return (
    <PermissionGate
      appId="study_radar"
      action="run_reports"
      fallback={
        <div className="p-8 text-center text-sm text-muted-foreground">
          Reports are restricted.
        </div>
      }
    >
      <div className="flex flex-1 flex-col gap-4 p-6">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <h1 className="text-lg font-semibold text-foreground">Reports</h1>
            <p className="mt-0.5 text-sm text-muted-foreground">
              Every run is kept with what it was asked for and what it produced,
              so a failure is visible rather than silent.
            </p>
          </div>
          <Button size="sm" onClick={() => setRequesting(true)}>
            <Play className="mr-1.5 h-3.5 w-3.5" />
            Run a report
          </Button>
        </div>

        {banner && (
          <div className="flex items-start justify-between gap-3 rounded-md border border-border bg-muted/40 px-3 py-2 text-sm text-muted-foreground">
            <span>{banner}</span>
            <button
              type="button"
              onClick={() => setBanner(null)}
              className="text-xs underline"
            >
              Dismiss
            </button>
          </div>
        )}

        {isLoading ? (
          <p className="text-sm text-muted-foreground">Loading runs…</p>
        ) : runs.length === 0 ? (
          <div className="flex flex-col items-center justify-center gap-1 py-20 text-center">
            <FileSpreadsheet className="mb-1 h-6 w-6 text-muted-foreground" />
            <p className="text-sm text-foreground">No reports have been run</p>
            <p className="text-xs text-muted-foreground">
              Runs are kept here with their as-of date, so two can be compared.
            </p>
          </div>
        ) : (
          <div className="overflow-x-auto rounded-md border border-border">
            <table className="w-full">
              <thead className="bg-muted/40">
                <tr className="border-b border-border">
                  {["Report", "As of", "Requested", "Rows", "State", ""].map(
                    (h, i) => (
                      <th
                        key={h || `spacer-${i}`}
                        scope="col"
                        className="px-3 py-2 text-left text-xs font-semibold text-muted-foreground"
                      >
                        {h}
                      </th>
                    ),
                  )}
                </tr>
              </thead>
              <tbody>
                {runs.map((run) => (
                  <tr
                    key={run.id}
                    className="border-b border-border align-top last:border-0"
                  >
                    <td className="px-3 py-2 text-sm text-foreground">
                      {REPORT_LABELS[run.report_type]}
                      {run.error_message && (
                        <span className="mt-1 block max-w-md text-xs text-destructive">
                          {run.error_message}
                        </span>
                      )}
                    </td>
                    <td className="px-3 py-2 text-sm text-muted-foreground whitespace-nowrap">
                      {String(run.params.as_of_date ?? "—")}
                    </td>
                    <td className="px-3 py-2 text-sm text-muted-foreground whitespace-nowrap">
                      {new Date(run.requested_at).toLocaleString()}
                    </td>
                    <td className="px-3 py-2 text-sm tabular-nums text-muted-foreground">
                      {run.row_count ?? "—"}
                    </td>
                    <td className="px-3 py-2">
                      <span
                        className={cn(
                          "inline-flex rounded-full border px-2 py-0.5 text-xs font-medium",
                          STATUS_STYLES[run.status],
                        )}
                      >
                        {run.status}
                      </span>
                    </td>
                    <td className="px-3 py-2">
                      <div className="flex flex-wrap justify-end gap-1.5">
                        {run.has_artifact && (
                          <Button
                            size="sm"
                            variant="ghost"
                            disabled={download.isPending}
                            onClick={() => download.mutate(run)}
                          >
                            <Download className="mr-1 h-3 w-3" />
                            Download
                          </Button>
                        )}
                        {canManage && run.status === "failed" && (
                          <Button
                            size="sm"
                            variant="ghost"
                            disabled={rerun.isPending}
                            onClick={() => rerun.mutate(run.id)}
                          >
                            <RotateCcw className="mr-1 h-3 w-3" />
                            Retry
                          </Button>
                        )}
                        {canManage && (
                          <Button
                            size="sm"
                            variant="ghost"
                            disabled={remove.isPending}
                            onClick={() => setDeleteTarget(run)}
                          >
                            <Trash2 className="h-3 w-3 text-destructive" />
                            <span className="sr-only">Delete run</span>
                          </Button>
                        )}
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}

        {requesting && (
          <RequestDialog
            pending={queue.isPending}
            error={queue.error}
            onCancel={() => {
              queue.reset();
              setRequesting(false);
            }}
            onSubmit={(data) => queue.mutate(data)}
          />
        )}

        <ConfirmDialog
          open={deleteTarget != null}
          title="Delete report run"
          message="Delete this run and the revenue snapshots it filed? The next comparison will read a different prior run."
          confirmLabel="Delete"
          pending={remove.isPending}
          error={remove.error}
          onCancel={() => {
            remove.reset();
            setDeleteTarget(null);
          }}
          onConfirm={() => deleteTarget && remove.mutate(deleteTarget.id)}
        />
      </div>
    </PermissionGate>
  );
}
