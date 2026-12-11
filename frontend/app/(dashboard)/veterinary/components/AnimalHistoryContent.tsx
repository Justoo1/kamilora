"use client";

import { useMemo, useState } from "react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { CartesianGrid, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";

import {
  AlertCircle,
  ClipboardList,
  ClipboardPlus,
  Download,
  FileClock,
  HeartPulse,
  Loader2,
  Pill,
  Plus,
  ScanSearch,
  Scale,
  Stethoscope,
  type LucideIcon,
} from "lucide-react";

import { ANIMAL_PAGER_SCOPE, fetchAnimalHistory, fetchAnimalHistoryPdf, type TimelineEntry } from "@/lib/veterinary";
import { isNotFound } from "@/lib/api-errors";
import { queryKeys } from "@/lib/query-keys";
import { useAppPermissions } from "@/lib/use-app-permissions";

import { AccessDenied } from "@/components/shared/AccessDenied";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { RecordNotFound } from "@/components/shared/RecordNotFound";
import { RecordPager } from "@/components/shared/RecordPager";

import { cn } from "@/lib/utils";

import { AnimalRecords } from "./AnimalRecords";
import { EndpointScoreDialog } from "./EndpointScoreDialog";
import { AnimalCard, EmptyHint, SectionCard, messageFor, useVetDates } from "./ui";

const KIND: Record<TimelineEntry["kind"], { icon: LucideIcon; tone: string; label: string }> = {
  case_opened: { icon: ClipboardList, tone: "bg-blue-500/10 text-blue-600", label: "Cases" },
  case_closed: { icon: ClipboardList, tone: "bg-emerald-500/10 text-emerald-600", label: "Cases" },
  exam: { icon: Stethoscope, tone: "bg-teal-500/10 text-teal-600", label: "Exams" },
  treatment: { icon: Pill, tone: "bg-violet-500/10 text-violet-600", label: "Treatments" },
  treatment_stopped: { icon: Pill, tone: "bg-muted text-muted-foreground", label: "Treatments" },
  observation: { icon: ScanSearch, tone: "bg-amber-500/10 text-amber-600", label: "Reports" },
  weight: { icon: Scale, tone: "bg-muted text-muted-foreground", label: "Weights" },
  endpoint: { icon: HeartPulse, tone: "bg-rose-500/10 text-rose-600", label: "Endpoints" },
  // The animal's health records, from body temperature to dental: one line
  // each here, the full row under Records (user feedback, 2026-11-19).
  record: { icon: ClipboardPlus, tone: "bg-sky-500/10 text-sky-600", label: "Records" },
};

const FILTERS = ["All", "Cases", "Exams", "Treatments", "Records", "Reports", "Endpoints", "Weights"] as const;

function HistoryInner({ id }: { id: string }) {
  const qc = useQueryClient();
  const [filter, setFilter] = useState<(typeof FILTERS)[number]>("All");
  const [scoring, setScoring] = useState(false);
  // ?records=vaccinations opens straight on that record type: the link the
  // animal's page in Test System Management gives.
  const wantedRecords = useSearchParams().get("records");
  // Records first: entering an animal's records is what this page is mostly
  // for (user feedback, 2026-11-24); the timeline is a tab away.
  const [view, setView] = useState<"timeline" | "records">("records");
  // The Records table to open on: the link's, or the timeline line pressed.
  const [recordsPath, setRecordsPath] = useState(wantedRecords ?? undefined);
  const key = queryKeys.veterinary.animals.history(id);
  const { data, isLoading, error } = useQuery({
    queryKey: key,
    queryFn: () => fetchAnimalHistory(id),
    retry: (count, err) => !isNotFound(err) && count < 2,
  });
  const { formatDate, formatDateTime } = useVetDates();
  const canOpenTestSystem = useAppPermissions("test_management").canRead;

  const pdf = useMutation({
    mutationFn: () => fetchAnimalHistoryPdf(id),
    onSuccess: (blob) => {
      const url = URL.createObjectURL(blob);
      window.open(url, "_blank", "noopener");
      setTimeout(() => URL.revokeObjectURL(url), 60_000);
    },
  });

  const entries = useMemo(
    () => (data?.timeline ?? []).filter((e) => filter === "All" || KIND[e.kind].label === filter),
    [data, filter],
  );
  const weights = useMemo(
    () => (data?.animal.weights ?? []).map((w) => ({ d: formatDate(w.weighed_on), g: Number(w.grams) })),
    [data, formatDate],
  );

  if (isLoading) return <div className="m-6 h-48 animate-pulse rounded-xl bg-muted/40" />;
  if (isNotFound(error)) return <RecordNotFound listHref="/veterinary/animals" listLabel="Animals" what="animal" />;
  if (error || !data)
    return (
      <div className="m-6 flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
        <AlertCircle className="size-4" /> {error ? messageFor(error) : "Animal not found."}
      </div>
    );

  const a = data.animal;
  return (
    <div className="flex h-full flex-col">
      <div className="flex shrink-0 flex-wrap items-center justify-between gap-3 border-b border-border bg-card/50 px-5 py-3.5">
        <div className="min-w-0">
          <p className="text-[11px] text-muted-foreground">
            <Link href="/veterinary" className="hover:underline">Veterinary Care</Link> /{" "}
            <Link href="/veterinary/animals" className="hover:underline">Animals</Link>
          </p>
          <h1 className="truncate text-base font-semibold leading-tight text-foreground" title={a.name}>
            {/* The ID leads back to the animal's page in Test System Management. */}
            {canOpenTestSystem ? (
              <Link href={`/tests/test-systems/${a.id}`} className="hover:text-primary hover:underline">{a.name}</Link>
            ) : (
              a.name
            )}
          </h1>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <button type="button" onClick={() => pdf.mutate()} disabled={pdf.isPending}
            className="flex items-center gap-1.5 rounded-lg border border-border px-3 py-1.5 text-xs font-medium hover:bg-muted/50 disabled:opacity-60">
            {pdf.isPending ? <Loader2 className="size-3.5 animate-spin" /> : <Download className="size-3.5" />} Clinical history PDF
          </button>
          <PermissionGate appId="veterinary" action="record">
            <button type="button" onClick={() => setScoring(true)}
              className="flex items-center gap-1.5 rounded-lg border border-border px-3 py-1.5 text-xs font-medium hover:bg-muted/50">
              <HeartPulse className="size-3.5" /> Endpoint score
            </button>
          </PermissionGate>
          <PermissionGate appId="veterinary" action="create">
            <Link href={`/veterinary/cases/new?animal=${a.id}`}
              className="flex items-center gap-1.5 rounded-lg bg-primary px-3 py-1.5 text-xs font-medium text-primary-foreground hover:bg-primary/90">
              <Plus className="size-3.5" /> New care request
            </Link>
          </PermissionGate>
          <RecordPager scope={ANIMAL_PAGER_SCOPE} id={id} hrefFor={(animalId) => `/veterinary/animals/${animalId}`} className="ml-1" />
        </div>
      </div>
      {pdf.error && <div className="border-b border-destructive/30 bg-destructive/5 px-5 py-2 text-sm text-destructive">{messageFor(pdf.error)}</div>}

      <div className="flex-1 overflow-auto">
        <div className="grid gap-5 px-4 py-5 lg:grid-cols-[320px_1fr]">
          <aside className="flex flex-col gap-3">
            <AnimalCard animal={a} />
            {weights.length > 1 && (
              <SectionCard title="Weight" bodyClassName="py-3">
                <div className="h-36">
                  <ResponsiveContainer width="100%" height="100%">
                    <LineChart data={weights} margin={{ top: 4, right: 4, left: -16, bottom: 0 }}>
                      <CartesianGrid strokeDasharray="3 3" vertical={false} className="stroke-border" />
                      <XAxis dataKey="d" tick={{ fontSize: 10 }} />
                      <YAxis tick={{ fontSize: 10 }} domain={["auto", "auto"]} />
                      <Tooltip contentStyle={{ fontSize: 12, borderRadius: 8, background: "var(--card)", border: "1px solid var(--border)" }} formatter={(v: number) => [`${v} g`, "Weight"]} />
                      <Line type="monotone" dataKey="g" stroke="var(--primary)" strokeWidth={2} dot={{ r: 2 }} />
                    </LineChart>
                  </ResponsiveContainer>
                </div>
              </SectionCard>
            )}
          </aside>

          <div className="min-w-0">
            <div role="tablist" aria-label="View" className="mb-4 flex gap-5 border-b border-border">
              {(["records", "timeline"] as const).map((v) => (
                <button
                  type="button"
                  key={v}
                  role="tab"
                  aria-selected={view === v}
                  onClick={() => setView(v)}
                  className={cn(
                    "-mb-px border-b-2 pb-2 text-sm font-medium",
                    view === v ? "border-primary text-foreground" : "border-transparent text-muted-foreground hover:text-foreground",
                  )}
                >
                  {v === "timeline" ? "Timeline" : "Records"}
                </button>
              ))}
            </div>
            {view === "records" ? (
              <AnimalRecords animalId={a.id} initialPath={recordsPath} />
            ) : (
            <>
            <div className="mb-3 flex flex-wrap gap-1.5">
              {FILTERS.map((f) => (
                <button
                  type="button"
                  key={f}
                  onClick={() => setFilter(f)}
                  className={cn(
                    "rounded-full border px-3 py-1 text-xs font-medium",
                    filter === f ? "border-primary bg-primary text-primary-foreground" : "border-border text-muted-foreground hover:bg-muted/40",
                  )}
                >
                  {f}
                </button>
              ))}
            </div>
            {entries.length === 0 ? (
              <EmptyHint icon={FileClock} title="Nothing recorded" hint="Cases, exams, treatments, records, reports, weights and endpoint scores appear here." />
            ) : (
              <ol className="relative space-y-3 border-l border-border pl-6">
                {entries.map((e, i) => {
                  const k = KIND[e.kind];
                  const Icon = k.icon;
                  return (
                    <li key={`${e.kind}-${e.at}-${i}`} className="relative">
                      <span className={cn("absolute -left-[37px] top-1 flex size-6 items-center justify-center rounded-full ring-4 ring-background", k.tone)}>
                        <Icon className="size-3.5" />
                      </span>
                      <div className="rounded-lg border border-border bg-card px-3.5 py-2.5">
                        <div className="flex flex-wrap items-center justify-between gap-2">
                          <p className={cn("text-sm font-medium text-foreground", e.level === "critical" && "text-rose-600")}>{e.title}</p>
                          {/* A record carries a date, not a time. */}
                          <span className="text-[11px] text-muted-foreground">{e.kind === "record" ? formatDate(e.at.slice(0, 10)) : formatDateTime(e.at)}</span>
                        </div>
                        {e.detail && <p className="mt-0.5 whitespace-pre-wrap text-xs text-muted-foreground">{e.detail}</p>}
                        <p className="mt-1 text-[11px] text-muted-foreground">
                          {e.actor ?? ""}
                          {e.case_id && (
                            <Link href={`/veterinary/cases/${e.case_id}`} className="ml-2 text-primary hover:underline">Open case</Link>
                          )}
                          {e.kind === "record" && e.record_kind && (
                            <button
                              type="button"
                              onClick={() => {
                                setRecordsPath(e.record_kind ?? undefined);
                                setView("records");
                              }}
                              className="ml-2 text-primary hover:underline"
                            >
                              Open record
                            </button>
                          )}
                        </p>
                      </div>
                    </li>
                  );
                })}
              </ol>
            )}
            </>
            )}
          </div>
        </div>
      </div>
      {scoring && (
        <EndpointScoreDialog
          open
          animal={{ id: a.id, name: a.name }}
          onClose={() => setScoring(false)}
          onScored={() => qc.invalidateQueries({ queryKey: key })}
        />
      )}
    </div>
  );
}

export function AnimalHistoryContent({ id }: { id: string }) {
  return (
    <PermissionGate appId="veterinary" action="read" fallback={<AccessDenied />}>
      <HistoryInner id={id} />
    </PermissionGate>
  );
}
