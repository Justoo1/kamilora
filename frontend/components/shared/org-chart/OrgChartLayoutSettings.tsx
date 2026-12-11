"use client";

import { useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { AlertCircle, AlertTriangle, Info, Loader2, Search, Settings2 } from "lucide-react";

import { formErrorFrom } from "@/lib/api-errors";
import { toast } from "@/lib/toast";
import { useUnsavedChanges } from "@/lib/use-unsaved-changes";

import { ErpSelect } from "@/components/erp";
import { Modal } from "@/components/shared/Modal";

import { cn } from "@/lib/utils";

import {
  DEFAULT_TEAM_DIRECTION_HINTS,
  DEFAULT_TEAM_DIRECTION_LABELS,
  LAYOUT_MODE_LABELS,
  TEAM_DIRECTION_LABELS,
  type DefaultTeamDirection,
  type OrgChartLayoutMode,
  type OrgChartSettings,
  type TeamDirection,
  type TeamRule,
} from "./layoutRules";
import type { OrgChartNodeLike } from "./orgChartUtils";

/**
 * "Layout settings" for an org chart — the switch between the hand-arranged
 * layout and the rule-based one, and the rules themselves. Shared by HR and
 * Consultant Management; each passes its own endpoints and query keys. One
 * setting covers every view of that chart (With Photos, Standard, …).
 */
interface Props {
  settingsQueryKey: readonly unknown[];
  /** Prefix of every view's chart query, refetched after a save. */
  chartQueryKey: readonly unknown[];
  nodesQueryKey: readonly unknown[];
  getSettings: () => Promise<OrgChartSettings>;
  saveSettings: (settings: OrgChartSettings) => Promise<OrgChartSettings>;
  /** Everyone on the chart with their manager — the managers are listed for rules. */
  getNodes: () => Promise<OrgChartNodeLike[]>;
}

export function OrgChartLayoutSettingsButton(props: Props) {
  const [openCount, setOpenCount] = useState(0);
  const [open, setOpen] = useState(false);

  return (
    <>
      <button
        onClick={() => {
          setOpenCount((n) => n + 1);
          setOpen(true);
        }}
        className="flex items-center gap-1.5 rounded-md border border-border bg-card px-3 py-1.5 text-xs transition-colors hover:bg-muted"
      >
        <Settings2 className="size-3" />
        Layout settings
      </button>
      {/* Keyed per opening, so a reopened dialog never shows the last
          session's unsaved edits or error (CB-20). */}
      {open && <LayoutSettingsDialog key={openCount} {...props} onClose={() => setOpen(false)} />}
    </>
  );
}

const MODES: OrgChartLayoutMode[] = ["manual", "rules"];
const DEFAULT_DIRECTIONS: DefaultTeamDirection[] = ["compact", "row", "column"];
const MODE_DESCRIPTIONS: Record<OrgChartLayoutMode, string> = {
  manual:
    "You arrange the chart yourself with Edit Layout. When someone joins, leaves or changes manager, cards can overlap or land in odd places and need tidying by hand.",
  rules:
    "The chart arranges itself from the rules below every time anything changes. New people slot into their team and everyone else moves to make room — nothing to tidy.",
};

/** Rules that only restate the default are dropped, so "changed" means changed. */
function normalize(settings: OrgChartSettings): OrgChartSettings {
  const teams: Record<string, TeamRule> = {};
  for (const [id, rule] of Object.entries(settings.rules.teams)) {
    if (rule.direction !== null || rule.collapsed) teams[id] = rule;
  }
  return { ...settings, rules: { ...settings.rules, teams } };
}

interface Manager {
  id: string;
  name: string;
  jobTitle: string | null;
  teamSize: number;
  /** Someone in their team manages people (decides the Compact default). */
  teamManagesAnyone: boolean;
}

function managersOf(nodes: OrgChartNodeLike[]): Manager[] {
  const reports = new Map<string, string[]>();
  for (const n of nodes) {
    if (n.manager_id) reports.set(n.manager_id, [...(reports.get(n.manager_id) ?? []), n.id]);
  }
  return nodes
    .filter((n) => reports.has(n.id))
    .map((n) => {
      const team = reports.get(n.id)!;
      return {
        id: n.id,
        name: n.name,
        jobTitle: n.job_title,
        teamSize: team.length,
        teamManagesAnyone: team.some((id) => reports.has(id)),
      };
    })
    .sort((a, b) => a.name.localeCompare(b.name, undefined, { sensitivity: "base" }));
}

function resolvedDefault(defaultDirection: DefaultTeamDirection, manager: Manager): TeamDirection {
  if (defaultDirection === "compact") return manager.teamManagesAnyone ? "row" : "column";
  return defaultDirection;
}

function LayoutSettingsDialog({
  settingsQueryKey,
  chartQueryKey,
  nodesQueryKey,
  getSettings,
  saveSettings,
  getNodes,
  onClose,
}: Props & { onClose: () => void }) {
  const settingsQuery = useQuery({ queryKey: settingsQueryKey, queryFn: getSettings, staleTime: 0 });
  const nodesQuery = useQuery({ queryKey: nodesQueryKey, queryFn: getNodes });

  const loadError = settingsQuery.error ?? nodesQuery.error;

  if (settingsQuery.data && nodesQuery.data && !loadError) {
    return (
      <SettingsForm
        initial={normalize(settingsQuery.data)}
        managers={managersOf(nodesQuery.data)}
        settingsQueryKey={settingsQueryKey}
        chartQueryKey={chartQueryKey}
        saveSettings={saveSettings}
        onClose={onClose}
      />
    );
  }
  return (
    <Modal open onClose={onClose} title={DIALOG_TITLE} maxWidth="max-w-3xl">
      {loadError ? (
        <ErrorBanner message={formErrorFrom(loadError, "Couldn't load the layout settings.")} />
      ) : (
        <div className="flex items-center justify-center py-16">
          <Loader2 className="size-5 animate-spin text-muted-foreground" />
        </div>
      )}
    </Modal>
  );
}

const DIALOG_TITLE = "Org chart layout settings";

function SettingsForm({
  initial,
  managers,
  settingsQueryKey,
  chartQueryKey,
  saveSettings,
  onClose,
}: {
  initial: OrgChartSettings;
  managers: Manager[];
  settingsQueryKey: readonly unknown[];
  chartQueryKey: readonly unknown[];
  saveSettings: (settings: OrgChartSettings) => Promise<OrgChartSettings>;
  onClose: () => void;
}) {
  const qc = useQueryClient();
  const [mode, setMode] = useState(initial.layout_mode);
  const [defaultDirection, setDefaultDirection] = useState(initial.rules.default_direction);
  const [teams, setTeams] = useState(initial.rules.teams);
  const [search, setSearch] = useState("");

  const draft = normalize({
    layout_mode: mode,
    rules: { default_direction: defaultDirection, teams },
  });
  const dirty = JSON.stringify(draft) !== JSON.stringify(initial);

  const { mutate: save, isPending: saving, error: saveError } = useMutation({
    mutationFn: () => saveSettings(draft),
    onSuccess: (saved) => {
      qc.setQueryData(settingsQueryKey, saved);
      qc.invalidateQueries({ queryKey: chartQueryKey });
      toast("Saved");
      onClose();
    },
  });

  const { guard, dialog } = useUnsavedChanges(dirty && !saving);
  const cancel = () => guard(onClose);

  function setRule(id: string, patch: Partial<TeamRule>) {
    setTeams((current) => ({
      ...current,
      [id]: { ...(current[id] ?? { direction: null, collapsed: false }), ...patch },
    }));
  }

  const visibleManagers = useMemo(() => {
    const q = search.trim().toLocaleLowerCase();
    if (!q) return managers;
    return managers.filter(
      (m) =>
        m.name.toLocaleLowerCase().includes(q) ||
        (m.jobTitle ?? "").toLocaleLowerCase().includes(q),
    );
  }, [managers, search]);
  const customised = Object.keys(draft.rules.teams).length;
  const formError = formErrorFrom(saveError);

  return (
    <Modal open onClose={cancel} title={DIALOG_TITLE} maxWidth="max-w-3xl">
      <div className="flex flex-col gap-5">
        <section className="flex flex-col gap-2">
          <h3 className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">
            Layout mode
          </h3>
          <div role="radiogroup" aria-label="Layout mode" className="grid grid-cols-1 gap-2 sm:grid-cols-2">
            {MODES.map((m) => (
              <button
                key={m}
                type="button"
                role="radio"
                aria-checked={mode === m}
                onClick={() => setMode(m)}
                className={cn(
                  "flex flex-col gap-1 rounded-lg border p-3 text-left transition-colors",
                  mode === m
                    ? "border-primary bg-primary/5 ring-1 ring-primary"
                    : "border-border hover:bg-muted/40",
                )}
              >
                <span className="text-sm font-medium text-foreground">{LAYOUT_MODE_LABELS[m]}</span>
                <span className="text-xs leading-snug text-muted-foreground">{MODE_DESCRIPTIONS[m]}</span>
              </button>
            ))}
          </div>

          {mode === "rules" ? (
            <div className="flex gap-2.5 rounded-lg border border-amber-300 bg-amber-50 px-3 py-2.5 text-xs leading-snug text-amber-900 dark:border-amber-800 dark:bg-amber-950/40 dark:text-amber-200">
              <AlertTriangle className="mt-0.5 size-4 shrink-0" />
              <div className="flex flex-col gap-1">
                <p className="font-semibold">You can no longer drag cards where you want them.</p>
                <p>
                  Every card&apos;s position comes from the rules below, so you can&apos;t nudge a card
                  to line it up, place someone outside their team&apos;s row or column, or leave a
                  deliberate gap. Edit Layout is turned off while this is on.
                </p>
                <p>
                  Your hand-arranged layout is kept. Switch back to Manual at any time to get it back
                  (it will still need tidying after any changes).
                </p>
              </div>
            </div>
          ) : (
            initial.layout_mode === "rules" && (
              <div className="flex gap-2.5 rounded-lg border border-border bg-muted/30 px-3 py-2.5 text-xs leading-snug text-muted-foreground">
                <Info className="mt-0.5 size-4 shrink-0" />
                <p>
                  The chart goes back to the layout last saved with Edit Layout. Anyone who joined or
                  moved since then may land in an odd place and need tidying. Your rules are kept for
                  next time.
                </p>
              </div>
            )
          )}
        </section>

        {mode === "rules" && (
          <>
            <section className="flex flex-col gap-2">
              <h3 className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">
                Default team layout
              </h3>
              <div
                role="radiogroup"
                aria-label="Default team layout"
                className="flex w-fit items-center gap-1 rounded-lg border border-border bg-muted/40 p-1"
              >
                {DEFAULT_DIRECTIONS.map((d) => (
                  <button
                    key={d}
                    type="button"
                    role="radio"
                    aria-checked={defaultDirection === d}
                    onClick={() => setDefaultDirection(d)}
                    className={cn(
                      "rounded-md px-3 py-1 text-xs font-medium transition-colors",
                      defaultDirection === d
                        ? "bg-card text-foreground shadow-sm"
                        : "text-muted-foreground hover:text-foreground",
                    )}
                  >
                    {DEFAULT_TEAM_DIRECTION_LABELS[d]}
                    {d === "compact" && <span className="ml-1 text-muted-foreground">(recommended)</span>}
                  </button>
                ))}
              </div>
              <p className="text-xs text-muted-foreground">
                {DEFAULT_TEAM_DIRECTION_HINTS[defaultDirection]} Applies to every manager without a
                rule of their own below, including anyone who becomes a manager later.
              </p>
            </section>

            <section className="flex flex-col gap-2">
              <div className="flex flex-wrap items-end justify-between gap-2">
                <div>
                  <h3 className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">
                    Teams
                  </h3>
                  <p className="text-xs text-muted-foreground">
                    {managers.length} managers · {customised} with their own rule. Collapsed teams
                    show a + to open them, on screen and in the PDF.
                  </p>
                </div>
                <div className="relative w-full sm:w-56">
                  <Search className="absolute left-2.5 top-1/2 size-3.5 -translate-y-1/2 text-muted-foreground" />
                  <input
                    type="text"
                    value={search}
                    maxLength={100}
                    onChange={(e) => setSearch(e.target.value)}
                    placeholder="Search managers…"
                    aria-label="Search managers"
                    className="w-full rounded-lg border border-border bg-card py-1.5 pl-8 pr-3 text-xs text-foreground placeholder:text-muted-foreground focus:outline-none focus:ring-1 focus:ring-primary"
                  />
                </div>
              </div>

              <div className="rounded-xl border border-border bg-card">
                <div className="overflow-x-auto">
                  <table className="w-full text-sm">
                    <thead>
                      <tr className="border-b border-border bg-muted/30">
                        <th className="whitespace-nowrap px-3 py-2 text-left text-xs font-medium uppercase tracking-wide text-muted-foreground">
                          Manager
                        </th>
                        <th className="whitespace-nowrap px-3 py-2 text-right text-xs font-medium uppercase tracking-wide text-muted-foreground">
                          Team
                        </th>
                        <th className="whitespace-nowrap px-3 py-2 text-left text-xs font-medium uppercase tracking-wide text-muted-foreground">
                          Team layout
                        </th>
                        <th className="whitespace-nowrap px-3 py-2 text-left text-xs font-medium uppercase tracking-wide text-muted-foreground">
                          Start collapsed
                        </th>
                      </tr>
                    </thead>
                    <tbody>
                      {visibleManagers.length === 0 ? (
                        <tr>
                          <td colSpan={4} className="px-3 py-6 text-center text-xs text-muted-foreground">
                            {managers.length === 0
                              ? "Nobody on the chart has a team yet."
                              : "No managers match your search."}
                          </td>
                        </tr>
                      ) : (
                        visibleManagers.map((m) => {
                          const rule = teams[m.id];
                          const fallback = TEAM_DIRECTION_LABELS[resolvedDefault(defaultDirection, m)];
                          return (
                            <tr key={m.id} className="border-b border-border last:border-0">
                              <td className="max-w-[16rem] px-3 py-2">
                                <p className="truncate text-sm text-foreground" title={m.name}>
                                  {m.name}
                                </p>
                                {m.jobTitle && (
                                  <p className="truncate text-xs text-muted-foreground" title={m.jobTitle}>
                                    {m.jobTitle}
                                  </p>
                                )}
                              </td>
                              <td className="px-3 py-2 text-right font-mono text-sm tabular-nums">
                                {m.teamSize}
                              </td>
                              <td className="px-3 py-2">
                                <ErpSelect
                                  aria-label={`Team layout for ${m.name}`}
                                  value={rule?.direction ?? ""}
                                  onChange={(e) =>
                                    setRule(m.id, {
                                      direction: (e.target.value || null) as TeamDirection | null,
                                    })
                                  }
                                  className="h-8 w-40 text-xs"
                                >
                                  <option value="">Default ({fallback})</option>
                                  <option value="row">{TEAM_DIRECTION_LABELS.row}</option>
                                  <option value="column">{TEAM_DIRECTION_LABELS.column}</option>
                                </ErpSelect>
                              </td>
                              <td className="px-3 py-2">
                                <input
                                  type="checkbox"
                                  aria-label={`Start ${m.name}'s team collapsed`}
                                  checked={rule?.collapsed ?? false}
                                  onChange={(e) => setRule(m.id, { collapsed: e.target.checked })}
                                  className="size-4 accent-[hsl(var(--foreground))]"
                                />
                              </td>
                            </tr>
                          );
                        })
                      )}
                    </tbody>
                  </table>
                </div>
              </div>
            </section>
          </>
        )}

        {formError && <ErrorBanner message={formError} />}

        <div className="flex justify-end gap-2">
          <button
            type="button"
            onClick={cancel}
            className="rounded-lg border border-border px-3 py-1.5 text-xs font-medium text-foreground transition-colors hover:bg-muted/50"
          >
            Cancel
          </button>
          <button
            type="button"
            onClick={() => save()}
            disabled={!dirty || saving}
            title={!dirty ? "Nothing has changed yet." : undefined}
            className="flex items-center gap-1.5 rounded-lg bg-primary px-3 py-1.5 text-xs font-medium text-primary-foreground transition-colors hover:bg-primary/90 disabled:opacity-60"
          >
            {saving && <Loader2 className="size-3.5 animate-spin" />}
            Save
          </button>
        </div>
        {dialog}
      </div>
    </Modal>
  );
}

function ErrorBanner({ message }: { message: string | null }) {
  if (!message) return null;
  return (
    <div className="flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-3 py-2 text-sm text-destructive">
      <AlertCircle className="size-4 shrink-0" />
      {message}
    </div>
  );
}
