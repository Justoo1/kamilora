/**
 * Study fixtures for the Study Radar tests.
 *
 * These replace the old `MOCK_STUDIES` array, which was the component's data
 * source rather than a test fixture — the components read it directly, so the
 * tests could not tell a rendering bug from a mock-data bug.
 */

import type { Study, StudyListItem, TransitionOption } from "@/lib/study-radar";

export function makeStudy(overrides: Partial<StudyListItem> = {}): StudyListItem {
  return {
    id: "11111111-1111-1111-1111-111111111111",
    study_number: "2126-0011",
    title: "Acute oral toxicity in rats",
    state: "uninitiated",
    status_id: null,
    sponsor_id: null,
    client_id: null,
    study_director_id: null,
    study_coordinator_id: null,
    is_glp: true,
    is_active: true,
    version: 1,
    ...overrides,
  };
}

export function makeFullStudy(overrides: Partial<Study> = {}): Study {
  return {
    ...makeStudy(),
    wip_status_id: null,
    sale_order_id: null,
    salesperson_id: null,
    external_study_director: null,
    lead_technician_id: null,
    agency_id: null,
    cancelled_reason: null,
    design: {
      study_code_id: null,
      site_id: null,
      species_id: null,
      species_strain_id: null,
      species_count: 40,
      category_id: null,
      type_id: null,
      subtype_id: null,
      functional_endpoint_id: null,
      length_id: null,
      dose_route_id: null,
      duration_id: null,
      recovery_id: null,
      frequency_of_administration_id: null,
      guideline_id: null,
      post_in_life_duration_id: null,
      design_template_id: null,
      is_pk_data_analysis: false,
      is_ecg_screening: false,
      is_tk_data_analysis: false,
      drf_vs_main: null,
      sponsor_study_number: "SP-99",
      enquiry_number: null,
      reference_number: "PO-4471",
      legacy_index_number: null,
    },
    schedule: {
      milestone_template_id: null,
      date_estimated_initiated: null,
      date_initiated: null,
      date_completed: null,
      date_in_life_end: null,
      date_costing_requested: null,
      date_costing_provided: "2026-02-01",
      date_scheduling_requested: "2026-01-20",
      date_scheduling_provided: null,
      date_study_director_requested: null,
      date_study_director_assigned: null,
      draft_report_due_date: null,
      draft_report_send_date_estimated: null,
      draft_report_send_date_actual: null,
      is_pps_sc_confirmed: false,
      is_pps_sd_confirmed: false,
      is_exclude_from_mss: false,
    },
    financials: {
      currency: "USD",
      base_study_value: "125000.00",
      change_order_value: "0.00",
      study_value: "125000.00",
      unapplied_advance_balance: "0.00",
      is_accounting_information_verified: false,
      revenue_account_id: null,
    },
    integration: {
      external_system: null,
      external_id: null,
      salesforce_id: null,
      salesforce_opportunity_number: null,
      salesforce_mapping_state: null,
      sync_status: "not_synced",
    },
    contributors: [],
    ...overrides,
  };
}

export function makeTransition(
  overrides: Partial<TransitionOption> = {},
): TransitionOption {
  return {
    target: "protocol_issued",
    allowed: true,
    reason: null,
    requires_reason: false,
    requires_signature: null,
    ...overrides,
  };
}
