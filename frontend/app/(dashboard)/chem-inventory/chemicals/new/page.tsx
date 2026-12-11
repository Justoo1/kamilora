"use client";

/**
 * Book a chemical into the register.
 *
 * The chemical number is not asked for: it comes from this module's own
 * per-company, per-day counter. The barcode may be left blank to
 * auto-generate a checked, unique value, same as Substance Tracker's own
 * register — but unlike a substance, a chemical's barcode is read-only after
 * creation (Odoo source), so this is the only screen that will ever let it
 * be typed.
 */

import { useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useMutation, useQuery } from "@tanstack/react-query";
import { AlertCircle } from "lucide-react";
import { AccessDenied } from "@/components/shared/AccessDenied";
import { DecimalInput } from "@/components/shared/DecimalInput";
import { EquipmentCombobox, type EquipmentRef } from "@/components/maintenance/EquipmentCombobox";
import { PartnerCombobox, type PartnerRef } from "@/components/shared/PartnerCombobox";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { SearchableSelect } from "@/components/shared/SearchableSelect";
import { SafetyFieldsSection } from "@/components/chem-inventory/SafetyFieldsSection";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { ApiError } from "@/lib/api-client";
import { queryKeys } from "@/lib/query-keys";
import {
  createChemical,
  fetchContainers,
  fetchLookup,
  SAFETY_FIELDS,
  type LookupValue,
  type SafetyFlags,
} from "@/lib/chem-inventory";
import { fetchUoMs } from "@/lib/products";
import { fetchReferenceValues, type ReferenceValue } from "@/lib/substance-tracker";
import { listUserDirectory } from "@/lib/user-directory";

function emptySafetyFlags(): SafetyFlags {
  return Object.fromEntries(SAFETY_FIELDS.map((f) => [f, false])) as SafetyFlags;
}

function useLookup(kind: Parameters<typeof fetchLookup>[0]) {
  return useQuery({
    queryKey: queryKeys.chemInventory.lookups(kind),
    queryFn: () => fetchLookup(kind),
    staleTime: 5 * 60 * 1000,
  });
}

type Option = { id: string; label: string };

function asOptions(values: LookupValue[]): Option[] {
  return values.map((v) => ({ id: v.id, label: v.name }));
}

function refOptions(values: ReferenceValue[]): Option[] {
  return values.map((v) => ({ id: v.id, label: v.label }));
}

/** Real units of measure from `products`' UoM table — amount/weight fields
 *  point there now, not a local pick-list (CLAUDE.md, `chem_inventory`/
 *  `substance_tracker` dependency notes). Every active UoM is offered,
 *  whatever its category (Weight, Volume, Unit, ...): the backend itself
 *  accepts any active UoM for either field (`_LOOKUP_FIELDS`,
 *  `chem_inventory/services.py`), and a chemical can just as validly be
 *  received by count ("Units") as by mass or volume. */
function useUoMOptions(): Option[] {
  const { data: page } = useQuery({
    queryKey: queryKeys.products.uoms(),
    queryFn: () => fetchUoMs(),
    staleTime: 5 * 60 * 1000,
  });
  return (page?.items ?? []).filter((u) => u.active).map((u) => ({ id: u.id, label: u.name }));
}

function Field({
  label,
  htmlFor,
  required,
  children,
}: {
  label: string;
  htmlFor?: string;
  required?: boolean;
  children: React.ReactNode;
}) {
  return (
    <div>
      <label htmlFor={htmlFor} className="block text-xs font-medium text-muted-foreground mb-1">
        {label} {required && <span className="text-destructive">*</span>}
      </label>
      {children}
    </div>
  );
}

function Select({
  id,
  options,
  value,
  onChange,
}: {
  id: string;
  options: Option[];
  value: string;
  onChange: (value: string) => void;
}) {
  return (
    <div id={id}>
      <SearchableSelect
        value={value}
        onChange={onChange}
        placeholder="—"
        options={[
          { value: "", label: "—" },
          ...options.map((option) => ({ value: option.id, label: option.label })),
        ]}
      />
    </div>
  );
}

function NewChemicalForm() {
  const router = useRouter();

  // Details
  const [name, setName] = useState("");
  const [barcode, setBarcode] = useState("");
  const [printSize, setPrintSize] = useState("100");
  const [userId, setUserId] = useState("");
  const [department, setDepartment] = useState("");
  const [manufacturer, setManufacturer] = useState<PartnerRef | null>(null);
  const [client, setClient] = useState<PartnerRef | null>(null);
  const [batchLot, setBatchLot] = useState("");
  const [dateOpenStart, setDateOpenStart] = useState("");
  const [dateReceived, setDateReceived] = useState("");
  const [expirationDate, setExpirationDate] = useState("");
  const [expirationBasedOn, setExpirationBasedOn] = useState("");
  const [amountReceived, setAmountReceived] = useState("");
  const [amountReceivedUnitId, setAmountReceivedUnitId] = useState("");
  const [chemicalConcentration, setChemicalConcentration] = useState("");
  const [testArticleConcentration, setTestArticleConcentration] = useState("");
  const [balanceUsedEquipment, setBalanceUsedEquipment] = useState<EquipmentRef | null>(null);
  const [physicalCharacterization, setPhysicalCharacterization] = useState("");
  const [finalDisposition, setFinalDisposition] = useState("");
  const [fateId, setFateId] = useState("");
  const [comments, setComments] = useState("");
  const [excludeFromMss, setExcludeFromMss] = useState(false);

  // Storage
  const [containerId, setContainerId] = useState("");
  const [containerDescription, setContainerDescription] = useState("");
  const [containerWeight, setContainerWeight] = useState("");
  const [containerWeightUnitId, setContainerWeightUnitId] = useState("");
  const [receiptConditionId, setReceiptConditionId] = useState("");
  const [storageConditionId, setStorageConditionId] = useState("");
  const [storageLocationId, setStorageLocationId] = useState("");
  const [storageOptionIds, setStorageOptionIds] = useState<string[]>([]);

  // Safety
  const [safety, setSafety] = useState<SafetyFlags>(emptySafetyFlags);

  const [error, setError] = useState<string | null>(null);
  const [showValidation, setShowValidation] = useState(false);

  const { data: users = [] } = useQuery({
    queryKey: queryKeys.users.directory(true),
    queryFn: () => listUserDirectory({ activeOnly: true }),
    staleTime: 5 * 60 * 1000,
  });
  const userOptions: Option[] = users.map((u) => ({
    id: u.id,
    label: u.full_name || u.email,
  }));

  const { data: fates = [] } = useLookup("fate");
  const { data: storageConditions = [] } = useLookup("storage_condition");
  const { data: storageOptions = [] } = useLookup("storage_option");
  const { data: receiptConditions = [] } = useLookup("receipt_condition");
  const { data: containers = [] } = useQuery({
    queryKey: queryKeys.chemInventory.lookups("container"),
    queryFn: () => fetchContainers(),
    staleTime: 5 * 60 * 1000,
  });

  /** The description lives on the container configuration; picking a
   *  container copies it in (still editable per chemical). */
  function pickContainer(id: string) {
    setContainerId(id);
    const picked = containers.find((c) => c.id === id);
    setContainerDescription(picked?.description ?? "");
  }

  const units = useUoMOptions();
  const { data: storageLocations = [] } = useQuery({
    queryKey: queryKeys.substanceTracker.referenceValues("storage_location"),
    queryFn: () => fetchReferenceValues({ domain: "storage_location" }),
    staleTime: 5 * 60 * 1000,
  });

  function toggleStorageOption(id: string) {
    setStorageOptionIds((prev) =>
      prev.includes(id) ? prev.filter((v) => v !== id) : [...prev, id],
    );
  }

  function toggleSafety(field: keyof SafetyFlags, checked: boolean) {
    setSafety((prev) => ({ ...prev, [field]: checked }));
  }

  // Mirrors the backend's own required-on-create set, so a submit never
  // round-trips for something this form already knows is missing.
  const missing: string[] = [];
  if (!name.trim()) missing.push("Name");
  if (!storageConditionId) missing.push("Storage condition");
  if (!storageLocationId) missing.push("Storage location");
  if (storageOptionIds.length === 0) missing.push("Storage option");
  const ready = missing.length === 0;

  const create = useMutation({
    mutationFn: () =>
      createChemical({
        name: name.trim(),
        barcode: barcode.trim() || null,
        barcode_print_size: Number(printSize) || 100,
        user_id: userId || null,
        department: department.trim() || null,
        manufacturer_id: manufacturer?.id ?? null,
        client_id: client?.id ?? null,
        batch_lot_number: batchLot.trim() || null,
        date_open_start: dateOpenStart || null,
        date_received: dateReceived || null,
        expiration_date: expirationDate || null,
        expiration_based_on: expirationBasedOn.trim() || null,
        amount_received: amountReceived || null,
        amount_received_unit_id: amountReceivedUnitId || null,
        chemical_concentration: chemicalConcentration || null,
        test_article_concentration: testArticleConcentration || null,
        balance_used_equipment_id: balanceUsedEquipment?.id ?? null,
        physical_characterization: physicalCharacterization.trim() || null,
        final_disposition: finalDisposition || null,
        fate_id: fateId || null,
        storage_condition_id: storageConditionId,
        storage_location_id: storageLocationId,
        receipt_condition_id: receiptConditionId || null,
        container_id: containerId || null,
        container_description: containerDescription.trim() || null,
        chemical_and_container_weight: containerWeight || null,
        chemical_and_container_weight_unit_id: containerWeightUnitId || null,
        comments: comments.trim() || null,
        is_exclude_from_mss: excludeFromMss,
        storage_option_ids: storageOptionIds,
        ...safety,
      }),
    onSuccess: (chemical) => router.push(`/chem-inventory/chemicals/${chemical.id}`),
    onError: (err) =>
      setError(
        err instanceof ApiError || err instanceof Error
          ? err.message
          : "Could not register the chemical.",
      ),
  });

  return (
    <div className="flex flex-col h-full overflow-auto">
      <div className="flex items-center gap-2 px-4 py-2 border-b border-border bg-card/50 shrink-0 text-sm">
        <Link href="/chem-inventory/chemicals" className="text-muted-foreground hover:text-primary">
          Chemicals
        </Link>
        <span className="text-muted-foreground">/</span>
        <span className="text-foreground font-medium">Register a chemical</span>
      </div>

      <form
        className="p-6 max-w-5xl space-y-8"
        onSubmit={(e) => {
          e.preventDefault();
          setError(null);
          setShowValidation(true);
          if (ready) create.mutate();
        }}
      >
        <div className="grid grid-cols-1 lg:grid-cols-2 gap-x-8 gap-y-6">
          <div className="space-y-4">
            <h3 className="text-xs font-semibold text-muted-foreground uppercase tracking-wide">
              Details
            </h3>

            <Field label="Name" htmlFor="ci-name" required>
              <Input
                id="ci-name"
                value={name}
                onChange={(e) => setName(e.target.value)}
                placeholder="e.g. Sodium chloride"
                className="h-9"
              />
            </Field>

            <div className="grid grid-cols-2 gap-3">
              <Field label="Barcode" htmlFor="ci-barcode">
                <Input
                  id="ci-barcode"
                  value={barcode}
                  onChange={(e) => setBarcode(e.target.value)}
                  placeholder="Leave blank to auto-generate"
                  className="h-9 font-mono"
                />
              </Field>
              <Field label="Barcode print size (%)" htmlFor="ci-print-size">
                <Input
                  id="ci-print-size"
                  type="number"
                  min={1}
                  max={100}
                  value={printSize}
                  onChange={(e) => setPrintSize(e.target.value)}
                  className="h-9"
                />
              </Field>
            </div>
            <p className="text-xs text-muted-foreground">
              A chemical&apos;s barcode cannot be changed once it is created — leave it
              blank unless you have a specific value to use instead.
            </p>

            <div className="grid grid-cols-2 gap-3">
              <Field label="Responsible user" htmlFor="ci-user">
                <Select id="ci-user" options={userOptions} value={userId} onChange={setUserId} />
              </Field>
              <Field label="Department" htmlFor="ci-department">
                <Input
                  id="ci-department"
                  value={department}
                  onChange={(e) => setDepartment(e.target.value)}
                  className="h-9"
                />
              </Field>
            </div>

            <Field label="Client">
              <PartnerCombobox value={client} onChange={setClient} />
            </Field>
            <Field label="Manufacturer">
              <PartnerCombobox value={manufacturer} onChange={setManufacturer} isVendor />
            </Field>

            <Field label="Batch / lot number" htmlFor="ci-batch">
              <Input
                id="ci-batch"
                value={batchLot}
                onChange={(e) => setBatchLot(e.target.value)}
                className="h-9"
              />
            </Field>

            <div className="grid grid-cols-2 gap-3">
              <Field label="Date opened" htmlFor="ci-date-open">
                <Input
                  id="ci-date-open"
                  type="date"
                  value={dateOpenStart}
                  onChange={(e) => setDateOpenStart(e.target.value)}
                  className="h-9"
                />
              </Field>
              <Field label="Date received" htmlFor="ci-date-received">
                <Input
                  id="ci-date-received"
                  type="date"
                  value={dateReceived}
                  onChange={(e) => setDateReceived(e.target.value)}
                  className="h-9"
                />
              </Field>
            </div>

            <div className="grid grid-cols-2 gap-3">
              <Field label="Expiration date" htmlFor="ci-expiration">
                <Input
                  id="ci-expiration"
                  type="date"
                  value={expirationDate}
                  onChange={(e) => setExpirationDate(e.target.value)}
                  className="h-9"
                />
              </Field>
              <Field label="Expiration based on" htmlFor="ci-expiration-based-on">
                <Input
                  id="ci-expiration-based-on"
                  value={expirationBasedOn}
                  onChange={(e) => setExpirationBasedOn(e.target.value)}
                  className="h-9"
                />
              </Field>
            </div>

            <div className="grid grid-cols-3 gap-3">
              <div className="col-span-2">
                <Field label="Amount received" htmlFor="ci-amount">
                  <DecimalInput
                    id="ci-amount"
                    value={amountReceived}
                    onChange={setAmountReceived}
                    decimalPlaces={4}
                    className="h-9"
                  />
                </Field>
              </div>
              <Field label="Unit" htmlFor="ci-amount-unit">
                <Select
                  id="ci-amount-unit"
                  options={units}
                  value={amountReceivedUnitId}
                  onChange={setAmountReceivedUnitId}
                />
              </Field>
            </div>

            <div className="grid grid-cols-2 gap-3">
              <Field label="Chemical concentration" htmlFor="ci-chem-conc">
                <Input
                  id="ci-chem-conc"
                  value={chemicalConcentration}
                  onChange={(e) => setChemicalConcentration(e.target.value)}
                  inputMode="decimal"
                  className="h-9"
                />
              </Field>
              <Field label="Test article concentration" htmlFor="ci-ta-conc">
                <Input
                  id="ci-ta-conc"
                  value={testArticleConcentration}
                  onChange={(e) => setTestArticleConcentration(e.target.value)}
                  inputMode="decimal"
                  className="h-9"
                />
              </Field>
            </div>

            <Field label="Balance used">
              <EquipmentCombobox
                value={balanceUsedEquipment}
                onChange={setBalanceUsedEquipment}
                usage="weighing"
              />
            </Field>

            <Field label="Physical characterization" htmlFor="ci-physical">
              <Input
                id="ci-physical"
                value={physicalCharacterization}
                onChange={(e) => setPhysicalCharacterization(e.target.value)}
                placeholder="Visual description of the compound"
                className="h-9"
              />
            </Field>

            <Field label="Final disposition" htmlFor="ci-final-disposition">
              <Input
                id="ci-final-disposition"
                type="date"
                value={finalDisposition}
                onChange={(e) => setFinalDisposition(e.target.value)}
                className="h-9"
              />
            </Field>

            <Field label="Fate" htmlFor="ci-fate">
              <Select
                id="ci-fate"
                options={asOptions(fates)}
                value={fateId}
                onChange={setFateId}
              />
            </Field>

            <label className="flex items-center gap-2 text-sm text-foreground">
              <input
                type="checkbox"
                checked={excludeFromMss}
                onChange={(e) => setExcludeFromMss(e.target.checked)}
              />
              Exclude from Master Schedule
            </label>

            <Field label="Comments" htmlFor="ci-comments">
              <textarea
                id="ci-comments"
                value={comments}
                onChange={(e) => setComments(e.target.value)}
                rows={3}
                className="w-full rounded-md border border-border bg-background px-3 py-2 text-sm"
              />
            </Field>
          </div>

          <div className="space-y-4">
            <h3 className="text-xs font-semibold text-muted-foreground uppercase tracking-wide">
              Storage
            </h3>

            <div className="grid grid-cols-2 gap-3">
              <Field label="Container" htmlFor="ci-container">
                <Select
                  id="ci-container"
                  options={asOptions(containers)}
                  value={containerId}
                  onChange={pickContainer}
                />
              </Field>
              <Field label="Container description" htmlFor="ci-container-desc">
                <Input
                  id="ci-container-desc"
                  value={containerDescription}
                  onChange={(e) => setContainerDescription(e.target.value)}
                  className="h-9"
                />
              </Field>
            </div>

            <div className="grid grid-cols-3 gap-3">
              <div className="col-span-2">
                <Field label="Chemical and container weight" htmlFor="ci-weight">
                  <DecimalInput
                    id="ci-weight"
                    value={containerWeight}
                    onChange={setContainerWeight}
                    decimalPlaces={4}
                    className="h-9"
                  />
                </Field>
              </div>
              <Field label="Unit" htmlFor="ci-weight-unit">
                <Select
                  id="ci-weight-unit"
                  options={units}
                  value={containerWeightUnitId}
                  onChange={setContainerWeightUnitId}
                />
              </Field>
            </div>

            <Field label="Receipt condition" htmlFor="ci-receipt-condition">
              <Select
                id="ci-receipt-condition"
                options={asOptions(receiptConditions)}
                value={receiptConditionId}
                onChange={setReceiptConditionId}
              />
            </Field>

            <Field label="Storage condition" htmlFor="ci-storage-condition" required>
              <Select
                id="ci-storage-condition"
                options={asOptions(storageConditions)}
                value={storageConditionId}
                onChange={setStorageConditionId}
              />
            </Field>

            <Field label="Storage location" htmlFor="ci-storage-location" required>
              <Select
                id="ci-storage-location"
                options={refOptions(storageLocations)}
                value={storageLocationId}
                onChange={setStorageLocationId}
              />
            </Field>

            {storageOptions.length > 0 && (
              <Field label="Storage options" required>
                <div className="flex flex-col gap-1.5">
                  {storageOptions.map((option) => (
                    <label
                      key={option.id}
                      className="flex items-center gap-2 text-sm text-foreground"
                    >
                      <input
                        type="checkbox"
                        checked={storageOptionIds.includes(option.id)}
                        onChange={() => toggleStorageOption(option.id)}
                      />
                      {option.name}
                    </label>
                  ))}
                </div>
              </Field>
            )}
          </div>
        </div>

        <SafetyFieldsSection values={safety} onChange={toggleSafety} />

        <p className="text-xs text-muted-foreground">
          The chemical number and barcode are assigned on save — the number from
          this module&apos;s own daily counter, the barcode as a checked, unique
          value unless you supplied one above.
        </p>

        {showValidation && !ready && (
          <div className="flex items-start gap-2 rounded-md border border-destructive/40 bg-destructive/10 p-3 text-sm text-destructive">
            <AlertCircle className="h-4 w-4 mt-0.5 shrink-0" />
            <span>Fill in required fields first: {missing.join(", ")}.</span>
          </div>
        )}

        {error && (
          <div className="flex items-start gap-2 rounded-md border border-destructive/40 bg-destructive/10 p-3 text-sm text-destructive">
            <AlertCircle className="h-4 w-4 mt-0.5 shrink-0" />
            <span>{error}</span>
          </div>
        )}

        <div className="flex items-center gap-2 pt-2">
          <Button type="submit" disabled={create.isPending}>
            {create.isPending ? "Registering…" : "Register chemical"}
          </Button>
          <Button type="button" variant="outline" asChild>
            <Link href="/chem-inventory/chemicals">Cancel</Link>
          </Button>
        </div>
      </form>
    </div>
  );
}

export default function NewChemicalPage() {
  return (
    <PermissionGate appId="chem_inventory" action="create" fallback={<AccessDenied />}>
      <NewChemicalForm />
    </PermissionGate>
  );
}
