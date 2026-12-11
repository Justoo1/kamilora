/**
 * Substance fixtures.
 *
 * Separate from the Study Radar fixtures because the module is separate: a test
 * of the pharmacy register should not have to import anything from studies.
 */

import type { Substance, SubstanceListItem } from "@/lib/substance-tracker";

export function makeSubstance(
  overrides: Partial<SubstanceListItem> = {},
): SubstanceListItem {
  return {
    id: "22222222-2222-2222-2222-222222222222",
    kind: "reagent",
    number: "RG-26-0001",
    barcode: "2123471152776",
    name: "Sodium chloride",
    name_ref_id: null,
    dea_schedule: null,
    batch_lot_number: "LOT-1",
    date_received: "2026-01-15",
    expiration_date: null,
    storage_location_id: null,
    is_active: true,
    version: 1,
    ...overrides,
  };
}

/** The detail page's own shape — every stored field, not just the list
 *  columns. Separate from `makeSubstance` because most list tests never need
 *  these, and spelling out two dozen nulls on every call would bury them. */
export function makeFullSubstance(overrides: Partial<Substance> = {}): Substance {
  return {
    ...makeSubstance(),
    barcode_print_size: 100,
    manufacturer_id: null,
    client_id: null,
    catalog_number: null,
    retested_date: null,
    amount_received: null,
    amount_received_unit_id: null,
    substance_and_container_weight: null,
    container_weight_unit_id: null,
    container_id: null,
    container_description: null,
    receipt_condition_id: null,
    storage_condition_id: null,
    fate_id: null,
    balance_used_equipment_id: null,
    is_radiolabeled: false,
    isotope: null,
    specific_activity: null,
    test_article_concentration: null,
    physical_characterization: null,
    expiration_based_on: null,
    final_disposition: null,
    is_exclude_from_mss: false,
    comments: null,
    storage_option_ids: [],
    study_ids: [],
    concentrations: [],
    balance: {
      amount_received: "0",
      total_removed: "0",
      amount_remaining: "0",
      open_checkouts: 0,
      is_overdrawn: false,
    },
    ...overrides,
  };
}
