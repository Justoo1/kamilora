/**
 * Product Moves — the movement history report (NAP-171).
 *
 * The screen is read-only, so what these cover is the wiring that is easy to get
 * quietly wrong: which filters reach the API, that a bare day covers the whole
 * day, that a movement with no transfer document is named rather than linked to
 * a page that does not exist, and that paging asks the server rather than
 * slicing what it already has.
 */
import { fireEvent, render, screen, waitFor, within } from "@/test-utils";
import ProductMovesPage from "@/app/(dashboard)/inventory/moves/page";

jest.mock("next/navigation", () => ({
  // The transfer form reads `picking_type_id` off the URL (NAP-214).
  // Empty here, so it falls back to the direction's first type.
  useSearchParams: jest.fn(() => new URLSearchParams()),
  usePathname: jest.fn(() => "/inventory/moves"),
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
    fetchProductMoves: jest.fn(),
    fetchStockLocations: jest.fn(),
    fetchPickingTypes: jest.fn(),
    fetchProductMovesPdf: jest.fn(),
    openPdfBlob: jest.fn(),
  };
});

import {
  fetchPickingTypes,
  fetchProductMoves,
  fetchProductMovesPdf,
  openPdfBlob,
  fetchStockLocations,
} from "@/lib/inventory";

const receiptRow = (over: Record<string, unknown> = {}) => ({
  id: "l1",
  move_id: "m1",
  date: "2026-08-17T17:20:52Z",
  reference: "WH/IN/00001",
  picking_id: "p1",
  picking_type_id: "pt1",
  picking_type_name: "Receipts",
  picking_type_code: "incoming",
  origin_kind: null,
  product_id: "v1",
  product_name: "Pipette Tip Rack 1000uL",
  product_default_code: "TIP-1000-RK",
  quantity: "100.000000",
  location_id: "loc-vendors",
  location_name: "Vendors",
  location_dest_id: "loc-input",
  location_dest_name: "WH/Input",
  location_party: null,
  location_dest_party: null,
  state: "done",
  user_id: "u1",
  user_name: "Ama Mensah",
  responsible_id: null,
  responsible_name: null,
  lot_id: null,
  ...over,
});

const adjustmentRow = (over: Record<string, unknown> = {}) =>
  receiptRow({
    id: "l2",
    move_id: "m2",
    date: "2026-08-17T17:25:27Z",
    reference: "Adjustment",
    picking_id: null,
    picking_type_id: null,
    picking_type_name: null,
    picking_type_code: null,
    origin_kind: "adjustment",
    product_name: "Amber Glass Vial 20ml",
    product_default_code: "VIAL-AMB-20",
    quantity: "2.000000",
    location_name: "WH/Stock/Shelf B",
    location_dest_name: "Inventory adjustment",
    ...over,
  });

const page = (items: unknown[], over: Record<string, unknown> = {}) => ({
  items,
  total: items.length,
  page: 1,
  size: 50,
  pages: 1,
  ...over,
});

beforeEach(() => {
  jest.clearAllMocks();
  (fetchStockLocations as jest.Mock).mockResolvedValue([
    { id: "loc-shelf-a", complete_name: "WH/Stock/Shelf A", usage: "internal" },
    { id: "loc-shelf-b", complete_name: "WH/Stock/Shelf B", usage: "internal" },
  ]);
  (fetchPickingTypes as jest.Mock).mockResolvedValue([
    { id: "pt1", name: "Receipts", code: "incoming" },
    { id: "pt2", name: "Internal Transfers", code: "internal" },
  ]);
  (fetchProductMoves as jest.Mock).mockResolvedValue(
    page([adjustmentRow(), receiptRow()]),
  );
});

/** The filter args of the most recent call. */
function lastCall() {
  const calls = (fetchProductMoves as jest.Mock).mock.calls;
  return calls[calls.length - 1][0];
}

it("lists what moved, with both ends and the quantity", async () => {
  render(<ProductMovesPage />);
  await screen.findByText("WH/IN/00001");

  const row = screen.getByText("WH/IN/00001").closest("tr") as HTMLElement;
  expect(within(row).getByText("Pipette Tip Rack 1000uL")).toBeInTheDocument();
  expect(within(row).getByText("TIP-1000-RK")).toBeInTheDocument();
  expect(within(row).getByText("Vendors")).toBeInTheDocument();
  expect(within(row).getByText("WH/Input")).toBeInTheDocument();
  // Trailing zeros trimmed — 100.000000 is not a quantity anyone writes.
  expect(within(row).getByText("100")).toBeInTheDocument();
  expect(within(row).getByText("Done")).toBeInTheDocument();
});

it("names who did it, and leaves it blank when nobody is recorded", async () => {
  // Every movement written before NAP-180 has no author. A blank is the honest
  // answer; a placeholder name would invent one.
  (fetchProductMoves as jest.Mock).mockResolvedValue(
    page([adjustmentRow({ user_id: null, user_name: null }), receiptRow()]),
  );
  render(<ProductMovesPage />);
  await screen.findByText("WH/IN/00001");

  const receipt = screen.getByText("WH/IN/00001").closest("tr") as HTMLElement;
  expect(within(receipt).getByText("Ama Mensah")).toBeInTheDocument();

  const adjustment = screen.getByText("Adjustment").closest("tr") as HTMLElement;
  expect(within(adjustment).queryByText("Ama Mensah")).not.toBeInTheDocument();
});

it("counts the movements in the header", async () => {
  render(<ProductMovesPage />);
  expect(await screen.findByText("2 movements")).toBeInTheDocument();
});

it("links a transfer's reference to its own board", async () => {
  (fetchProductMoves as jest.Mock).mockResolvedValue(
    page([
      receiptRow(),
      receiptRow({
        id: "l3",
        reference: "WH/INT/00002",
        picking_id: "p3",
        picking_type_code: "internal",
      }),
    ]),
  );

  render(<ProductMovesPage />);
  await screen.findByText("WH/IN/00001");

  expect(screen.getByText("WH/IN/00001").closest("a")).toHaveAttribute(
    "href",
    "/inventory/receipts/p1",
  );
  expect(screen.getByText("WH/INT/00002").closest("a")).toHaveAttribute(
    "href",
    "/inventory/internal-transfers/p3",
  );
});

it("names an adjustment instead of linking it nowhere", async () => {
  render(<ProductMovesPage />);
  const label = await screen.findByText("Adjustment");

  // No picking means no detail page — a link here would 404 (NAP-134).
  expect(label.closest("a")).toBeNull();
});

it("narrows to one product when its name is clicked, and says so", async () => {
  render(<ProductMovesPage />);
  await screen.findByText("WH/IN/00001");

  fireEvent.click(screen.getByText("Pipette Tip Rack 1000uL"));

  await waitFor(() =>
    expect(lastCall()).toMatchObject({ productId: "v1", page: 1 }),
  );
  // The chip is the only thing telling you the list is no longer everything.
  const chip = screen.getByTitle("Stop filtering by this product");
  expect(chip).toHaveTextContent("Pipette Tip Rack 1000uL");

  fireEvent.click(chip);
  await waitFor(() => expect(lastCall().productId).toBeUndefined());
});

it("asks for every unfinished state when you pick Open", async () => {
  render(<ProductMovesPage />);
  await screen.findByText("WH/IN/00001");

  fireEvent.click(screen.getByRole("button", { name: "Open" }));

  // in_transit joined these when two-step transfers landed (NAP-188): goods on
  // the van have left one shelf and not reached the other, so the movement is
  // emphatically not finished.
  await waitFor(() =>
    expect(lastCall().state).toEqual(["draft", "confirmed", "in_transit"]),
  );

  fireEvent.click(screen.getByRole("button", { name: "Done" }));
  await waitFor(() => expect(lastCall().state).toEqual(["done"]));

  fireEvent.click(screen.getByRole("button", { name: "All" }));
  await waitFor(() => expect(lastCall().state).toBeUndefined());
});

it("widens a bare day so that day's movements are included", async () => {
  render(<ProductMovesPage />);
  await screen.findByText("WH/IN/00001");

  fireEvent.change(screen.getByLabelText("Moved on or before"), {
    target: { value: "2026-08-19" },
  });

  await waitFor(() =>
    expect(lastCall().dateTo).toBe("2026-08-19T23:59:59.999Z"),
  );
});

it("pushes the location and operation filters to the server", async () => {
  render(<ProductMovesPage />);
  await screen.findByText("WH/IN/00001");
  // Options come from /inventory reads, so they populate for an operator too.
  // Queried inside the select: every location appears in both the From and the
  // To dropdown, so a bare getByText would be ambiguous.
  const source = screen.getByLabelText("Filter by source shelf");
  await waitFor(() =>
    expect(within(source).getByText("WH/Stock/Shelf A")).toBeInTheDocument(),
  );

  fireEvent.change(source, { target: { value: "loc-shelf-a" } });
  await waitFor(() => expect(lastCall().locationId).toBe("loc-shelf-a"));

  fireEvent.change(screen.getByLabelText("Filter by operation type"), {
    target: { value: "pt2" },
  });
  await waitFor(() => expect(lastCall().pickingTypeId).toBe("pt2"));
});

it("asks the server for the next page rather than slicing this one", async () => {
  (fetchProductMoves as jest.Mock).mockResolvedValue(
    page([receiptRow()], { total: 120, pages: 3 }),
  );

  render(<ProductMovesPage />);
  await screen.findByText("WH/IN/00001");
  expect(screen.getByText("1 / 3")).toBeInTheDocument();

  fireEvent.click(screen.getByRole("button", { name: "Next page" }));
  await waitFor(() => expect(lastCall().page).toBe(2));
});

it("says nothing has moved yet when nothing is filtered", async () => {
  (fetchProductMoves as jest.Mock).mockResolvedValue(page([]));

  render(<ProductMovesPage />);
  expect(
    await screen.findByText(/There's no product move yet/i),
  ).toBeInTheDocument();
});

it("blames the filters when they are what emptied the list", async () => {
  (fetchProductMoves as jest.Mock).mockResolvedValue(page([]));

  render(<ProductMovesPage />);
  await screen.findByText(/There's no product move yet/i);

  fireEvent.click(screen.getByRole("button", { name: "Done" }));

  expect(
    await screen.findByText("No movement matches these filters."),
  ).toBeInTheDocument();
});

it("reports a load failure", async () => {
  (fetchProductMoves as jest.Mock).mockRejectedValue(new Error("Boom"));

  render(<ProductMovesPage />);
  await waitFor(() => expect(screen.getByText("Boom")).toBeInTheDocument());
});

it("still shows the history when the filter dropdowns fail to load", async () => {
  (fetchStockLocations as jest.Mock).mockRejectedValue(new Error("nope"));
  (fetchPickingTypes as jest.Mock).mockRejectedValue(new Error("nope"));

  render(<ProductMovesPage />);
  expect(await screen.findByText("WH/IN/00001")).toBeInTheDocument();
});

/* ── Who acted, and who is answerable ────────────────────────────────────────
 *
 * Two different questions. Who acted is stamped at validate, so it is null on
 * anything not yet done — correct, but it left every draft and cancelled row
 * naming nobody at exactly the moment somebody needs chasing.
 */

it("names the responsible person on a transfer nobody has actioned", async () => {
  (fetchProductMoves as jest.Mock).mockResolvedValue(
    page([
      receiptRow({
        state: "draft",
        user_id: null,
        user_name: null,
        responsible_id: "u2",
        responsible_name: "Nii Nartey",
      }),
    ]),
  );
  render(<ProductMovesPage />);

  const row = (await screen.findByText("WH/IN/00001")).closest("tr") as HTMLElement;
  expect(within(row).getByText(/Nii Nartey/)).toBeInTheDocument();
});

it("asks one question the column can answer at every stage", async () => {
  (fetchProductMoves as jest.Mock).mockResolvedValue(
    page([receiptRow({ state: "cancel", responsible_name: "Nii Nartey" })]),
  );
  render(<ProductMovesPage />);
  await screen.findByText("WH/IN/00001");

  /* "Done by" was only ever true on a done row — on a cancelled one, any name
     under it claims somebody did something they did not. */
  expect(screen.getByRole("columnheader", { name: /responsible/i })).toBeInTheDocument();
  expect(
    screen.queryByRole("columnheader", { name: /done by/i }),
  ).not.toBeInTheDocument();
});

it("names the assignee even on a row somebody else validated", async () => {
  (fetchProductMoves as jest.Mock).mockResolvedValue(
    page([receiptRow({ responsible_name: "Nii Nartey" })]),
  );
  render(<ProductMovesPage />);

  /* Two different people can be involved. The column asks who ANSWERS for the
     row, and that is the assignee whether or not somebody else pressed
     Validate. */
  const row = (await screen.findByText("WH/IN/00001")).closest("tr") as HTMLElement;
  expect(within(row).getByText("Nii Nartey")).toBeInTheDocument();
  expect(within(row).queryByText("Ama Mensah")).not.toBeInTheDocument();
});

it("falls back to whoever acted when there is no transfer to assign", async () => {
  /* An adjustment has no document, so nobody was assigned it — the person who
     made it is the person who answers for it. */
  (fetchProductMoves as jest.Mock).mockResolvedValue(
    page([adjustmentRow({ responsible_name: null, user_name: "Ama Mensah" })]),
  );
  render(<ProductMovesPage />);

  const row = (await screen.findByText("Adjustment")).closest("tr") as HTMLElement;
  expect(within(row).getByText("Ama Mensah")).toBeInTheDocument();
});

it("is blank only when neither was ever captured", async () => {
  (fetchProductMoves as jest.Mock).mockResolvedValue(
    page([adjustmentRow({ responsible_name: null, user_name: null })]),
  );
  render(<ProductMovesPage />);

  const row = (await screen.findByText("Adjustment")).closest("tr") as HTMLElement;
  expect(within(row).getByText("—")).toBeInTheDocument();
});

// ── Who each end is ──────────────────────────────────────────────────────────

it("leads with the vendor's name, the location underneath", async () => {
  (fetchProductMoves as jest.Mock).mockResolvedValue(
    page([receiptRow({ location_party: "BioSupply Co." })]),
  );
  render(<ProductMovesPage />);
  const row = (await screen.findByText("WH/IN/00001")).closest("tr") as HTMLElement;

  const name = within(row).getByText("BioSupply Co.");
  // Same cell as the location label, so the kind of end is still said.
  expect(name.parentElement).toHaveTextContent("BioSupply Co.Vendors");
  // Our own shelf has nobody to name and reads as before.
  expect(within(row).getByText("WH/Input")).toBeInTheDocument();
});

it("names the customer on the receiving end of a delivery", async () => {
  (fetchProductMoves as jest.Mock).mockResolvedValue(
    page([
      receiptRow({
        reference: "WH/OUT/00001",
        picking_type_code: "outgoing",
        location_name: "WH/Stock",
        location_dest_name: "Customers",
        location_dest_party: "Northfield Clinic",
      }),
    ]),
  );
  render(<ProductMovesPage />);
  const row = (await screen.findByText("WH/OUT/00001")).closest("tr") as HTMLElement;

  expect(within(row).getByText("Northfield Clinic")).toBeInTheDocument();
  expect(within(row).getByText("Customers")).toBeInTheDocument();
});

// ── Print is what is on screen ────────────────────────────────────────────────

it("prints with the filters the list is showing, not the whole history", async () => {
  /* Print used to be called with no arguments at all, so narrowing the report
     to one shelf and pressing Print produced every movement ever made. */
  (fetchProductMovesPdf as jest.Mock).mockResolvedValue(new Blob(["%PDF"]));
  render(<ProductMovesPage />);
  await screen.findByText("Pipette Tip Rack 1000uL");

  fireEvent.click(screen.getByRole("button", { name: "Done" }));
  fireEvent.change(screen.getByLabelText(/filter by source shelf/i), {
    target: { value: "loc-shelf-b" },
  });
  fireEvent.change(screen.getByLabelText(/search product moves/i), {
    target: { value: "vial" },
  });
  await waitFor(() => expect(lastCall().q).toBe("vial"));

  fireEvent.click(screen.getByRole("button", { name: /print/i }));

  await waitFor(() =>
    expect(fetchProductMovesPdf).toHaveBeenCalledWith(
      expect.objectContaining({
        q: "vial",
        locationId: "loc-shelf-b",
        state: ["done"],
      }),
    ),
  );
  // Every page, not the one on screen.
  const printed = (fetchProductMovesPdf as jest.Mock).mock.calls[0][0];
  expect(printed).not.toHaveProperty("page");
  expect(openPdfBlob).toHaveBeenCalled();
});

it("leads back to Reporting and Inventory from its breadcrumb", async () => {
  /* The case that was reported: "Reporting" sat above Product Moves looking
     like a link and went nowhere, on a screen with no back button. */
  render(<ProductMovesPage />);
  await screen.findByText("WH/IN/00001");

  const trail = within(screen.getByRole("navigation", { name: "Breadcrumb" }));
  expect(trail.getByRole("link", { name: "Reporting" })).toHaveAttribute("href", "/inventory/reports");
  expect(trail.getByRole("link", { name: "Inventory" })).toHaveAttribute("href", "/inventory");
});
