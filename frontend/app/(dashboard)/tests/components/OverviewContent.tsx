"use client";

import Link from "next/link";
import { useQuery } from "@tanstack/react-query";
import { ArrowRight, Plus, Settings } from "lucide-react";

import { cn } from "@/lib/utils";
import { queryKeys } from "@/lib/query-keys";
import { getSpeciesBoard, formatWeight, type SpeciesBoardRow } from "@/lib/test-management";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { Tooltip, TooltipContent, TooltipProvider, TooltipTrigger } from "@/components/ui/tooltip";
import { useAppPermissions } from "@/lib/use-app-permissions";
import { EmptyState, ErrorState, PageHeader, TableSkeleton } from "./shared";

export function OverviewContent() {
  const board = useQuery({
    queryKey: queryKeys.testManagement.board(),
    queryFn: getSpeciesBoard,
  });
  const unconfigured = (board.data ?? []).filter((r) => !r.has_policy);
  // A Viewer has no New Test System button, so is not told to use one.
  const canCreate = useAppPermissions("test_management").has("create");

  return (
    <div className="p-6">
      <PageHeader
        title="Test System Management"
        subtitle="The colony by species"
        actions={
          <PermissionGate appId="test_management" action="create">
            <Link
              href="/tests/test-systems/new"
              className="inline-flex items-center gap-1.5 rounded-lg bg-primary px-3 py-1.5 text-sm font-medium text-primary-foreground hover:opacity-90"
            >
              <Plus className="size-4" />
              New Test System
            </Link>
          </PermissionGate>
        }
      />

      {/*
        Shown only while a species has no policy. Availability treats a missing
        rest period as none, so an unconfigured species reads as "every animal
        is ready now". The banner names the species and says exactly where the
        fix is, and the link lands on that tab with those rows marked "Set up".
      */}
      {unconfigured.length > 0 ? (
        <Link
          href="/tests/config#species-policies"
          className="mb-5 flex items-start justify-between gap-3 rounded-xl border border-amber-400/50 bg-amber-50 px-4 py-3 hover:bg-amber-100 dark:bg-amber-900/20 dark:hover:bg-amber-900/30"
        >
          <span className="flex items-start gap-2 text-sm text-amber-900 dark:text-amber-200">
            <Settings className="mt-0.5 size-4 shrink-0" />
            <span>
              <strong>
                {unconfigured.length === 1 ? "1 species has" : `${unconfigured.length} species have`} no rest period
              </strong>{" "}
              ({unconfigured.map((r) => r.species_name).join(", ")}). Until it is set, their animals count as
              available the day a study closes.
              <span className="block text-amber-800/80 dark:text-amber-300/80">
                Fix: Configuration → Species Policies → <em>Set up</em> on each species.
              </span>
            </span>
          </span>
          <ArrowRight className="mt-0.5 size-4 shrink-0 text-amber-800 dark:text-amber-300" />
        </Link>
      ) : null}

      {board.isLoading ? <TableSkeleton /> : null}
      {board.isError ? <ErrorState message="Could not load the colony." /> : null}

      {board.data && board.data.length === 0 ? (
        <EmptyState
          title="No animals on record"
          detail={
            canCreate
              ? "Use New Test System above, or receive a flagged product from a purchase order."
              : "No test systems have been recorded yet."
          }
        />
      ) : null}

      {board.data && board.data.length > 0 ? (
        <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
          {board.data.map((row) => (
            <SpeciesCard key={row.species_id} row={row} />
          ))}
        </div>
      ) : null}
    </div>
  );
}

function SpeciesCard({ row }: { row: SpeciesBoardRow }) {
  /*
    Odoo's kanban is a three-row grid: Available Total / Male / Female, each
    with a count AND a weight range, each clicking through to that filtered
    list. The count without the range is half the card — a study director
    picking animals for a 10–12 kg protocol needs to know whether the eleven
    available males are the right size, and the previous version of this card
    made them open the list to find out.

    Each link opens the list's "Available for study" tab for the species
    (and sex): the animals this figure counts, and no others.
  */
  const rows: {
    label: string;
    href: string;
    count: number;
    min: string | null;
    max: string | null;
    unweighed: number;
    emphasis?: boolean;
  }[] = [
    {
      label: "Available",
      href: `/tests/test-systems?species_id=${row.species_id}&scope=available`,
      count: row.available,
      min: row.min_weight_grams,
      max: row.max_weight_grams,
      unweighed: row.unweighed,
      emphasis: true,
    },
    {
      label: "Male",
      href: `/tests/test-systems?species_id=${row.species_id}&scope=available&sex=male`,
      count: row.available_male,
      min: row.male_min_weight_grams,
      max: row.male_max_weight_grams,
      unweighed: row.male_unweighed,
    },
    {
      label: "Female",
      href: `/tests/test-systems?species_id=${row.species_id}&scope=available&sex=female`,
      count: row.available_female,
      min: row.female_min_weight_grams,
      max: row.female_max_weight_grams,
      unweighed: row.female_unweighed,
    },
  ];

  /* The range is of the weighed animals in the group. One nobody has put on
     a scale is left out of it rather than counted as nothing — the addon's
     "0 – 4.2 kg" was one unweighed animal pulling the floor to zero — and the
     hover says how many were left out. The column was hidden when no group
     had a range (Nii, 2026-11-08); it is always there now, a dash where
     nothing is weighed, with the count behind it (Nii, 2026-11-10). */

  /*
    The whole card opens the species' records, not just Detail (Nii,
    2026-10-09). The name link stretches over the card through its ::after,
    so there is one link and no anchor nested in another; Detail and the
    Available / Male / Female links sit above the stretch (relative z-10) and
    keep their own, filtered destinations.
  */
  return (
    <div className="group relative rounded-xl border border-border bg-card p-4 transition-colors hover:border-primary/50 hover:bg-muted/30">
      <div className="flex items-baseline justify-between gap-2">
        <Link
          href={`/tests/test-systems?species_id=${row.species_id}`}
          className="font-semibold text-foreground after:absolute after:inset-0 after:rounded-xl after:content-[''] group-hover:text-primary focus-visible:outline-none focus-visible:after:ring-2 focus-visible:after:ring-primary"
        >
          {row.species_name}
        </Link>
        <span className="text-xs text-muted-foreground">
          Total in house: {row.alive}
        </span>
      </div>

      {/* The addon's Detail button, which opens the species' records. */}
      <div className="mt-2">
        <Link
          href={`/tests/test-systems?species_id=${row.species_id}`}
          className="relative z-10 inline-flex items-center rounded-lg bg-primary px-2.5 py-1 text-xs font-medium text-primary-foreground hover:opacity-90"
        >
          Detail
        </Link>
      </div>

      <table className="mt-3 w-full text-sm">
        <thead>
          <tr className="text-[10px] uppercase tracking-wide text-muted-foreground">
            <th className="text-left font-medium" />
            <th className="text-center font-medium">Number</th>
            <th className="text-right font-medium">
              Weight range ({row.weight_unit === "grams" ? "g" : "kg"})
            </th>
          </tr>
        </thead>
        <tbody>
          {rows.map((r) => (
            <tr key={r.label}>
              <td className="py-0.5">
                <Link
                  href={r.href}
                  className="relative z-10 text-muted-foreground hover:text-primary hover:underline"
                >
                  {r.label}
                </Link>
              </td>
              <td
                className={
                  r.emphasis
                    ? "py-0.5 text-center font-semibold text-primary tabular-nums"
                    : "py-0.5 text-center text-foreground tabular-nums"
                }
              >
                {r.count}
              </td>
              <td className="py-0.5 text-right tabular-nums text-muted-foreground">
                <WeightRangeCell
                  range={weightRange(r.min, r.max, row.weight_unit)}
                  count={r.count}
                  unweighed={r.unweighed}
                />
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

/**
 * The group's range, or a dash, with how many of the group it leaves out on
 * hover. Nothing to say about an empty group. Above the card's stretched
 * link (relative z-10) so the hover reaches it.
 */
function WeightRangeCell({
  range,
  count,
  unweighed,
}: {
  range: string | null;
  count: number;
  unweighed: number;
}) {
  const text = range ?? "—";
  if (count === 0) return <>{text}</>;
  const note = unweighed === 0 ? `All ${count} weighed` : `${unweighed} of ${count} not weighed`;
  return (
    <TooltipProvider delayDuration={200}>
      <Tooltip>
        <TooltipTrigger asChild>
          <span
            tabIndex={0}
            aria-label={note}
            className={cn(
              "relative z-10 cursor-help",
              unweighed > 0 && "underline decoration-dotted underline-offset-2",
            )}
          >
            {text}
          </span>
        </TooltipTrigger>
        <TooltipContent side="bottom">{note}</TooltipContent>
      </Tooltip>
    </TooltipProvider>
  );
}

function weightRange(
  min: string | null,
  max: string | null,
  unit: SpeciesBoardRow["weight_unit"],
): string | null {
  if (min === null || max === null) return null;
  // The unit is in the header, so the numbers stand alone here.
  const low = formatWeight(min, unit).replace(/ (g|kg)$/, "");
  const high = formatWeight(max, unit).replace(/ (g|kg)$/, "");
  // One weighed animal is a point, not a range.
  return low === high ? low : `${low} – ${high}`;
}
