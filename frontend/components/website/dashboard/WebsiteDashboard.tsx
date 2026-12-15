"use client";

/**
 * Website home (`/website`): whether the site is switched on and where it
 * is, what is waiting to be done, and how many people visited.
 *
 * Tiles copy `school/SchoolDashboard.tsx` (every dashboard keeps its own).
 * An empty site shows zeros, never a dash or a loading bar that stays (CB-30).
 * Switching the site on is refused while the API lists a reason it can't be
 * (`publish_problems`); switching it off asks first.
 */

import { useState } from "react";
import Link from "next/link";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  CalendarDays,
  FilePen,
  FileText,
  Globe,
  Inbox,
  Newspaper,
  Wrench,
  type LucideIcon,
} from "lucide-react";

import { ConfirmDialog } from "@/components/shared/ConfirmDialog";
import { PageHeader, StatusPill } from "@/components/erp";
import { VisitsChart, visitsLabel } from "@/components/website/dashboard/VisitsChart";
import { WebsiteGate } from "@/components/website/WebsiteGate";
import { useSettings } from "@/context/settings-context";
import { formErrorFrom } from "@/lib/api-errors";
import { queryKeys } from "@/lib/query-keys";
import { toast } from "@/lib/toast";
import { useAppPermissions } from "@/lib/use-app-permissions";
import { cn } from "@/lib/utils";
import {
  SUBMISSION_STATUS_LABELS,
  SUBMISSION_STATUS_TONE,
  fetchDashboard,
  publishSite,
  type Site,
} from "@/lib/website";

type Tone = "neutral" | "good" | "warn";

const TONES: Record<Tone, { icon: string; value: string }> = {
  neutral: { icon: "bg-primary/10 text-primary", value: "text-foreground" },
  good: { icon: "bg-emerald-500/10 text-emerald-600", value: "text-foreground" },
  warn: { icon: "bg-amber-500/10 text-amber-600", value: "text-amber-600" },
};

function StatTile({
  label,
  value,
  icon: Icon,
  tone = "neutral",
  hint,
  href,
  extra,
  loading,
}: {
  label: string;
  value: number;
  icon: LucideIcon;
  tone?: Tone;
  hint?: string;
  href: string;
  /** A second link under the number ("2 scheduled"). */
  extra?: { label: string; href: string };
  loading: boolean;
}) {
  return (
    <div className="flex h-full flex-col rounded-xl border border-border bg-card shadow-sm">
      <Link
        href={href}
        aria-label={`${label}: ${loading ? "loading" : value.toLocaleString()}${hint ? `, ${hint}` : ""}`}
        className="block flex-1 rounded-xl px-5 py-4 hover:bg-muted/30 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
      >
        <div className="flex items-center gap-2.5">
          <span className={cn("flex size-7 shrink-0 items-center justify-center rounded-lg", TONES[tone].icon)}>
            <Icon className="size-4" aria-hidden="true" />
          </span>
          <span className="text-xs font-medium text-muted-foreground">{label}</span>
        </div>
        <p className={cn("mt-3 font-mono text-2xl font-bold tabular-nums tracking-tight", TONES[tone].value)}>
          {loading ? (
            <span aria-label="Loading" className="inline-block h-7 w-12 animate-pulse rounded bg-muted/50 align-middle" />
          ) : (
            value.toLocaleString()
          )}
        </p>
        {hint && <p className="mt-1 text-xs text-muted-foreground">{hint}</p>}
      </Link>
      {extra && (
        <Link href={extra.href} className="border-t border-border px-5 py-2 text-xs text-primary underline-offset-2 hover:underline">
          {extra.label}
        </Link>
      )}
    </div>
  );
}

function Section({ title, action, children }: { title: string; action?: React.ReactNode; children: React.ReactNode }) {
  return (
    <section className="rounded-xl border border-border bg-card shadow-sm">
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-border px-5 py-3">
        <h2 className="text-sm font-semibold text-foreground">{title}</h2>
        {action}
      </div>
      {children}
    </section>
  );
}

/** Whether the site is on, where it is, and the switch. */
function StatusBand({ site }: { site: Site }) {
  const perms = useAppPermissions("website");
  const canPublish = perms.has("publish");
  const canConfigure = perms.has("configure");
  const queryClient = useQueryClient();
  const [confirmOff, setConfirmOff] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const on = site.is_published;
  const problems = site.publish_problems;
  const blocked = !on && problems.length > 0;

  const publish = useMutation({
    mutationFn: (next: boolean) => publishSite(next),
    onSuccess: (_, next) => {
      setConfirmOff(false);
      setError(null);
      queryClient.invalidateQueries({ queryKey: queryKeys.website.site() });
      queryClient.invalidateQueries({ queryKey: queryKeys.website.dashboard() });
      toast(next ? "The site is switched on" : "The site is switched off");
    },
    onError: (err, next) => {
      // Turning off fails inside its dialog; turning on has no dialog.
      if (next) setError(formErrorFrom(err, "Couldn't switch the site on."));
    },
  });

  const switchTitle = !canPublish
    ? "Only someone who may publish can switch the site on or off"
    : blocked
      ? "The site can't be switched on yet. See what is still needed below."
      : on
        ? "Switch the site off"
        : "Switch the site on";

  return (
    <section
      aria-label="Site status"
      className={cn(
        "rounded-xl border px-5 py-4 shadow-sm",
        on ? "border-emerald-500/30 bg-emerald-500/5" : "border-border bg-card",
      )}
    >
      <div className="flex flex-wrap items-center gap-x-6 gap-y-3">
        <div className="flex min-w-0 flex-1 items-center gap-3">
          <span className={cn("flex size-10 shrink-0 items-center justify-center rounded-full", on ? "bg-emerald-500/15 text-emerald-600" : "bg-muted text-muted-foreground")}>
            <Globe className="size-5" aria-hidden="true" />
          </span>
          <div className="min-w-0">
            <p className="flex flex-wrap items-center gap-2 text-sm font-semibold">
              <span className="truncate" title={site.name}>{site.name}</span>
              <StatusPill tone={on ? "good" : "neutral"}>{on ? "Switched on" : "Switched off"}</StatusPill>
            </p>
            <p className="mt-0.5 truncate text-sm text-muted-foreground">
              {site.primary_url ? (
                <a
                  href={site.primary_url}
                  target="_blank"
                  rel="noopener noreferrer"
                  title={site.primary_url}
                  className="text-primary underline-offset-2 hover:underline"
                >
                  {site.primary_url}
                </a>
              ) : (
                "No address yet."
              )}
              {!on && site.primary_url && " (visitors can't open it while the site is off)"}
            </p>
          </div>
        </div>

        <div className="flex items-center gap-2.5">
          <span id="site-switch-label" className="text-sm">
            {on ? "The site is on" : "The site is off"}
          </span>
          <button
            type="button"
            role="switch"
            aria-checked={on}
            aria-labelledby="site-switch-label"
            title={switchTitle}
            disabled={!canPublish || blocked || publish.isPending}
            onClick={() => {
              setError(null);
              publish.reset();
              if (on) setConfirmOff(true);
              else publish.mutate(true);
            }}
            className={cn(
              "relative h-6 w-11 shrink-0 rounded-full transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring disabled:opacity-50",
              on ? "bg-emerald-600" : "bg-muted-foreground/40",
            )}
          >
            <span
              aria-hidden="true"
              className={cn("absolute top-0.5 size-5 rounded-full bg-white shadow transition-all", on ? "left-[22px]" : "left-0.5")}
            />
          </button>
        </div>
      </div>

      {blocked && (
        <div className="mt-3 rounded-md border border-amber-500/30 bg-amber-500/5 px-4 py-3 text-sm">
          <p className="font-medium">The site can&apos;t be switched on yet:</p>
          <ul className="mt-1 list-disc space-y-0.5 pl-5 text-muted-foreground">
            {problems.map((problem) => (
              <li key={problem}>{problem}</li>
            ))}
          </ul>
        </div>
      )}

      {!canPublish && (
        <p className="mt-3 text-[13px] text-muted-foreground">
          Only someone who may publish can switch the site on or off.
        </p>
      )}

      {error && (
        <p role="alert" className="mt-3 text-sm text-destructive">
          {error}
        </p>
      )}

      {site.maintenance_mode && (
        <div role="status" className="mt-3 flex items-start gap-2 rounded-md border border-amber-500/30 bg-amber-500/5 px-4 py-3 text-sm text-amber-800 dark:text-amber-300">
          <Wrench className="mt-0.5 size-4 shrink-0" aria-hidden="true" />
          <span>
            Maintenance mode is on: visitors see a holding page instead of the site.{" "}
            {canConfigure && (
              <Link href="/website/settings" className="font-medium underline underline-offset-2">
                Change it in Site settings
              </Link>
            )}
          </span>
        </div>
      )}

      <ConfirmDialog
        open={confirmOff}
        title="Switch the site off?"
        message="Visitors will no longer be able to open any page of the site. Nothing is deleted, and you can switch it on again at any time."
        confirmLabel="Switch off"
        destructive
        pending={publish.isPending}
        error={publish.error ? formErrorFrom(publish.error, "Couldn't switch the site off.") : undefined}
        onConfirm={() => publish.mutate(false)}
        onCancel={() => setConfirmOff(false)}
      />
    </section>
  );
}

/** "+12 (+50%)", "0 (0%)", or "+12" when there is nothing to compare with. */
export function visitsChange(current: number, previous: number): string {
  const diff = current - previous;
  const signed = `${diff > 0 ? "+" : diff < 0 ? "−" : ""}${Math.abs(diff).toLocaleString()}`;
  if (previous === 0) return diff === 0 ? "0 (0%)" : signed;
  const percent = Math.round((diff / previous) * 100);
  return `${signed} (${percent > 0 ? "+" : percent < 0 ? "−" : ""}${Math.abs(percent)}%)`;
}

function DashboardInner({ site }: { site: Site }) {
  const { formatDateTime } = useSettings();
  const { data, isLoading, error } = useQuery({
    queryKey: queryKeys.website.dashboard(),
    queryFn: fetchDashboard,
  });
  const loading = isLoading;
  const zero = (n: number | undefined) => n ?? 0;

  const views = data?.views ?? [];
  const current = zero(data?.views_30_days);
  const previous = zero(data?.views_previous_30_days);
  const topPages = data?.top_pages ?? [];
  const recent = data?.recent_submissions ?? [];
  const toDo = data?.to_do ?? [];
  const scheduled = zero(data?.scheduled_posts);

  return (
    <div className="flex h-full min-h-0 flex-col">
      <PageHeader title="Overview" />
      <div className="min-h-0 flex-1 space-y-6 overflow-y-auto p-6">
        {error && (
          <div role="alert" className="rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
            {formErrorFrom(error, "Couldn't load the overview.")}
          </div>
        )}

        <StatusBand site={site} />

        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-5">
          <StatTile
            label="Published pages"
            value={zero(data?.published_pages)}
            icon={FileText}
            tone="good"
            hint={`of ${zero(data?.pages).toLocaleString()} page${zero(data?.pages) === 1 ? "" : "s"}`}
            href="/website/pages?status=published"
            extra={{ label: "All pages", href: "/website/pages" }}
            loading={loading}
          />
          <StatTile
            label="Pages with unpublished changes"
            value={zero(data?.unpublished_changes)}
            icon={FilePen}
            tone={zero(data?.unpublished_changes) > 0 ? "warn" : "neutral"}
            href="/website/pages?status=changed"
            loading={loading}
          />
          <StatTile
            label="Published posts"
            value={zero(data?.posts)}
            icon={Newspaper}
            href="/website/posts?status=published"
            extra={{ label: `${scheduled.toLocaleString()} scheduled`, href: "/website/posts?status=scheduled" }}
            loading={loading}
          />
          <StatTile
            label="Upcoming events"
            value={zero(data?.upcoming_events)}
            icon={CalendarDays}
            href="/website/events?when=upcoming"
            loading={loading}
          />
          <StatTile
            label="New messages"
            value={zero(data?.new_submissions)}
            icon={Inbox}
            tone={zero(data?.new_submissions) > 0 ? "warn" : "neutral"}
            href="/website/messages?status=new"
            loading={loading}
          />
        </div>

        <div className="grid grid-cols-1 gap-6 lg:grid-cols-3">
          <div className="lg:col-span-2">
            <Section title="Visits in the last 30 days">
              <div className="space-y-4 px-5 py-4">
                <dl className="grid grid-cols-1 gap-4 text-sm sm:grid-cols-3">
                  <div>
                    <dt className="text-xs text-muted-foreground">Last 30 days</dt>
                    <dd className="font-mono text-xl font-bold tabular-nums" data-testid="visits-current">
                      {current.toLocaleString()}
                    </dd>
                  </div>
                  <div>
                    <dt className="text-xs text-muted-foreground">The 30 days before</dt>
                    <dd className="font-mono text-xl font-bold tabular-nums" data-testid="visits-previous">
                      {previous.toLocaleString()}
                    </dd>
                  </div>
                  <div>
                    <dt className="text-xs text-muted-foreground">Change</dt>
                    <dd className="font-mono text-xl font-bold tabular-nums" data-testid="visits-change">
                      {visitsChange(current, previous)}
                    </dd>
                  </div>
                </dl>
                <VisitsChart days={views} />
                <p className="text-xs text-muted-foreground">
                  Each opening of a page counts as one visit. Nothing about the visitor is kept.
                </p>
              </div>
            </Section>
          </div>

          <Section title="To do">
            <ul className="divide-y divide-border text-sm">
              {toDo.map((sentence) => (
                <li key={sentence} className="px-5 py-2.5">{sentence}</li>
              ))}
              {toDo.length === 0 && (
                <li className="px-5 py-4 text-center text-muted-foreground">
                  {loading ? "Loading…" : "Nothing to do: 0 things are waiting."}
                </li>
              )}
            </ul>
          </Section>
        </div>

        <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
          <Section title="Most visited pages">
            <ul className="divide-y divide-border text-sm">
              {topPages.map((page) => (
                <li key={page.path} className="flex items-center gap-4 px-5 py-2.5">
                  <span className="min-w-0 flex-1 truncate" title={`${page.title ?? page.path} (${page.path})`}>
                    <span className="font-medium">{page.title ?? page.path}</span>
                    {page.title && <span className="text-muted-foreground"> {page.path}</span>}
                  </span>
                  <span className="shrink-0 font-mono tabular-nums" title={visitsLabel(page.views)}>
                    {page.views.toLocaleString()}
                  </span>
                </li>
              ))}
              {topPages.length === 0 && (
                <li className="px-5 py-4 text-center text-muted-foreground">
                  {loading ? "Loading…" : "No page has been visited in the last 30 days: 0 visits."}
                </li>
              )}
            </ul>
          </Section>

          <Section
            title="Latest messages"
            action={
              <Link href="/website/messages" className="text-xs text-primary underline-offset-2 hover:underline">
                All messages
              </Link>
            }
          >
            <ul className="divide-y divide-border text-sm">
              {recent.map((message) => {
                const from = message.submitter_name ?? message.submitter_email ?? "No name given";
                return (
                  <li key={message.id}>
                    <Link href={`/website/messages/${message.id}`} className="block px-5 py-2.5 hover:bg-muted/40">
                      <span className="flex items-center gap-2">
                        <span className="min-w-0 flex-1 truncate font-medium" title={from}>{from}</span>
                        <StatusPill tone={SUBMISSION_STATUS_TONE[message.status]}>
                          {SUBMISSION_STATUS_LABELS[message.status]}
                        </StatusPill>
                      </span>
                      <span className="block truncate text-muted-foreground" title={message.preview}>
                        {message.preview}
                      </span>
                      <span className="block truncate text-xs text-muted-foreground">
                        {message.form.name} · {formatDateTime(message.created_at)}
                      </span>
                    </Link>
                  </li>
                );
              })}
              {recent.length === 0 && (
                <li className="px-5 py-4 text-center text-muted-foreground">
                  {loading ? "Loading…" : "No messages yet: 0 in the inbox."}
                </li>
              )}
            </ul>
          </Section>
        </div>
      </div>
    </div>
  );
}

export function WebsiteDashboard() {
  return <WebsiteGate>{(site) => <DashboardInner site={site} />}</WebsiteGate>;
}
