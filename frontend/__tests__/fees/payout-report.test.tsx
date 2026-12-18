/**
 * Fees → Reports → Online payouts, against a mocked data layer: a payout the
 * gateway shortened by a refund names the deduction, and recording it warns
 * only when the amounts don't clear what the payout should.
 */

import { fireEvent, render, screen } from "@/test-utils";
import { PayoutReport } from "@/components/fees/online/PayoutReport";
import * as api from "@/lib/online-payments";
import type { Payout, PayoutReport as Report } from "@/lib/online-payments";

jest.mock("@/lib/online-payments", () => ({
  ...jest.requireActual("@/lib/online-payments"),
  getPayoutReport: jest.fn(),
  listRecordedPayouts: jest.fn(),
  getPayoutJournals: jest.fn(),
  recordPayout: jest.fn(),
}));
jest.mock("next/navigation", () => ({
  useRouter: () => ({ push: jest.fn(), replace: jest.fn(), back: jest.fn() }),
  useParams: () => ({}),
  usePathname: () => "/fees/reports/payouts",
  useSearchParams: () => new URLSearchParams(),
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
    canRead: true,
    canCreate: true,
    canUpdate: true,
    canDelete: false,
    canSeePersonalData: false,
    has: (action: string) => ["read", "settle"].includes(action),
  }),
}));

const getPayoutReport = api.getPayoutReport as jest.Mock;

/** Two payments (61.20 and 40.80), 1.99 charges, and a 40.00 refund taken out. */
function payout(overrides: Partial<Payout> = {}): Payout {
  return {
    provider_id: "SBX-20261218",
    settled_on: "2026-12-18",
    status: "success",
    currency: "GHS",
    paid: 60.01,
    gross: 102,
    charges: 1.99,
    net: 100.01,
    transactions: [
      { reference: "OP1", amount: 61.2, fee: 1.19, txn_id: "t1", description: "School fees", status: "paid" },
      { reference: "OP2", amount: 40.8, fee: 0.8, txn_id: "t2", description: "School fees", status: "paid" },
    ],
    unknown_count: 0,
    recorded: null,
    ...overrides,
  };
}

function report(p: Payout): Report {
  return {
    date_from: "2026-11-18",
    date_to: "2026-12-18",
    provider_label: "Sandbox",
    currency: "GHS",
    payouts: [p],
    clearing_balance: 62,
    clearing_account: { id: "a1180", name: "1180 Online payments clearing" },
  };
}

beforeEach(() => {
  jest.clearAllMocks();
  (api.listRecordedPayouts as jest.Mock).mockResolvedValue({ items: [], total: 0, page: 1, size: 20, pages: 0 });
  (api.getPayoutJournals as jest.Mock).mockResolvedValue([{ id: "bank", name: "Bank" }]);
});

it("names what the gateway took out besides its charges", async () => {
  getPayoutReport.mockResolvedValue(report(payout()));
  render(<PayoutReport />);
  expect(
    await screen.findByText(/GHS 102\.00 taken · GHS 1\.99 charges · GHS 40\.00 refunds and deductions · GHS 60\.01 paid out/),
  ).toBeInTheDocument();
});

it("doesn't warn when what arrived plus the charges clears the payout", async () => {
  getPayoutReport.mockResolvedValue(report(payout()));
  render(<PayoutReport />);
  fireEvent.click(await screen.findByRole("button", { name: "Record payout" }));
  expect(screen.getByDisplayValue("60.01")).toBeInTheDocument();
  expect(screen.getByDisplayValue("1.99")).toBeInTheDocument();
  expect(screen.queryByText(/The difference stays on the clearing account/)).not.toBeInTheDocument();
});

it("warns when the amounts typed leave money on the clearing account", async () => {
  getPayoutReport.mockResolvedValue(report(payout()));
  render(<PayoutReport />);
  fireEvent.click(await screen.findByRole("button", { name: "Record payout" }));
  fireEvent.change(screen.getByDisplayValue("60.01"), { target: { value: "50.01" } });
  expect(screen.getByText(/GHS 10\.00 less than this payout clears \(GHS 62\.00\)/)).toBeInTheDocument();
});

it("goes by the gross when the gateway gives no paid figure", async () => {
  getPayoutReport.mockResolvedValue(report(payout({ paid: null })));
  render(<PayoutReport />);
  fireEvent.click(await screen.findByRole("button", { name: "Record payout" }));
  expect(screen.getByDisplayValue("100.01")).toBeInTheDocument();
  expect(screen.queryByText(/The difference stays on the clearing account/)).not.toBeInTheDocument();
  expect(screen.queryByText(/refunds and deductions/)).not.toBeInTheDocument();
});
