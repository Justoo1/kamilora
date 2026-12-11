import { render, screen, fireEvent, waitFor, within } from "@/test-utils";
import ReorderRulesPage from "@/app/(dashboard)/inventory/reorder-rules/page";

jest.mock("next/navigation", () => ({
  // The transfer form reads `picking_type_id` off the URL (NAP-214).
  // Empty here, so it falls back to the direction's first type.
  useSearchParams: jest.fn(() => new URLSearchParams()),
  usePathname: jest.fn(() => "/inventory/reorder-rules"),
  useRouter: jest.fn(() => ({ push: jest.fn(), replace: jest.fn() })),
}));

const mockUseAuth = jest.fn();
jest.mock("@/context/auth-context", () => ({
  useAuth: () => mockUseAuth(),
}));

jest.mock("@/components/shared/ProductCombobox", () => ({
  ProductCombobox: ({
    onSelect,
  }: {
    onSelect: (r: { variant_id: string; display_name: string }) => void;
  }) => (
    <button
      onClick={() => onSelect({ variant_id: "v9", display_name: "Shellac" })}
    >
      pick-product
    </button>
  ),
}));

jest.mock("@/lib/inventory", () => {
  const actual = jest.requireActual("@/lib/inventory");
  return {
    ...actual,
    fetchReorderRules: jest.fn(),
    fetchReorderRulesSummary: jest.fn(),
    fetchStockLocations: jest.fn(),
    createReorderRule: jest.fn(),
    updateReorderRule: jest.fn(),
    deleteReorderRule: jest.fn(),
    replenishAll: jest.fn(),
    replenishRule: jest.fn(),
  };
});

import {
  createReorderRule,
  deleteReorderRule,
  fetchReorderRules,
  fetchReorderRulesSummary,
  fetchStockLocations,
  replenishAll,
  replenishRule,
  updateReorderRule,
} from "@/lib/inventory";

const asAdmin = () => ({
  state: {
    status: "authenticated",
    user: { id: "u1", is_admin: true, groups: [] },
    accessToken: "t",
  },
});

/** Inventory User holds read/create/update but NOT configure or delete — the
 *  tier that runs the warehouse without reshaping how it is run. */
const asOperator = () => ({
  state: {
    status: "authenticated",
    user: {
      id: "u1",
      is_admin: false,
      groups: [
        { app_name: "inventory", permissions: ["read", "create", "update"] },
      ],
    },
    accessToken: "t",
  },
});

const LOCATIONS = [
  { id: "l1", name: "Stock", complete_name: "WH/Stock", usage: "internal" },
  { id: "l9", name: "Vendors", complete_name: "Vendors", usage: "supplier" },
];

const RULE = (over: Record<string, unknown> = {}) => ({
  id: "r1",
  product_id: "v1",
  product_name: "Varnish",
  product_default_code: "VRN",
  location_id: "l1",
  location_name: "WH/Stock",
  min_qty: "10.000000",
  max_qty: null,
  on_hand: "3.000000",
  below_minimum: true,
  suggested_order_qty: "7.000000",
  inbound_qty: "0.000000",
  ...over,
});

const page = (items: unknown[]) => items;

/* The screen asks the server for one page of rules and, separately, for the
   header's counts over every rule. Both are answered from the same rows here,
   the way the server would. */
function serveRules(rows: unknown[]) {
  (fetchReorderRules as jest.Mock).mockResolvedValue({
    items: rows,
    total: rows.length,
    page: 1,
    size: 50,
    pages: 1,
  });
  (fetchReorderRulesSummary as jest.Mock).mockResolvedValue({
    rows: rows.length,
    below: rows.filter((r) => (r as { below_minimum?: boolean }).below_minimum)
      .length,
  });
}

beforeEach(() => {
  jest.clearAllMocks();
  mockUseAuth.mockReturnValue(asAdmin());
  (fetchStockLocations as jest.Mock).mockResolvedValue(LOCATIONS);
  serveRules([RULE()]);
});

// ── The list ─────────────────────────────────────────────────────────────────

it("shows stock against the minimum, and what to order", async () => {
  render(<ReorderRulesPage />);
  const row = (await screen.findByText("Varnish")).closest("tr") as HTMLElement;

  expect(within(row).getByText("3")).toBeInTheDocument();
  expect(within(row).getByLabelText(/minimum for varnish/i)).toHaveValue(10);
  expect(within(row).getByText("7")).toBeInTheDocument();
  expect(within(row).getByText("Below minimum")).toBeInTheDocument();
});

it("counts how many have run low", async () => {
  serveRules(
    page([RULE(), RULE({ id: "r2", product_name: "Wax", below_minimum: false })]),
  );
  render(<ReorderRulesPage />);
  await screen.findByText("Varnish");

  expect(screen.getByText("1 below minimum")).toBeInTheDocument();
});

it("shows no order quantity for a rule that is met", async () => {
  serveRules(
    page([
      RULE({
        below_minimum: false,
        on_hand: "50.000000",
        suggested_order_qty: "0",
      }),
    ]),
  );
  render(<ReorderRulesPage />);
  const row = (await screen.findByText("Varnish")).closest("tr") as HTMLElement;

  expect(within(row).queryByText("Below minimum")).not.toBeInTheDocument();
  expect(screen.queryByText(/below minimum$/)).not.toBeInTheDocument();
});

it("asks the server for only what has run low", async () => {
  render(<ReorderRulesPage />);
  await screen.findByText("Varnish");

  fireEvent.click(screen.getByLabelText(/only show what has run low/i));

  await waitFor(() =>
    expect(fetchReorderRules).toHaveBeenLastCalledWith(
      expect.objectContaining({ belowOnly: true, page: 1 }),
    ),
  );
});

it("counts every rule below minimum, not only this page's", async () => {
  serveRules([RULE()]);
  (fetchReorderRulesSummary as jest.Mock).mockResolvedValue({
    rows: 250,
    below: 38,
  });
  render(<ReorderRulesPage />);
  await screen.findByText("Varnish");

  expect(await screen.findByText("38 below minimum")).toBeInTheDocument();
});

it("searches the rules on the server", async () => {
  render(<ReorderRulesPage />);
  await screen.findByText("Varnish");

  fireEvent.change(screen.getByLabelText(/search rules/i), {
    target: { value: "wax" },
  });

  await waitFor(() =>
    expect(fetchReorderRules).toHaveBeenLastCalledWith(
      expect.objectContaining({ q: "wax", page: 1 }),
    ),
  );
});

it("says so plainly when nothing has run low", async () => {
  serveRules([]);
  render(<ReorderRulesPage />);
  await screen.findByText(/no reordering rules yet/i);
});

// ── Setting a rule ───────────────────────────────────────────────────────────

it("only offers internal locations", async () => {
  render(<ReorderRulesPage />);
  await screen.findByText("Varnish");
  fireEvent.click(screen.getByRole("button", { name: /new rule/i }));

  const select = await screen.findByLabelText("Shelf", {
    selector: "select",
  });
  expect(within(select).getByText("WH/Stock")).toBeInTheDocument();
  expect(within(select).queryByText("Vendors")).not.toBeInTheDocument();
});

it("saves a new rule, with the top-up left blank", async () => {
  (createReorderRule as jest.Mock).mockResolvedValue(RULE());
  render(<ReorderRulesPage />);
  await screen.findByText("Varnish");
  fireEvent.click(screen.getByRole("button", { name: /new rule/i }));

  fireEvent.click(await screen.findByRole("button", { name: "pick-product" }));
  fireEvent.change(screen.getByLabelText("Shelf", { selector: "select" }), {
    target: { value: "l1" },
  });
  fireEvent.change(screen.getByLabelText(/^minimum$/i), {
    target: { value: "12" },
  });
  fireEvent.click(screen.getByRole("button", { name: /save rule/i }));

  await waitFor(() =>
    expect(createReorderRule).toHaveBeenCalledWith({
      productId: "v9",
      locationId: "l1",
      minQty: "12",
      maxQty: null,
    }),
  );
});

it("will not save until product, location and minimum are all given", async () => {
  render(<ReorderRulesPage />);
  await screen.findByText("Varnish");
  fireEvent.click(screen.getByRole("button", { name: /new rule/i }));

  const save = await screen.findByRole("button", { name: /save rule/i });
  expect(save).toBeDisabled();

  fireEvent.click(screen.getByRole("button", { name: "pick-product" }));
  fireEvent.change(screen.getByLabelText("Shelf", { selector: "select" }), {
    target: { value: "l1" },
  });
  expect(save).toBeDisabled();

  fireEvent.change(screen.getByLabelText(/^minimum$/i), {
    target: { value: "3" },
  });
  expect(save).toBeEnabled();
});

it("surfaces why a rule was refused", async () => {
  (createReorderRule as jest.Mock).mockRejectedValue(
    new Error("'WH/Stock' already has a reordering rule for this product."),
  );
  render(<ReorderRulesPage />);
  await screen.findByText("Varnish");
  fireEvent.click(screen.getByRole("button", { name: /new rule/i }));

  fireEvent.click(await screen.findByRole("button", { name: "pick-product" }));
  fireEvent.change(screen.getByLabelText("Shelf", { selector: "select" }), {
    target: { value: "l1" },
  });
  fireEvent.change(screen.getByLabelText(/^minimum$/i), {
    target: { value: "3" },
  });
  fireEvent.click(screen.getByRole("button", { name: /save rule/i }));

  expect(
    await screen.findByText(/already has a reordering rule/i),
  ).toBeInTheDocument();
});

// ── Editing ──────────────────────────────────────────────────────────────────

it("saves an edited minimum on blur", async () => {
  (updateReorderRule as jest.Mock).mockResolvedValue(
    RULE({ min_qty: "20.000000", suggested_order_qty: "17.000000" }),
  );
  render(<ReorderRulesPage />);
  const input = await screen.findByLabelText(/minimum for varnish/i);

  fireEvent.change(input, { target: { value: "20" } });
  fireEvent.blur(input);

  await waitFor(() =>
    expect(updateReorderRule).toHaveBeenCalledWith("r1", { minQty: "20" }),
  );
});

it("does not save when the minimum was not actually changed", async () => {
  render(<ReorderRulesPage />);
  const input = await screen.findByLabelText(/minimum for varnish/i);

  fireEvent.change(input, { target: { value: "10" } });
  fireEvent.blur(input);

  await waitFor(() => expect(updateReorderRule).not.toHaveBeenCalled());
});

it("deletes a rule", async () => {
  (deleteReorderRule as jest.Mock).mockImplementation(async () => {
    // Gone from the server, so gone from the next page it sends.
    serveRules([]);
  });
  render(<ReorderRulesPage />);
  await screen.findByText("Varnish");

  fireEvent.click(screen.getByRole("button", { name: /delete rule for varnish/i }));

  await waitFor(() => expect(deleteReorderRule).toHaveBeenCalledWith("r1"));
  await waitFor(() =>
    expect(screen.queryByText("Varnish")).not.toBeInTheDocument(),
  );
});

// ── Permissions ──────────────────────────────────────────────────────────────

it("an operator can see what ran low but not change a minimum", async () => {
  // Reads need `read`; setting a minimum needs `configure`. Someone who cannot
  // set one still has to know what to go and pick.
  mockUseAuth.mockReturnValue(asOperator());
  render(<ReorderRulesPage />);
  await screen.findByText("Varnish");

  expect(screen.getByText("3")).toBeInTheDocument();
  expect(
    screen.queryByLabelText(/minimum for varnish/i),
  ).not.toBeInTheDocument();
  expect(
    screen.queryByRole("button", { name: /new rule/i }),
  ).not.toBeInTheDocument();
  expect(
    screen.queryByRole("button", { name: /delete rule for varnish/i }),
  ).not.toBeInTheDocument();
});

// ── Replenishment (NAP-192) ──────────────────────────────────────────────────

const RESULT = (over: Record<string, unknown> = {}) => ({
  orders: [
    {
      id: "o1",
      name: "PO00007",
      vendor_id: "pt1",
      vendor_name: "Acme",
      line_count: 1,
      total_qty: "7.000000",
    },
  ],
  skipped: [],
  ...over,
});

/** Replenish asks first (Nii, 2026-10-20): it raises RFQs in Purchase. */
const confirmRfqs = async () =>
  fireEvent.click(await screen.findByRole("button", { name: /^create rfqs?$/i }));

it("shows what is already coming beside what to order, not folded into it", async () => {
  serveRules(
    page([RULE({ min_qty: "45.000000", suggested_order_qty: "45.000000", inbound_qty: "20.000000" })]),
  );
  render(<ReorderRulesPage />);
  await screen.findByText("Varnish");

  // The Order figure has to keep matching what is on the shelf. A row that
  // quietly netted off a van somewhere would stop being checkable against the
  // shelf itself.
  expect(screen.getByText("Coming")).toBeInTheDocument();
  const row = screen.getByText("Varnish").closest("tr")!;
  expect(within(row).getByText("20")).toBeInTheDocument();
  expect(within(row).getByText("45")).toBeInTheDocument();
});

it("asks first, then raises RFQs in Purchase and links to each one", async () => {
  (replenishAll as jest.Mock).mockResolvedValue(RESULT());
  render(<ReorderRulesPage />);
  await screen.findByText("Varnish");

  fireEvent.click(screen.getByRole("button", { name: /replenish all/i }));

  // Said before anything is raised: these are purchase orders.
  expect(await screen.findByText("Create RFQs?")).toBeInTheDocument();
  expect(
    screen.getByText("One draft RFQ per vendor, in Purchase, for everything below its minimum."),
  ).toBeInTheDocument();
  expect(replenishAll).not.toHaveBeenCalled();

  await confirmRfqs();

  await waitFor(() => expect(replenishAll).toHaveBeenCalled());
  const link = await screen.findByRole("link", { name: "PO00007" });
  expect(link).toHaveAttribute("href", "/purchase/orders/o1");
  expect(screen.getByText("1 RFQ raised in Purchase.")).toBeInTheDocument();
});

it("raises nothing when the question is cancelled", async () => {
  render(<ReorderRulesPage />);
  await screen.findByText("Varnish");

  fireEvent.click(screen.getByRole("button", { name: /replenish all/i }));
  fireEvent.click(await screen.findByRole("button", { name: "Cancel" }));

  await waitFor(() => expect(screen.queryByText("Create RFQs?")).not.toBeInTheDocument());
  expect(replenishAll).not.toHaveBeenCalled();
});

it("names the RFQ without a link for someone who cannot open Purchase", async () => {
  /* Raising a draft needs no Purchase right (Nii, 2026-10-20); opening it
     does, so the number is there to quote to a buyer, not to click. */
  mockUseAuth.mockReturnValue(asOperator());
  (replenishAll as jest.Mock).mockResolvedValue(RESULT());
  render(<ReorderRulesPage />);
  await screen.findByText("Varnish");

  fireEvent.click(screen.getByRole("button", { name: /replenish all/i }));
  await confirmRfqs();

  expect(await screen.findByText("PO00007")).toBeInTheDocument();
  expect(screen.queryByRole("link", { name: "PO00007" })).not.toBeInTheDocument();
});

it("refetches after replenishing, because every Order figure is now stale", async () => {
  (replenishAll as jest.Mock).mockResolvedValue(RESULT());
  render(<ReorderRulesPage />);
  await screen.findByText("Varnish");
  expect(fetchReorderRules).toHaveBeenCalledTimes(1);

  fireEvent.click(screen.getByRole("button", { name: /replenish all/i }));
  await confirmRfqs();

  await waitFor(() => expect(fetchReorderRules).toHaveBeenCalledTimes(2));
});

it("says out loud what it passed over, and why", async () => {
  (replenishAll as jest.Mock).mockResolvedValue(
    RESULT({
      orders: [],
      skipped: [
        {
          rule_id: "r1",
          product_id: "v1",
          product_name: "Varnish",
          location_name: "WH/Stock",
          needed: "7.000000",
          already_inbound: "0.000000",
          reason: "No vendor for this product.",
        },
      ],
    }),
  );
  render(<ReorderRulesPage />);
  await screen.findByText("Varnish");

  fireEvent.click(screen.getByRole("button", { name: /replenish all/i }));
  await confirmRfqs();

  // A replenishment screen that quietly does nothing is the one everybody
  // stops trusting.
  expect(await screen.findByText(/passed over/i)).toBeInTheDocument();
  expect(screen.getByText(/no vendor for this product/i)).toBeInTheDocument();
});

it("shows the figures behind a rule it passed over", async () => {
  /* Reported from a real run: a rule said it was short, Replenish All raised
     nothing, and the operator went looking through Receipts for a draft that
     was never going to be there. "Already on an open receipt" is true and
     unhelpful on its own — what settles it is seeing that more is already
     coming than is needed. (The reason reads "Already on order." since
     Replenish raises RFQs.) Both numbers were in the response and the screen
     was dropping them. */
  (replenishAll as jest.Mock).mockResolvedValue(
    RESULT({
      orders: [],
      skipped: [
        {
          rule_id: "r1",
          product_id: "v1",
          product_name: "Varnish",
          location_name: "WH/Stock",
          needed: "20.000000",
          already_inbound: "60.000000",
          reason: "Already on order.",
        },
      ],
    }),
  );
  render(<ReorderRulesPage />);
  await screen.findByText("Varnish");

  fireEvent.click(screen.getByRole("button", { name: /replenish all/i }));
  await confirmRfqs();

  expect(await screen.findByText(/nothing to order/i)).toBeInTheDocument();
  expect(
    screen.getByText(/20 needed · 60 already on the way/i),
  ).toBeInTheDocument();
});

it("replenishes one rule from its own row", async () => {
  (replenishRule as jest.Mock).mockResolvedValue(RESULT());
  render(<ReorderRulesPage />);
  await screen.findByText("Varnish");

  fireEvent.click(screen.getByRole("button", { name: /replenish varnish/i }));

  // The question names the product.
  expect(
    await screen.findByText("A draft RFQ in Purchase for Varnish, to its vendor."),
  ).toBeInTheDocument();
  await confirmRfqs();

  await waitFor(() => expect(replenishRule).toHaveBeenCalledWith("r1"));
});

it("offers no Replenish on a rule that is met", async () => {
  serveRules(
    page([
      RULE({
        on_hand: "40.000000",
        below_minimum: false,
        suggested_order_qty: "0.000000",
      }),
    ]),
  );
  render(<ReorderRulesPage />);
  await screen.findByText("Varnish");

  expect(
    screen.queryByRole("button", { name: /replenish varnish/i }),
  ).not.toBeInTheDocument();
  expect(
    screen.queryByRole("button", { name: /replenish all/i }),
  ).not.toBeInTheDocument();
});

it("lets an operator replenish even though they cannot create the rule", async () => {
  // Setting a minimum is warehouse configuration; raising a receipt against
  // one is ordinary operations.
  mockUseAuth.mockReturnValue(asOperator());
  render(<ReorderRulesPage />);
  await screen.findByText("Varnish");

  expect(
    screen.getByRole("button", { name: /replenish all/i }),
  ).toBeInTheDocument();
  expect(
    screen.queryByRole("button", { name: /new rule/i }),
  ).not.toBeInTheDocument();
});
