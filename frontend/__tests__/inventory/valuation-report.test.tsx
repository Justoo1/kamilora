import { render, screen, waitFor, within } from "@/test-utils";
import ValuationReportPage from "@/app/(dashboard)/inventory/valuation/page";

jest.mock("next/navigation", () => ({
  // The transfer form reads `picking_type_id` off the URL (NAP-214).
  // Empty here, so it falls back to the direction's first type.
  useSearchParams: jest.fn(() => new URLSearchParams()),
  usePathname: jest.fn(() => "/inventory/valuation"),
  useRouter: jest.fn(() => ({ push: jest.fn(), replace: jest.fn() })),
}));

jest.mock("@/context/auth-context", () => ({
  useAuth: () => ({
    state: {
      status: "authenticated",
      user: { id: "u1", is_admin: true, groups: [] },
      accessToken: "t",
    },
  }),
}));

jest.mock("@/lib/inventory", () => {
  const actual = jest.requireActual("@/lib/inventory");
  return { ...actual, fetchValuationReport: jest.fn() };
});

jest.mock("@/lib/products", () => {
  const actual = jest.requireActual("@/lib/products");
  return { ...actual, fetchProductCategories: jest.fn(() => Promise.resolve([])) };
});

import { fetchValuationReport } from "@/lib/inventory";
import { fetchProductCategories } from "@/lib/products";
import { fireEvent } from "@/test-utils";

const report = (over: Record<string, unknown> = {}) => ({
  lines: [
    {
      product_id: "p1",
      product_name: "Varnish",
      category_id: "c1",
      category_name: "All / Reagents",
      quantity: "5.000000",
      unit_cost: "10.000000",
      value: "50.000000",
    },
  ],
  by_category: [
    { category_id: "c1", category_name: "All / Reagents", value: "50.000000" },
  ],
  total_value: "50.000000",
  account_balance: "50.000000",
  difference: "0.000000",
  reconcilable: true,
  selection_value: "50.000000",
  selection_account_balance: null,
  selection_difference: null,
  selection_unsplit_moves: 0,
  ...over,
});

beforeEach(() => {
  jest.clearAllMocks();
  (fetchValuationReport as jest.Mock).mockResolvedValue(report());
});

it("shows stock value beside the account balance", async () => {
  render(<ValuationReportPage />);
  await screen.findByText("Varnish");

  /* Scoped: "Stock on hand" is the reconciliation tile's label. The grouped
     table below is headed "Stock by category" precisely so the two cannot be
     confused. */
  expect(screen.getByText("Stock on hand")).toBeInTheDocument();
  expect(screen.getByText("Stock Valuation account")).toBeInTheDocument();
  expect(screen.getAllByText("50.00").length).toBeGreaterThanOrEqual(2);
});

/** The difference tile — scoped, because the same figure often appears as a
 *  unit cost or a category total elsewhere on the page. */
function differenceTile() {
  return screen.getByText("Difference").closest("div") as HTMLElement;
}

it("calls a zero difference out as reconciled", async () => {
  render(<ValuationReportPage />);
  await screen.findByText("Varnish");

  expect(within(differenceTile()).getByLabelText("0.00")).toBeInTheDocument();
});

it("surfaces a discrepancy rather than hiding it", async () => {
  (fetchValuationReport as jest.Mock).mockResolvedValue(
    report({ account_balance: "40.000000", difference: "10.000000" }),
  );

  render(<ValuationReportPage />);
  await screen.findByText("Varnish");

  expect(within(differenceTile()).getByLabelText("10.00")).toBeInTheDocument();
});

it("groups the products under their category, with the category's total", async () => {
  /* One section since NAP-214. "By category" and "By product" were the same
     figures cut two ways; the category is now the group header and carries its
     own total, so the summary and the detail are the same object. */
  render(<ValuationReportPage />);

  // The category header is always there — it IS the report.
  const header = await screen.findByRole("button", { name: /All \/ Reagents/ });
  expect(header).toBeInTheDocument();
  expect(screen.getByText("Stock by category")).toBeInTheDocument();
});

it("opens a lone category rather than showing nothing", async () => {
  /* Groups are collapsed by default, because the totals are the report and
     the product rows are the working — but collapsing the ONLY group would
     leave an empty screen, so a single group opens itself. */
  render(<ValuationReportPage />);

  expect(await screen.findByText("Varnish")).toBeInTheDocument();
  expect(
    screen.getByRole("button", { name: /All \/ Reagents/ }),
  ).toHaveAttribute("aria-expanded", "true");
});

it("warns when several valuation accounts make the balance incomparable", async () => {
  (fetchValuationReport as jest.Mock).mockResolvedValue(
    report({ reconcilable: false }),
  );

  render(<ValuationReportPage />);
  await screen.findByText("Varnish");

  expect(
    screen.getByText(/more than one Stock Valuation\s+account/i),
  ).toBeInTheDocument();
});

it("explains an empty report instead of showing a bare zero", async () => {
  (fetchValuationReport as jest.Mock).mockResolvedValue(
    report({ lines: [], by_category: [], total_value: "0", account_balance: "0" }),
  );

  render(<ValuationReportPage />);

  expect(await screen.findByText(/nothing to value here/i)).toBeInTheDocument();
  expect(
    screen.getByText(/valuation turned on/i),
  ).toBeInTheDocument();
});

it("reports a load failure", async () => {
  (fetchValuationReport as jest.Mock).mockRejectedValue(new Error("Boom"));

  render(<ValuationReportPage />);

  await waitFor(() => expect(screen.getByText("Boom")).toBeInTheDocument());
});

// ── The cards follow the category filter ─────────────────────────────────────
// With a filter on, all three cards are the selection's: its stock value
// against what those products' movements posted to the valuation account.

const CATEGORIES = [
  { id: "c1", name: "Reagents", complete_name: "All / Reagents", product_count: 1 },
  { id: "c2", name: "Media", complete_name: "All / Media", product_count: 2 },
];

async function pick(...names: string[]) {
  fireEvent.click(await screen.findByRole("button", { name: /categories/i }));
  // The label also carries the product count, so match the name as a prefix.
  for (const name of names)
    fireEvent.click(
      await screen.findByRole("checkbox", {
        name: new RegExp(`^${name}`),
      }),
    );
}

it("sends every chosen category and switches the cards to the selection", async () => {
  (fetchProductCategories as jest.Mock).mockResolvedValue(CATEGORIES);
  render(<ValuationReportPage />);
  await screen.findByText("Stock on hand");
  (fetchValuationReport as jest.Mock).mockResolvedValue(
    report({
      total_value: "900.000000",
      account_balance: "900.000000",
      selection_value: "50.000000",
      selection_account_balance: "45.000000",
      selection_difference: "5.000000",
    }),
  );

  await pick("All / Reagents", "All / Media");

  await waitFor(() =>
    expect(fetchValuationReport).toHaveBeenLastCalledWith(["c1", "c2"]),
  );
  expect(await screen.findByText("Stock on hand · selected")).toBeInTheDocument();
  expect(screen.getByText("Stock Valuation account · selected")).toBeInTheDocument();
  expect(screen.getByLabelText("45.00")).toBeInTheDocument();
  expect(screen.getByLabelText("5.00")).toBeInTheDocument();
  // The whole-company figure is not what the filtered cards show.
  expect(screen.queryByLabelText("900.00")).not.toBeInTheDocument();
});

it("says when older movements are missing from the filtered account figure", async () => {
  (fetchProductCategories as jest.Mock).mockResolvedValue(CATEGORIES);
  render(<ValuationReportPage />);
  await screen.findByText("Stock on hand");
  (fetchValuationReport as jest.Mock).mockResolvedValue(
    report({
      selection_account_balance: "0.000000",
      selection_difference: "50.000000",
      selection_unsplit_moves: 3,
    }),
  );

  await pick("All / Reagents");

  expect(
    await screen.findByText(/3 older movements were posted on transfers that mixed categories/i),
  ).toBeInTheDocument();
});

it("keeps the whole-company cards when nothing is filtered", async () => {
  render(<ValuationReportPage />);
  expect(await screen.findByText("Stock on hand")).toBeInTheDocument();
  expect(screen.queryByText(/· selected/)).not.toBeInTheDocument();
});

// ── Changing the filter keeps the page ───────────────────────────────────────

it("keeps the report on screen while a new filter loads", async () => {
  (fetchProductCategories as jest.Mock).mockResolvedValue(CATEGORIES);
  render(<ValuationReportPage />);
  await screen.findByText("Stock on hand");

  let resolve!: (r: unknown) => void;
  (fetchValuationReport as jest.Mock).mockReturnValue(
    new Promise((r) => {
      resolve = r;
    }),
  );
  await pick("All / Reagents");

  // Still showing the previous figures and the table, with a small note.
  expect(await screen.findByText("Updating…")).toBeInTheDocument();
  expect(screen.getByText("Stock on hand")).toBeInTheDocument();
  expect(screen.getByText("Stock by category")).toBeInTheDocument();

  resolve(report({ selection_account_balance: "50.000000", selection_difference: "0.000000" }));
  expect(await screen.findByText("Stock on hand · selected")).toBeInTheDocument();
  expect(screen.queryByText("Updating…")).not.toBeInTheDocument();
});

it("ignores a slow answer to an older filter", async () => {
  (fetchProductCategories as jest.Mock).mockResolvedValue(CATEGORIES);
  render(<ValuationReportPage />);
  await screen.findByText("Stock on hand");

  let resolveOld!: (r: unknown) => void;
  (fetchValuationReport as jest.Mock)
    .mockReturnValueOnce(new Promise((r) => { resolveOld = r; }))
    .mockResolvedValueOnce(
      report({ selection_value: "20.000000", selection_account_balance: "20.000000", selection_difference: "0.000000" }),
    );
  await pick("All / Reagents", "All / Media");
  expect(await screen.findAllByLabelText("20.00")).toHaveLength(2); // stock and account

  // The first request finishes last — it must not replace the newer figures.
  resolveOld(report({ selection_value: "999.000000", selection_account_balance: "999.000000", selection_difference: "0.000000" }));
  await new Promise((r) => setTimeout(r, 50));
  expect(screen.queryAllByLabelText("999.00")).toHaveLength(0);
});
