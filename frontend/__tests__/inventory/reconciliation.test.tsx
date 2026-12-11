import { fireEvent, render, screen, waitFor, within } from "@/test-utils";
import ReconciliationPage from "@/app/(dashboard)/inventory/reconciliation/page";

/**
 * Stock Reconciliation: one side at a time, searched, narrowed and paged by
 * the server.
 *
 * It used to be one long scroll — a partner list, then every unbilled receipt
 * line, then every uninvoiced delivery line — with nothing to search or narrow
 * by. The server's filtering is pinned in `test_stock_settlement.py`; these
 * check the screen asks for the right slice and shows it.
 */

jest.mock("next/navigation", () => ({
  useSearchParams: jest.fn(() => new URLSearchParams()),
  usePathname: jest.fn(() => "/inventory/reconciliation"),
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
  return {
    ...actual,
    fetchReconciliationLines: jest.fn(),
    fetchReconciliationSummary: jest.fn(),
    fetchReconciliationPartners: jest.fn(),
    fetchReconciliationPdf: jest.fn(),
    openPdfBlob: jest.fn(),
  };
});

import {
  fetchReconciliationLines,
  fetchReconciliationPartners,
  fetchReconciliationPdf,
  fetchReconciliationSummary,
  openPdfBlob,
} from "@/lib/inventory";

const line = (over: Record<string, unknown> = {}) => ({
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
  quantity_settled: "6.000000",
  quantity_outstanding: "4.000000",
  unit_cost: "10.000000",
  value_outstanding: "40.000000",
  date_done: "2026-06-01T00:00:00Z",
  age_days: 68,
  ...over,
});

const OUT = line({
  stock_move_id: "m2",
  picking_id: "p2",
  picking_name: "WH/OUT/00001",
  kind: "output",
  partner_id: "pa2",
  partner_name: "Northfield Clinic",
  value_outstanding: "25.000000",
});

/** Answer the three endpoints from `rows`, roughly as the server would. */
function serve(rows: ReturnType<typeof line>[]) {
  const matching = (f: { q?: string; partnerId?: string; minAgeDays?: number }) =>
    rows.filter(
      (r) =>
        (!f.partnerId || r.partner_id === f.partnerId) &&
        (!f.minAgeDays || (r.age_days as number) >= f.minAgeDays) &&
        (!f.q ||
          [r.picking_name, r.product_name, r.partner_name].some((t) =>
            String(t).toLowerCase().includes(f.q!.toLowerCase()),
          )),
    );
  const pageOf = <T,>(items: T[]) => ({
    items,
    total: items.length,
    page: 1,
    size: 50,
    pages: 1,
  });
  (fetchReconciliationLines as jest.Mock).mockImplementation(async (p) =>
    pageOf(matching(p).filter((r) => r.kind === p.kind)),
  );
  (fetchReconciliationSummary as jest.Mock).mockImplementation(async (p) => {
    const hit = matching(p);
    const sum = (kind: string) =>
      String(
        hit
          .filter((r) => r.kind === kind)
          .reduce((s, r) => s + Number(r.value_outstanding), 0),
      );
    return {
      input_total: sum("input"),
      output_total: sum("output"),
      input_lines: hit.filter((r) => r.kind === "input").length,
      output_lines: hit.filter((r) => r.kind === "output").length,
    };
  });
  (fetchReconciliationPartners as jest.Mock).mockImplementation(async (p) => {
    const hit = matching(p);
    const byPartner = new Map<string, ReturnType<typeof line>[]>();
    for (const r of hit) {
      byPartner.set(r.partner_id as string, [
        ...(byPartner.get(r.partner_id as string) ?? []),
        r,
      ]);
    }
    return pageOf(
      [...byPartner.entries()].map(([id, rs]) => ({
        partner_id: id,
        partner_name: rs[0].partner_name,
        input_value: String(
          rs.filter((r) => r.kind === "input").reduce((s, r) => s + Number(r.value_outstanding), 0),
        ),
        output_value: String(
          rs.filter((r) => r.kind === "output").reduce((s, r) => s + Number(r.value_outstanding), 0),
        ),
        input_lines: rs.filter((r) => r.kind === "input").length,
        output_lines: rs.filter((r) => r.kind === "output").length,
        oldest_age_days: Math.max(...rs.map((r) => r.age_days as number)),
      })),
    );
  });
}

const lastLinesCall = () =>
  (fetchReconciliationLines as jest.Mock).mock.calls.at(-1)?.[0] ?? {};

beforeEach(() => {
  jest.clearAllMocks();
  serve([line(), OUT]);
});

it("opens on what is received but not yet billed", async () => {
  render(<ReconciliationPage />);
  await screen.findByText("WH/IN/00001");

  expect(screen.getByText("4 of 10")).toBeInTheDocument();
  expect(screen.queryByText("WH/OUT/00001")).not.toBeInTheDocument();
  // The document is one click away.
  expect(screen.getByRole("link", { name: "WH/IN/00001" })).toHaveAttribute(
    "href",
    "/inventory/receipts/p1",
  );
  expect(lastLinesCall()).toEqual(
    expect.objectContaining({ kind: "input", page: 1, sort: "age" }),
  );
});

it("shows both clearing accounts' totals at the top", async () => {
  render(<ReconciliationPage />);
  await screen.findByText("WH/IN/00001");

  const input = screen.getByRole("button", { name: /stock input.*40\.00/i });
  const output = screen.getByRole("button", { name: /stock output.*25\.00/i });
  expect(input).toHaveAttribute("aria-pressed", "true");
  expect(output).toHaveAttribute("aria-pressed", "false");
});

it("switches to the delivery side", async () => {
  render(<ReconciliationPage />);
  await screen.findByText("WH/IN/00001");

  fireEvent.click(screen.getByRole("tab", { name: /stock output/i }));

  expect(await screen.findByText("WH/OUT/00001")).toBeInTheDocument();
  expect(lastLinesCall()).toEqual(expect.objectContaining({ kind: "output" }));
  expect(screen.getByRole("link", { name: "WH/OUT/00001" })).toHaveAttribute(
    "href",
    "/inventory/deliveries/p2",
  );
});

it("searches on the server", async () => {
  render(<ReconciliationPage />);
  await screen.findByText("WH/IN/00001");

  fireEvent.change(screen.getByLabelText(/search the reconciliation/i), {
    target: { value: "varnish" },
  });

  await waitFor(() =>
    expect(lastLinesCall()).toEqual(
      expect.objectContaining({ q: "varnish", page: 1 }),
    ),
  );
});

it("narrows to the old balances", async () => {
  render(<ReconciliationPage />);
  await screen.findByText("WH/IN/00001");

  fireEvent.click(screen.getByRole("button", { name: "90+ days" }));

  await waitFor(() =>
    expect(lastLinesCall()).toEqual(expect.objectContaining({ minAgeDays: 90 })),
  );
  // The 68-day line is not old enough.
  expect(await screen.findByText("Nothing matches these filters.")).toBeInTheDocument();
});

it("summarises by partner and opens one partner's lines", async () => {
  render(<ReconciliationPage />);
  await screen.findByText("WH/IN/00001");

  fireEvent.click(screen.getByRole("tab", { name: /by partner/i }));
  const row = (await screen.findByText("Northfield Clinic")).closest(
    "tr",
  ) as HTMLElement;
  expect(within(row).getByText("25.00")).toBeInTheDocument();

  fireEvent.click(row);

  // On the side that partner owes, narrowed to them, with a chip to undo it.
  expect(await screen.findByText("WH/OUT/00001")).toBeInTheDocument();
  expect(lastLinesCall()).toEqual(
    expect.objectContaining({ kind: "output", partnerId: "pa2" }),
  );
  expect(
    screen.getByRole("button", { name: /northfield clinic/i }),
  ).toBeInTheDocument();
});

it("flags an old balance more loudly than a fresh one", async () => {
  serve([line({ age_days: 120 })]);
  render(<ReconciliationPage />);
  const row = (await screen.findByText("WH/IN/00001")).closest(
    "tr",
  ) as HTMLElement;

  expect(within(row).getByText("120d")).toHaveClass("text-destructive");
});

it("says plainly when a side is settled", async () => {
  serve([line()]);
  render(<ReconciliationPage />);
  await screen.findByText("WH/IN/00001");

  fireEvent.click(screen.getByRole("tab", { name: /stock output/i }));

  expect(await screen.findByText("Nothing outstanding here.")).toBeInTheDocument();
  expect(screen.getByText("Every delivery has been invoiced.")).toBeInTheDocument();
});

it("says so when everything is settled", async () => {
  serve([]);
  render(<ReconciliationPage />);

  expect(
    await screen.findByText("Nothing is waiting on paperwork."),
  ).toBeInTheDocument();
});

it("prints this side under these filters", async () => {
  (fetchReconciliationPdf as jest.Mock).mockResolvedValue(new Blob(["%PDF"]));
  render(<ReconciliationPage />);
  await screen.findByText("WH/IN/00001");
  fireEvent.change(screen.getByLabelText(/search the reconciliation/i), {
    target: { value: "stratton" },
  });
  await waitFor(() => expect(lastLinesCall().q).toBe("stratton"));

  fireEvent.click(screen.getByRole("button", { name: /print/i }));

  await waitFor(() =>
    expect(fetchReconciliationPdf).toHaveBeenCalledWith(
      expect.objectContaining({ kind: "input", q: "stratton", sort: "age" }),
    ),
  );
  expect(openPdfBlob).toHaveBeenCalled();
});

it("reports a load failure", async () => {
  (fetchReconciliationLines as jest.Mock).mockRejectedValue(new Error("Boom"));

  render(<ReconciliationPage />);

  await waitFor(() => expect(screen.getByText("Boom")).toBeInTheDocument());
});

it("shows a vendor return as a credit on the received side, linked to its delivery", async () => {
  /* A return reverses its receipt, so it sits in Stock Input as something the
     vendor owes back — and the transfer is a delivery, not a receipt. */
  serve([
    line(),
    line({
      stock_move_id: "m3",
      picking_id: "p3",
      picking_name: "WH/OUT/00009",
      is_return: true,
      quantity_moved: "4.000000",
      quantity_settled: "0.000000",
      quantity_outstanding: "-4.000000",
      value_outstanding: "-40.000000",
    }),
  ]);
  render(<ReconciliationPage />);
  await screen.findByText("WH/OUT/00009");

  expect(screen.getByRole("link", { name: "WH/OUT/00009" })).toHaveAttribute(
    "href",
    "/inventory/deliveries/p3",
  );
  expect(screen.getByText("Return")).toBeInTheDocument();
  expect(screen.getByText("4 of 4")).toBeInTheDocument();
  expect(screen.getByText("-40.00")).toBeInTheDocument();
});
