/**
 * Seeing what is holding stock (NAP-196).
 *
 * `reserved_quantity` was a total with no story attached: the shelf said 140
 * held and nobody could ask by whom. And a delivery could show what it had
 * *failed* to hold — the shortfall banner — but never what it was holding, even
 * though `reserved_qty` had been on every line since reservations shipped.
 *
 * Both matter in the same moment: deciding whether a promise can be broken, or
 * reading a count that trimmed somebody's hold away.
 */
import { render, screen, fireEvent } from "@/test-utils";
import PhysicalInventoryPage from "@/app/(dashboard)/inventory/physical-inventory/page";

const push = jest.fn();

jest.mock("next/navigation", () => ({
  useRouter: () => ({ push, replace: jest.fn() }),
  usePathname: () => "/inventory/physical-inventory",
  useSearchParams: () => new URLSearchParams(),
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
    fetchStockQuantPage: jest.fn(),
    fetchStockQuantSummary: jest.fn(),
    fetchStockQuantGroups: jest.fn(),
    fetchStockLocations: jest.fn(),
    fetchQuantReservations: jest.fn(),
  };
});

import {
  fetchQuantReservations,
  fetchStockLocations,
} from "@/lib/inventory";
import { serveQuants } from "@/test-fixtures/quant-server";

const QUANT = {
  id: "q1",
  product_id: "v1",
  product_name: "Reagent B",
  product_default_code: "RGB-01",
  product_tmpl_id: "t1",
  location_id: "l1",
  location_name: "WH/Stock",
  lot_id: null,
  quantity: "140.000000",
  reserved_quantity: "140.000000",
  available_quantity: "0.000000",
  in_date: null,
};

const HOLDERS = [
  {
    picking_id: "p2",
    picking_name: "WH/OUT/00002",
    picking_type_code: "outgoing",
    state: "confirmed",
    partner_name: "Fairview Clinic",
    quantity: "40.000000",
  },
  {
    picking_id: "p1",
    picking_name: "WH/OUT/00001",
    picking_type_code: "outgoing",
    state: "confirmed",
    partner_name: "St Anne's Hospital",
    quantity: "100.000000",
  },
];

beforeEach(() => {
  jest.clearAllMocks();
  serveQuants([QUANT]);
  (fetchStockLocations as jest.Mock).mockResolvedValue([
    { id: "l1", name: "Stock", complete_name: "WH/Stock", usage: "internal" },
  ]);
  (fetchQuantReservations as jest.Mock).mockResolvedValue(HOLDERS);
});

const openHolders = async () => {
  render(<PhysicalInventoryPage />);
  await screen.findByText("Reagent B");
  fireEvent.click(screen.getByRole("button", { name: "140" }));
  return screen.findByText(/what is holding this stock/i);
};

it("turns the reserved figure into a way in", async () => {
  render(<PhysicalInventoryPage />);
  await screen.findByText("Reagent B");

  // Not just a number — the question "held by whom" has to be reachable from
  // the place the number is shown.
  expect(screen.getByRole("button", { name: "140" })).toBeInTheDocument();
});

it("names every document holding the shelf", async () => {
  await openHolders();

  expect(await screen.findByText("WH/OUT/00001")).toBeInTheDocument();
  expect(screen.getByText("WH/OUT/00002")).toBeInTheDocument();
  expect(screen.getByText("St Anne's Hospital")).toBeInTheDocument();
  expect(screen.getByText("Fairview Clinic")).toBeInTheDocument();
});

it("keeps the newest promise at the top", async () => {
  await openHolders();
  await screen.findByText("WH/OUT/00002");

  /* The order is load-bearing rather than cosmetic: a recount below what is
     promised trims the newest hold first, so the top row is what a shortfall
     would take from. Asserting the rendered order, not the fetched order —
     the component must not sort it back. */
  const names = screen
    .getAllByRole("row")
    .map((r) => r.textContent ?? "")
    .filter((t) => t.includes("WH/OUT/"));
  expect(names[0]).toContain("WH/OUT/00002");
  expect(names[1]).toContain("WH/OUT/00001");
});

it("opens the document that made the promise", async () => {
  await openHolders();
  fireEvent.click(await screen.findByText("WH/OUT/00001"));

  // Breaking a promise happens on the document, where the customer and the
  // rest of the order are in front of you — not from a stock list.
  expect(push).toHaveBeenCalledWith("/inventory/deliveries/p1");
});

it("says so plainly when nothing holds it", async () => {
  (fetchQuantReservations as jest.Mock).mockResolvedValue([]);
  await openHolders();

  expect(await screen.findByText(/nothing is holding it/i)).toBeInTheDocument();
});

it("offers no way in when nothing is reserved", async () => {
  // A shelf nobody has promised from should not invite a question with no
  // answer.
  serveQuants([
    { ...QUANT, reserved_quantity: "0.000000", available_quantity: "140.000000" },
  ]);
  render(<PhysicalInventoryPage />);
  await screen.findByText("Reagent B");

  expect(screen.queryByRole("button", { name: "0" })).not.toBeInTheDocument();
});
