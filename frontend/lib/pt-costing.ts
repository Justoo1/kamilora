/**
 * Cost Estimate ("pt_costing") data layer.
 *
 * Mirrors `lib/chem-inventory.ts`'s conventions: a `BASE` constant, a `qs()`
 * query-string helper, a local `Page<T>` generic, one function per endpoint.
 *
 * The eight catalogue lists are genuinely different shapes (a plain `{name}`
 * row, a `{name, active, is_pk}` row, a phase-FK row, a product/cost-kind
 * row, three `{name, <metric>, active}` variants) — rather than forcing one
 * shared field set, `crudFor()`/`lineCrudFor()` are generic over the
 * response/create/update TYPES only, so each resource still gets its own
 * named, fully-typed functions. Same precedent as chem-inventory's own
 * `ContainerValue` extending `LookupValue`: mostly generic, shaped where it
 * has to be.
 */

import { apiClient } from "@/lib/api-client";

const BASE = "/pt_costing";

function qs(params: object): string {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value === undefined || value === null || value === "") continue;
    search.set(key, String(value));
  }
  const query = search.toString();
  return query ? `?${query}` : "";
}

export interface Page<T> {
  items: T[];
  total: number;
  pages: number;
  page: number;
  size: number;
}

// ── Generic CRUD factories ──────────────────────────────────────────────────

function crudFor<TResponse, TCreate, TUpdate>(endpoint: string) {
  return {
    fetch: () => apiClient.get<TResponse[]>(`${BASE}/${endpoint}`),
    create: (data: TCreate) => apiClient.post<TResponse>(`${BASE}/${endpoint}`, data),
    update: (id: string, data: TUpdate) =>
      apiClient.patch<TResponse>(`${BASE}/${endpoint}/${id}`, data),
    remove: (id: string) => apiClient.delete<void>(`${BASE}/${endpoint}/${id}`),
    bulkDelete: (ids: string[]) =>
      apiClient.post<{ deleted: number }>(`${BASE}/${endpoint}/bulk-delete`, { ids }),
  };
}

function lineCrudFor<TResponse, TCreate, TUpdate>(segment: string) {
  return {
    add: (estimateId: string, data: TCreate) =>
      apiClient.post<TResponse>(
        `${BASE}/cost-estimates/${estimateId}/${segment}`,
        data,
      ),
    update: (estimateId: string, lineId: string, data: TUpdate) =>
      apiClient.patch<TResponse>(
        `${BASE}/cost-estimates/${estimateId}/${segment}/${lineId}`,
        data,
      ),
    remove: (estimateId: string, lineId: string) =>
      apiClient.delete<void>(
        `${BASE}/cost-estimates/${estimateId}/${segment}/${lineId}`,
      ),
  };
}

// ── Catalogue: Cost Types ───────────────────────────────────────────────────

export interface CostType {
  id: string;
  name: string;
  active: boolean;
  is_pk: boolean;
}

export interface CostTypeCreateInput {
  name: string;
  active?: boolean;
  is_pk?: boolean;
}

export type CostTypeUpdateInput = Partial<CostTypeCreateInput>;

const costTypeCrud = crudFor<CostType, CostTypeCreateInput, CostTypeUpdateInput>(
  "cost-types",
);
export const fetchCostTypes = costTypeCrud.fetch;
export const createCostType = costTypeCrud.create;
export const updateCostType = costTypeCrud.update;
export const deleteCostType = costTypeCrud.remove;
export const bulkDeleteCostTypes = costTypeCrud.bulkDelete;

// ── Catalogue: Task Phases ───────────────────────────────────────────────────

export interface TaskPhase {
  id: string;
  name: string;
}

export interface TaskPhaseCreateInput {
  name: string;
}

export type TaskPhaseUpdateInput = Partial<TaskPhaseCreateInput>;

const phaseCrud = crudFor<TaskPhase, TaskPhaseCreateInput, TaskPhaseUpdateInput>(
  "phases",
);
export const fetchPhases = phaseCrud.fetch;
export const createPhase = phaseCrud.create;
export const updatePhase = phaseCrud.update;
export const deletePhase = phaseCrud.remove;
export const bulkDeletePhases = phaseCrud.bulkDelete;

// ── Catalogue: Cost Tasks ("Sub Task") ──────────────────────────────────────

export interface CostTask {
  id: string;
  name: string;
  phase_id: string;
  work_code: string | null;
  is_default: boolean;
}

export interface CostTaskCreateInput {
  name: string;
  phase_id: string;
  work_code?: string | null;
  is_default?: boolean;
}

export interface CostTaskUpdateInput {
  name?: string;
  phase_id?: string;
  work_code?: string | null;
  is_default?: boolean;
}

const taskCrud = crudFor<CostTask, CostTaskCreateInput, CostTaskUpdateInput>("tasks");
export const fetchTasks = taskCrud.fetch;
export const createTask = taskCrud.create;
export const updateTask = taskCrud.update;
export const deleteTask = taskCrud.remove;
export const bulkDeleteTasks = taskCrud.bulkDelete;

// ── Catalogue: Direct Costs ──────────────────────────────────────────────────

export type CostKind =
  | "product"
  | "consumable"
  | "service"
  | "animal"
  | "study"
  | "courier";

export const COST_KIND_LABELS: Record<CostKind, string> = {
  product: "Product",
  consumable: "Consumable",
  service: "Service",
  animal: "Animal",
  study: "Study-specific",
  courier: "Courier",
};

export interface DirectCost {
  id: string;
  product_id: string | null;
  product_name: string | null;
  category_id: string | null;
  cost_kind: CostKind;
  cost: string;
  description: string | null;
  is_default: boolean;
}

export interface DirectCostCreateInput {
  product_id: string;
  category_id?: string | null;
  cost_kind: CostKind;
  cost?: string | null;
  description?: string | null;
  is_default?: boolean;
}

export interface DirectCostUpdateInput {
  category_id?: string | null;
  cost_kind?: CostKind;
  cost?: string | null;
  description?: string | null;
  is_default?: boolean;
}

const directCostCrud = crudFor<
  DirectCost,
  DirectCostCreateInput,
  DirectCostUpdateInput
>("direct-costs");
export const fetchDirectCosts = directCostCrud.fetch;
export const createDirectCost = directCostCrud.create;
export const updateDirectCost = directCostCrud.update;
export const deleteDirectCost = directCostCrud.remove;
export const bulkDeleteDirectCosts = directCostCrud.bulkDelete;

// ── Catalogue: PK Models / PK Expenses (share one {name, cost, active} shape) ─

export interface PkListValue {
  id: string;
  name: string;
  cost: string;
  active: boolean;
}

export interface PkListCreateInput {
  name: string;
  cost?: string;
  active?: boolean;
}

export type PkListUpdateInput = Partial<PkListCreateInput>;

const pkModelCrud = crudFor<PkListValue, PkListCreateInput, PkListUpdateInput>(
  "pk-models",
);
export const fetchPkModels = pkModelCrud.fetch;
export const createPkModel = pkModelCrud.create;
export const updatePkModel = pkModelCrud.update;
export const deletePkModel = pkModelCrud.remove;
export const bulkDeletePkModels = pkModelCrud.bulkDelete;

const pkExpenseCrud = crudFor<PkListValue, PkListCreateInput, PkListUpdateInput>(
  "pk-expenses",
);
export const fetchPkExpenses = pkExpenseCrud.fetch;
export const createPkExpense = pkExpenseCrud.create;
export const updatePkExpense = pkExpenseCrud.update;
export const deletePkExpense = pkExpenseCrud.remove;
export const bulkDeletePkExpenses = pkExpenseCrud.bulkDelete;

// ── Catalogue: PK Samples ────────────────────────────────────────────────────

export interface PkSample {
  id: string;
  name: string;
  time: string;
  active: boolean;
}

export interface PkSampleCreateInput {
  name: string;
  time?: string;
  active?: boolean;
}

export type PkSampleUpdateInput = Partial<PkSampleCreateInput>;

const pkSampleCrud = crudFor<PkSample, PkSampleCreateInput, PkSampleUpdateInput>(
  "pk-samples",
);
export const fetchPkSamples = pkSampleCrud.fetch;
export const createPkSample = pkSampleCrud.create;
export const updatePkSample = pkSampleCrud.update;
export const deletePkSample = pkSampleCrud.remove;
export const bulkDeletePkSamples = pkSampleCrud.bulkDelete;

// ── Catalogue: PK Productions ────────────────────────────────────────────────

export interface PkProduction {
  id: string;
  name: string;
  labor_rate: string;
  est_hours: string;
  active: boolean;
}

export interface PkProductionCreateInput {
  name: string;
  labor_rate?: string;
  est_hours?: string;
  active?: boolean;
}

export type PkProductionUpdateInput = Partial<PkProductionCreateInput>;

const pkProductionCrud = crudFor<
  PkProduction,
  PkProductionCreateInput,
  PkProductionUpdateInput
>("pk-productions");
export const fetchPkProductions = pkProductionCrud.fetch;
export const createPkProduction = pkProductionCrud.create;
export const updatePkProduction = pkProductionCrud.update;
export const deletePkProduction = pkProductionCrud.remove;
export const bulkDeletePkProductions = pkProductionCrud.bulkDelete;

// ── Settings ─────────────────────────────────────────────────────────────────

export interface CostingSettings {
  cost_per_man_hour: string;
  margin_percentage: string;
}

export interface CostingSettingsUpdateInput {
  cost_per_man_hour?: string;
  margin_percentage?: string;
}

export function fetchCostingSettings() {
  return apiClient.get<CostingSettings>(`${BASE}/settings`);
}

export function updateCostingSettings(data: CostingSettingsUpdateInput) {
  return apiClient.put<CostingSettings>(`${BASE}/settings`, data);
}

// ── Estimate lines ───────────────────────────────────────────────────────────

export type LineDisplayType = "section" | "note" | null;

export interface CostTaskLine {
  id: string;
  sequence: number;
  display_type: LineDisplayType;
  name: string | null;
  phase_id: string | null;
  task_id: string | null;
  repeat: number | null;
  hour_per_repeat: string | null;
  num_of_workers: number | null;
  total_hours: string;
  current_cost_per_man_hour: string;
  total_cost: string;
}

export interface CostTaskLineCreateInput {
  sequence?: number;
  display_type?: LineDisplayType;
  name?: string | null;
  phase_id?: string | null;
  task_id?: string | null;
  repeat?: number | null;
  hour_per_repeat?: string | null;
  num_of_workers?: number | null;
}

export type CostTaskLineUpdateInput = Partial<CostTaskLineCreateInput>;

const taskLineCrud = lineCrudFor<
  CostTaskLine,
  CostTaskLineCreateInput,
  CostTaskLineUpdateInput
>("task-lines");
export const addTaskLine = taskLineCrud.add;
export const updateTaskLine = taskLineCrud.update;
export const deleteTaskLine = taskLineCrud.remove;

export interface CostDirectLine {
  id: string;
  sequence: number;
  display_type: LineDisplayType;
  name: string | null;
  direct_cost_id: string | null;
  units: number | null;
  category_id: string | null;
  description: string | null;
  cost: string;
  total: string;
}

export interface CostDirectLineCreateInput {
  sequence?: number;
  display_type?: LineDisplayType;
  name?: string | null;
  direct_cost_id?: string | null;
  units?: number | null;
}

export interface CostDirectLineUpdateInput {
  sequence?: number;
  display_type?: LineDisplayType;
  name?: string | null;
  units?: number | null;
}

const directLineCrud = lineCrudFor<
  CostDirectLine,
  CostDirectLineCreateInput,
  CostDirectLineUpdateInput
>("direct-lines");
export const addDirectLine = directLineCrud.add;
export const updateDirectLine = directLineCrud.update;
export const deleteDirectLine = directLineCrud.remove;

export interface CostPkModelLine {
  id: string;
  model_id: string | null;
  cost_per_animal: string | null;
  num_animals: number | null;
  num_spares: number | null;
  sub_total: string;
}

export interface CostPkModelLineCreateInput {
  model_id: string;
  cost_per_animal?: string | null;
  num_animals?: number | null;
  num_spares?: number | null;
}

export type CostPkModelLineUpdateInput = Partial<CostPkModelLineCreateInput>;

const pkModelLineCrud = lineCrudFor<
  CostPkModelLine,
  CostPkModelLineCreateInput,
  CostPkModelLineUpdateInput
>("pk-model-lines");
export const addPkModelLine = pkModelLineCrud.add;
export const updatePkModelLine = pkModelLineCrud.update;
export const deletePkModelLine = pkModelLineCrud.remove;

export interface CostPkExpenseLine {
  id: string;
  expense_id: string;
  unit_cost: string | null;
  units: number | null;
  sub_total: string;
}

export interface CostPkExpenseLineCreateInput {
  expense_id: string;
  unit_cost?: string | null;
  units?: number | null;
}

export type CostPkExpenseLineUpdateInput = Partial<CostPkExpenseLineCreateInput>;

const pkExpenseLineCrud = lineCrudFor<
  CostPkExpenseLine,
  CostPkExpenseLineCreateInput,
  CostPkExpenseLineUpdateInput
>("pk-expense-lines");
export const addPkExpenseLine = pkExpenseLineCrud.add;
export const updatePkExpenseLine = pkExpenseLineCrud.update;
export const deletePkExpenseLine = pkExpenseLineCrud.remove;

export interface CostPkSampleLine {
  id: string;
  sample_id: string;
  num_samples: number | null;
  time_per_sample: string | null;
  subtotal_sample: string;
  sub_total: string;
}

export interface CostPkSampleLineCreateInput {
  sample_id: string;
  num_samples?: number | null;
  time_per_sample?: string | null;
}

export type CostPkSampleLineUpdateInput = Partial<CostPkSampleLineCreateInput>;

const pkSampleLineCrud = lineCrudFor<
  CostPkSampleLine,
  CostPkSampleLineCreateInput,
  CostPkSampleLineUpdateInput
>("pk-sample-lines");
export const addPkSampleLine = pkSampleLineCrud.add;
export const updatePkSampleLine = pkSampleLineCrud.update;
export const deletePkSampleLine = pkSampleLineCrud.remove;

export interface CostPkProductionLine {
  id: string;
  production_id: string | null;
  est_hours: string | null;
  labor_rate: string | null;
  sub_total: string;
}

export interface CostPkProductionLineCreateInput {
  production_id: string;
  est_hours?: string | null;
  labor_rate?: string | null;
}

export type CostPkProductionLineUpdateInput = Partial<CostPkProductionLineCreateInput>;

const pkProductionLineCrud = lineCrudFor<
  CostPkProductionLine,
  CostPkProductionLineCreateInput,
  CostPkProductionLineUpdateInput
>("pk-production-lines");
export const addPkProductionLine = pkProductionLineCrud.add;
export const updatePkProductionLine = pkProductionLineCrud.update;
export const deletePkProductionLine = pkProductionLineCrud.remove;

// ── The estimate ─────────────────────────────────────────────────────────────

export type CostEstimateState = "draft" | "locked" | "cancel";

export interface CostEstimateCreateInput {
  cost_type_id: string;
  quotation_product_id: string;
  partner_id?: string | null;
  description?: string | null;
}

export interface CostEstimateUpdateInput {
  description?: string | null;
  comments?: string | null;
  partner_id?: string | null;
  cost_type_id?: string;
  quotation_product_id?: string;
  man_hour_rate?: string | null;
  /** Super User only — enforced server-side (§adjust verb). */
  adj_percentage?: string;
  profit_margin?: string | null;
  pk?: string | null;
  expected_version?: number;
}

export interface CostEstimateListItem {
  id: string;
  name: string;
  cost_type_id: string;
  partner_id: string | null;
  state: CostEstimateState;
  is_generated: boolean;
  is_quoted: boolean;
  revised: boolean;
  revision_number: number;
  created_at: string;
  net_total: string;
}

export interface AnalyticTotals {
  total_directs: string;
  total_labour: string;
  sub_total: string;
  margin_value: string;
  adjustment: string;
  net_total: string;
  /** Pharmacokinetics only; null for a standard estimate. */
  study_subtotal: string | null;
  study_total_cost: string | null;
}

export interface CostEstimate {
  id: string;
  name: string;
  unrevisioned_name: string;
  description: string | null;
  comments: string | null;
  partner_id: string | null;
  cost_type_id: string;
  quotation_product_id: string;
  rel_product_id: string | null;
  rel_sale_order_id: string | null;
  state: CostEstimateState;
  is_generated: boolean;
  is_quoted: boolean;
  revised: boolean;
  is_revised: boolean;
  revision_number: number;
  revised_date: string | null;
  parent_id: string | null;
  active: boolean;
  user_id: string | null;
  /** Null when masked — caller lacks `configure` (Manager+). Render "—". */
  man_hour_rate: string | null;
  margin_percentage: string;
  adj_percentage: string;
  profit_margin: string | null;
  pk: string | null;
  currency: string;
  version: number;
  created_at: string;

  totals: AnalyticTotals;
  task_lines: CostTaskLine[];
  direct_lines: CostDirectLine[];
  pk_model_lines: CostPkModelLine[];
  pk_expense_lines: CostPkExpenseLine[];
  pk_sample_lines: CostPkSampleLine[];
  pk_production_lines: CostPkProductionLine[];
}

export interface CostEstimateRevisionItem {
  id: string;
  name: string;
  revision_number: number;
  revised_date: string | null;
  user_id: string | null;
}

export interface FetchCostEstimatesParams {
  search?: string;
  state?: CostEstimateState;
  cost_type_id?: string;
  page?: number;
  size?: number;
}

export function fetchCostEstimates(
  params: FetchCostEstimatesParams = {},
): Promise<Page<CostEstimateListItem>> {
  return apiClient.get<Page<CostEstimateListItem>>(
    `${BASE}/cost-estimates${qs(params)}`,
  );
}

export function fetchCostEstimate(id: string) {
  return apiClient.get<CostEstimate>(`${BASE}/cost-estimates/${id}`);
}

export function createCostEstimate(data: CostEstimateCreateInput) {
  return apiClient.post<CostEstimate>(`${BASE}/cost-estimates`, data);
}

export function updateCostEstimate(id: string, data: CostEstimateUpdateInput) {
  return apiClient.patch<CostEstimate>(`${BASE}/cost-estimates/${id}`, data);
}

export function deleteCostEstimate(id: string) {
  return apiClient.delete<void>(`${BASE}/cost-estimates/${id}`);
}

export function bulkDeleteCostEstimates(ids: string[]) {
  return apiClient.post<{ deleted: number }>(
    `${BASE}/cost-estimates/bulk-delete`,
    { ids },
  );
}

// ── Estimate actions ─────────────────────────────────────────────────────────

export function buildCosting(id: string) {
  return apiClient.post<CostEstimate>(`${BASE}/cost-estimates/${id}/build`, {});
}

export function createQuotation(id: string) {
  return apiClient.post<CostEstimate>(
    `${BASE}/cost-estimates/${id}/quotation`,
    {},
  );
}

export function updateQuotation(id: string) {
  return apiClient.post<CostEstimate>(
    `${BASE}/cost-estimates/${id}/quotation/update`,
    {},
  );
}

export function reviseCostEstimate(id: string) {
  return apiClient.post<CostEstimate>(`${BASE}/cost-estimates/${id}/revise`, {});
}

export function fetchRevisions(id: string) {
  return apiClient.get<CostEstimateRevisionItem[]>(
    `${BASE}/cost-estimates/${id}/revisions`,
  );
}

// ── Breakdown popup ──────────────────────────────────────────────────────────

export interface DirectBreakdownRow {
  cost_kind: CostKind;
  cost: string;
}

export interface LabourBreakdownRow {
  phase_id: string;
  phase_name: string;
  cost: string;
}

export interface CostBreakdown {
  currency: string;
  analytic_data: AnalyticTotals;
  directs: DirectBreakdownRow[];
  labour: LabourBreakdownRow[];
}

export function fetchBreakdown(id: string) {
  return apiClient.get<CostBreakdown>(`${BASE}/cost-estimates/${id}/breakdown`);
}
