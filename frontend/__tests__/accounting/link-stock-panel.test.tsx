import { render, screen, fireEvent, waitFor } from "@/test-utils";
import { LinkStockPanel } from "@/app/(dashboard)/accounting/invoices/new/components/LinkStockPanel";

jest.mock("@/lib/inventory", () => {
  const actual = jest.requireActual("@/lib/inventory");
  return { ...actual, fetchSettleableMoves: jest.fn() };
});

import { fetchSettleableMoves } from "@/lib/inventory";

const receipt = (over: Record<string, unknown> = {}) => ({
  stock_move_id: "m1",
  picking_id: "p1",
  picking_name: "WH/IN/00001",
  kind: "input",
  is_return: false,
  partner_id: "pa1",
  partner_name: "Stratton Labware",
  product_id: "v1",
  product_name: "Varnish",
  quantity_moved: "10.000000",
  quantity_settled: "0.000000",
  quantity_outstanding: "10.000000",
  unit_cost: "10.000000",
  value_outstanding: "100.000000",
  date_done: "2026-08-01T00:00:00Z",
  age_days: 7,
  ...over,
});

beforeEach(() => {
  jest.clearAllMocks();
  (fetchSettleableMoves as jest.Mock).mockResolvedValue([receipt()]);
});

/* A chart in the shape the seed produces: balance-sheet accounts sort first,
   which is exactly why picking `accounts[0]` was wrong. */
const ACCOUNTS = [
  { id: "cash", code: "1000", type: "asset" },
  { id: "ar", code: "1100", type: "asset" },
  { id: "rev", code: "4000", type: "income" },
  { id: "a1", code: "5000", type: "expense" },
  { id: "ppd", code: "5050", type: "expense" },
];

it("lists a vendor's unbilled receipts", async () => {
  render(
    <LinkStockPanel
      partnerId="pa1"
      kind="input"
      accounts={ACCOUNTS}
      onAdd={jest.fn()}
    />,
  );

  expect(await screen.findByText(/WH\/IN\/00001/)).toBeInTheDocument();
  expect(screen.getByText(/10 outstanding at 10.00/)).toBeInTheDocument();
  expect(screen.getByText(/Unbilled receipts/i)).toBeInTheDocument();
});

it("builds a line from the receipt, priced at the capitalised cost", async () => {
  const onAdd = jest.fn();
  render(
    <LinkStockPanel
      partnerId="pa1"
      kind="input"
      accounts={ACCOUNTS}
      onAdd={onAdd}
    />,
  );

  fireEvent.click(await screen.findByRole("button", { name: /add line/i }));

  expect(onAdd).toHaveBeenCalledWith(
    expect.objectContaining({
      description: "Varnish",
      quantity: "10",
      price_unit: "10",
      account_id: "a1",
      product_id: "v1",
      settlements: [{ stock_move_id: "m1", quantity: "10" }],
    }),
  );
});

it("won't let the same transfer be added twice", async () => {
  render(
    <LinkStockPanel
      partnerId="pa1"
      kind="input"
      accounts={ACCOUNTS}
      onAdd={jest.fn()}
    />,
  );

  const button = await screen.findByRole("button", { name: /add line/i });
  fireEvent.click(button);

  expect(await screen.findByRole("button", { name: /added/i })).toBeDisabled();
});

it("asks for deliveries on an invoice, not receipts", async () => {
  (fetchSettleableMoves as jest.Mock).mockResolvedValue([
    receipt({ kind: "output", picking_name: "WH/OUT/00001" }),
  ]);

  render(
    <LinkStockPanel
      partnerId="pa1"
      kind="output"
      accounts={ACCOUNTS}
      onAdd={jest.fn()}
    />,
  );

  await screen.findByText(/WH\/OUT\/00001/);
  expect(fetchSettleableMoves).toHaveBeenCalledWith("pa1", "output", false);
  expect(screen.getByText("Uninvoiced deliveries")).toBeInTheDocument();
});

it("stays out of the way when there is nothing to settle", async () => {
  (fetchSettleableMoves as jest.Mock).mockResolvedValue([]);

  const { container } = render(
    <LinkStockPanel
      partnerId="pa1"
      kind="input"
      accounts={ACCOUNTS}
      onAdd={jest.fn()}
    />,
  );

  await waitFor(() => expect(container).toBeEmptyDOMElement());
});

it("shows nothing until a partner is chosen", () => {
  const { container } = render(
    <LinkStockPanel
      partnerId={null}
      kind="input"
      accounts={ACCOUNTS}
      onAdd={jest.fn()}
    />,
  );

  expect(container).toBeEmptyDOMElement();
  expect(fetchSettleableMoves).not.toHaveBeenCalled();
});

// ── The account a linked line starts on (NAP-201) ─────────────────────────────

/* Local to this block: the tests above each declare their own, and a shared one
   would carry calls between them. */
const onAdd = jest.fn();
beforeEach(() => onAdd.mockClear());


it("never starts a line on an account the server would refuse", async () => {
  /* This used to be `accounts[0]` — whichever sorted first, which on the seeded
     chart is 1000 Cash. Every document line must be a P&L account: a
     balance-sheet one posts a self-cancelling entry that drops out of the P&L,
     so the server refuses it. Every linked line therefore arrived unpostable,
     and the operator only found out from a 422 after filling in the rest. */
  render(
    <LinkStockPanel
      partnerId="p1"
      kind="input"
      accounts={ACCOUNTS}
      onAdd={onAdd}
    />,
  );
  fireEvent.click(await screen.findByRole("button", { name: /add/i }));

  const line = onAdd.mock.calls[0][0];
  const chosen = ACCOUNTS.find((a) => a.id === line.account_id);
  expect(chosen?.type).not.toBe("asset");
});

it("starts a bill line on cost, not revenue", async () => {
  /* A vendor bill *may* use an income account — netting a refund against
     revenue — but what it books is cost. Taking the lowest code across both
     allowed types picks 4000 Sales Revenue over 5000 Cost of Goods Sold: legal,
     and wrong. */
  render(
    <LinkStockPanel
      partnerId="p1"
      kind="input"
      accounts={ACCOUNTS}
      onAdd={onAdd}
    />,
  );
  fireEvent.click(await screen.findByRole("button", { name: /add/i }));

  expect(onAdd.mock.calls[0][0].account_id).toBe("a1"); // 5000 COGS
});

it("leaves the account empty when the chart offers nothing valid", async () => {
  // A hand-built chart with no P&L accounts. Better an empty required field
  // than a confident wrong answer.
  render(
    <LinkStockPanel
      partnerId="p1"
      kind="input"
      accounts={[{ id: "cash", code: "1000", type: "asset" }]}
      onAdd={onAdd}
    />,
  );
  fireEvent.click(await screen.findByRole("button", { name: /add/i }));

  expect(onAdd.mock.calls[0][0].account_id).toBe("");
});

it("offers returns on a credit note, as positive quantities", async () => {
  /* A return's outstanding figure is negative — owed back to us — but the
     credit note line counts goods sent back. */
  (fetchSettleableMoves as jest.Mock).mockResolvedValue([
    receipt({
      stock_move_id: "m9",
      picking_name: "WH/OUT/00004",
      is_return: true,
      quantity_moved: "4.000000",
      quantity_outstanding: "-4.000000",
      value_outstanding: "-40.000000",
    }),
  ]);
  const onAdd = jest.fn();
  render(
    <LinkStockPanel partnerId="pa1" kind="input" returns accounts={ACCOUNTS} onAdd={onAdd} />,
  );

  expect(await screen.findByText("Goods sent back to this vendor")).toBeInTheDocument();
  expect(fetchSettleableMoves).toHaveBeenCalledWith("pa1", "input", true);
  expect(screen.getByText(/^4 outstanding at 10.00/)).toBeInTheDocument();

  fireEvent.click(await screen.findByRole("button", { name: /add line/i }));
  expect(onAdd).toHaveBeenCalledWith(
    expect.objectContaining({
      quantity: "4",
      settlements: [{ stock_move_id: "m9", quantity: "4" }],
    }),
  );
});
