"use client";

/**
 * Fill in a School config list (grade levels, programmes, closures) from the
 * ready-made Ghanaian lists. The API says what each item is (new, already
 * there, or can't be added and why) and which ones fit the school, read from
 * the school type and grade levels; those start ticked. Adding only ever adds:
 * nothing already in the list is changed.
 *
 * Closures are dated, so they come for one academic year (the current one to
 * start with), picked at the top.
 */

import { useMemo, useState } from "react";
import Link from "next/link";
import { useMutation, useQuery } from "@tanstack/react-query";

import { Modal } from "@/components/shared/Modal";
import { SearchableSelect } from "@/components/shared/SearchableSelect";
import { GhostButton, PrimaryButton, StatusPill } from "@/components/erp";
import { formErrorFrom } from "@/lib/api-errors";
import { queryKeys } from "@/lib/query-keys";
import {
  PERIOD_PRESET_LABELS,
  fetchAcademicYears,
  fetchSetupPresets,
  populateSetupPresets,
  type PeriodPresetKey,
  type PresetCatalog,
  type PresetItem,
  type PresetPopulateResult,
  type SetupPresetKind,
} from "@/lib/school";
import { toast } from "@/lib/toast";
import { useSettings } from "@/context/settings-context";

const listLevels = (keys: PeriodPresetKey[]) => {
  const labels = keys.map((k) => PERIOD_PRESET_LABELS[k]);
  return labels.length > 1 ? `${labels.slice(0, -1).join(", ")} and ${labels.at(-1)}` : labels[0];
};

/** The note above the list: what the school looks like, or how to tell us. */
export function DetectedSchool({
  levels,
  reason,
  extra,
}: {
  levels: PeriodPresetKey[];
  reason: string | null;
  extra?: React.ReactNode;
}) {
  if (!levels.length) {
    return (
      <div className="rounded-md border border-border bg-muted/30 px-3 py-2 text-[13px] text-muted-foreground">
        We couldn&apos;t tell the school&apos;s level from its school type or grade levels, so
        nothing is ticked. Tick what you need, or set the school type (e.g. &quot;Primary and
        JHS&quot;) on the{" "}
        <Link href="/school/config/profile" className="text-primary hover:underline">
          School Profile
        </Link>
        .
      </div>
    );
  }
  return (
    <div className="rounded-md border border-border bg-muted/30 px-3 py-2 text-[13px]">
      <p>
        Your school looks like <strong>{listLevels(levels)}</strong>.{" "}
        <span className="text-muted-foreground">{reason}</span>
      </p>
      {extra}
    </div>
  );
}

/** A closure's dates in the company's format; anything else as the server
 * wrote it. */
function itemDetail(item: PresetItem, formatDate: (iso: string) => string): string | null {
  if (!item.start) return item.detail;
  const when =
    item.end && item.end !== item.start
      ? `${formatDate(item.start)} – ${formatDate(item.end)}`
      : formatDate(item.start);
  return item.outside_terms ? `${when}. Falls outside the terms.` : when;
}

function statusPill(item: PresetItem) {
  if (item.status === "exists") return <StatusPill tone="neutral">Already added</StatusPill>;
  if (item.status === "blocked") return <StatusPill tone="warn">Can&apos;t add</StatusPill>;
  return null;
}

function Body({
  kind,
  data,
  yearId,
  onClose,
  onDone,
}: {
  kind: SetupPresetKind;
  data: PresetCatalog;
  yearId: string;
  onClose: () => void;
  onDone: () => void;
}) {
  const { formatDate } = useSettings();
  const all = useMemo(() => data.groups.flatMap((g) => g.items), [data]);
  const [picked, setPicked] = useState<Set<string>>(
    () => new Set(all.filter((i) => i.suggested).map((i) => i.key)),
  );
  const [result, setResult] = useState<PresetPopulateResult | null>(null);

  const mutation = useMutation({
    mutationFn: () =>
      populateSetupPresets(kind, {
        items: [...picked],
        ...(kind === "closures" && yearId ? { academic_year_id: yearId } : {}),
      }),
    onSuccess: (res) => {
      // The catalog itself refetches on the next opening (staleTime 0);
      // refreshing it now would remount this and lose the summary below.
      onDone();
      toast("Saved");
      // Close unless something was skipped: then say what and why.
      if (res.skipped.length) setResult(res);
      else onClose();
    },
  });

  const toggle = (key: string, on: boolean) =>
    setPicked((prev) => {
      const next = new Set(prev);
      if (on) next.add(key);
      else next.delete(key);
      return next;
    });

  if (result) {
    return (
      <div className="space-y-3 text-sm">
        <p>
          Added {result.created.length} item{result.created.length === 1 ? "" : "s"}. These were
          left out:
        </p>
        <ul className="list-disc space-y-1 pl-5 text-[13px]">
          {result.skipped.map((s) => (
            <li key={s.label}>
              <strong>{s.label}</strong>: <span className="text-muted-foreground">{s.reason}</span>
            </li>
          ))}
        </ul>
        <div className="flex justify-end">
          <PrimaryButton onClick={onClose}>Done</PrimaryButton>
        </div>
      </div>
    );
  }

  const addable = all.filter((i) => i.status === "new").length;
  const disabledReason =
    addable === 0
      ? "Everything here is already in the list."
      : picked.size === 0
        ? "Tick at least one."
        : undefined;

  return (
    <div className="space-y-4 text-sm">
      {data.groups.map((g) => {
        const fresh = g.items.filter((i) => i.status === "new");
        const allOn = fresh.length > 0 && fresh.every((i) => picked.has(i.key));
        return (
          <fieldset key={g.key} className="rounded-md border border-border">
            <legend className="sr-only">{g.label}</legend>
            <div className="flex flex-wrap items-center justify-between gap-2 border-b border-border bg-muted/30 px-3 py-2">
              <div className="min-w-0">
                <p className="font-medium">{g.label}</p>
                <p className="text-xs text-muted-foreground">{g.description}</p>
              </div>
              {fresh.length > 0 && (
                <label className="flex items-center gap-2 text-[13px]">
                  <input
                    type="checkbox"
                    className="size-3.5"
                    checked={allOn}
                    onChange={(e) => fresh.forEach((i) => toggle(i.key, e.target.checked))}
                    aria-label={`Tick every ${g.label} item`}
                  />
                  All
                </label>
              )}
            </div>
            <ul className="divide-y divide-border">
              {g.items.map((item) => {
                const disabled = item.status !== "new";
                return (
                  <li key={item.key} className="px-3 py-2">
                    <label
                      className={`flex items-start gap-2 ${disabled ? "cursor-not-allowed opacity-70" : "cursor-pointer"}`}
                      title={item.reason ?? undefined}
                    >
                      <input
                        type="checkbox"
                        className="mt-0.5 size-3.5"
                        disabled={disabled}
                        checked={!disabled && picked.has(item.key)}
                        onChange={(e) => toggle(item.key, e.target.checked)}
                      />
                      <span className="min-w-0 flex-1">
                        <span className="flex flex-wrap items-center gap-2">
                          <span className="font-medium">{item.label}</span>
                          {statusPill(item)}
                        </span>
                        {itemDetail(item, formatDate) && (
                          <span className="block text-xs text-muted-foreground">
                            {itemDetail(item, formatDate)}
                          </span>
                        )}
                        {item.status === "blocked" && item.reason && (
                          <span className="block text-xs text-amber-700 dark:text-amber-400">
                            {item.reason}
                          </span>
                        )}
                        {item.note && item.status === "new" && (
                          <span className="block text-xs text-amber-700 dark:text-amber-400">
                            {item.note}
                          </span>
                        )}
                      </span>
                    </label>
                  </li>
                );
              })}
            </ul>
          </fieldset>
        );
      })}

      {mutation.error && (
        <p className="text-[13px] text-destructive">
          {formErrorFrom(mutation.error, "Couldn't add them.")}
        </p>
      )}

      <div className="flex flex-wrap items-center justify-between gap-2 pt-1">
        <span className="text-[13px] text-muted-foreground">
          {picked.size} ticked · you can edit or delete anything afterwards
        </span>
        <div className="flex items-center gap-2">
          <GhostButton onClick={onClose}>Cancel</GhostButton>
          <PrimaryButton
            onClick={() => mutation.mutate()}
            disabled={mutation.isPending || !!disabledReason}
            title={disabledReason}
          >
            {mutation.isPending ? "Saving…" : `Add ${picked.size}`}
          </PrimaryButton>
        </div>
      </div>
    </div>
  );
}

export function SetupPresetDialog({
  open,
  onClose,
  kind,
  title,
  onDone,
}: {
  open: boolean;
  onClose: () => void;
  kind: SetupPresetKind;
  title: string;
  /** Refresh the page's own queries after adding. */
  onDone: () => void;
}) {
  const withYear = kind === "closures";
  const [yearId, setYearId] = useState("");

  const years = useQuery({
    queryKey: queryKeys.school.years(),
    queryFn: fetchAcademicYears,
    enabled: open && withYear,
  });
  const { data, error } = useQuery({
    queryKey: queryKeys.school.setupPresets(kind, yearId),
    queryFn: () => fetchSetupPresets(kind, yearId || undefined),
    enabled: open,
    staleTime: 0,
  });
  // The year the dates are for: the one picked, else the API's (the current).
  const shownYear = yearId || data?.academic_year?.id || "";

  const close = () => {
    setYearId("");
    onClose();
  };

  return (
    <Modal open={open} onClose={close} title={title} maxWidth="max-w-3xl">
      {error ? (
        <p className="text-sm text-destructive">{formErrorFrom(error, "Couldn't load the list.")}</p>
      ) : !data ? (
        <p className="text-sm text-muted-foreground">Loading…</p>
      ) : (
        <div className="space-y-4">
          <DetectedSchool levels={data.detected_levels} reason={data.reason} />
          {withYear && (
            <div className="max-w-xs">
              <label className="text-[13px] font-medium" htmlFor="preset-year">
                Academic year
              </label>
              <SearchableSelect
                id="preset-year"
                value={shownYear}
                onChange={setYearId}
                placeholder="Pick a year"
                options={(years.data ?? []).map((y) => ({ value: y.id, label: y.name }))}
              />
            </div>
          )}
          {withYear && !data.academic_year ? (
            <p className="text-sm text-muted-foreground">
              Add an academic year first: the dates come from it.{" "}
              <Link href="/school/config/academic-years" className="text-primary hover:underline">
                Academic years
              </Link>
            </p>
          ) : (
            <Body
              // A new list (another year, or after adding) starts fresh.
              key={`${shownYear}|${data.groups.map((g) => g.items.map((i) => i.status).join()).join()}`}
              kind={kind}
              data={data}
              yearId={shownYear}
              onClose={close}
              onDone={onDone}
            />
          )}
        </div>
      )}
    </Modal>
  );
}
