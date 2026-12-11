import { render, screen, fireEvent, waitFor, act } from "@/test-utils";
import { InventorySearch } from "@/app/(dashboard)/inventory/components/InventorySearch";

/**
 * One box that finds anything in Inventory (NAP-215).
 *
 * Replaces GlobalScan, whose routing and `/` handling are carried over here
 * wholesale — those tests moved with the behaviour rather than being deleted
 * with the component.
 *
 * The distinction worth holding on to: a typed code still resolves by the
 * scanner's own rules and is marked `exact`, but everything else is a
 * candidate a person clicks. Nothing here is written onto a document.
 */

const push = jest.fn();

jest.mock("next/navigation", () => ({
  useSearchParams: jest.fn(() => new URLSearchParams()),
  useRouter: jest.fn(() => ({ push, replace: jest.fn() })),
  usePathname: jest.fn(() => "/inventory"),
}));

jest.mock("@/lib/inventory", () => {
  const actual = jest.requireActual("@/lib/inventory");
  return { ...actual, searchInventory: jest.fn(), fetchStockQuants: jest.fn() };
});

import { fetchStockQuants, searchInventory } from "@/lib/inventory";

const PRODUCT = {
  kind: "product" as const,
  id: "v1",
  label: "Varnish",
  product_id: "v1",
  product_tmpl_id: "t1",
  exact: true,
};

const LOT = { kind: "lot" as const, id: "l1", label: "B-2026-01" };
const SHELF = { kind: "location" as const, id: "loc1", label: "WH/Stock/Shelf 1" };
const RECEIPT = {
  kind: "picking" as const,
  id: "p1",
  label: "WH/IN/00007",
  picking_type_code: "incoming",
  state: "draft",
};

/** Type into the box and let the debounce fire. */
async function typeAndSettle(value: string) {
  fireEvent.change(
    screen.getByLabelText(/search products, batches, shelves and transfers/i),
    { target: { value } },
  );
  await act(async () => {
    jest.advanceTimersByTime(250);
  });
}

function openSheet() {
  render(<InventorySearch />);
  fireEvent.click(screen.getByRole("button", { name: /search inventory/i }));
}

beforeEach(() => {
  jest.clearAllMocks();
  jest.useFakeTimers();
  (searchInventory as jest.Mock).mockResolvedValue([]);
  (fetchStockQuants as jest.Mock).mockResolvedValue([]);
});

afterEach(() => {
  jest.useRealTimers();
});

// ── Routing: every kind lands on a screen that already exists ────────────────

it("says where a scanned product is sitting, rather than what it is", async () => {
  /* The point of scanning a box (NAP-221). It used to open the product page,
     which told an operator holding the box what the box is — readable off the
     label. The question a scan asks is which shelf.

     Reverting the product branch in `go` back to `router.push` makes this
     fail: the sheet closes and no location is ever shown. */
  (searchInventory as jest.Mock).mockResolvedValue([PRODUCT]);
  (fetchStockQuants as jest.Mock).mockResolvedValue([
    {
      id: "q1",
      product_id: "v1",
      location_name: "WH/Stock/Shelf 1",
      quantity: "40",
      reserved_quantity: "0",
    },
    {
      id: "q2",
      product_id: "v1",
      location_name: "WH/Stock",
      quantity: "10",
      reserved_quantity: "4",
    },
  ]);
  openSheet();
  await typeAndSettle("varn");

  fireEvent.click(await screen.findByText("Varnish"));

  expect(await screen.findByText("WH/Stock/Shelf 1")).toBeInTheDocument();
  expect(screen.getByText("40")).toBeInTheDocument();
  // Held is what decides whether the trip is worth making.
  expect(screen.getByText("4 held")).toBeInTheDocument();
  // And it did NOT wander off to the product page.
  expect(push).not.toHaveBeenCalled();
});

it("says so plainly when a scanned product is nowhere", async () => {
  /* None on hand is the answer somebody holding the box most needs, and an
     empty table is not that answer. */
  (searchInventory as jest.Mock).mockResolvedValue([PRODUCT]);
  (fetchStockQuants as jest.Mock).mockResolvedValue([]);
  openSheet();
  await typeAndSettle("varn");

  fireEvent.click(await screen.findByText("Varnish"));

  expect(await screen.findByText(/none on hand anywhere/i)).toBeInTheDocument();
});

it("takes a location row to the stock on that shelf", async () => {
  (searchInventory as jest.Mock).mockResolvedValue([PRODUCT]);
  (fetchStockQuants as jest.Mock).mockResolvedValue([
    {
      id: "q1",
      product_id: "v1",
      location_name: "WH/Stock/Shelf 1",
      quantity: "40",
      reserved_quantity: "0",
    },
  ]);
  openSheet();
  await typeAndSettle("varn");
  fireEvent.click(await screen.findByText("Varnish"));

  fireEvent.click(await screen.findByText("WH/Stock/Shelf 1"));

  await waitFor(() =>
    expect(push).toHaveBeenCalledWith(
      "/inventory/physical-inventory?q=WH%2FStock%2FShelf%201",
    ),
  );
});

it("takes a batch to the register, filtered to it", async () => {
  (searchInventory as jest.Mock).mockResolvedValue([LOT]);
  openSheet();
  await typeAndSettle("B-2026");

  fireEvent.click(await screen.findByText("B-2026-01"));

  await waitFor(() =>
    expect(push).toHaveBeenCalledWith("/inventory/lots?q=B-2026-01"),
  );
});

it("takes a shelf to the stock on it", async () => {
  (searchInventory as jest.Mock).mockResolvedValue([SHELF]);
  openSheet();
  await typeAndSettle("shelf");

  fireEvent.click(await screen.findByText("WH/Stock/Shelf 1"));

  await waitFor(() =>
    expect(push).toHaveBeenCalledWith(
      "/inventory/physical-inventory?q=WH%2FStock%2FShelf%201",
    ),
  );
});

it("opens a transfer on the board it belongs to", async () => {
  /* New in NAP-215 — GlobalScan could not find a transfer at all, because a
     reference is not something a scanner resolves. */
  (searchInventory as jest.Mock).mockResolvedValue([RECEIPT]);
  openSheet();
  await typeAndSettle("IN/000");

  fireEvent.click(await screen.findByText("WH/IN/00007"));

  await waitFor(() =>
    expect(push).toHaveBeenCalledWith("/inventory/receipts/p1"),
  );
});

// ── An exact hit is called out ───────────────────────────────────────────────

it("marks the hit a scanner would have resolved to", async () => {
  (searchInventory as jest.Mock).mockResolvedValue([PRODUCT, LOT]);
  openSheet();
  await typeAndSettle("VRN");

  await screen.findByText("Varnish");
  // Exactly one — the control. Without it this would pass against a list that
  // badged everything.
  expect(screen.getAllByText("exact")).toHaveLength(1);
});

// ── The `/` hotkey, carried over from GlobalScan ─────────────────────────────

it("opens on / when nothing is being typed into", () => {
  render(<InventorySearch />);

  fireEvent.keyDown(window, { key: "/" });

  expect(
    screen.getByLabelText(/search products, batches, shelves and transfers/i),
  ).toBeInTheDocument();
});

it("leaves / alone while typing, because shelf paths contain slashes", () => {
  render(<InventorySearch />);

  const field = document.createElement("input");
  document.body.appendChild(field);
  field.focus();
  fireEvent.keyDown(field, { key: "/" });

  expect(
    screen.queryByLabelText(/search products, batches, shelves and transfers/i),
  ).not.toBeInTheDocument();
  field.remove();
});

it("ignores / with a modifier held, which is a browser shortcut", () => {
  render(<InventorySearch />);

  fireEvent.keyDown(window, { key: "/", metaKey: true });

  expect(
    screen.queryByLabelText(/search products, batches, shelves and transfers/i),
  ).not.toBeInTheDocument();
});

it("does not open on the slash inside a scanned shelf code", () => {
  render(<InventorySearch />);

  /* A scanner typing WH/Stock/Shelf 1 into no particular field. The characters
     before the first slash are already gone — nothing was focused to receive
     them — and if the slash opens the sheet, the remainder lands in a box that
     was not there when the scan started, producing "Stock/Shelf 1".

     The keys arrive with no gap, which is what a gun looks like. */
  for (const key of ["W", "H"]) {
    fireEvent.keyDown(window, { key });
  }
  fireEvent.keyDown(window, { key: "/" });

  expect(
    screen.queryByLabelText(/search products, batches, shelves and transfers/i),
  ).not.toBeInTheDocument();
});

it("still opens on a slash typed by a person", () => {
  render(<InventorySearch />);

  fireEvent.keyDown(window, { key: "W" });
  // A human pause. Under 50ms is a machine; this is not.
  act(() => {
    jest.advanceTimersByTime(300);
  });
  fireEvent.keyDown(window, { key: "/" });

  expect(
    screen.getByLabelText(/search products, batches, shelves and transfers/i),
  ).toBeInTheDocument();
});

// ── Nothing found says so ────────────────────────────────────────────────────

it("says when nothing matches rather than showing an empty box", async () => {
  (searchInventory as jest.Mock).mockResolvedValue([]);
  openSheet();
  await typeAndSettle("zzzz");

  expect(await screen.findByText(/nothing matches/i)).toBeInTheDocument();
});
