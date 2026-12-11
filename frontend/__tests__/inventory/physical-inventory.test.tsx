import { render, screen, fireEvent, waitFor } from "@/test-utils";
import PhysicalInventoryPage from "@/app/(dashboard)/inventory/physical-inventory/page";

/* Scanning is hidden behind `SHOW_SCANNING` while there is no scanner
   hardware in the building, but the engine behind it is untouched and these
   tests still cover it. Turning the flag on here keeps that coverage alive
   rather than deleting it and hoping somebody rewrites it if the hardware
   arrives. */
jest.mock("@/lib/inventory-ui-flags", () => ({
  ...jest.requireActual("@/lib/inventory-ui-flags"),
  SHOW_SCANNING: true,
}));

jest.mock("next/navigation", () => ({
  usePathname: jest.fn(() => "/inventory/physical-inventory"),
  useRouter: jest.fn(() => ({ push: jest.fn(), replace: jest.fn() })),
  // The page seeds its search from `?q=` so the global scanner can land on
  // something specific (NAP-190).
  useSearchParams: jest.fn(() => new URLSearchParams()),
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
    // The page also loads internal locations now, for the Relocate picker.
    fetchStockLocations: jest.fn(),
    resolveScan: jest.fn(),
  };
});

import {
  fetchStockQuantPage,
  fetchStockLocations,
  resolveScan,
} from "@/lib/inventory";
import { serveQuants } from "@/test-fixtures/quant-server";
import { useSearchParams } from "next/navigation";

const quant = (over: Partial<Record<string, unknown>>) => ({
  id: "q1",
  product_id: "v1",
  product_name: "Varnish",
  product_default_code: "VRN",
  product_tmpl_id: "t1",
  location_id: "l1",
  location_name: "WH/Stock",
  lot_id: null,
  quantity: "10.000000",
  reserved_quantity: "0.000000",
  available_quantity: "10.000000",
  in_date: null,
  ...over,
});

const ROWS = [
  quant({}),
  quant({
    id: "q2",
    location_id: "l2",
    location_name: "WH/Stock/Shelf 1",
    quantity: "4.000000",
    available_quantity: "4.000000",
  }),
  quant({
    id: "q3",
    product_id: "v2",
    product_name: "Reagent",
    product_default_code: null,
    product_tmpl_id: "t2",
    location_id: "l2",
    location_name: "WH/Stock/Shelf 1",
    quantity: "2.500000",
    available_quantity: "2.500000",
  }),
];

beforeEach(() => {
  jest.clearAllMocks();
  serveQuants(ROWS);
  (fetchStockLocations as jest.Mock).mockResolvedValue([
    { id: "l1", name: "Stock", complete_name: "WH/Stock", usage: "internal" },
    { id: "l2", name: "Shelf 1", complete_name: "WH/Stock/Shelf 1", usage: "internal" },
  ]);
});

/** The row's cells by position: product, location, On Hand, Reserved,
 *  Available, actions. Naming them beats matching on page text, which cannot
 *  tell On Hand from Available when nothing is reserved. */
const cellsOf = (product: string, nth = 0) =>
  screen.getAllByText(product)[nth].closest("tr")!.querySelectorAll("td");
const onHandCell = (product: string, nth = 0) => cellsOf(product, nth)[2];

it("lists on-hand rows with product, location and quantity", async () => {
  render(<PhysicalInventoryPage />);
  await screen.findAllByText("Varnish");

  expect(screen.getByText("WH/Stock")).toBeInTheDocument();
  expect(screen.getAllByText("WH/Stock/Shelf 1")).toHaveLength(2);
  // By column, not by page text: On Hand and Available carry the same figure
  // while nothing is reserved, so a bare getByText("10") is ambiguous.
  // Varnish sits on two shelves; Reagent on one.
  expect(onHandCell("Varnish", 0)).toHaveTextContent("10");
  expect(onHandCell("Varnish", 1)).toHaveTextContent("4");
  expect(onHandCell("Reagent")).toHaveTextContent("2.5");
});

it("trims trailing zeros but keeps real decimals", async () => {
  render(<PhysicalInventoryPage />);
  await screen.findAllByText("Varnish");

  // 10.000000 -> "10", 2.500000 -> "2.5"
  expect(onHandCell("Varnish")).toHaveTextContent(/^10$/);
  expect(onHandCell("Reagent")).toHaveTextContent(/^2\.5$/);
});

it("shows the total on hand in the header", async () => {
  render(<PhysicalInventoryPage />);
  expect(await screen.findByText(/16\.5 units on hand/i)).toBeInTheDocument();
});

it("filters by product name", async () => {
  render(<PhysicalInventoryPage />);
  await screen.findAllByText("Varnish");

  fireEvent.change(screen.getByPlaceholderText(/search products or shelves/i), {
    target: { value: "reagent" },
  });

  // Asked of the server once typing settles, not filtered here.
  await waitFor(() =>
    expect(screen.queryByText("Varnish")).not.toBeInTheDocument(),
  );
  expect(screen.getByText("Reagent")).toBeInTheDocument();
  expect(fetchStockQuantPage).toHaveBeenLastCalledWith(
    expect.objectContaining({ q: "reagent", page: 1 }),
  );
});

it("filters by location path", async () => {
  render(<PhysicalInventoryPage />);
  await screen.findAllByText("Varnish");

  fireEvent.change(screen.getByPlaceholderText(/search products or shelves/i), {
    target: { value: "Shelf 1" },
  });

  await waitFor(() =>
    expect(screen.queryByText("WH/Stock")).not.toBeInTheDocument(),
  );
  expect(screen.getAllByText("WH/Stock/Shelf 1")).toHaveLength(2);
});

it("pages on the server and says how far through it is", async () => {
  const many = Array.from({ length: 120 }, (_, i) =>
    quant({
      id: `m${i}`,
      product_name: `Item ${String(i).padStart(3, "0")}`,
      product_id: `p${i}`,
    }),
  );
  serveQuants(many);
  render(<PhysicalInventoryPage />);

  await screen.findByText("Item 000");
  expect(screen.getByText("1–50 of 120")).toBeInTheDocument();
  expect(screen.queryByText("Item 050")).not.toBeInTheDocument();

  fireEvent.click(screen.getByRole("button", { name: "Next page" }));

  await screen.findByText("Item 050");
  expect(screen.getByText("51–100 of 120")).toBeInTheDocument();
  expect(fetchStockQuantPage).toHaveBeenLastCalledWith(
    expect.objectContaining({ page: 2, size: 50 }),
  );
  // The header still speaks for all 120, not the page.
  expect(screen.getByText(/1200 units on hand/i)).toBeInTheDocument();
});

it("groups by product with a per-group subtotal", async () => {
  render(<PhysicalInventoryPage />);
  await screen.findAllByText("Varnish");

  fireEvent.click(screen.getByRole("button", { name: /by product/i }));

  // Varnish: 10 + 4 across two locations.
  await waitFor(() => expect(screen.getByText("14")).toBeInTheDocument());
});

it("groups by location with a per-group subtotal", async () => {
  render(<PhysicalInventoryPage />);
  await screen.findAllByText("Varnish");

  fireEvent.click(screen.getByRole("button", { name: /by shelf/i }));

  // Shelf 1 holds 4 Varnish + 2.5 Reagent.
  await waitFor(() => expect(screen.getByText("6.5")).toBeInTheDocument());
});

it("explains the empty state in terms of Track Inventory", async () => {
  serveQuants([]);
  render(<PhysicalInventoryPage />);

  expect(await screen.findByText(/no stock on hand yet/i)).toBeInTheDocument();
  expect(
    screen.getByText(/only products with track inventory switched on/i),
  ).toBeInTheDocument();
});

it("surfaces a load failure", async () => {
  serveQuants(new Error("Network down"));
  render(<PhysicalInventoryPage />);

  expect(await screen.findByText(/network down/i)).toBeInTheDocument();
});

// ── Reservations (NAP-189) ───────────────────────────────────────────────────

it("shows On Hand, Reserved and Available as three separate columns", async () => {
  serveQuants([
    quant({
      quantity: "40.000000",
      reserved_quantity: "10.000000",
      available_quantity: "30.000000",
    }),
  ]);

  render(<PhysicalInventoryPage />);
  await screen.findByText("Varnish");

  // On Hand alone was misleading the moment reservations existed: it is what
  // is physically there, not what a new delivery can take.
  expect(screen.getByText("On Hand")).toBeInTheDocument();
  expect(screen.getByText("Reserved")).toBeInTheDocument();
  expect(screen.getByText("Available")).toBeInTheDocument();

  const row = screen.getByText("Varnish").closest("tr")!;
  expect(row).toHaveTextContent("40");
  expect(row).toHaveTextContent("10");
  expect(row).toHaveTextContent("30");
});

it("still shows a zero Reserved rather than a blank", async () => {
  serveQuants([quant({})]);

  render(<PhysicalInventoryPage />);
  await screen.findByText("Varnish");

  // A blank would read as "no reservations here", which is exactly the thing
  // the column exists to stop people assuming.
  expect(cellsOf("Varnish")[3]).toHaveTextContent(/^0$/);
});

it("only mentions reserved in the summary when something is held", async () => {
  serveQuants([quant({})]);

  const { unmount } = render(<PhysicalInventoryPage />);
  await screen.findByText("Varnish");
  // The column header always says Reserved; the summary line should not,
  // because a permanent "0 reserved" is noise on a system nobody reserves on.
  expect(screen.getByText(/units on hand/i)).not.toHaveTextContent(/reserved/i);
  unmount();

  serveQuants([
    quant({
      quantity: "40.000000",
      reserved_quantity: "10.000000",
      available_quantity: "30.000000",
    }),
  ]);
  render(<PhysicalInventoryPage />);
  await screen.findByText("Varnish");
  const summary = screen.getByText(/units on hand/i);
  expect(summary).toHaveTextContent(/10 reserved/);
  expect(summary).toHaveTextContent(/30 available/);
});

// ── Scanning (NAP-190) ───────────────────────────────────────────────────────

it("seeds the search from ?q= so the global scanner can land here", async () => {
  (useSearchParams as jest.Mock).mockReturnValue(
    new URLSearchParams("q=Reagent"),
  );
  render(<PhysicalInventoryPage />);

  await screen.findByText("Reagent");
  expect(screen.queryByText("Varnish")).not.toBeInTheDocument();
  (useSearchParams as jest.Mock).mockReturnValue(new URLSearchParams());
});

it("hides the scan box until asked for it", async () => {
  render(<PhysicalInventoryPage />);
  await screen.findAllByText("Varnish");

  // A permanent scan box would take the focus on every page load, and this
  // screen is mostly read with a mouse.
  expect(screen.queryByLabelText("Scan a barcode")).not.toBeInTheDocument();

  fireEvent.click(screen.getByRole("button", { name: /^scan$/i }));
  expect(await screen.findByLabelText("Scan a barcode")).toBeInTheDocument();
});

it("filters to the scanned product and marks its rows", async () => {
  (resolveScan as jest.Mock).mockResolvedValue({
    code: "RGT",
    kind: "product",
    id: "v2",
    label: "Reagent",
    product_id: "v2",
    product_tmpl_id: "t2",
    product_name: "Reagent",
    tracking: "none",
    archived: false,
  });

  render(<PhysicalInventoryPage />);
  await screen.findAllByText("Varnish");
  fireEvent.click(screen.getByRole("button", { name: /^scan$/i }));
  const input = await screen.findByLabelText("Scan a barcode");
  fireEvent.change(input, { target: { value: "RGT" } });
  fireEvent.keyDown(input, { key: "Enter" });

  // Filtering rather than jumping: a product on four shelves has four rows and
  // picking one for the operator would be a guess.
  await waitFor(() =>
    expect(screen.queryByText("Varnish")).not.toBeInTheDocument(),
  );
  const row = screen.getByText("Reagent").closest("tr")!;
  expect(row).toHaveAttribute("data-scanned", "true");
});

it("says so when a scanned product has none on hand", async () => {
  (resolveScan as jest.Mock).mockResolvedValue({
    code: "NEW",
    kind: "product",
    id: "v9",
    label: "Nothing Yet",
    product_id: "v9",
    product_tmpl_id: "t9",
    product_name: "Nothing Yet",
    tracking: "none",
    archived: false,
  });

  render(<PhysicalInventoryPage />);
  await screen.findAllByText("Varnish");
  fireEvent.click(screen.getByRole("button", { name: /^scan$/i }));
  const input = await screen.findByLabelText("Scan a barcode");
  fireEvent.change(input, { target: { value: "NEW" } });
  fireEvent.keyDown(input, { key: "Enter" });

  // An empty table is not an answer — this is the one that sends someone to
  // Count Stock In.
  expect(await screen.findByText(/none on hand/i)).toBeInTheDocument();
});

// ── Batch column ─────────────────────────────────────────────────────────────
// One row per batch: without the batch, two rows of the same product on the
// same shelf look identical.

it("names the batch when two rows of one product share a shelf", async () => {
  serveQuants([
    quant({ id: "b1", lot_id: "lot1", lot_name: "TB-2409", lot_expiration_date: "2026-10-20" }),
    quant({ id: "b2", lot_id: "lot2", lot_name: "TB-2411", lot_expiration_date: null, quantity: "4.000000", available_quantity: "4.000000" }),
  ]);
  render(<PhysicalInventoryPage />);
  await screen.findAllByText("Varnish");

  expect(screen.getByRole("columnheader", { name: "Batch" })).toBeInTheDocument();
  expect(cellsOf("Varnish", 0)[2]).toHaveTextContent("TB-2409");
  expect(cellsOf("Varnish", 0)[2]).toHaveTextContent("exp 2026-10-20");
  expect(cellsOf("Varnish", 1)[2]).toHaveTextContent("TB-2411");
});

it("leaves the Batch column out when nothing here has a batch", async () => {
  render(<PhysicalInventoryPage />);
  await screen.findAllByText("Varnish");

  expect(screen.queryByRole("columnheader", { name: "Batch" })).not.toBeInTheDocument();
});
