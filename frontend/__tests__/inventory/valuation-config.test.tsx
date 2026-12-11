/**
 * Valuation Accounts, now an overview rather than a second editor.
 *
 * These fields live on the product category — Odoo keeps them on
 * `product.category` and so do we, where they sit beside the costing method
 * that goes with them and appear only once valuation is Automated. Two screens
 * writing one column meant the same setting could be changed from two places
 * with different surrounding context, and only one of them showed what turning
 * it on implied.
 *
 * So the tests that drove the toggle and the account selects are gone with the
 * controls. What replaces them checks the job this screen still does, which the
 * category form cannot: every category at once, so a gap in the setup is
 * visible without opening fifteen records.
 */
import { render, screen, within } from "@/test-utils";
import StockValuationPage from "@/app/(dashboard)/inventory/config/valuation/page";

jest.mock("next/navigation", () => ({
  // The transfer form reads `picking_type_id` off the URL (NAP-214).
  // Empty here, so it falls back to the direction's first type.
  useSearchParams: jest.fn(() => new URLSearchParams()),
  usePathname: jest.fn(() => "/inventory/config/valuation"),
  useRouter: jest.fn(() => ({ push: jest.fn(), replace: jest.fn() })),
}));

const mockUseAuth = jest.fn();
jest.mock("@/context/auth-context", () => ({
  useAuth: () => mockUseAuth(),
}));

jest.mock("@/lib/inventory", () => {
  const actual = jest.requireActual("@/lib/inventory");
  return {
    ...actual,
    fetchValuationCategories: jest.fn(),
    fetchValuationAccounts: jest.fn(),
  };
});

import {
  fetchValuationAccounts,
  fetchValuationCategories,
} from "@/lib/inventory";

const asAdmin = () => ({
  state: {
    status: "authenticated",
    user: { id: "u1", is_admin: true, groups: [] },
    accessToken: "t",
  },
});

const ACCOUNTS = [
  { id: "a1", code: "1210", name: "Stock Valuation", type: "asset" },
  { id: "a2", code: "1220", name: "Stock Interim (Received)", type: "asset" },
  { id: "a3", code: "5000", name: "Cost of Goods Sold", type: "expense" },
];

const category = (over: Record<string, unknown> = {}) => ({
  id: "c1",
  name: "Reagents",
  complete_name: "All / Reagents",
  stock_valuation: false,
  stock_valuation_account_id: null,
  stock_input_account_id: null,
  stock_output_account_id: null,
  stock_expense_account_id: null,
  stock_price_difference_account_id: null,
  ...over,
});

const AUTOMATED = category({
  stock_valuation: true,
  stock_valuation_account_id: "a1",
  stock_input_account_id: "a2",
});

beforeEach(() => {
  jest.clearAllMocks();
  mockUseAuth.mockReturnValue(asAdmin());
  (fetchValuationCategories as jest.Mock).mockResolvedValue([category()]);
  (fetchValuationAccounts as jest.Mock).mockResolvedValue(ACCOUNTS);
});

// ── What it shows ────────────────────────────────────────────────────────────

it("lists every category by its full path", async () => {
  render(<StockValuationPage />);

  expect(await screen.findByText("All / Reagents")).toBeInTheDocument();
});

it("uses Odoo's two words for the setting", async () => {
  render(<StockValuationPage />);

  // "Off" would read as broken rather than as a deliberate periodic setup.
  expect(await screen.findByText("Manual")).toBeInTheDocument();
  expect(screen.queryByText("Off")).not.toBeInTheDocument();
});

it("carries a column for every account, not a row to expand", async () => {
  (fetchValuationCategories as jest.Mock).mockResolvedValue([AUTOMATED]);
  render(<StockValuationPage />);
  await screen.findByText("All / Reagents");

  // The point of the screen: comparable across categories at a glance.
  const table = screen.getByRole("table");
  expect(within(table).getByText("Stock Valuation")).toBeInTheDocument();
  expect(within(table).getByText("Stock Input")).toBeInTheDocument();
});

it("names the account by its code, resolved from the chart", async () => {
  (fetchValuationCategories as jest.Mock).mockResolvedValue([AUTOMATED]);
  render(<StockValuationPage />);
  await screen.findByText("All / Reagents");

  // Seven columns of full account names is unreadable, so the code carries it
  // and the name is on the cell.
  const cell = screen.getByText("1210");
  expect(cell).toHaveAttribute("title", "1210 · Stock Valuation");
});

it("leaves the accounts blank on a Manual category", async () => {
  render(<StockValuationPage />);
  await screen.findByText("All / Reagents");

  // Manual posts nothing, so a blank here is the right answer rather than a
  // gap to chase.
  expect(screen.queryByText("1210")).not.toBeInTheDocument();
});

// ── What it no longer does ───────────────────────────────────────────────────

it("offers nothing that writes", async () => {
  (fetchValuationCategories as jest.Mock).mockResolvedValue([AUTOMATED]);
  render(<StockValuationPage />);
  await screen.findByText("All / Reagents");

  expect(screen.queryByRole("switch")).not.toBeInTheDocument();
  expect(screen.queryByRole("combobox")).not.toBeInTheDocument();
  // The client function that wrote these is gone too, so there is nothing to
  // assert was left uncalled — the module would not export it.
  expect(screen.queryByRole("button", { name: /save/i })).not.toBeInTheDocument();
});

it("sends anyone who wants to change it to the category", async () => {
  render(<StockValuationPage />);

  const link = await screen.findByRole("link", {
    name: /edit on product categories/i,
  });
  expect(link).toHaveAttribute("href", "/products/config/categories");
});

// ── Edges ────────────────────────────────────────────────────────────────────

it("says so when there are no categories", async () => {
  (fetchValuationCategories as jest.Mock).mockResolvedValue([]);
  render(<StockValuationPage />);

  expect(
    await screen.findByText(/no product categories yet/i),
  ).toBeInTheDocument();
});

it("reports a load that failed", async () => {
  (fetchValuationCategories as jest.Mock).mockRejectedValue(
    new Error("Server said no."),
  );
  render(<StockValuationPage />);

  expect(await screen.findByText("Server said no.")).toBeInTheDocument();
});
