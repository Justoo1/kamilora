"use client";

/**
 * Pieces the staff portal screens share: state badges and the audience
 * picker (whole school, grade levels or classes of the current year), used by
 * announcements and by inviting guardians in bulk.
 */

import { useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";

import { FilterInput, StatusPill } from "@/components/erp";
import { queryKeys } from "@/lib/query-keys";
import {
  ANNOUNCEMENT_STATUS_LABELS,
  ANNOUNCEMENT_STATUS_TONES,
  AUDIENCE_LABELS,
  STATE_LABELS,
  STATE_TONES,
  type AccountState,
  type AnnouncementStatus,
  type Audience,
} from "@/lib/portal";
import { fetchAcademicYears, fetchClassOptions, fetchGradeLevels } from "@/lib/school";
import { cn } from "@/lib/utils";

export function StateBadge({ state }: { state: AccountState }) {
  return <StatusPill tone={STATE_TONES[state]}>{STATE_LABELS[state]}</StatusPill>;
}

export function AnnouncementStatusBadge({ status }: { status: AnnouncementStatus }) {
  return <StatusPill tone={ANNOUNCEMENT_STATUS_TONES[status]}>{ANNOUNCEMENT_STATUS_LABELS[status]}</StatusPill>;
}

export function FieldError({ id, message }: { id?: string; message?: string }) {
  if (!message) return null;
  return (
    <p id={id} role="alert" className="text-xs text-destructive">
      {message}
    </p>
  );
}

export function plural(n: number, one: string, many = `${one}s`): string {
  return `${n} ${n === 1 ? one : many}`;
}

// ── Audience picker ───────────────────────────────────────────────────────────

export interface AudienceValue {
  audience: Audience;
  grade_level_ids: string[];
  class_ids: string[];
}

/** Active grade levels, and the current year's classes. */
export function useAudienceOptions(enabled = true) {
  const levels = useQuery({
    queryKey: queryKeys.school.gradeLevels(false),
    queryFn: () => fetchGradeLevels(false),
    enabled,
  });
  const years = useQuery({
    queryKey: queryKeys.school.years(),
    queryFn: fetchAcademicYears,
    enabled,
  });
  const current = years.data?.find((y) => y.is_current) ?? null;
  const classParams = { academic_year_id: current?.id, limit: 200 };
  const classes = useQuery({
    queryKey: queryKeys.school.classes.options(classParams),
    queryFn: () => fetchClassOptions(classParams),
    enabled: enabled && Boolean(current),
  });
  return {
    gradeLevels: (levels.data ?? []).map((l) => ({ id: l.id, name: l.name })),
    classes: (classes.data ?? []).map((c) => ({ id: c.id, name: c.name, hint: c.grade_level })),
    currentYear: current?.name ?? null,
    loading: levels.isLoading || years.isLoading || (Boolean(current) && classes.isLoading),
    noCurrentYear: years.isSuccess && !current,
  };
}

function CheckList({
  label,
  items,
  chosen,
  onChange,
  disabled,
  invalid,
}: {
  label: string;
  items: { id: string; name: string; hint?: string }[];
  chosen: string[];
  onChange: (ids: string[]) => void;
  disabled?: boolean;
  invalid?: boolean;
}) {
  const [q, setQ] = useState("");
  const shown = useMemo(() => {
    const term = q.trim().toLowerCase();
    if (!term) return items;
    return items.filter((i) => `${i.name} ${i.hint ?? ""}`.toLowerCase().includes(term));
  }, [items, q]);
  const set = new Set(chosen);
  const toggle = (id: string) => {
    const next = new Set(set);
    if (next.has(id)) next.delete(id);
    else next.add(id);
    onChange(items.filter((i) => next.has(i.id)).map((i) => i.id));
  };

  return (
    <div
      role="group"
      aria-label={label}
      className={cn(
        "rounded-md border bg-card",
        invalid ? "border-destructive" : "border-border",
      )}
    >
      <div className="flex items-center gap-2 border-b border-border p-2">
        {items.length > 8 && (
          <FilterInput
            type="search"
            className="h-7 flex-1"
            placeholder={`Search ${label.toLowerCase()}`}
            aria-label={`Search ${label.toLowerCase()}`}
            maxLength={100}
            value={q}
            onChange={(e) => setQ(e.target.value)}
          />
        )}
        <span className="ml-auto shrink-0 text-xs text-muted-foreground">{chosen.length} chosen</span>
      </div>
      <ul className="max-h-52 overflow-y-auto p-1">
        {shown.map((item) => (
          <li key={item.id}>
            <label className="flex cursor-pointer items-center gap-2 rounded px-2 py-1 text-[13px] hover:bg-muted/60">
              <input
                type="checkbox"
                className="size-3.5"
                checked={set.has(item.id)}
                disabled={disabled}
                onChange={() => toggle(item.id)}
              />
              <span className="truncate" title={item.name}>
                {item.name}
              </span>
              {item.hint && <span className="ml-auto shrink-0 text-xs text-muted-foreground">{item.hint}</span>}
            </label>
          </li>
        ))}
        {shown.length === 0 && (
          <li className="px-2 py-2 text-[13px] text-muted-foreground">
            {items.length === 0 ? "None set up yet." : "Nothing matches."}
          </li>
        )}
      </ul>
    </div>
  );
}

export function AudiencePicker({
  value,
  onChange,
  disabled,
  errors,
}: {
  value: AudienceValue;
  onChange: (next: AudienceValue) => void;
  disabled?: boolean;
  errors?: { grade_level_ids?: string; class_ids?: string };
}) {
  const options = useAudienceOptions();
  const choices: Audience[] = ["school", "grade_levels", "classes"];

  return (
    <div className="space-y-3">
      <div role="radiogroup" aria-label="Who it is for" className="flex flex-wrap gap-1.5">
        {choices.map((choice) => (
          <button
            key={choice}
            type="button"
            role="radio"
            aria-checked={value.audience === choice}
            disabled={disabled}
            onClick={() => onChange({ ...value, audience: choice })}
            className={cn(
              "rounded-md px-2.5 py-1 text-[13px] transition-colors disabled:opacity-60",
              value.audience === choice
                ? "bg-foreground text-background"
                : "bg-muted text-foreground hover:bg-muted/70",
            )}
          >
            {AUDIENCE_LABELS[choice]}
          </button>
        ))}
      </div>

      {value.audience === "grade_levels" && (
        <>
          <CheckList
            label="Grade levels"
            items={options.gradeLevels}
            chosen={value.grade_level_ids}
            disabled={disabled}
            invalid={Boolean(errors?.grade_level_ids)}
            onChange={(ids) => onChange({ ...value, grade_level_ids: ids })}
          />
          <FieldError message={errors?.grade_level_ids} />
        </>
      )}

      {value.audience === "classes" && (
        <>
          {options.noCurrentYear ? (
            <p className="text-[13px] text-muted-foreground">
              No academic year is marked current, so there are no classes to choose. Set the current year in School.
            </p>
          ) : (
            <>
              {options.currentYear && (
                <p className="text-xs text-muted-foreground">Classes of {options.currentYear}</p>
              )}
              <CheckList
                label="Classes"
                items={options.classes}
                chosen={value.class_ids}
                disabled={disabled}
                invalid={Boolean(errors?.class_ids)}
                onChange={(ids) => onChange({ ...value, class_ids: ids })}
              />
            </>
          )}
          <FieldError message={errors?.class_ids} />
        </>
      )}
    </div>
  );
}

/** What the server needs: only the list the audience uses. */
export function audiencePayload(value: AudienceValue) {
  return {
    audience: value.audience,
    grade_level_ids: value.audience === "grade_levels" ? value.grade_level_ids : [],
    class_ids: value.audience === "classes" ? value.class_ids : [],
  };
}

/** Client-side check matching the server's: a list audience needs a pick. */
export function audienceProblems(value: AudienceValue): { grade_level_ids?: string; class_ids?: string } {
  if (value.audience === "grade_levels" && value.grade_level_ids.length === 0)
    return { grade_level_ids: "Choose at least one grade level." };
  if (value.audience === "classes" && value.class_ids.length === 0)
    return { class_ids: "Choose at least one class." };
  return {};
}
