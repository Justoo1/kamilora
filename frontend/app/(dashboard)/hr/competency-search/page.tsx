"use client";

import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { Loader2, ScanSearch, ExternalLink, Award } from "lucide-react";

import { PermissionGate } from "@/components/shared/PermissionGate";
import { AccessDenied } from "@/components/shared/AccessDenied";
import { Button } from "@/components/ui/button";
import { ApiError } from "@/lib/api-client";
import {
  type ApprovalTrack,
  type CompetencySearchResult,
  getCompetencySearchSkills,
  getCompetencySearchSpecies,
  searchCompetency,
  userLabel,
} from "@/lib/hr";
import { queryKeys } from "@/lib/query-keys";
import { SearchableSelect } from "@/components/shared/SearchableSelect";
import { useSettings } from "@/context/settings-context";

export default function CompetencySearchPage() {
  // Every Employee User may search, as may training-record readers — the
  // API's COMPETENCY_SEARCH_GRANTS (hr/dependencies.py).
  return (
    <PermissionGate
      appId="hr_employees"
      action="read"
      fallback={
        <PermissionGate appId="hr_training" action="read" fallback={<AccessDenied />}>
          <CompetencySearchContent />
        </PermissionGate>
      }
    >
      <CompetencySearchContent />
    </PermissionGate>
  );
}

function CompetencySearchContent() {
  const { formatDate: formatCompanyDate } = useSettings();
  // Dates in the company's format and time zone (QA CB-04/05).
  const formatDate = (iso: string | null) => (iso ? formatCompanyDate(iso) : "—");
  const { data: skills = [], isLoading: skillsLoading } = useQuery({
    queryKey: queryKeys.hr.competencySearchSkills(),
    queryFn: () => getCompetencySearchSkills(),
    staleTime: 5 * 60 * 1000,
  });
  const { data: speciesList = [], isLoading: speciesLoading } = useQuery({
    queryKey: queryKeys.hr.competencySearchSpecies(),
    queryFn: () => getCompetencySearchSpecies(),
    staleTime: 5 * 60 * 1000,
  });
  const optsLoaded = !skillsLoading && !speciesLoading;

  const [skillId, setSkillId] = useState("");
  const [speciesId, setSpeciesId] = useState("");
  const [track, setTrack] = useState<ApprovalTrack>("perform");

  const [results, setResults] = useState<CompetencySearchResult[] | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function search() {
    if (!skillId) {
      setError("Pick a skill to search.");
      return;
    }
    setBusy(true);
    setError(null);
    try {
      const data = await searchCompetency({
        skill_id: skillId,
        species_id: speciesId || undefined,
        track,
      });
      setResults(data);
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "Search failed");
      setResults(null);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="flex flex-col h-full">
      {/* Header */}
      <div className="flex items-center gap-2 px-6 py-3 border-b border-border bg-card/50 shrink-0 text-xs text-muted-foreground">
        <span className="text-foreground font-medium">Employees</span>
        <span>/</span>
        <span>Competency Search</span>
      </div>

      <div className="flex-1 overflow-auto px-6 py-5">
        <div className="mb-5 max-w-3xl">
          <h1 className="flex items-center gap-2 text-lg font-semibold text-foreground">
            <ScanSearch className="size-5 text-primary" />
            Competency Search
          </h1>
          <p className="mt-1 text-sm text-muted-foreground">
            Find employees who are approved-competent on a skill — &ldquo;who is
            qualified to {track === "perform" ? "perform" : "train"}{" "}this?&rdquo;
          </p>
        </div>

        {/* Search form */}
        <div className="flex flex-wrap items-end gap-3 rounded-xl border border-border bg-card p-4">
          <div className="flex flex-col gap-1">
            <label className="text-xs font-medium text-muted-foreground">Skill</label>
            <div className="w-56">
              <SearchableSelect
                value={skillId}
                onChange={setSkillId}
                disabled={!optsLoaded}
                placeholder="Select a skill…"
                options={skills.map((s) => ({ value: s.id, label: s.name }))}
              />
            </div>
          </div>
          <div className="flex flex-col gap-1">
            <label className="text-xs font-medium text-muted-foreground">Species</label>
            <div className="w-56">
              <SearchableSelect
                value={speciesId}
                onChange={setSpeciesId}
                disabled={!optsLoaded}
                placeholder="Any species"
                options={[
                  { value: "", label: "Any species" },
                  ...speciesList.map((s) => ({ value: s.id, label: s.name })),
                ]}
              />
            </div>
          </div>
          <div className="flex flex-col gap-1">
            <label className="text-xs font-medium text-muted-foreground">Competency</label>
            <div className="inline-flex rounded-lg border border-border bg-muted/30 p-0.5">
              {(["perform", "train"] as ApprovalTrack[]).map((t) => (
                <button
                  key={t}
                  onClick={() => setTrack(t)}
                  className={
                    "rounded-md px-3 py-1.5 text-xs font-medium capitalize transition-colors " +
                    (track === t
                      ? "bg-card text-foreground shadow-sm"
                      : "text-muted-foreground hover:text-foreground")
                  }
                >
                  {t}
                </button>
              ))}
            </div>
          </div>
          <Button size="sm" onClick={search} disabled={busy || !optsLoaded}>
            {busy ? (
              <Loader2 className="size-3.5 animate-spin" />
            ) : (
              <ScanSearch className="size-3.5" />
            )}
            Search
          </Button>
        </div>

        {error && <p className="mt-3 text-sm text-destructive">{error}</p>}

        {/* Results */}
        {results !== null && (
          <div className="mt-5">
            <p className="mb-2 text-xs text-muted-foreground">
              {results.length} employee{results.length === 1 ? "" : "s"} approved to{" "}
              {track}.
            </p>
            {results.length === 0 ? (
              <div className="rounded-xl border border-dashed border-border p-10 text-center">
                <Award className="mx-auto size-6 text-muted-foreground/40" />
                <p className="mt-2 text-sm text-muted-foreground">
                  No employees hold this competency yet.
                </p>
              </div>
            ) : (
              <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
                {results.map((r) => (
                  <Link
                    key={`${r.employee_id}-${r.skill?.id}-${r.species?.id}`}
                    href={`/hr/employees/${r.employee_id}`}
                    className="group rounded-xl border border-border bg-card p-4 transition-colors hover:border-primary/40"
                  >
                    <div className="flex items-start justify-between gap-2">
                      <p className="text-sm font-medium text-foreground">
                        {r.employee_name}
                      </p>
                      <ExternalLink className="size-3.5 shrink-0 text-muted-foreground/50 group-hover:text-primary" />
                    </div>
                    <p className="mt-0.5 text-xs text-muted-foreground">
                      {r.skill?.name ?? "—"}
                      {r.species ? ` · ${r.species.name}` : ""}
                    </p>
                    <p className="mt-2 text-xs text-emerald-600">
                      Approved to {r.track} · {formatDate(r.date_signed)}
                    </p>
                    {r.approver && (
                      <p className="text-xs text-muted-foreground">
                        by {userLabel(r.approver) ?? "—"}
                      </p>
                    )}
                  </Link>
                ))}
              </div>
            )}
          </div>
        )}
      </div>
    </div>
  );
}
