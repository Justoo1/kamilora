/**
 * Online payments (Phase 10) data layer: the settings, the payments list
 * and one payment's page, payouts, the family portal's "Pay online", and
 * the public pages a payer reaches without signing in (a bill's pay link
 * and the development sandbox's payment page). Mirrors
 * `backend/app/api/v1/online_payments/schemas.py`, the Fees app's
 * `online_controllers.py` and `fees/online.py`.
 *
 * Staff routes are under `/fees/online/…` (Fees permissions); the public
 * ones answer without a session, so they use plain `fetch`.
 */

import { apiClient } from "@/lib/api-client";
import { qs, type Page, type Ref } from "@/lib/fees";
import type { BulkDeleteResult } from "@/lib/school";
import { MAX_AMOUNT } from "@/lib/accounting";

const BASE = "/fees/online";

/** Chatter models (audit trails). */
export const TXN_RES_MODEL = "opay_transactions";
export const SETTINGS_RES_MODEL = "opay_settings";
export const SETTLEMENT_RES_MODEL = "opay_settlements";

export const OPAY_LIMITS = {
  key: 200,
  reason: 500,
  search: 200,
  email: 254,
  maxPercent: 19.99,
} as const;

// ── Vocabulary ────────────────────────────────────────────────────────────────

export type Provider = "paystack" | "sandbox";
export const PROVIDER_LABELS: Record<Provider, string> = {
  paystack: "Paystack",
  sandbox: "Sandbox (development)",
};

export type TxnStatus = "pending" | "processing" | "paid" | "failed" | "abandoned" | "needs_attention";
export const TXN_STATUSES: TxnStatus[] = ["pending", "processing", "paid", "failed", "abandoned", "needs_attention"];
export const TXN_STATUS_LABELS: Record<TxnStatus, string> = {
  pending: "Pending",
  processing: "Recording",
  paid: "Paid",
  failed: "Failed",
  abandoned: "Abandoned",
  needs_attention: "Needs attention",
};
export const TXN_STATUS_TONE: Record<TxnStatus, "neutral" | "warn" | "info" | "good"> = {
  pending: "info",
  processing: "info",
  paid: "good",
  failed: "neutral",
  abandoned: "neutral",
  needs_attention: "warn",
};

export type CreditState = "open" | "applied" | "refund_pending" | "refunded";
export const CREDIT_STATE_LABELS: Record<CreditState, string> = {
  open: "Credit held",
  applied: "Credit applied",
  refund_pending: "Refund pending",
  refunded: "Refunded",
};

export type StartedVia = "portal" | "pay_link" | "admissions" | "subscription";
export const STARTED_VIA_LABELS: Record<StartedVia, string> = {
  portal: "Family portal",
  pay_link: "Emailed pay link",
  admissions: "Application status page",
  subscription: "School subscription",
};

/** The payer's view of a payment. */
export type PayerState = "pending" | "paid" | "failed" | "abandoned" | "problem";
export const PAYER_STATE_LABELS: Record<PayerState, string> = {
  pending: "Being checked",
  paid: "Paid",
  failed: "Not paid",
  abandoned: "Not finished",
  problem: "Received, being checked by the school",
};

/** Mobile money, card…: Paystack's channel names, in words. */
export function channelLabel(channel: string | null | undefined): string {
  if (!channel) return "—";
  const known: Record<string, string> = {
    mobile_money: "Mobile Money",
    card: "Card",
    bank: "Bank",
    bank_transfer: "Bank transfer",
    ussd: "USSD",
    qr: "QR",
  };
  return known[channel] ?? channel.replace(/_/g, " ");
}

/**
 * What the payer pays on top so the school nets `amount` when they bear the
 * gateway's charge: amount / (1 − rate), rounded up to the cent, less the
 * amount. Mirrors `online_payments/services/common.py::charge_for`.
 */
/**
 * What is wrong with an amount typed into a money field, or null. The field
 * keeps what was typed (CB-06/08/09): letters, a minus sign or a third
 * decimal are refused with a message, never stripped or rounded away.
 */
export function amountProblem(text: string, label: string): string | null {
  const t = text.trim();
  if (!t) return `${label} is required.`;
  if (!/^-?(\d+(\.\d*)?|\.\d+)$/.test(t)) return `${label} must be an amount, such as 150.00.`;
  const n = Number(t);
  if (n < 0) return `${label} can't be negative.`;
  if (/\.\d{3,}$/.test(t)) return `${label} can have at most 2 decimal places.`;
  if (n > MAX_AMOUNT) return `${label} can be at most ${MAX_AMOUNT.toLocaleString("en-US")}.`;
  return null;
}

/** On leaving a money field: "150" → "150.00"; anything that isn't a clean amount is left as typed. */
export function padAmount(text: string): string {
  const t = text.trim();
  return /^(\d+(\.\d{0,2})?|\.\d{1,2})$/.test(t) ? Number(t).toFixed(2) : text;
}

export function chargeFor(amount: number, percent: number, payerBears: boolean): number {
  if (!payerBears || !(percent > 0) || !(amount > 0)) return 0;
  const cents = Math.round(amount * 100);
  // toFixed trims float noise (101988.78000000001) before rounding up.
  const totalCents = Math.ceil(Number((cents / (1 - percent / 100)).toFixed(6)));
  return (totalCents - cents) / 100;
}

// ── Settings ──────────────────────────────────────────────────────────────────

export interface Option {
  value: string;
  label: string;
}

export interface OnlineSettings {
  id: string;
  enabled: boolean;
  provider: Provider;
  providers: Option[];
  public_key: string | null;
  secret_key_set: boolean;
  secret_key_hint: string | null;
  test_mode: boolean;
  keys_checked_at: string | null;
  payer_bears_charge: boolean;
  charge_percent: number;
  minimum_amount: number;
  pay_links_in_emails: boolean;
  journal: Ref | null;
  charges_account: Ref | null;
  clearing_account: Ref | null;
  webhook_url: string;
  currency: string;
  problems: string[];
  ready: boolean;
}

export interface OnlineSettingsInput {
  enabled: boolean;
  provider: Provider;
  public_key: string | null;
  /** Omitted or null keeps the key that is set. */
  secret_key?: string | null;
  clear_secret_key?: boolean;
  payer_bears_charge: boolean;
  charge_percent: string;
  minimum_amount: string;
  pay_links_in_emails: boolean;
  journal_id: string | null;
  charges_account_id: string | null;
}

export interface CheckKeysResult {
  ok: boolean;
  message: string;
  test_mode: boolean;
}

export interface OnlineOptions {
  journals: Ref[];
  charges_accounts: Ref[];
}

export const getOnlineSettings = () => apiClient.get<OnlineSettings>(`${BASE}/settings`);
export const updateOnlineSettings = (body: OnlineSettingsInput) =>
  apiClient.put<OnlineSettings>(`${BASE}/settings`, body);
export const checkOnlineKeys = () => apiClient.post<CheckKeysResult>(`${BASE}/settings/check-keys`, {});
export const setupOnlineAccounts = () => apiClient.post<OnlineSettings>(`${BASE}/settings/setup-accounts`, {});
export const getOnlineOptions = () => apiClient.get<OnlineOptions>(`${BASE}/options`);

// ── Payments ──────────────────────────────────────────────────────────────────

export interface TxnListItem {
  id: string;
  reference: string;
  created_at: string;
  purpose: string;
  purpose_label: string;
  subject_id: string | null;
  subject_label: string | null;
  description: string;
  payer_email: string;
  payer_name: string | null;
  amount: number;
  charge: number;
  total: number;
  currency: string;
  status: TxnStatus;
  credit_amount: number;
  credit_state: CreditState | null;
  channel: string | null;
  paid_at: string | null;
  started_via: StartedVia;
  result_label: string | null;
}

export interface TxnActions {
  check: boolean;
  retry: boolean;
  apply_credit: boolean;
  refund: boolean;
  delete: boolean;
}

export interface Txn extends TxnListItem {
  provider: Provider;
  provider_txn_id: string | null;
  gateway_status: string | null;
  gateway_fee: number | null;
  checked_at: string | null;
  booked_at: string | null;
  attention: string | null;
  started_by: string | null;
  result_model: string | null;
  result_id: string | null;
  result_path: string | null;
  refund_amount: number | null;
  refund_reason: string | null;
  refund_requested_at: string | null;
  refund_requested_by: string | null;
  refund_done_at: string | null;
  settlement: { id: string; provider_settlement_id: string; date: string } | null;
  test_mode: boolean;
  actions: TxnActions;
}

export interface TxnListParams {
  q?: string;
  status?: TxnStatus;
  purpose?: string;
  attention?: boolean;
  student_id?: string;
  date_from?: string;
  date_to?: string;
  sort?: string;
  page?: number;
  size?: number;
}

export interface OnlineSummary {
  attention: number;
  purposes: Option[];
  ready: boolean;
}

export interface ApplyCreditInput {
  bill_ids: string[];
  amount: string;
}

export const getOnlineSummary = () => apiClient.get<OnlineSummary>(`${BASE}/payments/summary`);
export const listOnlinePayments = (p: TxnListParams = {}) =>
  apiClient.get<Page<TxnListItem>>(`${BASE}/payments${qs(p)}`);
export const getOnlinePayment = (id: string) => apiClient.get<Txn>(`${BASE}/payments/${id}`);
export const checkOnlinePayment = (id: string) => apiClient.post<Txn>(`${BASE}/payments/${id}/check`, {});
export const retryOnlinePayment = (id: string) => apiClient.post<Txn>(`${BASE}/payments/${id}/retry`, {});
export const applyOnlineCredit = (id: string, body: ApplyCreditInput) =>
  apiClient.post<Txn>(`${BASE}/payments/${id}/apply-credit`, body);
export const refundOnlineCredit = (id: string, reason: string) =>
  apiClient.post<Txn>(`${BASE}/payments/${id}/refund`, { reason });
export const deleteOnlinePayment = (id: string) => apiClient.delete<void>(`${BASE}/payments/${id}`);
export const bulkDeleteOnlinePayments = (ids: string[]) =>
  apiClient.post<BulkDeleteResult>(`${BASE}/payments/bulk-delete`, { ids });

// ── Payouts ───────────────────────────────────────────────────────────────────

export interface PayoutTxn {
  reference: string;
  amount: number;
  fee: number;
  txn_id: string | null;
  description: string | null;
  status: TxnStatus | null;
}

export interface RecordedPayout {
  id: string;
  date: string;
  amount_received: number;
  charges: number;
  bank_journal: Ref;
  move_id: string | null;
  move_name: string | null;
  recorded_by: string | null;
  recorded_at: string;
}

export interface Payout {
  provider_id: string;
  settled_on: string | null;
  status: string;
  currency: string | null;
  paid: number | null;
  gross: number;
  charges: number;
  net: number;
  transactions: PayoutTxn[];
  unknown_count: number;
  recorded: RecordedPayout | null;
}

export interface PayoutReport {
  date_from: string;
  date_to: string;
  provider_label: string;
  currency: string;
  payouts: Payout[];
  clearing_balance: number;
  clearing_account: Ref | null;
}

export interface RecordPayoutInput {
  provider_settlement_id: string;
  date: string;
  bank_journal_id: string;
  amount_received: string;
  charges: string;
  references: string[];
  settled_on: string | null;
}

export interface SettlementListItem {
  id: string;
  provider_settlement_id: string;
  settled_on: string | null;
  date: string;
  bank_journal: Ref;
  amount_received: number;
  charges: number;
  status: "recorded" | "undone";
  move_name: string | null;
  recorded_by: string | null;
  created_at: string;
}

export const SETTLEMENT_STATUS_LABELS: Record<SettlementListItem["status"], string> = {
  recorded: "Recorded",
  undone: "Undone",
};

/** The longest range one payout report may ask for (the backend's MAX_DAYS). */
export const PAYOUT_MAX_DAYS = 92;

export const getPayoutReport = (p: { date_from?: string; date_to?: string }) =>
  apiClient.get<PayoutReport>(`${BASE}/payouts${qs(p)}`);
export const getPayoutJournals = () => apiClient.get<Ref[]>(`${BASE}/payouts/journals`);
export const listRecordedPayouts = (p: { page?: number; size?: number } = {}) =>
  apiClient.get<Page<SettlementListItem>>(`${BASE}/payouts/recorded${qs(p)}`);
export const recordPayout = (body: RecordPayoutInput) =>
  apiClient.post<SettlementListItem>(`${BASE}/payouts`, body);
export const undoPayout = (id: string, reason: string) =>
  apiClient.post<SettlementListItem>(`${BASE}/payouts/${id}/undo`, { reason });

// ── Paying (portal and public) ────────────────────────────────────────────────

export interface PayableBill {
  id: string;
  number: string;
  description: string;
  due_date: string | null;
  owed: number;
  overdue: boolean;
}

export interface PayerStatus {
  reference: string;
  status: PayerState;
  description: string;
  amount: number;
  charge: number;
  total: number;
  currency: string;
  paid_at: string | null;
  result_label: string | null;
  credit_amount: number;
  test_mode: boolean;
}

export interface PayOptions {
  available: boolean;
  currency: string;
  bills: PayableBill[];
  total_owed: number;
  minimum: number;
  payer_bears_charge: boolean;
  charge_percent: number;
  test_mode: boolean;
  pending: PayerStatus | null;
}

export interface StartResult {
  reference: string;
  redirect_url: string;
}

export const getPortalPayOptions = (studentId: string) =>
  apiClient.get<PayOptions>(`/portal/my/students/${studentId}/fees/pay-options`);
export const startPortalPayment = (studentId: string, body: { amount: string; bill_ids: string[] }) =>
  apiClient.post<StartResult>(`/portal/my/students/${studentId}/fees/pay`, body);
export const getPortalPayment = (reference: string) =>
  apiClient.get<PayerStatus>(`/portal/my/payments/${encodeURIComponent(reference)}`);

/** A bill's pay link, as the payer sees it. */
export interface PayLinkInfo {
  state: "open" | "paid" | "cancelled" | "unavailable";
  school: string;
  logo_url: string | null;
  student: string;
  bill_number: string;
  description: string;
  /** In the school's date format already (the page has no company settings). */
  due_date: string | null;
  owed: number;
  currency: string;
  minimum: number;
  payer_bears_charge: boolean;
  charge_percent: number;
  test_mode: boolean;
}

/** A refused public call, in words; `fields` by field name. */
export interface PublicFailure {
  status: number;
  message: string;
  fields: Record<string, string>;
}

function failureOf(status: number, body: unknown, fallback: string): PublicFailure {
  const root = body && typeof body === "object" ? (body as Record<string, unknown>) : {};
  const detail = root.detail && typeof root.detail === "object" ? (root.detail as Record<string, unknown>) : root;
  const details =
    detail.details && typeof detail.details === "object" ? (detail.details as Record<string, unknown>) : detail;
  const fields = details.fields && typeof details.fields === "object" ? (details.fields as Record<string, string>) : {};
  const message =
    typeof detail.message === "string" ? detail.message : typeof root.detail === "string" ? root.detail : null;
  if (status === 429) {
    return { status, message: "Too many tries from here. Please wait a few minutes and try again.", fields: {} };
  }
  return { status, message: message ?? fallback, fields };
}

export type PublicResult<T> = { ok: true; data: T } | { ok: false; failure: PublicFailure };

/**
 * Where a public call goes. Pages on the app's own address (the pay link,
 * the sandbox) reach the API where the signed-in app does
 * (`NEXT_PUBLIC_API_URL`). The application fee is paid from the school's
 * website, whose own hostname answers `/api/admissions/public/…` and tells
 * the backend which site it is; that call stays on the page's host.
 */
const APP_API = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";

async function publicCall<T>(
  path: string,
  init: RequestInit,
  fallback: string,
  base: "app" | "site" = "app",
): Promise<PublicResult<T>> {
  try {
    const res = await fetch(`${base === "app" ? APP_API : "/api"}${path}`, {
      ...init,
      headers: { "Content-Type": "application/json", ...(init.headers ?? {}) },
    });
    const data = await res.json().catch(() => null);
    if (res.ok) return { ok: true, data: data as T };
    return { ok: false, failure: failureOf(res.status, data, fallback) };
  } catch {
    return {
      ok: false,
      failure: { status: 0, message: `${fallback} Check your connection and try again.`, fields: {} },
    };
  }
}

const tokenPath = (token: string) => `/fees/public/pay/${encodeURIComponent(token)}`;

export const getPayLink = (token: string) =>
  publicCall<PayLinkInfo>(tokenPath(token), { method: "GET" }, "This pay link couldn't be opened.");
export const startPayLink = (token: string, body: { amount: string; email?: string | null }) =>
  publicCall<StartResult>(
    tokenPath(token),
    { method: "POST", body: JSON.stringify(body) },
    "The payment couldn't be started.",
  );
export const getPayLinkPayment = (token: string, reference: string) =>
  publicCall<PayerStatus>(
    `${tokenPath(token)}/payments/${encodeURIComponent(reference)}`,
    { method: "GET" },
    "The payment couldn't be checked.",
  );

/** The development sandbox's payment page. */
export interface SandboxPage {
  reference: string;
  school: string;
  description: string;
  amount: number;
  charge: number;
  total: number;
  currency: string;
  status: TxnStatus;
  return_url: string | null;
}


export const getSandboxPayment = (reference: string) =>
  publicCall<SandboxPage>(
    `/online_payments/public/sandbox/${encodeURIComponent(reference)}`,
    { method: "GET" },
    "This test payment couldn't be found.",
  );
export const actOnSandboxPayment = (reference: string, action: "pay" | "decline") =>
  publicCall<{ redirect_url: string | null; status: TxnStatus }>(
    `/online_payments/public/sandbox/${encodeURIComponent(reference)}`,
    { method: "POST", body: JSON.stringify({ action }) },
    "The test payment couldn't be finished.",
  );

/** An application fee, from the admissions status page (the site's own host). */
export const startApplicationFee = (body: { ref: string; token: string; email?: string | null }) =>
  publicCall<StartResult>(
    "/admissions/public/pay",
    { method: "POST", body: JSON.stringify(body) },
    "The payment couldn't be started.",
    "site",
  );
