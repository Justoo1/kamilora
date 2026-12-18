"use client";

/**
 * Year end (/school/year-end, School Manager): from one academic year to the
 * next in five steps, each previewed and run on its own, each safe to run
 * again (what is already done is skipped and said so):
 *
 * 1. next year's classes (copies at the same grade level),
 * 2. their first-term timetables,
 * 3. the whole school's promotion,
 * 4. the fee structures (Fees' own route, shown to whoever may configure Fees),
 * 5. making next year current.
 *
 * The two years are in the URL, so a link opens the same page.
 */

import { useMemo } from "react";
import Link from "next/link";
import { useQuery } from "@tanstack/react-query";

import { AccessDenied } from "@/components/shared/AccessDenied";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { SearchableSelect } from "@/components/shared/SearchableSelect";
import { Field, PageHeader } from "@/components/erp";
import { useAuth } from "@/context/auth-context";
import { formErrorFrom } from "@/lib/api-errors";
import { isAppEnabledForRegion } from "@/lib/apps-registry";
import { queryKeys } from "@/lib/query-keys";
import { fetchAcademicYears, type AcademicYear } from "@/lib/school";
import { useAppPermissions } from "@/lib/use-app-permissions";
import { useUrlFilters } from "@/lib/use-url-filters";

import { ClassesStep } from "./year-end/ClassesStep";
import { CurrentStep } from "./year-end/CurrentStep";
import { FeesStep } from "./year-end/FeesStep";
import { PromotionStep } from "./year-end/PromotionStep";
import { TimetablesStep } from "./year-end/TimetablesStep";

const FILTER_DEFAULTS = { from: "", to: "" };

/** The from-year and to-year the page works on: the chosen ones when they
 *  make sense, else the current year and the first year after it. */
export function pickYears(
  years: AcademicYear[],
  chosen: { from: string; to: string },
): { from: AcademicYear | null; to: AcademicYear | null; later: AcademicYear[] } {
  const sorted = [...years].sort((a, b) => a.start_date.localeCompare(b.start_date));
  const from =
    sorted.find((y) => y.id === chosen.from) ??
    sorted.find((y) => y.is_current) ??
    sorted[0] ??
    null;
  const later = from ? sorted.filter((y) => y.start_date > from.start_date) : [];
  const to = later.find((y) => y.id === chosen.to) ?? later[0] ?? null;
  return { from, to, later };
}

export function YearEndContent() {
  return (
    <PermissionGate appId="school" action="configure" fallback={<AccessDenied />}>
      <YearEndPage />
    </PermissionGate>
  );
}

function YearEndPage() {
  const { filters, setFilters } = useUrlFilters(FILTER_DEFAULTS);
  const { data: years, isLoading, error } = useQuery({
    queryKey: queryKeys.school.years(),
    queryFn: fetchAcademicYears,
  });
  const { state: authState } = useAuth();
  const feesPerms = useAppPermissions("fees");
  const showFees =
    feesPerms.has("configure") &&
    (authState.status !== "authenticated" ||
      isAppEnabledForRegion("fees", authState.user.enabled_apps ?? null));

  const { from, to, later } = useMemo(
    () => pickYears(years ?? [], { from: filters.from, to: filters.to }),
    [years, filters.from, filters.to],
  );
  const sorted = useMemo(
    () => [...(years ?? [])].sort((a, b) => a.start_date.localeCompare(b.start_date)),
    [years],
  );
  const stepYears = from && to ? { from_year_id: from.id, to_year_id: to.id } : null;

  return (
    <div className="flex h-full min-h-0 flex-col">
      <PageHeader
        crumbs={[
          { label: "School", href: "/school" },
          { label: "Configuration" },
        ]}
        title="Year End"
      />
      <div className="min-h-0 flex-1 overflow-auto bg-muted/20">
        <div className="mx-auto max-w-5xl space-y-4 p-4 sm:p-6">
          <section className="rounded-lg border border-border bg-card px-4 py-4 sm:px-5">
            <p className="mb-4 text-[13px] text-muted-foreground">
              Move the school from one academic year to the next. Each step previews what it
              will do and can be run again later: what is already done is skipped.
            </p>
            {isLoading ? (
              <p className="text-sm text-muted-foreground">Loading academic years…</p>
            ) : error ? (
              <p className="text-sm text-destructive">
                {formErrorFrom(error, "Couldn't load the academic years.")}
              </p>
            ) : sorted.length === 0 ? (
              <p className="text-sm text-muted-foreground">
                There are no academic years yet.{" "}
                <Link
                  href="/school/config/academic-years/new"
                  className="text-primary underline underline-offset-2"
                >
                  Add one
                </Link>
                .
              </p>
            ) : (
              <div className="grid gap-4 sm:grid-cols-2">
                <Field label="From">
                  <SearchableSelect
                    value={from?.id ?? ""}
                    onChange={(v) => setFilters({ from: v, to: "" })}
                    options={sorted.map((y) => ({
                      value: y.id,
                      label: y.is_current ? `${y.name} (current)` : y.name,
                    }))}
                  />
                </Field>
                <Field label="To">
                  {later.length > 0 ? (
                    <SearchableSelect
                      value={to?.id ?? ""}
                      onChange={(v) => setFilters({ to: v })}
                      options={later.map((y) => ({
                        value: y.id,
                        label: y.is_current ? `${y.name} (current)` : y.name,
                      }))}
                    />
                  ) : (
                    <p className="text-sm text-muted-foreground">
                      No academic year starts after {from?.name}.{" "}
                      <Link
                        href="/school/config/academic-years/new"
                        className="text-primary underline underline-offset-2"
                      >
                        Add next year
                      </Link>{" "}
                      first.
                    </p>
                  )}
                </Field>
              </div>
            )}
          </section>

          {stepYears && from && to && (
            <>
              <ClassesStep years={stepYears} fromName={from.name} toName={to.name} />
              <TimetablesStep years={stepYears} fromName={from.name} toName={to.name} />
              <PromotionStep years={stepYears} fromName={from.name} toName={to.name} />
              {showFees ? (
                <FeesStep years={stepYears} fromName={from.name} toName={to.name} />
              ) : (
                <section className="rounded-lg border border-dashed border-border bg-card px-4 py-3 text-sm text-muted-foreground sm:px-5">
                  <span className="font-medium text-foreground">4 · Fee structures.</span> Fees
                  isn&apos;t on, or you can&apos;t configure it: someone who manages Fees copies
                  the fee structures.
                </section>
              )}
              <CurrentStep toYear={to} />
            </>
          )}
        </div>
      </div>
    </div>
  );
}
