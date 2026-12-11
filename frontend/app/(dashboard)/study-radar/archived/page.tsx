"use client";

/**
 * Archived Studies: every study in the terminal "completed" state (labelled
 * "Archived" throughout the UI — `STATE_LABELS.completed`). Reached via
 * `archive_study` on the study detail page; this list is where a mistakenly
 * archived or no-longer-needed record gets removed for good.
 *
 * Delete is all-or-nothing and asks for a reason (CLAUDE.md: a destructive
 * GLP-adjacent action needs one, recorded on the study's own Chatter thread
 * before it disappears) — never `window.prompt`, a real Modal form instead.
 */

import { useMemo, useState } from "react";
import Link from "next/link";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertCircle, Archive, Loader2, Trash2 } from "lucide-react";
import { AccessDenied } from "@/components/shared/AccessDenied";
import { Modal } from "@/components/shared/Modal";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { Pager } from "@/components/erp";
import { queryKeys } from "@/lib/query-keys";
import { useUrlFilters } from "@/lib/use-url-filters";
import { toast } from "@/lib/toast";
import {
  bulkDeleteStudies,
  deleteStudy,
  fetchStudies,
  STATE_LABELS,
  STATE_STYLES,
  type StudyListItem,
} from "@/lib/study-radar";

function messageFor(err: unknown): string {
  if (err instanceof Error) return err.message;
  return "Something went wrong. Please try again.";
}

const PAGE_SIZES = [25, 50, 100];

const FILTER_DEFAULTS = {
  q: "",
  page: 1,
};

function DeleteDialog({
  ids,
  onClose,
  onDeleted,
}: {
  /** The study id(s) this confirmation applies to — one row, or the whole
   *  selection. `null` means closed. */
  ids: string[] | null;
  onClose: () => void;
  onDeleted: () => void;
}) {
  const [reason, setReason] = useState("");
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<string | null>(null);

  if (!ids) return null;
  const count = ids.length;

  async function submit() {
    if (!reason.trim()) {
      setError("A reason is required.");
      return;
    }
    setPending(true);
    setError(null);
    try {
      if (count === 1) {
        await deleteStudy(ids![0], reason.trim());
      } else {
        await bulkDeleteStudies(ids!, reason.trim());
      }
      toast(count === 1 ? "Study deleted" : `${count} studies deleted`);
      setReason("");
      onDeleted();
    } catch (err) {
      setError(messageFor(err));
    } finally {
      setPending(false);
    }
  }

  return (
    <Modal
      open
      onClose={() => { setReason(""); setError(null); onClose(); }}
      title={count === 1 ? "Delete study" : `Delete ${count} studies`}
      maxWidth="max-w-md"
    >
      <div className="space-y-4">
        <p className="text-sm text-muted-foreground">
          This permanently deletes {count === 1 ? "this study" : `these ${count} studies`}.
          Its activity history is kept, but the record itself cannot be recovered.
          A study with an accounting invoice still linked to it can&apos;t be deleted —
          cancel or archive it instead, or unlink/delete the invoice first.
          {count > 1 && " If any of them no longer exist, has stock issued to it, or still has an invoice linked, none are deleted."}
        </p>
        <div className="space-y-1.5">
          <label className="text-xs font-medium text-foreground">Reason</label>
          <textarea
            value={reason}
            onChange={(e) => { setReason(e.target.value); if (error) setError(null); }}
            maxLength={2000}
            rows={3}
            autoFocus
            className="w-full rounded-md border border-input bg-background px-3 py-2 text-sm text-foreground focus:outline-none focus:ring-2 focus:ring-ring"
            placeholder="Why is this being deleted?"
          />
        </div>
        {error && (
          <div className="flex items-start gap-2 rounded-md border border-destructive/40 bg-destructive/10 p-3 text-sm text-destructive">
            <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" />
            <span>{error}</span>
          </div>
        )}
        <div className="flex justify-end gap-2 pt-2">
          <button
            type="button"
            onClick={onClose}
            disabled={pending}
            className="rounded-lg border border-border px-3 py-1.5 text-xs font-medium hover:bg-muted/50 disabled:opacity-50 transition-colors"
          >
            Cancel
          </button>
          <button
            type="button"
            onClick={() => void submit()}
            disabled={pending}
            className="flex items-center gap-1.5 rounded-lg bg-destructive px-3 py-1.5 text-xs font-medium text-destructive-foreground hover:bg-destructive/90 disabled:opacity-60 transition-colors"
          >
            {pending && <Loader2 className="size-3.5 animate-spin" />}
            {pending ? "Working…" : "Delete"}
          </button>
        </div>
      </div>
    </Modal>
  );
}

function ArchivedStudiesContent() {
  const qc = useQueryClient();
  const { filters, setFilters, reset, isFiltered } = useUrlFilters(FILTER_DEFAULTS);
  const [size, setSize] = useState(PAGE_SIZES[0]);
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [deleteTarget, setDeleteTarget] = useState<string[] | null>(null);

  const params = { state: "completed" as const, include_archived: true, q: filters.q || undefined };

  const { data: studies = [], isLoading, isError, error } = useQuery({
    queryKey: queryKeys.studyRadar.studies.list(params),
    queryFn: () => fetchStudies(params),
  });

  const total = studies.length;
  const pages = Math.max(1, Math.ceil(total / size));
  const page = Math.min(filters.page, pages);
  const pageRows = useMemo(
    () => studies.slice((page - 1) * size, page * size),
    [studies, page, size],
  );

  function resetSelection() {
    setSelected(new Set());
  }

  const allOnPageSelected = pageRows.length > 0 && pageRows.every((s) => selected.has(s.id));

  function toggleAll() {
    setSelected(allOnPageSelected ? new Set() : new Set(pageRows.map((s) => s.id)));
  }

  function toggleOne(id: string) {
    setSelected((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  }

  function afterDelete() {
    setDeleteTarget(null);
    resetSelection();
    qc.invalidateQueries({ queryKey: queryKeys.studyRadar.studies.all() });
  }

  return (
    <div className="flex h-full flex-col overflow-auto">
      <div className="mx-auto flex w-full max-w-5xl flex-col gap-5 p-6">
        <div className="flex items-start justify-between gap-4">
          <div>
            <h1 className="text-2xl font-bold tracking-tight text-foreground">Archived Studies</h1>
            <p className="text-sm text-muted-foreground">Studies that have been archived</p>
          </div>
          {!isLoading && (
            <span className="shrink-0 text-sm font-medium text-muted-foreground">
              {total.toLocaleString()} {total === 1 ? "study" : "studies"}
            </span>
          )}
        </div>

        <div className="flex flex-wrap items-center gap-3">
          <input
            type="search"
            value={filters.q}
            onChange={(e) => { setFilters({ q: e.target.value, page: 1 }); }}
            placeholder="Search study number or title…"
            maxLength={200}
            className="h-9 w-64 rounded-md border border-input bg-background px-3 text-sm text-foreground placeholder:text-muted-foreground focus:outline-none focus:ring-2 focus:ring-ring"
          />
          {isFiltered && (
            <button
              onClick={() => { reset(); resetSelection(); }}
              className="text-xs text-muted-foreground hover:text-foreground"
            >
              Clear
            </button>
          )}
          {selected.size > 0 && (
            <PermissionGate appId="study_radar" action="delete">
              <button
                onClick={() => setDeleteTarget([...selected])}
                className="ml-auto flex items-center gap-1.5 rounded-lg border border-destructive/40 px-3 py-1.5 text-xs font-medium text-destructive hover:bg-destructive/5 transition-colors"
              >
                <Trash2 className="size-3.5" />
                Delete ({selected.size})
              </button>
            </PermissionGate>
          )}
        </div>

        {isError && (
          <div className="flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
            <AlertCircle className="size-4 shrink-0" />
            {messageFor(error)}
          </div>
        )}

        <div className="rounded-xl border border-border bg-card overflow-hidden">
          <table className="w-full text-sm">
            <thead>
              <tr className="border-b border-border bg-muted/30">
                <th className="w-8 px-4 py-2.5">
                  <input
                    type="checkbox"
                    aria-label="Select all"
                    checked={allOnPageSelected}
                    onChange={toggleAll}
                  />
                </th>
                {["Study #", "Title", "State", "GLP", ""].map((col) => (
                  <th
                    key={col}
                    className="px-4 py-2.5 text-left text-xs font-medium text-muted-foreground uppercase tracking-wide"
                  >
                    {col}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {isLoading ? (
                Array.from({ length: 5 }).map((_, i) => (
                  <tr key={i} className="animate-pulse border-b border-border">
                    {Array.from({ length: 5 }).map((__, j) => (
                      <td key={j} className="px-4 py-3"><div className="h-3 w-full rounded bg-muted" /></td>
                    ))}
                  </tr>
                ))
              ) : pageRows.length === 0 ? (
                <tr>
                  <td colSpan={5} className="px-4 py-16 text-center">
                    <div className="flex flex-col items-center gap-2">
                      <Archive className="size-10 text-muted-foreground/30" />
                      <p className="text-sm text-muted-foreground">
                        {isFiltered ? "No archived studies match this search." : "No archived studies."}
                      </p>
                    </div>
                  </td>
                </tr>
              ) : (
                pageRows.map((study: StudyListItem) => {
                  const style = STATE_STYLES[study.state];
                  return (
                    <tr key={study.id} className="border-b border-border last:border-0">
                      <td className="px-4 py-3">
                        <input
                          type="checkbox"
                          aria-label={`Select ${study.study_number ?? study.title}`}
                          checked={selected.has(study.id)}
                          onChange={() => toggleOne(study.id)}
                        />
                      </td>
                      <td className="px-4 py-3 font-mono text-xs text-primary font-semibold whitespace-nowrap">
                        {study.study_number ?? <span className="text-muted-foreground font-sans font-normal">—</span>}
                      </td>
                      <td className="max-w-80 truncate px-4 py-3" title={study.title}>
                        <Link
                          href={`/study-radar/studies/${study.id}`}
                          className="text-foreground hover:text-primary hover:underline"
                        >
                          {study.title}
                        </Link>
                      </td>
                      <td className="px-4 py-3">
                        <span className={`inline-flex items-center rounded-full px-2 py-0.5 text-xs font-medium ${style.badge}`}>
                          {STATE_LABELS[study.state]}
                        </span>
                      </td>
                      <td className="px-4 py-3 text-xs text-muted-foreground">
                        {study.is_glp ? "GLP" : "Non GLP"}
                      </td>
                      <td className="px-4 py-3 text-right">
                        <PermissionGate appId="study_radar" action="delete">
                          <button
                            onClick={() => setDeleteTarget([study.id])}
                            title={`Delete ${study.study_number ?? study.title}`}
                            aria-label={`Delete ${study.study_number ?? study.title}`}
                            className="rounded-md p-1.5 text-muted-foreground hover:bg-destructive/10 hover:text-destructive transition-colors"
                          >
                            <Trash2 className="size-3.5" />
                          </button>
                        </PermissionGate>
                      </td>
                    </tr>
                  );
                })
              )}
            </tbody>
          </table>
        </div>

        {!isLoading && total > 0 && (
          <Pager
            page={page}
            pages={pages}
            size={size}
            total={total}
            onPage={(next) => setFilters({ page: next })}
            sizes={PAGE_SIZES}
            onSize={(next) => { setSize(next); setFilters({ page: 1 }); }}
            noun="studies"
          />
        )}
      </div>

      <DeleteDialog
        ids={deleteTarget}
        onClose={() => setDeleteTarget(null)}
        onDeleted={afterDelete}
      />
    </div>
  );
}

export default function ArchivedStudiesPage() {
  return (
    <PermissionGate appId="study_radar" action="read" fallback={<AccessDenied />}>
      <ArchivedStudiesContent />
    </PermissionGate>
  );
}
