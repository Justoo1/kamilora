"use client";

/**
 * The score sheets kept on this device (`/offline/scores`): the downloaded
 * sheets of the bundle's term, with how many changes for each are saved on
 * the device and not sent yet, and in what state. Read from the device only;
 * search, sort and page live in the URL and work on the downloaded list.
 */

import Link from "next/link";
import { useMemo } from "react";

import {
  EmptyState,
  FilterInput,
  ListPage,
  ListTable,
  Pager,
  SortableTh,
  StatusPill,
  Td,
  Tr,
} from "@/components/erp";
import { useSettings } from "@/context/settings-context";
import { EXM_LIMITS, type Sheet } from "@/lib/exams";
import { nextSort, sortRows, type SortDir } from "@/lib/list-sort";
import {
  NEEDS_ATTENTION,
  OUTBOX_STATE_LABELS,
  scoresEntryId,
  type OutboxState,
} from "@/lib/offline/outbox";
import { useOfflineBundle } from "@/lib/offline/use-bundle";
import { useOfflineState } from "@/lib/offline/use-offline";
import { useUrlFilters } from "@/lib/use-url-filters";

import { useQueuedCounts } from "./use-queued-counts";

const PAGE_SIZE = 50;
const FILTER_DEFAULTS = { q: "", sort: "", dir: "asc" as SortDir, page: 1 };

export function sheetHref(classSubjectId: string, termId: string): string {
  return `/offline/scores/sheet?cs=${encodeURIComponent(classSubjectId)}&term=${encodeURIComponent(termId)}`;
}

interface Row {
  key: string;
  href: string;
  subject: string;
  className: string;
  teacher: string | null;
  assessments: number;
  students: number;
  waiting: number;
  state: OutboxState | null;
  editable: boolean;
  locked: boolean;
  reason: string | null;
}

function readOnlyReason(sheet: Sheet): string | null {
  if (sheet.can_edit && !sheet.locked) return null;
  return (
    sheet.read_only_reason ??
    (sheet.locked
      ? `Term reports for ${sheet.school_class.name} are published.`
      : "You can view these scores but not change them.")
  );
}

const ACCESSORS: Record<string, (row: Row) => string | number | null> = {
  subject: (r) => r.subject,
  class: (r) => r.className,
  assessments: (r) => r.assessments,
  students: (r) => r.students,
  waiting: (r) => r.waiting,
  state: (r) => (r.state ? OUTBOX_STATE_LABELS[r.state] : null),
};

export function ScoreSheetList() {
  const { filters, setFilters } = useUrlFilters(FILTER_DEFAULTS);
  const { formatDateTime } = useSettings();
  const offline = useOfflineState();
  const { data: bundle, loading, error } = useOfflineBundle("exams");
  const counts = useQueuedCounts(offline.outbox);

  const summaries = useMemo(
    () => new Map(offline.outbox.filter((e) => e.kind === "scores").map((e) => [e.id, e])),
    [offline.outbox],
  );

  const rows = useMemo<Row[]>(
    () =>
      (bundle?.sheets ?? []).map((sheet) => {
        const id = scoresEntryId(sheet.class_subject_id, sheet.term.id);
        const summary = summaries.get(id);
        const reason = readOnlyReason(sheet);
        return {
          key: id,
          href: sheetHref(sheet.class_subject_id, sheet.term.id),
          subject: sheet.subject.name,
          className: sheet.school_class.name,
          teacher: sheet.teacher?.name ?? null,
          assessments: sheet.assessments.length,
          students: sheet.students.filter((s) => s.in_class).length,
          waiting: summary ? (counts[id] ?? 0) : 0,
          state: summary?.state ?? null,
          editable: reason === null,
          locked: sheet.locked,
          reason,
        };
      }),
    [bundle, summaries, counts],
  );

  const q = filters.q.trim().toLowerCase();
  const matched = useMemo(() => {
    const found = q
      ? rows.filter((r) =>
          [r.subject, r.className, r.teacher ?? ""].some((text) => text.toLowerCase().includes(q)),
        )
      : rows;
    // Stable default order: class, then subject.
    const byDefault = sortRows(sortRows(found, { sort: "subject", dir: "asc" }, ACCESSORS), { sort: "class", dir: "asc" }, ACCESSORS);
    return filters.sort ? sortRows(byDefault, filters, ACCESSORS) : byDefault;
  }, [rows, q, filters]);

  const pages = Math.max(1, Math.ceil(matched.length / PAGE_SIZE));
  const page = Math.min(Math.max(1, filters.page), pages);
  const shown = matched.slice((page - 1) * PAGE_SIZE, page * PAGE_SIZE);
  const sortState = { sort: filters.sort, dir: filters.dir };
  const onSort = (field: string) => setFilters({ ...nextSort(sortState, field), page: 1 });

  const waitingTotal = rows.filter((r) => r.state !== null).length;
  const queuedElsewhere = [...summaries.values()].filter(
    (e) => !rows.some((r) => r.key === e.id),
  ).length;

  const body = () => {
    if (loading)
      return (
        <div className="flex justify-center py-16">
          <span
            className="size-6 animate-spin rounded-full border-2 border-primary/30 border-t-primary"
            aria-label="Loading"
          />
        </div>
      );
    if (error)
      return (
        <div role="alert" className="m-6 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
          {error}
        </div>
      );
    if (!bundle)
      return (
        <EmptyState
          title="No score sheets are kept on this device"
          hint={
            offline.profile?.downloadedAt ? (
              <>
                Your sign-in has no Exams access, so no score sheets were downloaded. If you have been
                given access since, download again on the{" "}
                <Link href="/offline" className="text-primary underline-offset-2 hover:underline">
                  Offline home
                </Link>{" "}
                while you&apos;re connected.
              </>
            ) : (
              <>
                Nothing has been downloaded yet. Download on the{" "}
                <Link href="/offline" className="text-primary underline-offset-2 hover:underline">
                  Offline home
                </Link>{" "}
                while you&apos;re connected.
              </>
            )
          }
        />
      );
    if (!bundle.term)
      return (
        <EmptyState
          title="No term is running"
          hint="Score sheets are downloaded for the current term. Between terms there are none to enter."
        />
      );
    if (rows.length === 0)
      return (
        <EmptyState
          title={`Nothing for you to score in ${bundle.term.name}`}
          hint="No class subject of this term was downloaded for you. Subjects you teach appear here once they are on the timetable and you download again."
        />
      );
    if (matched.length === 0)
      return <EmptyState title={`No score sheets match “${filters.q.trim()}”`} hint="Try another subject, class or teacher." />;
    return (
      <ListTable
        minWidth="min-w-[720px]"
        head={
          <>
            <SortableTh field="subject" state={sortState} onSort={onSort}>
              Subject
            </SortableTh>
            <SortableTh field="class" state={sortState} onSort={onSort}>
              Class
            </SortableTh>
            <SortableTh field="assessments" state={sortState} onSort={onSort} align="right">
              Assessments
            </SortableTh>
            <SortableTh field="students" state={sortState} onSort={onSort} align="right">
              Students
            </SortableTh>
            <SortableTh field="waiting" state={sortState} onSort={onSort} align="right">
              Not sent
            </SortableTh>
            <SortableTh field="state" state={sortState} onSort={onSort}>
              Sync
            </SortableTh>
          </>
        }
      >
        {shown.map((r) => (
          <Tr key={r.key} data-testid={`sheet-${r.key}`}>
            <Td className="max-w-[18rem]">
              <div className="flex min-w-0 items-center gap-2">
                <Link
                  href={r.href}
                  className="truncate font-medium text-foreground underline-offset-2 hover:underline"
                  title={r.subject}
                >
                  {r.subject}
                </Link>
                {r.locked ? (
                  <StatusPill tone="warn">Locked</StatusPill>
                ) : !r.editable ? (
                  <StatusPill>View only</StatusPill>
                ) : null}
              </div>
              {r.reason && (
                <span className="block truncate text-xs text-muted-foreground" title={r.reason}>
                  {r.reason}
                </span>
              )}
            </Td>
            <Td className="max-w-[14rem]">
              <span className="block truncate" title={r.className}>
                {r.className}
              </span>
              {r.teacher && (
                <span className="block truncate text-xs text-muted-foreground" title={r.teacher}>
                  {r.teacher}
                </span>
              )}
            </Td>
            <Td align="right" className="tabular-nums">
              {r.assessments}
            </Td>
            <Td align="right" className="tabular-nums">
              {r.students}
            </Td>
            <Td align="right" className="tabular-nums">
              {r.waiting}
            </Td>
            <Td>
              {r.state ? (
                <StatusPill tone={NEEDS_ATTENTION.has(r.state) ? "warn" : "info"}>
                  {OUTBOX_STATE_LABELS[r.state]}
                </StatusPill>
              ) : (
                <span className="text-[13px] text-muted-foreground">Nothing waiting</span>
              )}
            </Td>
          </Tr>
        ))}
      </ListTable>
    );
  };

  return (
    <ListPage
      title="Score sheets"
      crumbs={[{ label: "Offline", href: "/offline" }]}
      status={bundle?.term ? <StatusPill tone="info">{bundle.term.name}</StatusPill> : undefined}
      scrollKey={page}
      filters={
        <>
          <FilterInput
            type="search"
            aria-label="Search score sheets"
            placeholder="Search subject, class…"
            maxLength={EXM_LIMITS.search}
            value={filters.q}
            onChange={(e) => setFilters({ q: e.target.value, page: 1 })}
          />
          {bundle && (
            <span className="text-[13px] text-muted-foreground">
              Downloaded {formatDateTime(bundle.generated_at)}
              {waitingTotal > 0 && ` · ${waitingTotal} sheet${waitingTotal === 1 ? "" : "s"} with changes not sent`}
            </span>
          )}
          {queuedElsewhere > 0 && (
            <span className="text-[13px] text-muted-foreground">
              {queuedElsewhere} other sheet{queuedElsewhere === 1 ? " has" : "s have"} changes waiting: see the{" "}
              <Link href="/offline" className="text-primary underline-offset-2 hover:underline">
                Offline home
              </Link>
              .
            </span>
          )}
        </>
      }
      footer={
        bundle && rows.length > 0 ? (
          <Pager
            page={page}
            pages={pages}
            size={PAGE_SIZE}
            total={matched.length}
            onPage={(p) => setFilters({ page: p })}
            noun="score sheets"
          />
        ) : undefined
      }
    >
      {body()}
    </ListPage>
  );
}
