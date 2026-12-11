"use client";

/**
 * The substance's own stored fields — Details (left) and Storage (right),
 * per the Odoo reference screen's two-column layout.
 *
 * Locked behind an explicit Edit button on the detail page (`readOnly` below
 * reflects that): the fields render, disabled, until Edit is pressed, then
 * the page tracks what changed and shows Save/Discard. Before this panel
 * existed, none of these fields were shown or editable anywhere in the app —
 * the detail page was custody/balance only.
 *
 * Deliberately not here, per the spec this was built from: `is_radiolabeled`,
 * `isotope`, `specific_activity` and `concentrations` are real columns the
 * legacy Odoo forms kept off-screen everywhere too. `study_ids` is edited here,
 * as Odoo edited it on the substance form (2026-10-11): before, nothing in Kamilora
 * could set it, and the Formulation Sheet prints exactly these links.
 *
 * Barcode is editable here too — overriding the generated EAN-13 is a
 * deliberate choice the backend now allows (re-validated for uniqueness the
 * same way the generated kind is), not an oversight.
 */

import { useQuery } from "@tanstack/react-query";
import { DecimalInput } from "@/components/shared/DecimalInput";
import { EquipmentCombobox, type EquipmentRef } from "@/components/maintenance/EquipmentCombobox";
import { PartnerCombobox, type PartnerRef } from "@/components/shared/PartnerCombobox";
import { fetchEquipment } from "@/lib/maintenance";
import { getPartner } from "@/lib/partners";
import { fetchUoMCategories, fetchUoMs } from "@/lib/products";
import { StudyLinksField } from "@/components/substance-tracker/StudyLinksField";
import { queryKeys } from "@/lib/query-keys";
import {
  fetchReferenceValues,
  type ReferenceDomain,
  type Substance,
} from "@/lib/substance-tracker";

//: What `Select` below actually reads off an option -- a `ReferenceValue`
//: satisfies this structurally, and so does a mapped `UoM`.
interface SelectOption {
  id: string;
  label: string;
}

export interface Draft {
  barcode: string;
  /** Numeric-as-string, same "" == unset convention used elsewhere — except
   *  this one is never actually unset; always a digit string 1-100. */
  barcode_print_size: string;
  is_exclude_from_mss: boolean;
  catalog_number: string;
  batch_lot_number: string;
  manufacturer_id: string;
  client_id: string;
  fate_id: string;
  date_received: string;
  expiration_date: string;
  expiration_based_on: string;
  retested_date: string;
  amount_received: string;
  amount_received_unit_id: string;
  balance_used_equipment_id: string;
  physical_characterization: string;
  final_disposition: string;
  comments: string;
  container_id: string;
  container_description: string;
  substance_and_container_weight: string;
  container_weight_unit_id: string;
  receipt_condition_id: string;
  storage_condition_id: string;
  storage_location_id: string;
  storage_option_ids: string[];
  study_ids: string[];
}

export function draftFrom(substance: Substance): Draft {
  return {
    barcode: substance.barcode,
    barcode_print_size: String(substance.barcode_print_size),
    is_exclude_from_mss: substance.is_exclude_from_mss,
    catalog_number: substance.catalog_number ?? "",
    batch_lot_number: substance.batch_lot_number ?? "",
    manufacturer_id: substance.manufacturer_id ?? "",
    client_id: substance.client_id ?? "",
    fate_id: substance.fate_id ?? "",
    date_received: substance.date_received ?? "",
    expiration_date: substance.expiration_date ?? "",
    expiration_based_on: substance.expiration_based_on ?? "",
    retested_date: substance.retested_date ?? "",
    amount_received: substance.amount_received ?? "",
    amount_received_unit_id: substance.amount_received_unit_id ?? "",
    balance_used_equipment_id: substance.balance_used_equipment_id ?? "",
    physical_characterization: substance.physical_characterization ?? "",
    final_disposition: substance.final_disposition ?? "",
    comments: substance.comments ?? "",
    container_id: substance.container_id ?? "",
    container_description: substance.container_description ?? "",
    substance_and_container_weight: substance.substance_and_container_weight ?? "",
    container_weight_unit_id: substance.container_weight_unit_id ?? "",
    receipt_condition_id: substance.receipt_condition_id ?? "",
    storage_condition_id: substance.storage_condition_id ?? "",
    storage_location_id: substance.storage_location_id ?? "",
    // Sorted so two drafts holding the same set in a different order still
    // compare as unchanged.
    storage_option_ids: [...substance.storage_option_ids].sort(),
    study_ids: [...substance.study_ids].sort(),
  };
}

const ARRAY_KEYS = new Set<keyof Draft>(["storage_option_ids", "study_ids"]);

/** Which fields actually moved. Drives both the dirty flag and the save
 *  payload, so the two can never disagree about what is being saved. */
export function changedKeys(substance: Substance, draft: Draft): (keyof Draft)[] {
  const clean = draftFrom(substance);
  return (Object.keys(clean) as (keyof Draft)[]).filter((key) => {
    if (ARRAY_KEYS.has(key)) {
      const a = [...(draft[key] as string[])].sort();
      const b = clean[key] as string[];
      return a.length !== b.length || a.some((v, i) => v !== b[i]);
    }
    return draft[key] !== clean[key];
  });
}

/** CB-01: end on/after start, checked client-side too so Save doesn't round-trip
 *  for something the server will refuse anyway. */
export function dateErrorFor(draft: Draft): string | null {
  if (draft.date_received && draft.expiration_date && draft.expiration_date < draft.date_received) {
    return "Expiration date must be on or after Date received.";
  }
  return null;
}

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
 *  Weight and Volume categories. */
export function useMassVolumeUoms(): SelectOption[] {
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

/** Seeds a `PartnerCombobox` from an id-only field: the substance carries
 *  `manufacturer_id`/`client_id` with no denormalised name, unlike most of
 *  this app's other partner-linked records. */
function usePartnerRef(id: string): PartnerRef | null {
  const { data } = useQuery({
    queryKey: queryKeys.partners.detail(id),
    queryFn: () => getPartner(id),
    enabled: Boolean(id),
    staleTime: 5 * 60 * 1000,
  });
  return id && data ? { id, name: data.name } : null;
}

/** Seeds an `EquipmentCombobox` from an id-only field, the same way
 *  `usePartnerRef` does for `manufacturer_id`/`client_id` -- same shape
 *  `chem_inventory`'s own `DetailsStoragePanel` uses for its identical
 *  `balance_used_equipment_id` field. */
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
  children,
}: {
  label: string;
  htmlFor?: string;
  children: React.ReactNode;
}) {
  return (
    <div>
      <label
        htmlFor={htmlFor}
        className="block text-xs font-medium text-muted-foreground mb-1"
      >
        {label}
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
  disabled,
}: {
  id: string;
  options: SelectOption[];
  value: string;
  onChange: (value: string) => void;
  disabled?: boolean;
}) {
  return (
    <select
      id={id}
      value={value}
      onChange={(e) => onChange(e.target.value)}
      disabled={disabled}
      className="w-full h-9 rounded-md border border-border bg-background px-3 text-sm disabled:opacity-60"
    >
      <option value="">—</option>
      {options.map((option) => (
        <option key={option.id} value={option.id}>
          {option.label}
        </option>
      ))}
    </select>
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
  disabled,
}: {
  idPrefix: string;
  label: string;
  amount: string;
  onAmount: (value: string) => void;
  unitId: string;
  onUnit: (value: string) => void;
  units: SelectOption[];
  disabled?: boolean;
}) {
  return (
    <Field label={label} htmlFor={`${idPrefix}-amount`}>
      <div className="flex gap-2">
        <DecimalInput
          id={`${idPrefix}-amount`}
          value={amount}
          onChange={onAmount}
          decimalPlaces={4}
          disabled={disabled}
          className="h-9 w-0 flex-1 rounded-md border border-border bg-background px-3 text-sm disabled:opacity-60"
        />
        <div className="w-28 shrink-0">
          <Select
            id={`${idPrefix}-unit`}
            options={units}
            value={unitId}
            onChange={onUnit}
            disabled={disabled}
          />
        </div>
      </div>
    </Field>
  );
}

export function DetailsStoragePanel({
  draft,
  setDraft,
  readOnly = false,
}: {
  draft: Draft;
  setDraft: (update: (current: Draft) => Draft) => void;
  /** Locked behind the detail page's Edit button — disables every field
   *  without changing the layout, so switching into edit mode doesn't
   *  reshuffle anything the reader was just looking at. */
  readOnly?: boolean;
}) {
  const units = useMassVolumeUoms();
  const { data: containers = [] } = useDomain("container");
  const { data: receiptConditions = [] } = useDomain("receipt_condition");
  const { data: storageConditions = [] } = useDomain("storage_condition");
  const { data: storageLocations = [] } = useDomain("storage_location");
  const { data: storageOptions = [] } = useDomain("storage_option");
  const { data: fates = [] } = useDomain("fate");

  const manufacturer = usePartnerRef(draft.manufacturer_id);
  const client = usePartnerRef(draft.client_id);
  const balanceUsedEquipment = useEquipmentRef(draft.balance_used_equipment_id);

  const dateError = dateErrorFor(draft);

  function setField<K extends keyof Draft>(key: K, value: Draft[K]) {
    setDraft((current) => ({ ...current, [key]: value }));
  }

  /** The description lives on the container configuration; picking a
   *  container copies it in, when it has one (still editable afterward) —
   *  a container with no description configured leaves whatever is already
   *  typed here alone. */
  function pickContainer(id: string) {
    const picked = containers.find((c) => c.id === id);
    setDraft((current) => ({
      ...current,
      container_id: id,
      container_description: picked?.description || current.container_description,
    }));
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
      <h2 className="text-sm font-semibold text-foreground mb-1">
        Details &amp; storage
      </h2>
      <div className="border-b border-border mb-4" />

      <div className="grid grid-cols-1 lg:grid-cols-2 gap-x-8 gap-y-6">
        <div className="space-y-4">
          <h3 className="text-xs font-semibold text-muted-foreground uppercase tracking-wide">
            Details
          </h3>

          <div className="grid grid-cols-2 gap-3">
            <Field label="Date received" htmlFor="st-date-received">
              <input
                id="st-date-received"
                type="date"
                value={draft.date_received}
                onChange={(e) => setField("date_received", e.target.value)}
                disabled={readOnly}
                className="h-9 w-full rounded-md border border-border bg-background px-3 text-sm disabled:opacity-60"
              />
            </Field>
            <Field label="Expiration date" htmlFor="st-expiration">
              <input
                id="st-expiration"
                type="date"
                min={draft.date_received || undefined}
                value={draft.expiration_date}
                onChange={(e) => setField("expiration_date", e.target.value)}
                disabled={readOnly}
                className="h-9 w-full rounded-md border border-border bg-background px-3 text-sm disabled:opacity-60"
              />
              {dateError && <p className="mt-1 text-xs text-destructive">{dateError}</p>}
            </Field>
          </div>

          <Field label="Expiration based on" htmlFor="st-expiration-based-on">
            <input
              id="st-expiration-based-on"
              value={draft.expiration_based_on}
              onChange={(e) => setField("expiration_based_on", e.target.value)}
              disabled={readOnly}
              className="h-9 w-full rounded-md border border-border bg-background px-3 text-sm disabled:opacity-60"
            />
          </Field>

          <Field label="Re-tested date" htmlFor="st-retested-date">
            <input
              id="st-retested-date"
              type="date"
              value={draft.retested_date}
              onChange={(e) => setField("retested_date", e.target.value)}
              disabled={readOnly}
              className="h-9 w-full rounded-md border border-border bg-background px-3 text-sm disabled:opacity-60"
            />
          </Field>

          <AmountWithUnit
            idPrefix="st-amount-received"
            label="Amount received"
            amount={draft.amount_received}
            onAmount={(v) => setField("amount_received", v)}
            unitId={draft.amount_received_unit_id}
            onUnit={(v) => setField("amount_received_unit_id", v)}
            units={units}
            disabled={readOnly}
          />

          <Field label="Balance used">
            <EquipmentCombobox
              value={balanceUsedEquipment}
              onChange={(e) => setField("balance_used_equipment_id", e?.id ?? "")}
              usage="weighing"
              disabled={readOnly}
            />
          </Field>

          <div className="grid grid-cols-2 gap-3">
            <Field label="Barcode" htmlFor="st-barcode">
              <input
                id="st-barcode"
                value={draft.barcode}
                onChange={(e) => setField("barcode", e.target.value)}
                disabled={readOnly}
                className="h-9 w-full rounded-md border border-border bg-background px-3 font-mono text-sm disabled:opacity-60"
              />
            </Field>
            <Field label="Barcode print size (%)" htmlFor="st-print-size">
              <input
                id="st-print-size"
                type="number"
                min={1}
                max={100}
                value={draft.barcode_print_size}
                onChange={(e) => setField("barcode_print_size", e.target.value)}
                disabled={readOnly}
                className="h-9 w-full rounded-md border border-border bg-background px-3 text-sm disabled:opacity-60"
              />
            </Field>
          </div>

          <Field label="Client">
            <PartnerCombobox
              value={client}
              onChange={(p) => setField("client_id", p?.id ?? "")}
              disabled={readOnly}
            />
          </Field>
          <Field label="Manufacturer">
            <PartnerCombobox
              value={manufacturer}
              onChange={(p) => setField("manufacturer_id", p?.id ?? "")}
              isVendor
              disabled={readOnly}
            />
          </Field>

          <div className="grid grid-cols-2 gap-3">
            <Field label="Batch / lot number" htmlFor="st-batch">
              <input
                id="st-batch"
                value={draft.batch_lot_number}
                onChange={(e) => setField("batch_lot_number", e.target.value)}
                disabled={readOnly}
                className="h-9 w-full rounded-md border border-border bg-background px-3 text-sm disabled:opacity-60"
              />
            </Field>
            <Field label="Catalog number" htmlFor="st-catalog">
              <input
                id="st-catalog"
                value={draft.catalog_number}
                onChange={(e) => setField("catalog_number", e.target.value)}
                disabled={readOnly}
                className="h-9 w-full rounded-md border border-border bg-background px-3 text-sm disabled:opacity-60"
              />
            </Field>
          </div>

          <Field label="Fate / disposed as" htmlFor="st-fate">
            <Select
              id="st-fate"
              options={fates}
              value={draft.fate_id}
              onChange={(v) => setField("fate_id", v)}
              disabled={readOnly}
            />
          </Field>

          <Field label="Physical characterization" htmlFor="st-physical">
            <input
              id="st-physical"
              value={draft.physical_characterization}
              onChange={(e) => setField("physical_characterization", e.target.value)}
              placeholder="Visual description of the compound"
              disabled={readOnly}
              className="h-9 w-full rounded-md border border-border bg-background px-3 text-sm disabled:opacity-60"
            />
          </Field>

          <Field label="Final disposition" htmlFor="st-final-disposition">
            <input
              id="st-final-disposition"
              type="date"
              value={draft.final_disposition}
              onChange={(e) => setField("final_disposition", e.target.value)}
              disabled={readOnly}
              className="h-9 w-full rounded-md border border-border bg-background px-3 text-sm disabled:opacity-60"
            />
          </Field>

          <label className="flex items-center gap-2 text-sm text-foreground">
            <input
              type="checkbox"
              checked={draft.is_exclude_from_mss}
              onChange={(e) => setField("is_exclude_from_mss", e.target.checked)}
              disabled={readOnly}
            />
            Vehicle — not for Master Schedule
          </label>

          <Field label="Comments" htmlFor="st-comments">
            <textarea
              id="st-comments"
              value={draft.comments}
              onChange={(e) => setField("comments", e.target.value)}
              rows={3}
              disabled={readOnly}
              className="w-full rounded-md border border-border bg-background px-3 py-2 text-sm disabled:opacity-60"
            />
          </Field>

          <Field label="Studies" htmlFor="st-studies">
            <StudyLinksField
              inputId="st-studies"
              value={draft.study_ids}
              onChange={(ids) => setDraft((current) => ({ ...current, study_ids: ids }))}
              readOnly={readOnly}
            />
          </Field>
        </div>

        <div className="space-y-4">
          <h3 className="text-xs font-semibold text-muted-foreground uppercase tracking-wide">
            Storage
          </h3>

          <div className="grid grid-cols-2 gap-3">
            <Field label="Container" htmlFor="st-container">
              <Select
                id="st-container"
                options={containers}
                value={draft.container_id}
                onChange={pickContainer}
                disabled={readOnly}
              />
            </Field>
            <Field label="Container description" htmlFor="st-container-desc">
              <input
                id="st-container-desc"
                value={draft.container_description}
                onChange={(e) => setField("container_description", e.target.value)}
                disabled={readOnly}
                className="h-9 w-full rounded-md border border-border bg-background px-3 text-sm disabled:opacity-60"
              />
            </Field>
          </div>

          <AmountWithUnit
            idPrefix="st-container-weight"
            label="Substance and container weight"
            amount={draft.substance_and_container_weight}
            onAmount={(v) => setField("substance_and_container_weight", v)}
            unitId={draft.container_weight_unit_id}
            onUnit={(v) => setField("container_weight_unit_id", v)}
            units={units}
            disabled={readOnly}
          />

          <Field label="Receipt condition" htmlFor="st-receipt-condition">
            <Select
              id="st-receipt-condition"
              options={receiptConditions}
              value={draft.receipt_condition_id}
              onChange={(v) => setField("receipt_condition_id", v)}
              disabled={readOnly}
            />
          </Field>
          <Field label="Storage condition" htmlFor="st-storage-condition">
            <Select
              id="st-storage-condition"
              options={storageConditions}
              value={draft.storage_condition_id}
              onChange={(v) => setField("storage_condition_id", v)}
              disabled={readOnly}
            />
          </Field>
          <Field label="Storage location" htmlFor="st-storage-location">
            <Select
              id="st-storage-location"
              options={storageLocations}
              value={draft.storage_location_id}
              onChange={(v) => setField("storage_location_id", v)}
              disabled={readOnly}
            />
          </Field>

          {storageOptions.length > 0 && (
            <Field label="Storage options">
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
                      disabled={readOnly}
                    />
                    {option.label}
                  </label>
                ))}
              </div>
            </Field>
          )}
        </div>
      </div>
    </section>
  );
}
