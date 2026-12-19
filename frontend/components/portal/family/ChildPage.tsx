"use client";

/**
 * One child's school record for their family: overview, attendance, report
 * cards, fees (primary guardian only), the timetable and published exam
 * timetables (their own papers only). The tab is in the
 * URL, so a link can open on it. Sections the school hasn't switched on
 * (apps not installed) aren't offered.
 */

import { useState } from "react";
import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useQuery } from "@tanstack/react-query";
import { FileText, Pin } from "lucide-react";

import { RecordNotFound } from "@/components/shared/RecordNotFound";
import { useSettings } from "@/context/settings-context";
import { formErrorFrom } from "@/lib/api-errors";
import { formatRate } from "@/lib/attendance";
import { BILL_STATE_LABELS, formatMoney, type BillState } from "@/lib/fees";
import { apiClient } from "@/lib/api-client";
import { openPdf } from "@/components/exams/files";
import {
  ATTENDANCE_LABELS,
  WEEKDAY_LABELS,
  billPdfPath,
  fetchChildAttendance,
  fetchChildExams,
  fetchChildFees,
  fetchChildReports,
  fetchChildTimetable,
  fetchOverview,
  receiptPdfPath,
  reportCardPdfPath,
  statementPdfPath,
  type AttendanceStatus,
  type Child,
  type ChildAttendance,
  type PortalMe,
} from "@/lib/portal";
import { queryKeys } from "@/lib/query-keys";
import { toast } from "@/lib/toast";
import { useUrlFilters } from "@/lib/use-url-filters";
import { cn } from "@/lib/utils";

import { PayOnlineDialog } from "./PayOnline";
import { usePortalMe } from "./PortalShell";
import { StudentPhoto } from "@/components/school/StudentPhoto";

type Tab = "overview" | "attendance" | "reports" | "fees" | "timetable" | "exams";
const TAB_LABELS: Record<Tab, string> = {
  overview: "Overview",
  attendance: "Attendance",
  reports: "Report cards",
  fees: "Fees",
  timetable: "Timetable",
  exams: "Exams",
};

function tabsFor(me: PortalMe, child: Child): Tab[] {
  const tabs: Tab[] = ["overview"];
  if (me.sections.attendance) tabs.push("attendance");
  if (me.sections.reports) tabs.push("reports");
  if (me.sections.fees && child.sees_fees) tabs.push("fees");
  if (me.sections.timetable) tabs.push("timetable");
  if (me.sections.exams) tabs.push("exams");
  return tabs;
}

// ── Small pieces ──────────────────────────────────────────────────────────────

function Card({ title, children, className }: { title?: string; children: React.ReactNode; className?: string }) {
  return (
    <section className={cn("rounded-xl border border-border bg-card p-4", className)}>
      {title && <h3 className="mb-2 text-[13px] font-medium text-muted-foreground">{title}</h3>}
      {children}
    </section>
  );
}

function Loading() {
  return <p className="text-sm text-muted-foreground">Loading…</p>;
}

function Failed({ error, what }: { error: unknown; what: string }) {
  return (
    <p role="alert" className="text-sm text-destructive">
      {formErrorFrom(error, `Couldn't load ${what}.`)}
    </p>
  );
}

const MARK_TONE: Record<AttendanceStatus, string> = {
  present: "text-emerald-600 dark:text-emerald-400",
  late: "text-amber-700 dark:text-amber-400",
  absent: "text-destructive",
  excused: "text-blue-600 dark:text-blue-400",
  none: "text-muted-foreground",
};

/** Opens a PDF in a new tab; a failure is told, not swallowed. */
function PdfButton({ path, label, className }: { path: string; label: string; className?: string }) {
  const [busy, setBusy] = useState(false);
  return (
    <button
      type="button"
      disabled={busy}
      onClick={async () => {
        setBusy(true);
        try {
          await openPdf(() => apiClient.getBlob(path));
        } catch (err) {
          toast(formErrorFrom(err, "Couldn't open the PDF.") ?? "Couldn't open the PDF.", "error");
        } finally {
          setBusy(false);
        }
      }}
      className={cn(
        "inline-flex items-center gap-1.5 rounded-md border border-border px-2.5 py-1 text-[13px] text-foreground hover:bg-muted disabled:opacity-60",
        className,
      )}
    >
      <FileText className="size-3.5" aria-hidden="true" />
      {busy ? "Opening…" : label}
    </button>
  );
}

// ── Overview ──────────────────────────────────────────────────────────────────

function Overview({ child, me }: { child: Child; me: PortalMe }) {
  const { formatDate } = useSettings();
  const { data, error, isLoading } = useQuery({
    queryKey: queryKeys.portal.family.overview(child.id),
    queryFn: () => fetchOverview(child.id),
  });
  if (isLoading) return <Loading />;
  if (error || !data) return <Failed error={error} what="the overview" />;

  return (
    <div className="grid gap-3 sm:grid-cols-2">
      {me.sections.attendance && (
        <Card title="Today">
          {data.today ? (
            <>
              <p className={cn("text-lg font-semibold", MARK_TONE[data.today.status as AttendanceStatus])}>
                {data.today.closure
                  ? `No school: ${data.today.closure}`
                  : ATTENDANCE_LABELS[data.today.status as AttendanceStatus] ?? data.today.status}
                {data.today.status === "late" && data.today.minutes_late ? ` (${data.today.minutes_late} min)` : ""}
              </p>
              <p className="text-xs text-muted-foreground">{formatDate(data.today.date)}</p>
            </>
          ) : (
            <p className="text-sm text-muted-foreground">No school today.</p>
          )}
        </Card>
      )}

      {data.fees && (
        <Card title="Fees">
          <p className="text-lg font-semibold text-foreground">{formatMoney(data.fees.balance, data.fees.currency)}</p>
          <p className="text-xs text-muted-foreground">
            {data.fees.overdue > 0
              ? `${formatMoney(data.fees.overdue, data.fees.currency)} overdue`
              : data.fees.balance > 0
                ? "Nothing overdue"
                : "Nothing owed"}
          </p>
          {data.fees.pay_online && data.fees.balance > 0 && (
            <Link
              href={`/portal/students/${child.id}?tab=fees&pay=1`}
              className="mt-2 inline-flex h-8 items-center rounded-md bg-primary px-3 text-[13px] font-medium text-primary-foreground hover:opacity-90"
            >
              Pay online
            </Link>
          )}
        </Card>
      )}

      {me.sections.reports && (
        <Card title="Latest report card">
          {data.latest_report ? (
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="min-w-0">
                <p className="truncate font-medium text-foreground">
                  {data.latest_report.term} {data.latest_report.academic_year}
                </p>
                <p className="text-xs text-muted-foreground">
                  {[data.latest_report.average && `Average ${data.latest_report.average}`, data.latest_report.position]
                    .filter(Boolean)
                    .join(" · ") || data.latest_report.class_name}
                </p>
              </div>
              <PdfButton path={reportCardPdfPath(child.id, data.latest_report.id)} label="Open" />
            </div>
          ) : (
            <p className="text-sm text-muted-foreground">No report card published yet.</p>
          )}
        </Card>
      )}

      <Card title="This term">
        {data.current_term ? (
          <p className="text-sm text-foreground">
            {data.current_term.name}: {formatDate(data.current_term.start_date)} to {formatDate(data.current_term.end_date)}
          </p>
        ) : (
          <p className="text-sm text-muted-foreground">No term in session.</p>
        )}
        {data.next_closure && (
          <p className="mt-1 text-xs text-muted-foreground">
            Next break: {data.next_closure.name}, {formatDate(data.next_closure.start_date)}
            {data.next_closure.end_date !== data.next_closure.start_date
              ? ` to ${formatDate(data.next_closure.end_date)}`
              : ""}
          </p>
        )}
      </Card>

      {data.announcements.length > 0 && (
        <Card title="Announcements" className="sm:col-span-2">
          <ul className="divide-y divide-border">
            {data.announcements.map((a) => (
              <li key={a.id} className="py-2 first:pt-0 last:pb-0">
                <Link href={`/portal/announcements/${a.id}`} className="block hover:text-primary">
                  <span className="flex items-center gap-1.5 font-medium">
                    {a.pinned && <Pin className="size-3.5 shrink-0 text-primary" aria-label="Pinned" />}
                    <span className="truncate">{a.title}</span>
                  </span>
                  <span className="line-clamp-2 text-[13px] text-muted-foreground">{a.excerpt}</span>
                </Link>
              </li>
            ))}
          </ul>
        </Card>
      )}
    </div>
  );
}

// ── Attendance ────────────────────────────────────────────────────────────────

function Attendance({ child }: { child: Child }) {
  const { formatDate } = useSettings();
  const { data, error, isLoading } = useQuery({
    queryKey: queryKeys.portal.family.attendance(child.id),
    queryFn: () => fetchChildAttendance(child.id),
  });
  if (isLoading) return <Loading />;
  if (error || !data) return <Failed error={error} what="attendance" />;
  if (!data.academic_year) return <p className="text-sm text-muted-foreground">No school year is running.</p>;

  const counts = [
    ["Present", data.counts.present],
    ["Late", data.counts.late],
    ["Absent", data.counts.absent],
    ["Excused", data.counts.excused],
  ] as const;
  const termName = new Map(data.terms.map((t) => [t.id, t.name]));

  return (
    <div className="space-y-4">
      <Card title={`${data.academic_year} so far`}>
        {data.rate === null ? (
          <p className="text-sm text-muted-foreground">No school days have been marked yet.</p>
        ) : (
          <>
            <p className="text-2xl font-semibold text-foreground">{formatRate(data.rate)}</p>
            <p className="text-xs text-muted-foreground">of school days attended (present or late)</p>
          </>
        )}
        <dl className="mt-3 grid grid-cols-4 gap-2 text-center">
          {counts.map(([label, n]) => (
            <div key={label} className="rounded-md bg-muted/50 px-1 py-2">
              <dt className="text-[11px] text-muted-foreground">{label}</dt>
              <dd className="text-base font-semibold tabular-nums text-foreground">{n}</dd>
            </div>
          ))}
        </dl>
      </Card>

      {data.terms.length > 1 && (
        <Card title="By term">
          <ul className="divide-y divide-border text-sm">
            {data.terms.map((t) => (
              <li key={t.id} className="flex items-center justify-between py-1.5">
                <span>{t.name}</span>
                <span className="tabular-nums text-muted-foreground">
                  {t.rate === null
                    ? "Not marked yet"
                    : `${formatRate(t.rate)} · ${t.counts.absent} absent · ${t.counts.late} late`}
                </span>
              </li>
            ))}
          </ul>
        </Card>
      )}

      <Card title="Days not marked present">
        {data.days.length === 0 ? (
          <p className="text-sm text-muted-foreground">None this year.</p>
        ) : (
          <ul className="divide-y divide-border text-sm">
            {data.days.map((d) => (
              <li key={d.date} className="flex flex-wrap items-baseline justify-between gap-x-3 py-1.5">
                <span>
                  {formatDate(d.date)}
                  {d.term_id && termName.get(d.term_id) ? (
                    <span className="text-xs text-muted-foreground"> · {termName.get(d.term_id)}</span>
                  ) : null}
                </span>
                <span className={cn("font-medium", MARK_TONE[d.status as AttendanceStatus])}>
                  {ATTENDANCE_LABELS[d.status as AttendanceStatus] ?? d.status}
                  {d.status === "late" && d.minutes_late ? ` (${d.minutes_late} min)` : ""}
                </span>
                {d.reason && <span className="w-full text-xs text-muted-foreground">{d.reason}</span>}
              </li>
            ))}
          </ul>
        )}
      </Card>

      {data.lessons_in_use && <LessonsMissed data={data} formatDate={formatDate} />}
    </div>
  );
}

/** This term's lessons, when the school takes a register at each lesson: per
 *  subject how many were missed of those marked, then each lesson not marked
 *  present (newest first). */
function LessonsMissed({
  data,
  formatDate,
}: {
  data: ChildAttendance;
  formatDate: (iso: string) => string;
}) {
  const subjects = data.lesson_subjects ?? [];
  const missed = data.missed_lessons ?? [];
  return (
    <Card title={data.lessons_term ? `Lessons missed this term · ${data.lessons_term}` : "Lessons missed this term"}>
      {subjects.length === 0 ? (
        <p className="text-sm text-muted-foreground">No lessons have been marked this term yet.</p>
      ) : (
        <>
          <ul className="divide-y divide-border text-sm" aria-label="Lessons by subject">
            {subjects.map((s) => (
              <li key={s.subject} className="flex items-center justify-between gap-3 py-1.5">
                <span className="min-w-0 truncate" title={s.subject}>
                  {s.subject}
                </span>
                <span className="shrink-0 tabular-nums text-muted-foreground">
                  <span className={cn(s.missed > 0 && "font-medium text-destructive")}>{s.missed}</span>
                  {` of ${s.marked} missed`}
                  {s.late > 0 ? ` · ${s.late} late` : ""}
                </span>
              </li>
            ))}
          </ul>
          <h4 className="mb-1 mt-4 text-[13px] font-medium text-muted-foreground">Lessons not attended</h4>
          {missed.length === 0 ? (
            <p className="text-sm text-muted-foreground">None this term.</p>
          ) : (
            <ul className="divide-y divide-border text-sm" aria-label="Lessons not attended">
              {missed.map((m) => (
                <li
                  key={`${m.date}-${m.start_time}-${m.subject}`}
                  className="flex flex-wrap items-baseline justify-between gap-x-3 py-1.5"
                >
                  <span className="min-w-0">
                    {formatDate(m.date)}
                    <span className="text-xs text-muted-foreground">
                      {` · ${m.subject} · ${m.period} (${m.start_time.slice(0, 5)})`}
                    </span>
                  </span>
                  <span className={cn("font-medium", MARK_TONE[m.status])}>
                    {ATTENDANCE_LABELS[m.status] ?? m.status}
                    {m.status === "late" && m.minutes_late ? ` (${m.minutes_late} min)` : ""}
                  </span>
                  {m.reason && <span className="w-full text-xs text-muted-foreground">{m.reason}</span>}
                </li>
              ))}
            </ul>
          )}
        </>
      )}
    </Card>
  );
}

// ── Report cards ──────────────────────────────────────────────────────────────

function Reports({ child }: { child: Child }) {
  const { formatDate } = useSettings();
  const { data, error, isLoading } = useQuery({
    queryKey: queryKeys.portal.family.reports(child.id),
    queryFn: () => fetchChildReports(child.id),
  });
  if (isLoading) return <Loading />;
  if (error || !data) return <Failed error={error} what="report cards" />;
  if (data.length === 0) return <p className="text-sm text-muted-foreground">No report card has been published yet.</p>;

  return (
    <ul className="space-y-2">
      {data.map((r) => (
        <li key={r.id} className="flex flex-wrap items-center gap-3 rounded-xl border border-border bg-card p-4">
          <div className="min-w-0 flex-1">
            <p className="truncate font-medium text-foreground">
              {r.term} {r.academic_year}
            </p>
            <p className="text-xs text-muted-foreground">
              {[r.class_name, r.average && `Average ${r.average}`, r.position].filter(Boolean).join(" · ")}
              {r.published_at ? ` · Published ${formatDate(r.published_at)}` : ""}
            </p>
          </div>
          <PdfButton path={reportCardPdfPath(child.id, r.id)} label="Open report card" />
        </li>
      ))}
    </ul>
  );
}

// ── Fees ──────────────────────────────────────────────────────────────────────

function Fees({ child, payOpen, setPayOpen }: { child: Child; payOpen: boolean; setPayOpen: (open: boolean) => void }) {
  const { formatDate } = useSettings();
  const { data, error, isLoading } = useQuery({
    queryKey: queryKeys.portal.family.fees(child.id),
    queryFn: () => fetchChildFees(child.id),
  });
  if (isLoading) return <Loading />;
  if (error || !data) return <Failed error={error} what="fees" />;
  const m = (n: number) => formatMoney(n, data.currency);

  return (
    <div className="space-y-4">
      <Card>
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <p className="text-[13px] text-muted-foreground">Balance</p>
            <p className="text-2xl font-semibold text-foreground">{m(data.balance)}</p>
            {data.overdue > 0 && <p className="text-[13px] font-medium text-destructive">{m(data.overdue)} overdue</p>}
          </div>
          <div className="flex flex-wrap items-center gap-2">
            {data.pay_online && data.balance > 0 && (
              <button
                type="button"
                onClick={() => setPayOpen(true)}
                className="h-8 rounded-md bg-primary px-3 text-[13px] font-medium text-primary-foreground hover:opacity-90"
              >
                Pay online
              </button>
            )}
            <PdfButton path={statementPdfPath(child.id)} label="Statement" />
          </div>
        </div>
        {data.credit_held > 0 && (
          <p className="mt-3 rounded-md bg-muted px-3 py-2 text-[13px] text-muted-foreground">
            {m(data.credit_held)} you paid online is held by the school, not on a bill yet. The school will apply it to a
            bill or refund it.
          </p>
        )}
        <dl className="mt-3 grid grid-cols-2 gap-2 text-sm">
          <div>
            <dt className="text-xs text-muted-foreground">Billed</dt>
            <dd className="tabular-nums">{m(data.billed)}</dd>
          </div>
          <div>
            <dt className="text-xs text-muted-foreground">Paid</dt>
            <dd className="tabular-nums">{m(data.paid)}</dd>
          </div>
        </dl>
      </Card>

      <Card title="Bills">
        {data.bills.length === 0 ? (
          <p className="text-sm text-muted-foreground">No bills yet.</p>
        ) : (
          <ul className="divide-y divide-border">
            {data.bills.map((b) => (
              <li key={b.id} className="flex flex-wrap items-center gap-x-3 gap-y-1 py-2.5">
                <div className="min-w-0 flex-1">
                  <p className="truncate text-sm font-medium text-foreground" title={b.description}>
                    {b.description}
                  </p>
                  <p className="text-xs text-muted-foreground">
                    {b.number}
                    {b.due_date ? ` · Due ${formatDate(b.due_date)}` : ""}
                    {" · "}
                    <span className={b.overdue ? "font-medium text-destructive" : undefined}>
                      {b.overdue ? "Overdue" : (BILL_STATE_LABELS[b.status as BillState] ?? b.status)}
                    </span>
                  </p>
                </div>
                <div className="text-right text-sm tabular-nums">
                  <p className="font-medium">{m(b.balance)}</p>
                  <p className="text-xs text-muted-foreground">of {m(b.total)}</p>
                </div>
                <PdfButton path={billPdfPath(child.id, b.id)} label="Bill" />
              </li>
            ))}
          </ul>
        )}
      </Card>

      <Card title="Receipts">
        {data.receipts.length === 0 ? (
          <p className="text-sm text-muted-foreground">No payments recorded yet.</p>
        ) : (
          <ul className="divide-y divide-border">
            {data.receipts.map((r) => (
              <li key={r.id} className="flex flex-wrap items-center gap-x-3 gap-y-1 py-2.5">
                <div className="min-w-0 flex-1">
                  <p className={cn("text-sm font-medium", r.voided && "text-muted-foreground line-through")}>{r.number}</p>
                  <p className="text-xs text-muted-foreground">
                    {formatDate(r.date)}
                    {r.method ? ` · ${r.method}` : ""}
                    {r.voided ? " · Voided" : ""}
                  </p>
                </div>
                <p className="text-sm font-medium tabular-nums">{m(r.amount)}</p>
                {!r.voided && <PdfButton path={receiptPdfPath(child.id, r.id)} label="Receipt" />}
              </li>
            ))}
          </ul>
        )}
      </Card>
      {payOpen && <PayOnlineDialog studentId={child.id} childName={child.first_name} onClose={() => setPayOpen(false)} />}
    </div>
  );
}

// ── Timetable ─────────────────────────────────────────────────────────────────

function Timetable({ child }: { child: Child }) {
  const { data, error, isLoading } = useQuery({
    queryKey: queryKeys.portal.family.timetable(child.id),
    queryFn: () => fetchChildTimetable(child.id),
  });
  if (isLoading) return <Loading />;
  if (error || !data) return <Failed error={error} what="the timetable" />;
  if (data.note) return <p className="text-sm text-muted-foreground">{data.note}</p>;

  const cell = new Map(data.cells.map((c) => [`${c.weekday}:${c.period_id}`, c]));

  return (
    <div className="space-y-3">
      <p className="text-[13px] text-muted-foreground">
        {[data.class_name, data.term].filter(Boolean).join(" · ")}
      </p>
      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
        {data.weekdays.map((day) => (
          <Card key={day} title={WEEKDAY_LABELS[day]}>
            <ul className="space-y-1.5 text-sm">
              {data.periods.map((p) => {
                const c = cell.get(`${day}:${p.id}`);
                return (
                  <li key={p.id} className="flex gap-3">
                    <span className="w-24 shrink-0 tabular-nums text-xs leading-5 text-muted-foreground">
                      {p.start_time.slice(0, 5)}–{p.end_time.slice(0, 5)}
                    </span>
                    {p.is_break ? (
                      <span className="text-muted-foreground">{p.name}</span>
                    ) : c ? (
                      <span className="min-w-0">
                        <span className="block truncate font-medium" title={c.subject}>
                          {c.subject}
                        </span>
                        {(c.teacher || c.room) && (
                          <span
                            className="block truncate text-xs text-muted-foreground"
                            title={[c.teacher, c.room].filter(Boolean).join(" · ")}
                          >
                            {[c.teacher, c.room].filter(Boolean).join(" · ")}
                          </span>
                        )}
                      </span>
                    ) : (
                      <span className="text-muted-foreground">—</span>
                    )}
                  </li>
                );
              })}
            </ul>
          </Card>
        ))}
      </div>
    </div>
  );
}

// ── Exams ─────────────────────────────────────────────────────────────────────

const EXAM_DAY = new Intl.DateTimeFormat("en-GB", { weekday: "long", timeZone: "UTC" });

function Exams({ child }: { child: Child }) {
  const { formatDate } = useSettings();
  const { data, error, isLoading } = useQuery({
    queryKey: queryKeys.portal.family.exams(child.id),
    queryFn: () => fetchChildExams(child.id),
  });
  if (isLoading) return <Loading />;
  if (error || !data) return <Failed error={error} what="the exam timetables" />;
  if (data.length === 0) {
    return <p className="text-sm text-muted-foreground">No exam timetable has been published for {child.first_name} yet.</p>;
  }

  // The latest first: the one coming up is what a family opens this for.
  return (
    <div className="space-y-4">
      {[...data].reverse().map((tt) => {
        const days = new Map<string, typeof tt.sittings>();
        for (const s of tt.sittings) days.set(s.date, [...(days.get(s.date) ?? []), s]);
        return (
          <Card key={tt.id} className="space-y-3">
            <div>
              <h3 className="text-sm font-semibold">{tt.name}</h3>
              <p className="text-[13px] text-muted-foreground">
                {tt.term} · {formatDate(tt.start_date)} to {formatDate(tt.end_date)}
              </p>
            </div>
            <div className="space-y-3">
              {[...days.entries()].map(([day, sittings]) => (
                <div key={day}>
                  <p className="text-[13px] font-medium">
                    {EXAM_DAY.format(new Date(`${day}T00:00:00Z`))} {formatDate(day)}
                  </p>
                  <ul className="mt-1 space-y-1 text-sm">
                    {sittings.map((s, i) => (
                      <li key={`${s.start_time}-${i}`} className="flex gap-3">
                        <span className="w-24 shrink-0 tabular-nums text-xs leading-5 text-muted-foreground">
                          {s.start_time}–{s.end_time}
                        </span>
                        <span className="min-w-0">
                          <span className="block truncate font-medium">
                            {s.subject}
                            {s.paper ? ` ${s.paper}` : ""}
                          </span>
                          {s.room && <span className="block truncate text-xs text-muted-foreground">{s.room}</span>}
                        </span>
                      </li>
                    ))}
                  </ul>
                </div>
              ))}
            </div>
          </Card>
        );
      })}
    </div>
  );
}

// ── The page ──────────────────────────────────────────────────────────────────

export function ChildPage() {
  const { id } = useParams<{ id: string }>();
  const router = useRouter();
  const { data: me } = usePortalMe();
  const { filters, setFilters } = useUrlFilters({ tab: "overview", pay: "" });

  if (!me) return null;
  const child = me.children.find((c) => c.id === id);
  if (!child) return <RecordNotFound listHref="/portal" listLabel="Home" what="student" />;

  const tabs = tabsFor(me, child);
  const tab: Tab = (tabs as string[]).includes(filters.tab) ? (filters.tab as Tab) : "overview";
  const detail = [child.class_name, child.academic_year, child.student_number].filter(Boolean).join(" · ");

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div className="flex min-w-0 items-center gap-3">
          {child.photo_version && (
            <StudentPhoto
              studentId={child.id}
              name={child.name}
              version={child.photo_version}
              source="portal"
              size="md"
            />
          )}
          <div className="min-w-0">
            <h1 className="truncate text-xl font-semibold text-foreground" title={child.name}>
              {child.name}
            </h1>
            <p className="text-[13px] text-muted-foreground">{detail}</p>
          </div>
        </div>
        {me.children.length > 1 && (
          <label className="flex items-center gap-2 text-[13px] text-muted-foreground">
            <span>Child</span>
            <select
              value={child.id}
              onChange={(e) => router.push(`/portal/students/${e.target.value}?tab=${tab}`)}
              className="h-8 rounded-md border border-border bg-card px-2 text-[13px] text-foreground"
            >
              {me.children.map((c) => (
                <option key={c.id} value={c.id}>
                  {c.name}
                </option>
              ))}
            </select>
          </label>
        )}
      </div>

      <div role="tablist" aria-label="Sections" className="-mx-1 flex gap-1 overflow-x-auto px-1">
        {tabs.map((t) => (
          <button
            key={t}
            type="button"
            role="tab"
            aria-selected={tab === t}
            onClick={() => setFilters({ tab: t })}
            className={cn(
              "shrink-0 rounded-md px-3 py-1.5 text-[13px] transition-colors",
              tab === t ? "bg-primary text-primary-foreground" : "bg-muted text-foreground hover:bg-muted/70",
            )}
          >
            {TAB_LABELS[t]}
          </button>
        ))}
      </div>

      <div role="tabpanel">
        {tab === "overview" && <Overview child={child} me={me} />}
        {tab === "attendance" && <Attendance child={child} />}
        {tab === "reports" && <Reports child={child} />}
        {tab === "fees" && (
          <Fees
            child={child}
            payOpen={filters.pay === "1"}
            setPayOpen={(open) => setFilters({ pay: open ? "1" : "" })}
          />
        )}
        {tab === "timetable" && <Timetable child={child} />}
        {tab === "exams" && <Exams child={child} />}
      </div>
    </div>
  );
}

