import { apiClient } from "./api-client";

export type SequenceConfigItem = {
  prefix: string;
  suffix: string;
  padding: number;
  separator: string;
  reset_frequency: string;
};

export type SequenceNumberConfig = {
  po: SequenceConfigItem;
  so: SequenceConfigItem;
  bill: SequenceConfigItem;
  rinv: SequenceConfigItem;
  rbill: SequenceConfigItem;
  pay: SequenceConfigItem;
  stm: SequenceConfigItem;
  misc: SequenceConfigItem;
  invoice: SequenceConfigItem;
};

export async function getSequenceConfig(): Promise<SequenceNumberConfig> {
  return apiClient.get("/company/sequences/");
}

export async function updateSequenceConfig(config: Partial<SequenceNumberConfig>): Promise<SequenceNumberConfig> {
  return apiClient.patch("/company/sequences/", config);
}

// ── Apps (Settings → Apps) ────────────────────────────────────────────────────
// Launcher ids from lib/apps-registry.ts. `null` means "no restriction" at
// that level (backend core/apps.py).

export type CompanyApps = {
  /** What the company uses. null = every app the deployment offers. */
  installed_apps: string[] | null;
  /** What this deployment offers at all (ENABLED_APPS). null = every app. */
  offered_apps: string[] | null;
  /** Always installed (Dashboard, Settings). */
  core_apps: string[];
  /** The school's plan names its apps (Phase 15): `offered_apps` is what the
   *  server and the plan both allow. */
  plan_limits_apps?: boolean;
};

export async function getCompanyApps(): Promise<CompanyApps> {
  return apiClient.get("/company/apps");
}

export async function updateCompanyApps(installedApps: string[] | null): Promise<CompanyApps> {
  return apiClient.put("/company/apps", { installed_apps: installedApps });
}

// ── Payment details (invoice remittance) ──────────────────────────────────────

export type PaymentDetails = {
  bank_name: string | null;
  bank_account_name: string | null;
  bank_account_number: string | null;
  bank_branch_code: string | null;
  bank_swift_code: string | null;
  payment_instructions: string | null;
};

/** Column lengths, the same as CompanyPaymentDetails in backend company/schemas.py. */
export const PAYMENT_DETAIL_MAX_LENGTH: Record<keyof PaymentDetails, number> = {
  bank_name: 200,
  bank_account_name: 200,
  bank_account_number: 64,
  bank_branch_code: 64,
  bank_swift_code: 16,
  payment_instructions: 4000,
};

export async function getPaymentDetails(): Promise<PaymentDetails> {
  return apiClient.get("/company/payment-details");
}

/** Replaces every field: one left blank is cleared. */
export async function updatePaymentDetails(details: PaymentDetails): Promise<PaymentDetails> {
  return apiClient.put("/company/payment-details", details);
}
