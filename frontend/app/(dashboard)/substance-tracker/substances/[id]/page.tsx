"use client";

/**
 * A substance and its chain of custody.
 *
 * The balance panel answers two questions the legacy register could not:
 *
 * - **How much is actually left.** Its stored figure was computed with
 *   `@api.depends('study_ids')`, so material drawn for work belonging to no
 *   study never reached it, and the substance reported its full received
 *   amount however much had been used.
 * - **What is out right now.** An open checkout contributed zero removed and
 *   was indistinguishable from a container returned untouched.
 *
 * Both come from the ledger on every read; neither is stored.
 */

import { use, useState } from "react";
import Link from "next/link";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  AlertCircle,
  AlertTriangle,
  Archive,
  ArchiveRestore,
  ArrowDownToLine,
  ArrowUpFromLine,
  Loader2,
  Printer,
} from "lucide-react";
import { Modal } from "@/components/shared/Modal";
import { AccessDenied } from "@/components/shared/AccessDenied";
import { Attachments } from "@/components/shared/Attachments/Attachments";
import { Chatter } from "@/components/shared/Chatter/Chatter";
import { DecimalInput } from "@/components/shared/DecimalInput";
import { EquipmentCombobox, type EquipmentRef } from "@/components/maintenance/EquipmentCombobox";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { Button } from "@/components/ui/button";
import { useSettings } from "@/context/settings-context";
import { ApiError } from "@/lib/api-client";
import { isPastDue } from "@/lib/format";
import { queryKeys } from "@/lib/query-keys";
import {
  DEA_SCHEDULE_LABELS,
  SUBSTANCE_KIND_LABELS,
  archiveSubstance,
  fetchCustodyRecords,
  fetchSubstance,
  fetchSubstanceLabelBlob,
  lookupStudies,
  recordCustody,
  unarchiveSubstance,
  updateCustodyRecord,
  updateSubstance,
  type StudyLookup,
  type SubstanceUsage,
} from "@/lib/substance-tracker";
import { cn } from "@/lib/utils";
import {
  DetailsStoragePanel,
  changedKeys,
  dateErrorFor,
  draftFrom,
  useMassVolumeUoms,
  type Draft,
} from "./DetailsStoragePanel";

function messageFor(err: unknown): string {
  if (err instanceof ApiError) return err.message;
  if (err instanceof Error) return err.message;
  return "Something went wrong. Please try again.";
}

/** `<input type="datetime-local">` reads/writes local wall-clock time with no
 *  timezone offset, so this formats in the browser's own local time rather
 *  than `toISOString()`'s UTC — the reverse direction of `fromLocalInput`. */
function toLocalInput(date: Date): string {
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}T${pad(date.getHours())}:${pad(date.getMinutes())}`;
}

/** The value a datetime-local input hands back has no timezone of its own —
 *  `new Date(...)` on it is interpreted in the browser's local zone, which is
 *  what was entered, so this is just the ISO string the API expects. */
function fromLocalInput(value: string): string {
  return new Date(value).toISOString();
}

const SUBSTANCE_TABS = [
  { id: "details", label: "Details & Storage" },
  { id: "custody", label: "Usage" },
  { id: "attachments", label: "Attachments" },
] as const;

type SubstanceTabId = (typeof SUBSTANCE_TABS)[number]["id"];

function SubstanceTabStrip({
  active,
  onSelect,
}: {
  active: SubstanceTabId;
  onSelect: (id: SubstanceTabId) => void;
}) {
  return (
    <div
      role="tablist"
      aria-label="Record tabs"
      className="mb-4 flex flex-wrap gap-1 border-b border-border"
    >
      {SUBSTANCE_TABS.map((t) => (
        <button
          key={t.id}
          type="button"
          role="tab"
          aria-selected={active === t.id}
          onClick={() => onSelect(t.id)}
          className={cn(
            "-mb-px border-b-2 px-3 py-2 text-sm font-medium",
            active === t.id
              ? "border-primary text-foreground"
              : "border-transparent text-muted-foreground hover:text-foreground",
          )}
        >
          {t.label}
        </button>
      ))}
    </div>
  );
}

function Stat({
  label,
  value,
  unit,
  tone,
}: {
  label: string;
  value: string;
  unit?: string;
  tone?: "warn";
}) {
  return (
    <div className="rounded-md border border-border p-3">
      <p className="text-xs text-muted-foreground">{label}</p>
      <p
        className={cn(
          "text-lg font-semibold tabular-nums",
          tone === "warn" ? "text-destructive" : "text-foreground",
        )}
      >
        {value}
        {unit && <span className="ml-1 text-sm font-normal text-muted-foreground">{unit}</span>}
      </p>
    </div>
  );
}

function CheckOutDialog({
  open,
  onClose,
  onSubmit,
  pending,
  error,
  studies,
}: {
  open: boolean;
  onClose: () => void;
  onSubmit: (data: {
    datetime_out: string;
    starting_weight: string;
    ending_weight?: string;
    datetime_in?: string;
    balance_used_equipment_id?: string;
    study_id?: string;
    study_number?: string;
  }) => void;
  pending: boolean;
  error: string | null;
  /** This substance's own linked studies (one-to-many, Projects' own
   *  "Link a substance" — see `study_radar/services/substance_bridge.py`).
   *  Tagging a withdrawal with one is what lets that study's own Test
   *  Substances tab show how much of it was used for its own work, as
   *  opposed to the register-wide total. Omit it for a draw that belongs to
   *  no particular study — method development, reagent QC, and the like. */
  studies: StudyLookup[];
}) {
  const [datetimeOut, setDatetimeOut] = useState(() => toLocalInput(new Date()));
  const [starting, setStarting] = useState("");
  const [datetimeIn, setDatetimeIn] = useState("");
  const [ending, setEnding] = useState("");
  const [balance, setBalance] = useState<EquipmentRef | null>(null);
  const [studyId, setStudyId] = useState("");
  const [studyNumber, setStudyNumber] = useState("");

  if (!open) return null;

  const ready = datetimeOut !== "" && starting !== "" && (!ending || datetimeIn !== "");

  return (
    <Modal open onClose={onClose} title="Record a withdrawal" maxWidth="max-w-lg">
      <form
        className="space-y-4"
        onSubmit={(e) => {
          e.preventDefault();
          if (!ready || pending) return;
          onSubmit({
            datetime_out: fromLocalInput(datetimeOut),
            starting_weight: starting,
            ending_weight: ending || undefined,
            datetime_in: ending ? fromLocalInput(datetimeIn) : undefined,
            balance_used_equipment_id: balance?.id,
            study_id: studyId || undefined,
            study_number: studyNumber.trim() || undefined,
          });
        }}
      >
        <div className="grid grid-cols-2 gap-3">
          <div>
            <label
              htmlFor="sr-datetime-out"
              className="block text-xs font-medium text-muted-foreground mb-1"
            >
              Withdrawn at <span className="text-destructive">*</span>
            </label>
            <input
              id="sr-datetime-out"
              type="datetime-local"
              value={datetimeOut}
              onChange={(e) => setDatetimeOut(e.target.value)}
              className="flex h-9 w-full rounded-md border border-input bg-transparent px-2.5 text-sm shadow-xs outline-none"
            />
          </div>
          <div>
            <label
              htmlFor="sr-start-weight"
              className="block text-xs font-medium text-muted-foreground mb-1"
            >
              Starting weight <span className="text-destructive">*</span>
            </label>
            <DecimalInput
              id="sr-start-weight"
              value={starting}
              onChange={setStarting}
              decimalPlaces={4}
              className="h-9"
            />
          </div>
        </div>

        <div>
          <label
            htmlFor="sr-study"
            className="block text-xs font-medium text-muted-foreground mb-1"
          >
            Study
          </label>
          <select
            id="sr-study"
            value={studyId}
            onChange={(e) => {
              setStudyId(e.target.value);
              // Picking a study fills its number; "No particular study" clears
              // it so a number can be typed for work outside Projects.
              const picked = studies.find((s) => s.id === e.target.value);
              setStudyNumber(picked?.study_number ?? "");
            }}
            className="flex h-9 w-full rounded-md border border-input bg-transparent px-2.5 text-sm shadow-xs outline-none"
          >
            <option value="">No particular study</option>
            {studies.map((study) => (
              <option key={study.id} value={study.id}>
                {study.study_number ? `${study.study_number} — ${study.title}` : study.title}
              </option>
            ))}
          </select>
          {studies.length === 0 && (
            <p className="mt-1 text-xs text-muted-foreground">
              Link this substance to a study first if this draw is for one.
            </p>
          )}
        </div>

        <div>
          <label
            htmlFor="sr-study-number"
            className="block text-xs font-medium text-muted-foreground mb-1"
          >
            Study number
          </label>
          <input
            id="sr-study-number"
            type="text"
            maxLength={32}
            value={studyNumber}
            onChange={(e) => setStudyNumber(e.target.value)}
            readOnly={!!studyId}
            title={studyId ? "Taken from the selected study" : undefined}
            placeholder="Filled from the study, or type one"
            className="flex h-9 w-full rounded-md border border-input bg-transparent px-2.5 text-sm shadow-xs outline-none read-only:bg-muted/40"
          />
        </div>

        <div className="grid grid-cols-2 gap-3">
          <div>
            <label
              htmlFor="sr-end-weight"
              className="block text-xs font-medium text-muted-foreground mb-1"
            >
              Ending weight
            </label>
            <DecimalInput
              id="sr-end-weight"
              value={ending}
              onChange={(value) => {
                setEnding(value);
                // Defaults to the moment it's entered — the common case is
                // weighing back in right away — but stays editable since this
                // is also how a backdated same-visit withdrawal gets entered.
                if (value && !datetimeIn) setDatetimeIn(toLocalInput(new Date()));
              }}
              decimalPlaces={4}
              placeholder="Leave blank if still out"
              className="h-9"
            />
          </div>
          <div>
            <label
              htmlFor="sr-datetime-in"
              className="block text-xs font-medium text-muted-foreground mb-1"
            >
              Returned at{ending && <span className="text-destructive"> *</span>}
            </label>
            <input
              id="sr-datetime-in"
              type="datetime-local"
              value={datetimeIn}
              onChange={(e) => setDatetimeIn(e.target.value)}
              disabled={!ending}
              className="flex h-9 w-full rounded-md border border-input bg-transparent px-2.5 text-sm shadow-xs outline-none disabled:opacity-50"
            />
          </div>
        </div>
        <p className="text-xs text-muted-foreground">
          Leave the ending weight blank while the container is on the bench. It
          stays listed as out until you weigh it back in — that is a different
          thing from having used nothing.
        </p>

        <div>
          <label className="block text-xs font-medium text-muted-foreground mb-1">
            Balance used
          </label>
          <EquipmentCombobox value={balance} onChange={setBalance} usage="weighing" />
        </div>

        {error && (
          <div className="flex items-start gap-2 rounded-md border border-destructive/40 bg-destructive/10 p-3 text-sm text-destructive">
            <AlertCircle className="h-4 w-4 mt-0.5 shrink-0" />
            <span>{error}</span>
          </div>
        )}

        <div className="flex justify-end gap-2 pt-2">
          <Button type="button" variant="outline" onClick={onClose} disabled={pending}>
            Cancel
          </Button>
          <Button type="submit" disabled={!ready || pending}>
            {pending ? "Recording…" : "Record"}
          </Button>
        </div>
      </form>
    </Modal>
  );
}

/**
 * The ending weight is a measured custody value, not a note — defaulting or
 * skipping it would put a fabricated weight on a controlled substance's
 * chain-of-custody record. Unlike a deletion "reason", there is no honest
 * placeholder for it, so this stays a real form instead of being removed.
 */
function ReturnDialog({
  usage,
  onClose,
  onSubmit,
  pending,
  error,
}: {
  usage: SubstanceUsage | null;
  onClose: () => void;
  onSubmit: (data: { ending_weight: string; datetime_in: string }) => void;
  pending: boolean;
  error: string | null;
}) {
  const [ending, setEnding] = useState("");
  const [datetimeIn, setDatetimeIn] = useState(() => toLocalInput(new Date()));

  if (!usage) return null;

  const ready = ending !== "" && datetimeIn !== "";

  return (
    <Modal open onClose={onClose} title="Weigh the container back in" maxWidth="max-w-sm">
      <form
        className="space-y-4"
        onSubmit={(e) => {
          e.preventDefault();
          if (!ready || pending) return;
          onSubmit({
            ending_weight: ending,
            datetime_in: fromLocalInput(datetimeIn),
          });
        }}
      >
        <div>
          <label
            htmlFor="sr-return-weight"
            className="block text-xs font-medium text-muted-foreground mb-1"
          >
            Ending weight <span className="text-destructive">*</span>
          </label>
          <DecimalInput
            id="sr-return-weight"
            value={ending}
            onChange={setEnding}
            decimalPlaces={4}
            autoFocus
            className="h-9"
          />
        </div>

        <div>
          <label
            htmlFor="sr-return-datetime-in"
            className="block text-xs font-medium text-muted-foreground mb-1"
          >
            Returned at <span className="text-destructive">*</span>
          </label>
          <input
            id="sr-return-datetime-in"
            type="datetime-local"
            value={datetimeIn}
            onChange={(e) => setDatetimeIn(e.target.value)}
            className="flex h-9 w-full rounded-md border border-input bg-transparent px-2.5 text-sm shadow-xs outline-none"
          />
        </div>

        {error && (
          <div className="flex items-start gap-2 rounded-md border border-destructive/40 bg-destructive/10 p-3 text-sm text-destructive">
            <AlertCircle className="h-4 w-4 mt-0.5 shrink-0" />
            <span>{error}</span>
          </div>
        )}

        <div className="flex justify-end gap-2 pt-2">
          <Button type="button" variant="outline" onClick={onClose} disabled={pending}>
            Cancel
          </Button>
          <Button type="submit" disabled={!ready || pending}>
            {pending ? "Recording…" : "Return"}
          </Button>
        </div>
      </form>
    </Modal>
  );
}

function SubstanceDetailContent({ id }: { id: string }) {
  const queryClient = useQueryClient();
  const { settings } = useSettings();
  const [checkingOut, setCheckingOut] = useState(false);
  const [returningUsage, setReturningUsage] = useState<SubstanceUsage | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [printing, setPrinting] = useState(false);
  // Details/Storage is locked until Edit is pressed — a deliberate reversal
  // of the always-editable pattern this page started with, so a reader
  // browsing the register doesn't accidentally leave a field half-changed.
  const [isEditing, setIsEditing] = useState(false);
  const [tab, setTab] = useState<SubstanceTabId>("details");

  const { data: substance, isLoading } = useQuery({
    queryKey: queryKeys.substanceTracker.substances.detail(id),
    queryFn: () => fetchSubstance(id),
  });
  const massVolumeUoms = useMassVolumeUoms();

  const { data: custody = [] } = useQuery({
    queryKey: queryKeys.substanceTracker.substances.custody(id),
    queryFn: () => fetchCustodyRecords(id),
    enabled: Boolean(substance),
  });

  // Every study a withdrawal could be tagged with, plus every study any past
  // withdrawal already was — the second set can outlive the first once a
  // study is unbooked, since that only removes the join row, not the
  // history that was already recorded against it.
  const studyIds = Array.from(
    new Set([
      ...(substance?.study_ids ?? []),
      ...custody.map((u) => u.study_id).filter((v): v is string => v != null),
    ]),
  ).sort();
  const { data: studyLookup = [] } = useQuery({
    queryKey: queryKeys.substanceTracker.studyLookup({ ids: studyIds }),
    queryFn: () => lookupStudies({ ids: studyIds }),
    enabled: studyIds.length > 0,
    staleTime: 60_000,
  });
  const studyLabel = (studyId: string | null) => {
    if (!studyId) return null;
    const study = studyLookup.find((s) => s.id === studyId);
    if (!study) return null;
    return study.study_number ? `${study.study_number} — ${study.title}` : study.title;
  };

  // Seed the Details/Storage draft from the substance, and re-seed whenever
  // the server hands back a newer version (after a save) — the same
  // during-render pattern the Projects detail page uses, so a save never
  // paints one frame of the old values before correcting itself.
  const [seeded, setSeeded] = useState<{ version: number; draft: Draft } | null>(
    null,
  );
  if (substance && seeded?.version !== substance.version) {
    setSeeded({ version: substance.version, draft: draftFrom(substance) });
  }
  const draft = seeded?.draft ?? null;
  const setDraft = (update: (current: Draft) => Draft) =>
    setSeeded((current) =>
      current ? { ...current, draft: update(current.draft) } : current,
    );

  const changed = substance && draft ? changedKeys(substance, draft) : [];
  const isDirty = changed.length > 0;
  const dateError = draft ? dateErrorFor(draft) : null;

  function invalidate() {
    queryClient.invalidateQueries({
      queryKey: queryKeys.substanceTracker.substances.all(),
    });
    queryClient.invalidateQueries({
      queryKey: queryKeys.substanceTracker.substances.custody(id),
    });
  }

  const save = useMutation({
    mutationFn: () => {
      if (!substance || !draft) throw new Error("Nothing to save");
      const payload: Record<string, unknown> = {};
      for (const key of changed) {
        if (key === "is_exclude_from_mss") {
          payload[key] = draft.is_exclude_from_mss;
        } else if (key === "storage_option_ids") {
          payload[key] = draft.storage_option_ids;
        } else if (key === "study_ids") {
          payload[key] = draft.study_ids;
        } else if (key === "barcode_print_size") {
          payload[key] = Number(draft.barcode_print_size) || 100;
        } else {
          payload[key] = draft[key] || null;
        }
      }
      return updateSubstance(id, {
        ...payload,
        // Sent so a concurrent edit is a 409 rather than a silent overwrite.
        expected_version: substance.version,
      });
    },
    onSuccess: (updated) => {
      setError(null);
      setIsEditing(false);
      queryClient.setQueryData(queryKeys.substanceTracker.substances.detail(id), updated);
      invalidate();
    },
    onError: (err) => setError(messageFor(err)),
  });

  const archiveToggle = useMutation({
    mutationFn: () =>
      substance?.is_active ? archiveSubstance(id) : unarchiveSubstance(id),
    onSuccess: (updated) => {
      setError(null);
      queryClient.setQueryData(queryKeys.substanceTracker.substances.detail(id), updated);
      invalidate();
    },
    onError: (err) => setError(messageFor(err)),
  });

  const draw = useMutation({
    mutationFn: (data: Parameters<typeof recordCustody>[1]) =>
      recordCustody(id, data),
    onSuccess: () => {
      setError(null);
      setCheckingOut(false);
      invalidate();
    },
    onError: (err) => setError(messageFor(err)),
  });

  const closeOut = useMutation({
    mutationFn: ({
      usage,
      ending_weight,
      datetime_in,
    }: {
      usage: SubstanceUsage;
      ending_weight: string;
      datetime_in: string;
    }) => updateCustodyRecord(id, usage.id, { ending_weight, datetime_in }),
    onSuccess: () => {
      setError(null);
      setReturningUsage(null);
      invalidate();
    },
    onError: (err) => setError(messageFor(err)),
  });

  async function printLabel() {
    const win = window.open("", "_blank");
    try {
      setPrinting(true);
      const blob = await fetchSubstanceLabelBlob(id);
      const url = URL.createObjectURL(blob);
      if (win) win.location.href = url;
      else window.open(url, "_blank");
      setTimeout(() => URL.revokeObjectURL(url), 60_000);
    } catch (err) {
      win?.close();
      setError(messageFor(err));
    } finally {
      setPrinting(false);
    }
  }

  if (isLoading || !substance || !draft) {
    return <div className="p-6 text-sm text-muted-foreground">Loading substance…</div>;
  }

  const balance = substance.balance;
  const expired = isPastDue(substance.expiration_date, settings.timezone);
  const amountUnit = massVolumeUoms.find(
    (u) => u.id === substance.amount_received_unit_id,
  )?.label;

  return (
    <div className="flex flex-col h-full overflow-auto">
      <div className="flex items-center justify-between px-4 py-2 border-b border-border bg-card/50 shrink-0 gap-2 flex-wrap">
        <div className="flex items-center gap-2 text-sm min-w-0">
          <Link
            href="/substance-tracker/substances"
            className="text-muted-foreground hover:text-primary"
          >
            Substances
          </Link>
          <span className="text-muted-foreground">/</span>
          <span className="font-mono font-semibold text-primary">
            {substance.number}
          </span>
          {substance.dea_schedule && (
            <span className="rounded-full bg-amber-500/10 px-2 py-0.5 text-xs font-medium text-amber-700 dark:text-amber-400">
              {DEA_SCHEDULE_LABELS[substance.dea_schedule]}
            </span>
          )}
          {!substance.is_active && (
            <span className="rounded-full bg-muted px-2 py-0.5 text-xs font-medium text-muted-foreground">
              Archived
            </span>
          )}
          {expired && (
            <span className="rounded-full bg-rose-50 px-2 py-0.5 text-xs font-medium text-rose-700 dark:bg-rose-950 dark:text-rose-300">
              Expired
            </span>
          )}
          {isEditing && isDirty && (
            <span className="text-xs text-muted-foreground">· unsaved changes</span>
          )}
        </div>
        <div className="flex items-center gap-1.5 shrink-0">
          {isEditing ? (
            <>
              <Button
                size="sm"
                variant="outline"
                className="h-7 px-3 text-xs"
                disabled={save.isPending}
                onClick={() => {
                  setSeeded({ version: substance.version, draft: draftFrom(substance) });
                  setError(null);
                  setIsEditing(false);
                }}
              >
                Discard
              </Button>
              <Button
                size="sm"
                className="h-7 px-3 text-xs"
                disabled={!isDirty || !!dateError || save.isPending}
                onClick={() => save.mutate()}
              >
                {save.isPending ? "Saving…" : "Save"}
              </Button>
            </>
          ) : (
            <PermissionGate appId="substance_tracker" action="update">
              <Button
                size="sm"
                variant="outline"
                className="h-7 px-3 text-xs"
                onClick={() => setIsEditing(true)}
              >
                Edit
              </Button>
            </PermissionGate>
          )}
          <Button
            size="sm"
            variant="outline"
            className="h-7 gap-1.5"
            disabled={printing}
            onClick={printLabel}
          >
            {printing ? (
              <Loader2 className="h-3.5 w-3.5 animate-spin" />
            ) : (
              <Printer className="h-3.5 w-3.5" />
            )}
            Print barcode
          </Button>
          <PermissionGate appId="substance_tracker" action="archive">
            <Button
              size="sm"
              variant="outline"
              className="h-7 gap-1.5"
              disabled={archiveToggle.isPending}
              onClick={() => archiveToggle.mutate()}
            >
              {substance.is_active ? (
                <Archive className="h-3.5 w-3.5" />
              ) : (
                <ArchiveRestore className="h-3.5 w-3.5" />
              )}
              {substance.is_active ? "Archive" : "Reactivate"}
            </Button>
          </PermissionGate>
          <PermissionGate appId="substance_tracker" action="record_custody">
            <Button
              size="sm"
              className="h-7 gap-1.5"
              disabled={expired}
              title={expired ? "This substance has expired and cannot be withdrawn." : undefined}
              onClick={() => setCheckingOut(true)}
            >
              <ArrowUpFromLine className="h-3.5 w-3.5" />
              Withdraw
            </Button>
          </PermissionGate>
        </div>
      </div>

      {error && (
        <div className="flex items-start gap-2 mx-4 mt-3 rounded-md border border-destructive/40 bg-destructive/10 px-3 py-2 text-sm text-destructive">
          <AlertCircle className="h-4 w-4 mt-0.5 shrink-0" />
          <span>{error}</span>
        </div>
      )}

      <div className="p-6 space-y-8">
        <section>
          <h2 className="text-sm font-semibold text-foreground mb-1">
            {substance.name ?? substance.number} ·{" "}
            <span className="font-normal text-muted-foreground">
              {SUBSTANCE_KIND_LABELS[substance.kind]}
            </span>
          </h2>
          <div className="border-b border-border mb-4" />

          {balance && (
            <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
              <Stat label="Received" value={balance.amount_received} unit={amountUnit} />
              <Stat label="Removed" value={balance.total_removed} unit={amountUnit} />
              <Stat
                label="Remaining"
                value={balance.amount_remaining}
                unit={amountUnit}
                tone={balance.is_overdrawn ? "warn" : undefined}
              />
              <Stat label="Out on the bench" value={String(balance.open_checkouts)} />
            </div>
          )}

          {balance?.is_overdrawn && (
            <div className="mt-3 flex items-start gap-2 rounded-md border border-destructive/40 bg-destructive/10 p-3 text-sm text-destructive">
              <AlertTriangle className="h-4 w-4 mt-0.5 shrink-0" />
              <span>
                The ledger says more has left this container than ever entered
                it. Shown rather than hidden: it is a real discrepancy that needs
                explaining.
              </span>
            </div>
          )}
        </section>

        <SubstanceTabStrip active={tab} onSelect={setTab} />

        {tab === "details" && (
          <>
            <DetailsStoragePanel
              draft={draft}
              setDraft={setDraft}
              readOnly={!isEditing}
            />
            <Chatter resModel="st_substance" resId={id} />
          </>
        )}

        {tab === "custody" && (
          <section>
            <h2 className="text-sm font-semibold text-foreground mb-1">
              Usage
            </h2>
            <div className="border-b border-border mb-4" />

            {custody.length === 0 ? (
              <p className="text-sm text-muted-foreground">
                Nothing has been withdrawn from this container yet.
              </p>
            ) : (
              <div className="overflow-x-auto rounded-md border border-border">
                <table className="w-full text-sm">
                  <thead className="bg-muted/40">
                    <tr className="border-b border-border">
                      {["Out", "Start", "End", "Removed", "In", "Study", "Study No.", "Status", ""].map(
                        (heading) => (
                          <th
                            key={heading}
                            scope="col"
                            className="text-left px-3 py-2 text-xs font-semibold text-muted-foreground"
                          >
                            {heading}
                          </th>
                        ),
                      )}
                    </tr>
                  </thead>
                  <tbody>
                    {custody.map((usage) => (
                      <tr
                        key={usage.id}
                        className="border-b border-border last:border-0"
                      >
                        <td className="px-3 py-2 text-xs whitespace-nowrap">
                          {new Date(usage.datetime_out).toLocaleString()}
                        </td>
                        <td className="px-3 py-2 text-xs tabular-nums">
                          {usage.starting_weight}
                        </td>
                        <td className="px-3 py-2 text-xs tabular-nums">
                          {usage.ending_weight ?? "—"}
                        </td>
                        <td className="px-3 py-2 text-xs tabular-nums font-medium">
                          {usage.amount_removed}
                        </td>
                        <td className="px-3 py-2 text-xs whitespace-nowrap">
                          {usage.datetime_in
                            ? new Date(usage.datetime_in).toLocaleString()
                            : "—"}
                        </td>
                        <td className="px-3 py-2 text-xs">
                          {studyLabel(usage.study_id) ?? "—"}
                        </td>
                        <td className="px-3 py-2 text-xs whitespace-nowrap">
                          {usage.study_number ?? "—"}
                        </td>
                        <td className="px-3 py-2">
                          <span
                            className={cn(
                              "inline-flex rounded-full px-2 py-0.5 text-[11px] font-medium",
                              usage.is_open
                                ? "bg-amber-500/10 text-amber-700 dark:text-amber-400"
                                : "bg-muted text-muted-foreground",
                            )}
                          >
                            {usage.is_open ? "Out" : "Returned"}
                          </span>
                        </td>
                        <td className="px-3 py-2">
                          {usage.is_open && (
                            <PermissionGate
                              appId="substance_tracker"
                              action="record_custody"
                            >
                              <button
                                className="inline-flex items-center gap-1 text-xs text-primary hover:underline"
                                onClick={() => {
                                  setError(null);
                                  setReturningUsage(usage);
                                }}
                              >
                                <ArrowDownToLine className="h-3 w-3" />
                                Return
                              </button>
                            </PermissionGate>
                          )}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </section>
        )}

        {tab === "attachments" && (
          <Attachments resModel="st_substance" resId={id} startFolded={false} />
        )}
      </div>

      <CheckOutDialog
        key={String(checkingOut)}
        open={checkingOut}
        onClose={() => {
          setCheckingOut(false);
          setError(null);
        }}
        onSubmit={(data) => draw.mutate(data)}
        pending={draw.isPending}
        error={error}
        studies={studyLookup.filter((s) => substance.study_ids.includes(s.id))}
      />

      <ReturnDialog
        key={returningUsage?.id ?? "none"}
        usage={returningUsage}
        onClose={() => {
          setReturningUsage(null);
          setError(null);
        }}
        onSubmit={(data) => {
          if (!returningUsage) return;
          closeOut.mutate({ usage: returningUsage, ...data });
        }}
        pending={closeOut.isPending}
        error={error}
      />
    </div>
  );
}

export default function SubstanceDetailPage({
  params,
}: {
  params: Promise<{ id: string }>;
}) {
  const { id } = use(params);
  return (
    <PermissionGate appId="substance_tracker" action="read" fallback={<AccessDenied />}>
      <SubstanceDetailContent id={id} />
    </PermissionGate>
  );
}
