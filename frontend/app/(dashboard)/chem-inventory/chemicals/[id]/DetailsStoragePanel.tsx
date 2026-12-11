"use client";

/**
 * The chemical's own stored fields — Details (left) and Storage (right), the
 * same two-column shape the Odoo reference screen uses and that Substance
 * Tracker's own `DetailsStoragePanel` already carries over for its register.
 *
 * Unlike that sibling panel, there is no `readOnly` prop: the chemical detail
 * page follows the Projects pattern instead of Substance Tracker's own —
 * every field here is always editable, and the page above tracks what
 * changed to drive Save/Discard.
 *
 * Barcode is NOT editable here — per the Odoo source this port follows, a
 * chemical's barcode is fixed once the record is created, so it renders as
 * plain text instead of a field.
 */

import { useQuery } from "@tanstack/react-query";
import { EquipmentCombobox, type EquipmentRef } from "@/components/maintenance/EquipmentCombobox";
import { DecimalInput } from "@/components/shared/DecimalInput";
import { PartnerCombobox, type PartnerRef } from "@/components/shared/PartnerCombobox";
import { SearchableSelect } from "@/components/shared/SearchableSelect";
import { fetchEquipment } from "@/lib/maintenance";
import { getPartner } from "@/lib/partners";
import { fetchUoMs } from "@/lib/products";
import { queryKeys } from "@/lib/query-keys";
import {
  SAFETY_FIELDS,
  fetchContainers,
  fetchLookup,
  type Chemical,
  type LookupValue,
  type SafetyFlags,
} from "@/lib/chem-inventory";
import { fetchReferenceValues, type ReferenceValue } from "@/lib/substance-tracker";
import { listUserDirectory } from "@/lib/user-directory";

export interface Draft extends SafetyFlags {
  name: string;
  barcode_print_size: string;
  user_id: string;
  department: string;
  manufacturer_id: string;
  client_id: string;
  batch_lot_number: string;
  date_open_start: string;
  date_received: string;
  expiration_date: string;
  expiration_based_on: string;
  amount_received: string;
  amount_received_unit_id: string;
  chemical_concentration: string;
  test_article_concentration: string;
  balance_used_equipment_id: string;
  physical_characterization: string;
  final_disposition: string;
  fate_id: string;
  comments: string;
  is_exclude_from_mss: boolean;

  container_id: string;
  container_description: string;
  chemical_and_container_weight: string;
  chemical_and_container_weight_unit_id: string;
  receipt_condition_id: string;
  storage_condition_id: string;
  storage_location_id: string;
  storage_option_ids: string[];
}

export function draftFrom(chemical: Chemical): Draft {
  const safety = Object.fromEntries(
    SAFETY_FIELDS.map((field) => [field, chemical[field]]),
  ) as SafetyFlags;
  return {
    ...safety,
    name: chemical.name,
    barcode_print_size: String(chemical.barcode_print_size),
    user_id: chemical.user_id ?? "",
    department: chemical.department ?? "",
    manufacturer_id: chemical.manufacturer_id ?? "",
    client_id: chemical.client_id ?? "",
    batch_lot_number: chemical.batch_lot_number ?? "",
    date_open_start: chemical.date_open_start ?? "",
    date_received: chemical.date_received ?? "",
    expiration_date: chemical.expiration_date ?? "",
    expiration_based_on: chemical.expiration_based_on ?? "",
    amount_received: chemical.amount_received ?? "",
    amount_received_unit_id: chemical.amount_received_unit_id ?? "",
    chemical_concentration: chemical.chemical_concentration ?? "",
    test_article_concentration: chemical.test_article_concentration ?? "",
    balance_used_equipment_id: chemical.balance_used_equipment_id ?? "",
    physical_characterization: chemical.physical_characterization ?? "",
    final_disposition: chemical.final_disposition ?? "",
    fate_id: chemical.fate_id ?? "",
    comments: chemical.comments ?? "",
    is_exclude_from_mss: chemical.is_exclude_from_mss,
    container_id: chemical.container_id ?? "",
    container_description: chemical.container_description ?? "",
    chemical_and_container_weight: chemical.chemical_and_container_weight ?? "",
    chemical_and_container_weight_unit_id:
      chemical.chemical_and_container_weight_unit_id ?? "",
    receipt_condition_id: chemical.receipt_condition_id ?? "",
    storage_condition_id: chemical.storage_condition_id ?? "",
    storage_location_id: chemical.storage_location_id ?? "",
    // Sorted so two drafts holding the same set in a different order still
    // compare as unchanged.
    storage_option_ids: [...chemical.storage_option_ids].sort(),
  };
}

const ARRAY_KEYS = new Set<keyof Draft>(["storage_option_ids"]);

/** Which fields actually moved. Drives both the dirty flag and the save
 *  payload, so the two can never disagree about what is being saved. */
export function changedKeys(chemical: Chemical, draft: Draft): (keyof Draft)[] {
  const clean = draftFrom(chemical);
  return (Object.keys(clean) as (keyof Draft)[]).filter((key) => {
    if (ARRAY_KEYS.has(key)) {
      const a = [...(draft[key] as string[])].sort();
      const b = clean[key] as string[];
      return a.length !== b.length || a.some((v, i) => v !== b[i]);
    }
    return draft[key] !== clean[key];
  });
}

function useLookup(kind: Parameters<typeof fetchLookup>[0]) {
  return useQuery({
    queryKey: queryKeys.chemInventory.lookups(kind),
    queryFn: () => fetchLookup(kind),
    staleTime: 5 * 60 * 1000,
  });
}

/** Seeds a `PartnerCombobox` from an id-only field: the chemical carries
 *  `manufacturer_id`/`client_id` with no denormalised name. */
function usePartnerRef(id: string): PartnerRef | null {
  const { data } = useQuery({
    queryKey: queryKeys.partners.detail(id),
    queryFn: () => getPartner(id),
    enabled: Boolean(id),
    staleTime: 5 * 60 * 1000,
  });
  return id && data ? { id, name: data.name } : null;
}

/** Seeds an `EquipmentCombobox` from an id-only field: the chemical carries
 *  `balance_used_equipment_id` with no denormalised asset number/name. */
function useEquipmentRef(id: string): EquipmentRef | null {
  const { data } = useQuery({
    queryKey: queryKeys.maintenance.equipment.detail(id),
    queryFn: () => fetchEquipment(id),
    enabled: Boolean(id),
    staleTime: 5 * 60 * 1000,
  });
  if (!id || !data) return null;
  return { id, label: data.asset_number ? `${data.asset_number} · ${data.name}` : data.name };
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

/** A select backing a field the backend will never let go blank once set
 *  (`storage_condition_id`, `storage_location_id`) — no "—" option, so there
 *  is nothing in this control that would send an empty value and draw a
 *  422. */
function RequiredSelect({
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
        options={options.map((option) => ({ value: option.id, label: option.label }))}
      />
    </div>
  );
}

function AmountWithUnit({
  idPrefix,
  label,
  amount,
  onAmount,
  unitId,
  onUnit,
  units,
}: {
  idPrefix: string;
  label: string;
  amount: string;
  onAmount: (value: string) => void;
  unitId: string;
  onUnit: (value: string) => void;
  units: Option[];
}) {
  return (
    <Field label={label} htmlFor={`${idPrefix}-amount`}>
      <div className="flex gap-2">
        <DecimalInput
          id={`${idPrefix}-amount`}
          value={amount}
          onChange={onAmount}
          decimalPlaces={4}
          className="h-9 w-0 flex-1 rounded-md border border-border bg-background px-3 text-sm"
        />
        <div className="w-28 shrink-0">
          <Select id={`${idPrefix}-unit`} options={units} value={unitId} onChange={onUnit} />
        </div>
      </div>
    </Field>
  );
}

export function DetailsStoragePanel({
  chemical,
  draft,
  setDraft,
}: {
  chemical: Chemical;
  draft: Draft;
  setDraft: (update: (current: Draft) => Draft) => void;
}) {
  const { data: fates = [] } = useLookup("fate");
  const { data: storageConditions = [] } = useLookup("storage_condition");
  const { data: storageOptions = [] } = useLookup("storage_option");
  const { data: receiptConditions = [] } = useLookup("receipt_condition");
  const { data: containers = [] } = useQuery({
    queryKey: queryKeys.chemInventory.lookups("container"),
    queryFn: () => fetchContainers(),
    staleTime: 5 * 60 * 1000,
  });

  const units = useUoMOptions();
  const { data: storageLocations = [] } = useQuery({
    queryKey: queryKeys.substanceTracker.referenceValues("storage_location"),
    queryFn: () => fetchReferenceValues({ domain: "storage_location" }),
    staleTime: 5 * 60 * 1000,
  });
  const { data: users = [] } = useQuery({
    queryKey: queryKeys.users.directory(true),
    queryFn: () => listUserDirectory({ activeOnly: true }),
    staleTime: 5 * 60 * 1000,
  });
  const userOptions: Option[] = users.map((u) => ({
    id: u.id,
    label: u.full_name || u.email,
  }));

  const manufacturer = usePartnerRef(draft.manufacturer_id);
  const client = usePartnerRef(draft.client_id);
  const balanceUsedEquipment = useEquipmentRef(draft.balance_used_equipment_id);

  function setField<K extends keyof Draft>(key: K, value: Draft[K]) {
    setDraft((current) => ({ ...current, [key]: value }));
  }

  function toggleStorageOption(id: string) {
    setDraft((current) => {
      const has = current.storage_option_ids.includes(id);
      return {
        ...current,
        storage_option_ids: has
          ? current.storage_option_ids.filter((v) => v !== id)
          : [...current.storage_option_ids, id],
      };
    });
  }

  return (
    <section>
      <h2 className="text-sm font-semibold text-foreground mb-1">Details &amp; storage</h2>
      <div className="border-b border-border mb-4" />

      <div className="grid grid-cols-1 lg:grid-cols-2 gap-x-8 gap-y-6">
        <div className="space-y-4">
          <h3 className="text-xs font-semibold text-muted-foreground uppercase tracking-wide">
            Details
          </h3>

          <Field label="Name" htmlFor="ci-name" required>
            <input
              id="ci-name"
              value={draft.name}
              onChange={(e) => setField("name", e.target.value)}
              className="h-9 w-full rounded-md border border-border bg-background px-3 text-sm"
            />
          </Field>

          <div className="grid grid-cols-2 gap-3">
            <Field label="Barcode">
              <p className="flex h-9 items-center rounded-md border border-transparent bg-muted/40 px-3 font-mono text-sm text-muted-foreground">
                {chemical.barcode}
              </p>
            </Field>
            <Field label="Barcode print size (%)" htmlFor="ci-print-size">
              <input
                id="ci-print-size"
                type="number"
                min={1}
                max={100}
                value={draft.barcode_print_size}
                onChange={(e) => setField("barcode_print_size", e.target.value)}
                className="h-9 w-full rounded-md border border-border bg-background px-3 text-sm"
              />
            </Field>
          </div>

          <div className="grid grid-cols-2 gap-3">
            <Field label="Responsible user" htmlFor="ci-user">
              <Select
                id="ci-user"
                options={userOptions}
                value={draft.user_id}
                onChange={(v) => setField("user_id", v)}
              />
            </Field>
            <Field label="Department" htmlFor="ci-department">
              <input
                id="ci-department"
                value={draft.department}
                onChange={(e) => setField("department", e.target.value)}
                className="h-9 w-full rounded-md border border-border bg-background px-3 text-sm"
              />
            </Field>
          </div>

          <Field label="Client">
            <PartnerCombobox value={client} onChange={(p) => setField("client_id", p?.id ?? "")} />
          </Field>
          <Field label="Manufacturer">
            <PartnerCombobox
              value={manufacturer}
              onChange={(p) => setField("manufacturer_id", p?.id ?? "")}
              isVendor
            />
          </Field>

          <Field label="Batch / lot number" htmlFor="ci-batch">
            <input
              id="ci-batch"
              value={draft.batch_lot_number}
              onChange={(e) => setField("batch_lot_number", e.target.value)}
              className="h-9 w-full rounded-md border border-border bg-background px-3 text-sm"
            />
          </Field>

          <div className="grid grid-cols-2 gap-3">
            <Field label="Date opened" htmlFor="ci-date-open">
              <input
                id="ci-date-open"
                type="date"
                value={draft.date_open_start}
                onChange={(e) => setField("date_open_start", e.target.value)}
                className="h-9 w-full rounded-md border border-border bg-background px-3 text-sm"
              />
            </Field>
            <Field label="Date received" htmlFor="ci-date-received">
              <input
                id="ci-date-received"
                type="date"
                value={draft.date_received}
                onChange={(e) => setField("date_received", e.target.value)}
                className="h-9 w-full rounded-md border border-border bg-background px-3 text-sm"
              />
            </Field>
          </div>

          <div className="grid grid-cols-2 gap-3">
            <Field label="Expiration date" htmlFor="ci-expiration">
              <input
                id="ci-expiration"
                type="date"
                value={draft.expiration_date}
                onChange={(e) => setField("expiration_date", e.target.value)}
                className="h-9 w-full rounded-md border border-border bg-background px-3 text-sm"
              />
            </Field>
            <Field label="Expiration based on" htmlFor="ci-expiration-based-on">
              <input
                id="ci-expiration-based-on"
                value={draft.expiration_based_on}
                onChange={(e) => setField("expiration_based_on", e.target.value)}
                className="h-9 w-full rounded-md border border-border bg-background px-3 text-sm"
              />
            </Field>
          </div>

          <AmountWithUnit
            idPrefix="ci-amount-received"
            label="Amount received"
            amount={draft.amount_received}
            onAmount={(v) => setField("amount_received", v)}
            unitId={draft.amount_received_unit_id}
            onUnit={(v) => setField("amount_received_unit_id", v)}
            units={units}
          />

          <div className="grid grid-cols-2 gap-3">
            <Field label="Chemical concentration" htmlFor="ci-chem-conc">
              <input
                id="ci-chem-conc"
                value={draft.chemical_concentration}
                onChange={(e) => setField("chemical_concentration", e.target.value)}
                inputMode="decimal"
                className="h-9 w-full rounded-md border border-border bg-background px-3 text-sm"
              />
            </Field>
            <Field label="Test article concentration" htmlFor="ci-ta-conc">
              <input
                id="ci-ta-conc"
                value={draft.test_article_concentration}
                onChange={(e) => setField("test_article_concentration", e.target.value)}
                inputMode="decimal"
                className="h-9 w-full rounded-md border border-border bg-background px-3 text-sm"
              />
            </Field>
          </div>

          <Field label="Balance used">
            <EquipmentCombobox
              value={balanceUsedEquipment}
              onChange={(e) => setField("balance_used_equipment_id", e?.id ?? "")}
              usage="weighing"
            />
          </Field>

          <Field label="Physical characterization" htmlFor="ci-physical">
            <input
              id="ci-physical"
              value={draft.physical_characterization}
              onChange={(e) => setField("physical_characterization", e.target.value)}
              placeholder="Visual description of the compound"
              className="h-9 w-full rounded-md border border-border bg-background px-3 text-sm"
            />
          </Field>

          <Field label="Final disposition" htmlFor="ci-final-disposition">
            <input
              id="ci-final-disposition"
              type="date"
              value={draft.final_disposition}
              onChange={(e) => setField("final_disposition", e.target.value)}
              className="h-9 w-full rounded-md border border-border bg-background px-3 text-sm"
            />
          </Field>

          <Field label="Fate" htmlFor="ci-fate">
            <Select
              id="ci-fate"
              options={asOptions(fates)}
              value={draft.fate_id}
              onChange={(v) => setField("fate_id", v)}
            />
          </Field>

          <label className="flex items-center gap-2 text-sm text-foreground">
            <input
              type="checkbox"
              checked={draft.is_exclude_from_mss}
              onChange={(e) => setField("is_exclude_from_mss", e.target.checked)}
            />
            Exclude from Master Schedule
          </label>

          <Field label="Comments" htmlFor="ci-comments">
            <textarea
              id="ci-comments"
              value={draft.comments}
              onChange={(e) => setField("comments", e.target.value)}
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
                value={draft.container_id}
                onChange={(v) => {
                  // Description is maintained on the container configuration;
                  // copy it in on pick (still editable per chemical).
                  const picked = containers.find((c) => c.id === v);
                  setDraft((current) => ({
                    ...current,
                    container_id: v,
                    container_description: picked?.description ?? "",
                  }));
                }}
              />
            </Field>
            <Field label="Container description" htmlFor="ci-container-desc">
              <input
                id="ci-container-desc"
                value={draft.container_description}
                onChange={(e) => setField("container_description", e.target.value)}
                className="h-9 w-full rounded-md border border-border bg-background px-3 text-sm"
              />
            </Field>
          </div>

          <AmountWithUnit
            idPrefix="ci-container-weight"
            label="Chemical and container weight"
            amount={draft.chemical_and_container_weight}
            onAmount={(v) => setField("chemical_and_container_weight", v)}
            unitId={draft.chemical_and_container_weight_unit_id}
            onUnit={(v) => setField("chemical_and_container_weight_unit_id", v)}
            units={units}
          />

          <Field label="Receipt condition" htmlFor="ci-receipt-condition">
            <Select
              id="ci-receipt-condition"
              options={asOptions(receiptConditions)}
              value={draft.receipt_condition_id}
              onChange={(v) => setField("receipt_condition_id", v)}
            />
          </Field>
          <Field label="Storage condition" htmlFor="ci-storage-condition" required>
            <RequiredSelect
              id="ci-storage-condition"
              options={asOptions(storageConditions)}
              value={draft.storage_condition_id}
              onChange={(v) => setField("storage_condition_id", v)}
            />
          </Field>
          <Field label="Storage location" htmlFor="ci-storage-location" required>
            <RequiredSelect
              id="ci-storage-location"
              options={refOptions(storageLocations)}
              value={draft.storage_location_id}
              onChange={(v) => setField("storage_location_id", v)}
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
                      checked={draft.storage_option_ids.includes(option.id)}
                      onChange={() => toggleStorageOption(option.id)}
                    />
                    {option.name}
                  </label>
                ))}
              </div>
              {draft.storage_option_ids.length === 0 && (
                <p className="mt-1 text-xs text-destructive">
                  At least one storage option is required.
                </p>
              )}
            </Field>
          )}
        </div>
      </div>
    </section>
  );
}
