"use client";

/**
 * Book a substance into its register.
 *
 * The number and the barcode are not asked for: the number is drawn from this
 * module's per-register sequence and the barcode is a checked EAN-13 the server
 * guarantees is unused. The legacy form let both be typed, which is part of how
 * it ended up with duplicates.
 *
 * The form changes shape for the controlled register, because a controlled
 * substance is a different regulatory object: it names itself from a curated
 * list so every DEA log entry reads the same, and it must declare a schedule.
 *
 * Studies are picked here too, as on Odoo's substance form. A study's Test
 * Substances tab opens this form with `?study_id=` so the new substance comes
 * back already linked to it.
 */

import { Suspense, useState } from "react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { useMutation, useQuery } from "@tanstack/react-query";
import { AlertCircle, ShieldAlert } from "lucide-react";
import { AccessDenied } from "@/components/shared/AccessDenied";
import { DecimalInput } from "@/components/shared/DecimalInput";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { StudyLinksField } from "@/components/substance-tracker/StudyLinksField";
import { ApiError } from "@/lib/api-client";
import { fetchUoMCategories, fetchUoMs } from "@/lib/products";
import { queryKeys } from "@/lib/query-keys";
import {
  DEA_SCHEDULE_LABELS,
  SUBSTANCE_KINDS,
  createSubstance,
  fetchReferenceValues,
  type DeaSchedule,
  type ReferenceDomain,
  type SubstanceKind,
} from "@/lib/substance-tracker";

function useDomain(domain: ReferenceDomain) {
  return useQuery({
    queryKey: queryKeys.substanceTracker.referenceValues(domain),
    queryFn: () => fetchReferenceValues({ domain }),
    staleTime: 5 * 60 * 1000,
  });
}

/** Real, convertible units of mass/volume from `products`' UoM table —
 *  amount/weight fields point there now, not a local pick-list (CLAUDE.md,
 *  `chem_inventory`/`substance_tracker` dependency notes). Narrowed to the
 *  Weight and Volume categories: a substance's amount is never a length or
 *  a dozen. */
function useMassVolumeUoms(): SelectOption[] {
  const { data: categories = [] } = useQuery({
    queryKey: queryKeys.products.uomCategories(),
    queryFn: () => fetchUoMCategories(),
    staleTime: 5 * 60 * 1000,
  });
  const { data: page } = useQuery({
    queryKey: queryKeys.products.uoms(),
    queryFn: () => fetchUoMs(),
    staleTime: 5 * 60 * 1000,
  });
  const relevant = new Set(
    categories.filter((c) => c.name === "Weight" || c.name === "Volume").map((c) => c.id),
  );
  return (page?.items ?? [])
    .filter((u) => u.active && relevant.has(u.category_id))
    .map((u) => ({ id: u.id, label: u.name }));
}

//: What `Select` below actually reads off an option -- a `ReferenceValue`
//: satisfies this structurally, and so does a mapped `UoM`.
interface SelectOption {
  id: string;
  label: string;
}

function Select({
  id,
  label,
  options,
  value,
  onChange,
  required,
}: {
  id: string;
  label: string;
  options: SelectOption[];
  value: string;
  onChange: (value: string) => void;
  required?: boolean;
}) {
  return (
    <div>
      <label htmlFor={id} className="block text-xs font-medium text-muted-foreground mb-1">
        {label} {required && <span className="text-destructive">*</span>}
      </label>
      <select
        id={id}
        value={value}
        onChange={(e) => onChange(e.target.value)}
        className="w-full h-9 rounded-md border border-border bg-background px-3 text-sm"
      >
        <option value="">—</option>
        {options.map((option) => (
          <option key={option.id} value={option.id}>
            {option.label}
          </option>
        ))}
      </select>
    </div>
  );
}

function NewSubstanceForm() {
  const router = useRouter();
  const fromStudy = useSearchParams().get("study_id");
  const [studyIds, setStudyIds] = useState<string[]>(fromStudy ? [fromStudy] : []);
  const [kind, setKind] = useState<SubstanceKind>("reagent");
  const [name, setName] = useState("");
  const [nameRefId, setNameRefId] = useState("");
  const [schedule, setSchedule] = useState<DeaSchedule | "">("");
  const [barcode, setBarcode] = useState("");
  const [printSize, setPrintSize] = useState("100");
  const [lot, setLot] = useState("");
  const [amount, setAmount] = useState("");
  const [unitId, setUnitId] = useState("");
  const [locationId, setLocationId] = useState("");
  const [conditionId, setConditionId] = useState("");
  const [containerId, setContainerId] = useState("");
  const [containerDescription, setContainerDescription] = useState("");
  const [received, setReceived] = useState("");
  const [expires, setExpires] = useState("");
  const [error, setError] = useState<string | null>(null);

  const units = useMassVolumeUoms();
  const { data: locations = [] } = useDomain("storage_location");
  const { data: conditions = [] } = useDomain("storage_condition");
  const { data: containers = [] } = useDomain("container");
  const { data: drugNames = [] } = useDomain("controlled_substance_name");

  const isControlled = kind === "controlled";
  const dateError =
    received && expires && expires < received
      ? "Expiration date must be on or after Date received."
      : null;
  const ready =
    (isControlled ? nameRefId !== "" && schedule !== "" : name.trim() !== "") && !dateError;

  /** The description lives on the container configuration; picking a
   *  container copies it in (still editable per substance). */
  function pickContainer(id: string) {
    setContainerId(id);
    const picked = containers.find((c) => c.id === id);
    setContainerDescription(picked?.description ?? "");
  }

  const create = useMutation({
    mutationFn: () =>
      createSubstance({
        kind,
        // Exactly one of the two, matching the CHECK constraint: free text for
        // most registers, the curated list for controlled.
        name: isControlled ? null : name.trim(),
        name_ref_id: isControlled ? nameRefId : null,
        dea_schedule: isControlled ? (schedule as DeaSchedule) : null,
        // Blank auto-generates a checked, unique EAN-13 — supplying one
        // overrides that.
        barcode: barcode.trim() || null,
        barcode_print_size: Number(printSize) || 100,
        batch_lot_number: lot || null,
        amount_received: amount || null,
        amount_received_unit_id: unitId || null,
        storage_location_id: locationId || null,
        storage_condition_id: conditionId || null,
        container_id: containerId || null,
        container_description: containerDescription.trim() || null,
        date_received: received || null,
        expiration_date: expires || null,
        study_ids: studyIds,
      }),
    onSuccess: (substance) =>
      router.push(`/substance-tracker/substances/${substance.id}`),
    onError: (err) =>
      setError(
        err instanceof ApiError || err instanceof Error
          ? err.message
          : "Could not register the substance.",
      ),
  });

  return (
    <div className="flex flex-col h-full overflow-auto">
      <div className="flex items-center gap-2 px-4 py-2 border-b border-border bg-card/50 shrink-0 text-sm">
        <Link
          href="/substance-tracker/substances"
          className="text-muted-foreground hover:text-primary"
        >
          Substances
        </Link>
        <span className="text-muted-foreground">/</span>
        <span className="text-foreground font-medium">Register a substance</span>
      </div>

      <form
        className="p-6 max-w-3xl space-y-6"
        onSubmit={(e) => {
          e.preventDefault();
          setError(null);
          if (ready) create.mutate();
        }}
      >
        <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
          <div>
            <label
              htmlFor="st-kind"
              className="block text-xs font-medium text-muted-foreground mb-1"
            >
              Register <span className="text-destructive">*</span>
            </label>
            <select
              id="st-kind"
              value={kind}
              onChange={(e) => setKind(e.target.value as SubstanceKind)}
              className="w-full h-9 rounded-md border border-border bg-background px-3 text-sm"
            >
              {SUBSTANCE_KINDS.map((entry) => (
                <option key={entry.kind} value={entry.kind}>
                  {entry.label}
                </option>
              ))}
            </select>
          </div>

          {isControlled ? (
            <Select
              id="st-name-ref"
              label="Substance"
              options={drugNames}
              value={nameRefId}
              onChange={setNameRefId}
              required
            />
          ) : (
            <div>
              <label
                htmlFor="st-name"
                className="block text-xs font-medium text-muted-foreground mb-1"
              >
                Name <span className="text-destructive">*</span>
              </label>
              <Input
                id="st-name"
                value={name}
                onChange={(e) => setName(e.target.value)}
                placeholder="e.g. Sodium chloride"
                className="h-9"
              />
            </div>
          )}
        </div>

        {isControlled && (
          <div className="space-y-1.5 rounded-md border border-amber-500/40 bg-amber-500/5 p-3">
            <div className="flex items-center gap-2 text-sm font-medium text-foreground">
              <ShieldAlert className="h-4 w-4 text-amber-600 dark:text-amber-400" />
              Controlled substance
            </div>
            <p className="text-xs text-muted-foreground">
              The number is prefixed with the drug so the DEA log reads at a
              glance.
            </p>
            <label htmlFor="st-schedule" className="sr-only">
              DEA schedule
            </label>
            <select
              id="st-schedule"
              value={schedule}
              onChange={(e) => setSchedule(e.target.value as DeaSchedule | "")}
              className="h-9 rounded-md border border-border bg-background px-3 text-sm"
            >
              <option value="">Select a schedule…</option>
              {(Object.keys(DEA_SCHEDULE_LABELS) as DeaSchedule[]).map((key) => (
                <option key={key} value={key}>
                  {DEA_SCHEDULE_LABELS[key]}
                </option>
              ))}
            </select>
          </div>
        )}

        <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
          <div>
            <label
              htmlFor="st-barcode"
              className="block text-xs font-medium text-muted-foreground mb-1"
            >
              Barcode
            </label>
            <Input
              id="st-barcode"
              value={barcode}
              onChange={(e) => setBarcode(e.target.value)}
              placeholder="Leave blank to auto-generate"
              className="h-9 font-mono"
            />
          </div>
          <div>
            <label
              htmlFor="st-print-size"
              className="block text-xs font-medium text-muted-foreground mb-1"
            >
              Barcode print size (%)
            </label>
            <Input
              id="st-print-size"
              type="number"
              min={1}
              max={100}
              value={printSize}
              onChange={(e) => setPrintSize(e.target.value)}
              className="h-9"
            />
          </div>
        </div>

        <div className="grid grid-cols-1 sm:grid-cols-3 gap-4">
          <div>
            <label
              htmlFor="st-amount"
              className="block text-xs font-medium text-muted-foreground mb-1"
            >
              Amount received
            </label>
            <DecimalInput
              id="st-amount"
              value={amount}
              onChange={setAmount}
              decimalPlaces={4}
              className="h-9"
            />
          </div>
          <Select
            id="st-unit"
            label="Unit"
            options={units}
            value={unitId}
            onChange={setUnitId}
          />
          <div>
            <label
              htmlFor="st-lot"
              className="block text-xs font-medium text-muted-foreground mb-1"
            >
              Lot / batch number
            </label>
            <Input
              id="st-lot"
              value={lot}
              onChange={(e) => setLot(e.target.value)}
              className="h-9"
            />
          </div>
        </div>

        <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
          <Select
            id="st-container"
            label="Container"
            options={containers}
            value={containerId}
            onChange={pickContainer}
          />
          <div>
            <label
              htmlFor="st-container-desc"
              className="block text-xs font-medium text-muted-foreground mb-1"
            >
              Container description
            </label>
            <Input
              id="st-container-desc"
              value={containerDescription}
              onChange={(e) => setContainerDescription(e.target.value)}
              className="h-9"
            />
          </div>
        </div>

        <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
          <Select
            id="st-location"
            label="Storage location"
            options={locations}
            value={locationId}
            onChange={setLocationId}
          />
          <Select
            id="st-condition"
            label="Storage condition"
            options={conditions}
            value={conditionId}
            onChange={setConditionId}
          />
        </div>

        <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
          <div>
            <label
              htmlFor="st-received"
              className="block text-xs font-medium text-muted-foreground mb-1"
            >
              Date received
            </label>
            <Input
              id="st-received"
              type="date"
              value={received}
              onChange={(e) => setReceived(e.target.value)}
              className="h-9"
            />
          </div>
          <div>
            <label
              htmlFor="st-expires"
              className="block text-xs font-medium text-muted-foreground mb-1"
            >
              Expiry date
            </label>
            <Input
              id="st-expires"
              type="date"
              min={received || undefined}
              value={expires}
              onChange={(e) => setExpires(e.target.value)}
              className="h-9"
            />
            {dateError && (
              <p className="mt-1 text-xs text-destructive">{dateError}</p>
            )}
          </div>
        </div>

        <div>
          <label
            htmlFor="st-studies"
            className="block text-xs font-medium text-muted-foreground mb-1"
          >
            Studies
          </label>
          <StudyLinksField inputId="st-studies" value={studyIds} onChange={setStudyIds} />
        </div>

        <p className="text-xs text-muted-foreground">
          The register number and barcode are assigned on save — the number from
          this register&apos;s own sequence, the barcode as a checked EAN-13 that
          nothing else carries.
        </p>

        {error && (
          <div className="flex items-start gap-2 rounded-md border border-destructive/40 bg-destructive/10 p-3 text-sm text-destructive">
            <AlertCircle className="h-4 w-4 mt-0.5 shrink-0" />
            <span>{error}</span>
          </div>
        )}

        <div className="flex items-center gap-2 pt-2">
          <Button type="submit" disabled={!ready || create.isPending}>
            {create.isPending ? "Registering…" : "Register substance"}
          </Button>
          <Button type="button" variant="outline" asChild>
            <Link href="/substance-tracker/substances">Cancel</Link>
          </Button>
        </div>
      </form>
    </div>
  );
}

export default function NewSubstancePage() {
  return (
    <PermissionGate
      appId="substance_tracker"
      action="create"
      fallback={<AccessDenied />}
    >
      {/* useSearchParams needs a boundary for the static shell. */}
      <Suspense fallback={null}>
        <NewSubstanceForm />
      </Suspense>
    </PermissionGate>
  );
}
