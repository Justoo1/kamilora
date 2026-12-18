/**
 * Fees → Online payments, against a mocked data layer: statuses in words,
 * the "needs attention" banner and filter, the not-ready notice, and bulk
 * delete limited to payments that took no money.
 */

import { fireEvent, render, screen, waitFor, within } from "@/test-utils";
import { OnlinePaymentList } from "@/components/fees/online/OnlinePaymentList";
import * as api from "@/lib/online-payments";
import type { OnlineSummary, TxnListItem } from "@/lib/online-payments";

const PERMS = new Set<string>();
let mockSearchParams = new URLSearchParams();
const replace = jest.fn();

jest.mock("@/lib/online-payments", () => ({
  ...jest.requireActual("@/lib/online-payments"),
  getOnlineSummary: jest.fn(),
  listOnlinePayments: jest.fn(),
  bulkDeleteOnlinePayments: jest.fn(),
}));
jest.mock("next/navigation", () => ({
  useRouter: () => ({ push: jest.fn(), replace, back: jest.fn() }),
  useParams: () => ({}),
  usePathname: () => "/fees/online-payments",
  useSearchParams: () => mockSearchParams,
}));
jest.mock("@/context/settings-context", () => ({
  useSettings: () => ({
    settings: { timezone: "Africa/Accra" },
    formatDate: (iso: string) => `d:${iso}`,
    formatDateTime: (iso: string) => `dt:${iso}`,
  }),
}));
jest.mock("@/context/auth-context", () => ({
  useAuth: () => ({ state: { status: "authenticated", user: { is_admin: false, groups: [] } } }),
}));
jest.mock("@/components/shared/PermissionGate", () => ({
  PermissionGate: ({ children }: { children: React.ReactNode }) => <>{children}</>,
}));
jest.mock("@/lib/use-app-permissions", () => ({
  useAppPermissions: () => ({
    canRead: PERMS.has("read"),
    canCreate: PERMS.has("create"),
    canUpdate: PERMS.has("update"),
    canDelete: PERMS.has("delete"),
    canSeePersonalData: false,
    has: (action: string) => PERMS.has(action),
  }),
}));

const getOnlineSummary = api.getOnlineSummary as jest.Mock;
const listOnlinePayments = api.listOnlinePayments as jest.Mock;
const bulkDeleteOnlinePayments = api.bulkDeleteOnlinePayments as jest.Mock;

function txn(overrides: Partial<TxnListItem>): TxnListItem {
  return {
    id: "t1",
    reference: "OP-2026-00001",
    created_at: "2026-12-01T09:00:00Z",
    purpose: "fee_bills",
    purpose_label: "School fees",
    subject_id: "s1",
    subject_label: "Ama Mensah",
    description: "Fees for Ama Mensah",
    payer_email: "efua@example.com",
    payer_name: "Efua Mensah",
    amount: 600,
    charge: 11.94,
    total: 611.94,
    currency: "GHS",
    status: "paid",
    credit_amount: 0,
    credit_state: null,
    channel: "mobile_money",
    paid_at: "2026-12-01T09:02:00Z",
    started_via: "portal",
    result_label: null,
    ...overrides,
  };
}

const ROWS = [
  txn({}),
  txn({ id: "t2", reference: "OP-2026-00002", status: "failed" }),
  txn({ id: "t3", reference: "OP-2026-00003", status: "needs_attention" }),
  txn({ id: "t4", reference: "OP-2026-00004", status: "abandoned" }),
];
const SUMMARY: OnlineSummary = {
  attention: 1,
  purposes: [
    { value: "fee_bills", label: "School fees" },
    { value: "application_fee", label: "Application fee" },
  ],
  ready: true,
};

beforeEach(() => {
  jest.clearAllMocks();
  window.history.replaceState(null, "", "/fees/online-payments");
  PERMS.clear();
  ["read", "create", "update", "delete"].forEach((p) => PERMS.add(p));
  mockSearchParams = new URLSearchParams();
  getOnlineSummary.mockResolvedValue(SUMMARY);
  listOnlinePayments.mockResolvedValue({ items: ROWS, total: ROWS.length, page: 1, size: 25, pages: 1 });
});

const row = (reference: string) => screen.getByText(reference).closest("tr") as HTMLElement;

it("shows each payment's status in words, never the stored code", async () => {
  render(<OnlinePaymentList />);
  await screen.findByText("OP-2026-00003");
  expect(within(row("OP-2026-00001")).getByText("Paid")).toBeInTheDocument();
  expect(within(row("OP-2026-00002")).getByText("Failed")).toBeInTheDocument();
  expect(within(row("OP-2026-00003")).getByText("Needs attention")).toBeInTheDocument();
  expect(document.body).not.toHaveTextContent("needs_attention");
  expect(document.body).not.toHaveTextContent("fee_bills");
});

it("points at the payments needing attention", async () => {
  render(<OnlinePaymentList />);
  const banner = await screen.findByRole("button", { name: /1 payment needs attention/ });
  fireEvent.click(banner);
  await waitFor(() => expect(window.location.search).toContain("attention=true"));
  await waitFor(() => expect(listOnlinePayments).toHaveBeenLastCalledWith(expect.objectContaining({ attention: true })));
});

it("says when families can't pay online yet", async () => {
  getOnlineSummary.mockResolvedValue({ ...SUMMARY, ready: false, attention: 0 });
  render(<OnlinePaymentList />);
  expect(await screen.findByText(/Families can.t pay online at the moment/)).toBeInTheDocument();
});

it("deletes only failed and abandoned payments, after asking", async () => {
  bulkDeleteOnlinePayments.mockResolvedValue({ deleted: 2, failed: [] });
  render(<OnlinePaymentList />);
  await screen.findByText("OP-2026-00003");
  expect(screen.getByLabelText("Select payment OP-2026-00001")).toBeDisabled();
  expect(screen.getByLabelText("Select payment OP-2026-00003")).toBeDisabled();
  expect(screen.getByLabelText("Select payment OP-2026-00001")).toHaveAttribute(
    "title",
    expect.stringContaining("Only failed and abandoned payments can be deleted"),
  );

  fireEvent.click(screen.getByLabelText("Select payment OP-2026-00002"));
  fireEvent.click(screen.getByLabelText("Select payment OP-2026-00004"));
  fireEvent.click(screen.getByRole("button", { name: "Delete (2)" }));
  const dialog = await screen.findByRole("dialog");
  expect(dialog).toHaveTextContent("Delete 2 payments?");
  fireEvent.click(within(dialog).getByRole("button", { name: "Delete permanently" }));
  await waitFor(() => expect(bulkDeleteOnlinePayments).toHaveBeenCalledWith(["t2", "t4"]));
});

it("offers no ticking to someone who can't delete", async () => {
  PERMS.delete("delete");
  render(<OnlinePaymentList />);
  await screen.findByText("OP-2026-00001");
  expect(screen.queryByLabelText("Select payment OP-2026-00002")).not.toBeInTheDocument();
});
