import { render, screen, fireEvent, waitFor, within } from "@/test-utils";
import { TransferDetailContent } from "@/app/(dashboard)/inventory/components/TransferDetailContent";

jest.mock("next/navigation", () => ({
  // The transfer form reads `picking_type_id` off the URL (NAP-214).
  // Empty here, so it falls back to the direction's first type.
  useSearchParams: jest.fn(() => new URLSearchParams()),
  usePathname: jest.fn(() => "/inventory/deliveries/p1"),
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

jest.mock("@/lib/sop-tracker", () => {
  const actual = jest.requireActual("@/lib/sop-tracker");
  return { ...actual, listAllUsers: jest.fn() };
});

jest.mock("@/lib/inventory", () => {
  const actual = jest.requireActual("@/lib/inventory");
  return {
    ...actual,
    fetchTransfer: jest.fn(),
    fetchStockLocations: jest.fn(),
    updateMoveLine: jest.fn(),
    updateTransfer: jest.fn(),
    validateTransfer: jest.fn(),
    announceStockAlerts: jest.fn(),
    confirmDelivery: jest.fn(),
    checkDeliveryAvailability: jest.fn(),
    unreserveDelivery: jest.fn(),
  };
});

import {
  announceStockAlerts,
  checkDeliveryAvailability,
  confirmDelivery,
  fetchStockLocations,
  fetchTransfer,
  unreserveDelivery,
  updateMoveLine,
  updateTransfer,
  validateTransfer,
} from "@/lib/inventory";

import { listAllUsers } from "@/lib/sop-tracker";

const USERS = [
  { id: "u1", full_name: "Full Access", email: "full@kamilorademo.com" },
  { id: "u2", full_name: "Ops Operator", email: "ops@kamilorademo.com" },
];

const LOCATIONS = [
  { id: "l1", name: "Stock", complete_name: "WH/Stock", usage: "internal" },
  { id: "l2", name: "Shelf 1", complete_name: "WH/Stock/Shelf 1", usage: "internal" },
];

const delivery = (over: Record<string, unknown> = {}) => ({
  id: "p1",
  name: "WH/OUT/00001",
  origin: "SO-9",
  partner_id: null,
  partner_name: "Acme",
  user_id: "u1",
  user_name: "Full Access",
  picking_type_code: "outgoing",
  state: "draft",
  scheduled_date: null,
  date_done: null,
  // Out of our shelf, into the shared Customers endpoint.
  location_id: "l1",
  location_name: "WH/Stock",
  location_dest_id: "c1",
  location_dest_name: "Customers",
  picking_type_id: "pt2",
  backorder_id: null,
  backorder_name: null,
  return_of_id: null,
  return_of_name: null,
  returned_by: [],
  move_count: 1,
  moves: [
    {
      id: "m1",
      product_id: "v1",
      product_name: "Varnish",
      product_default_code: "VRN",
      product_tmpl_id: "t1",
      product_uom_qty: "5.000000",
      quantity_done: "5.000000",
      location_id: "l1",
      location_dest_id: "c1",
      state: "draft",
      is_tracked: true,
      move_lines: [
        {
          id: "ml1",
          move_id: "m1",
          product_id: "v1",
          product_name: "Varnish",
          qty_done: "5.000000",
          /* Mirrors `StockMoveLineResponse`. Worth stating because this fixture
             once ran ahead of the API: the Reserved column shipped reading
             `line.reserved_qty`, the tests passed on a fixture that supplied
             it, and the response builder never filled it — so every real
             delivery drew a dash while the suite stayed green. A fixture is a
             claim about the contract, not proof of it (NAP-203). */
          reserved_qty: "0.000000",
          location_id: "l1",
          location_name: "WH/Stock",
          location_dest_id: "c1",
          location_dest_name: "Customers",
          lot_id: null,
        },
      ],
    },
  ],
  ...over,
});

const renderDelivery = () =>
  render(<TransferDetailContent transferId="p1" kind="deliveries" />);

beforeEach(() => {
  jest.clearAllMocks();
  (fetchTransfer as jest.Mock).mockResolvedValue(delivery());
  (fetchStockLocations as jest.Mock).mockResolvedValue(LOCATIONS);
  (listAllUsers as jest.Mock).mockResolvedValue(USERS);
});

/** Render and wait until the fields are live.
 *
 *  A **draft** opens editable — it is an unfinished form and the fields exist
 *  to be filled. Anything already confirmed opens read-only, because editing it
 *  moves reservations. The fixture here is a draft, so this waits rather than
 *  clicking: edit mode arrives in an effect, and a click aimed at an Edit
 *  button that has already become "Done Editing" turns the mode back off. */
const renderAndEdit = async () => {
  renderDelivery();
  await screen.findByRole("heading", { name: "WH/OUT/00001" });
  await screen.findByRole("button", { name: /done editing/i });
};

it("loads from the deliveries endpoint, not receipts", async () => {
  renderDelivery();
  await screen.findByRole("heading", { name: "WH/OUT/00001" });

  expect(fetchTransfer).toHaveBeenCalledWith("deliveries", "p1");
});

it("labels a customer delivery's quantity column for delivering, not receiving", async () => {
  renderDelivery();
  await screen.findByRole("heading", { name: "WH/OUT/00001" });

  // Direction still decides the word; tense decides the form (NAP-204).
  expect(screen.getByText("To Deliver")).toBeInTheDocument();
  expect(screen.queryByText(/receive/i)).not.toBeInTheDocument();
});

it("says To Deliver while the goods are still on the shelf", async () => {
  /* It read "Shipped" from the moment a delivery was created, so a Ready
     delivery holding 100 announced 100 shipped — of goods that had not moved.
     The figure is what *will* go until validation writes it. */
  (fetchTransfer as jest.Mock).mockResolvedValue(
    delivery({ state: "confirmed" }),
  );
  renderDelivery();
  await screen.findByRole("heading", { name: "WH/OUT/00001" });

  expect(screen.getByText("To Deliver")).toBeInTheDocument();
  expect(screen.queryByText("Delivered")).not.toBeInTheDocument();
});

it("says Delivered once it has been", async () => {
  (fetchTransfer as jest.Mock).mockResolvedValue(delivery({ state: "done" }));
  renderDelivery();
  await screen.findByRole("heading", { name: "WH/OUT/00001" });

  expect(screen.getByText("Delivered")).toBeInTheDocument();
  expect(screen.queryByText("To Deliver")).not.toBeInTheDocument();
});

/** The fixture's one line, attributed to a study — how an issue looks. */
const forStudy = (over: Record<string, unknown> = {}) =>
  delivery({
    partner_name: null,
    moves: [{ ...delivery().moves[0], study_id: "s1", study_label: "ATS-2026-014" }],
    ...over,
  });

it("says To Issue, then Issued, for stock going to a study", async () => {
  /* A study uses the goods up; nothing is shipped or delivered anywhere. */
  (fetchTransfer as jest.Mock).mockResolvedValue(forStudy({ state: "confirmed" }));
  const { unmount } = renderDelivery();
  await screen.findByRole("heading", { name: "WH/OUT/00001" });
  expect(screen.getByText("To Issue")).toBeInTheDocument();
  expect(screen.queryByText("To Deliver")).not.toBeInTheDocument();
  unmount();

  (fetchTransfer as jest.Mock).mockResolvedValue(forStudy({ state: "done" }));
  renderDelivery();
  await screen.findByRole("heading", { name: "WH/OUT/00001" });
  expect(screen.getByText("Issued")).toBeInTheDocument();
});

it("words a return to the vendor as sending back, down to the prompt", async () => {
  const back = delivery({
    state: "confirmed",
    return_of_id: "r1",
    return_of_name: "WH/IN/00001",
    partner_name: "Summit Lab Supplies",
  });
  (fetchTransfer as jest.Mock).mockResolvedValue(back);
  (validateTransfer as jest.Mock).mockResolvedValue({
    status: "backorder_required",
    picking: back,
    backorder: null,
    shortfall: [
      {
        product_id: "v1",
        product_name: "Varnish",
        demand: "5.000000",
        done: "4.000000",
        missing: "1.000000",
      },
    ],
  });

  renderDelivery();
  await screen.findByRole("heading", { name: "WH/OUT/00001" });
  expect(screen.getAllByText("To Send Back").length).toBeGreaterThan(0);

  fireEvent.click(screen.getByRole("button", { name: /^validate$/i }));
  expect(await screen.findByText("Send back less than ordered?")).toBeInTheDocument();
  expect(
    screen.getByRole("button", { name: /send back 4, backorder 1/i }),
  ).toBeInTheDocument();
  expect(screen.getByRole("button", { name: /don't send back yet/i })).toBeInTheDocument();
});

it("edits the SOURCE shelf, because that's the end that is ours", async () => {
  (updateMoveLine as jest.Mock).mockResolvedValue(delivery());

  await renderAndEdit();

  const select = screen.getByLabelText(/picked from shelf for varnish/i);
  expect(select).toHaveValue("l1");

  fireEvent.change(select, { target: { value: "l2" } });

  await waitFor(() =>
    expect(updateMoveLine).toHaveBeenCalledWith("deliveries", "p1", "ml1", {
      location_id: "l2",
    }),
  );
});

it("saves an edited quantity to deliver", async () => {
  (updateMoveLine as jest.Mock).mockResolvedValue(delivery());

  await renderAndEdit();

  const input = screen.getByLabelText(/to deliver quantity for varnish/i);
  fireEvent.change(input, { target: { value: "4" } });
  fireEvent.blur(input);

  await waitFor(() =>
    expect(updateMoveLine).toHaveBeenCalledWith("deliveries", "p1", "ml1", {
      qty_done: "4",
    }),
  );
});

it("validates through the deliveries endpoint", async () => {
  (validateTransfer as jest.Mock).mockResolvedValue({
    status: "done",
    picking: delivery({ state: "done" }),
    backorder: null,
    shortfall: [],
  });

  renderDelivery();
  await screen.findByRole("heading", { name: "WH/OUT/00001" });
  fireEvent.click(screen.getByRole("button", { name: /validate/i }));

  await waitFor(() =>
    expect(validateTransfer).toHaveBeenCalledWith("deliveries", "p1", undefined),
  );
  expect(
    await screen.findByText(/stock has left the warehouse/i),
  ).toBeInTheDocument();
  // Stock left the shelf: ask whether it is now running low (2026-10-20).
  expect(announceStockAlerts).toHaveBeenCalledWith(["v1"]);
});

it("raises the same backorder prompt when short", async () => {
  (validateTransfer as jest.Mock).mockResolvedValue({
    status: "backorder_required",
    picking: delivery(),
    backorder: null,
    shortfall: [
      {
        product_id: "v1",
        product_name: "Varnish",
        demand: "5.000000",
        done: "4.000000",
        missing: "1.000000",
      },
    ],
  });

  renderDelivery();
  await screen.findByRole("heading", { name: "WH/OUT/00001" });
  fireEvent.click(screen.getByRole("button", { name: /validate/i }));

  // Titled for the decision being made, not for the footnote: the operator is
  // answering "finish with less than was ordered?", and the backorder is only
  // what happens to the difference (NAP-200).
  expect(await screen.findByText("Deliver less than ordered?")).toBeInTheDocument();
  // The prompt's column follows the direction, and the tense of the grid behind
  // it — nothing has shipped at the moment it is asking.
  expect(screen.getAllByText("To Deliver").length).toBeGreaterThan(0);
});

it("surfaces the not-enough-stock guard", async () => {
  (validateTransfer as jest.Mock).mockRejectedValue(
    new Error(
      "Only 3 of Varnish on hand at WH/Stock, but 5 is going out. " +
        "Adjust the counted quantity first if more really went out.",
    ),
  );

  renderDelivery();
  await screen.findByRole("heading", { name: "WH/OUT/00001" });
  fireEvent.click(screen.getByRole("button", { name: /validate/i }));

  expect(await screen.findByText(/on hand at WH\/Stock/i)).toBeInTheDocument();
});

it("locks a validated delivery down", async () => {
  (fetchTransfer as jest.Mock).mockResolvedValue(
    delivery({ state: "done", date_done: "2026-08-07T10:00:00Z" }),
  );

  renderDelivery();
  await screen.findByRole("heading", { name: "WH/OUT/00001" });

  expect(
    screen.queryByRole("button", { name: /validate/i }),
  ).not.toBeInTheDocument();
  expect(
    screen.queryByLabelText(/to deliver quantity for varnish/i),
  ).not.toBeInTheDocument();
  // Not even the way in: a done transfer's stock has already moved.
  expect(
    screen.queryByRole("button", { name: /^edit$/i }),
  ).not.toBeInTheDocument();
});

// ── Read-only by default, with an explicit way in ────────────────────────────

it("opens read-only, with no editable control on the record", async () => {
  renderDelivery();
  await screen.findByRole("heading", { name: "WH/OUT/00001" });

  // A draft anyone may change is still not a form until they say so.
  expect(screen.getByRole("button", { name: /^edit$/i })).toBeInTheDocument();
  expect(
    screen.queryByLabelText(/to deliver quantity for varnish/i),
  ).not.toBeInTheDocument();
  expect(screen.queryByLabelText(/picked from shelf for varnish/i)).not.toBeInTheDocument();
  expect(screen.queryByLabelText("Source Document")).not.toBeInTheDocument();
});

it("turns the record into a form only after Edit is pressed", async () => {
  await renderAndEdit();

  expect(screen.getByLabelText(/to deliver quantity for varnish/i)).toBeInTheDocument();
  expect(screen.getByLabelText("Source Document")).toBeInTheDocument();
  expect(screen.getByLabelText("Pick From")).toBeInTheDocument();
});

it("goes back to read-only when Done Editing is pressed", async () => {
  await renderAndEdit();
  fireEvent.click(screen.getByRole("button", { name: /done editing/i }));

  await waitFor(() =>
    expect(screen.queryByLabelText("Source Document")).not.toBeInTheDocument(),
  );
  expect(screen.getByRole("button", { name: /^edit$/i })).toBeInTheDocument();
});

// ── The whole record, not just the counterparty ──────────────────────────────

it("shows the full record, not only the customer", async () => {
  (fetchTransfer as jest.Mock).mockResolvedValue(
    delivery({ scheduled_date: "2026-08-20T00:00:00Z" }),
  );

  renderDelivery();
  await screen.findByRole("heading", { name: "WH/OUT/00001" });

  for (const label of [
    "Reference",
    "Customer",
    "Pick From",
    "Destination",
    "Scheduled Date",
    "Effective Date",
    "Source Document",
  ]) {
    expect(screen.getByText(label)).toBeInTheDocument();
  }

  expect(screen.getByText("Acme")).toBeInTheDocument();
  expect(screen.getByText("SO-9")).toBeInTheDocument();
  expect(screen.getByText("Customers")).toBeInTheDocument();
  // Still open, so there is no effective date to show yet.
  expect(screen.getByText("Not yet validated")).toBeInTheDocument();
});

it("stamps the effective date once validated", async () => {
  (fetchTransfer as jest.Mock).mockResolvedValue(
    delivery({ state: "done", date_done: "2026-08-07T10:00:00Z" }),
  );

  renderDelivery();
  await screen.findByRole("heading", { name: "WH/OUT/00001" });

  expect(screen.queryByText("Not yet validated")).not.toBeInTheDocument();
  expect(
    screen.getByText(new Date("2026-08-07T10:00:00Z").toLocaleDateString()),
  ).toBeInTheDocument();
});

it("saves a header field through the transfer endpoint", async () => {
  (updateTransfer as jest.Mock).mockResolvedValue(delivery({ origin: "SO-42" }));

  await renderAndEdit();

  const origin = screen.getByLabelText("Source Document");
  fireEvent.change(origin, { target: { value: "SO-42" } });
  fireEvent.blur(origin);

  await waitFor(() =>
    expect(updateTransfer).toHaveBeenCalledWith("deliveries", "p1", {
      origin: "SO-42",
    }),
  );
});

// ── Additional Info tab ──────────────────────────────────────────────────────

it("carries Responsible on an Additional Info tab", async () => {
  renderDelivery();
  await screen.findByRole("heading", { name: "WH/OUT/00001" });

  // Operations is the tab you land on — the work, not the paperwork.
  expect(screen.getByText("Varnish")).toBeInTheDocument();

  fireEvent.click(screen.getByRole("tab", { name: "Additional Info" }));

  expect(screen.getByText("Responsible")).toBeInTheDocument();
  expect(screen.getByText("Full Access")).toBeInTheDocument();
});

it("lists people under their own names in the Responsible picker", async () => {
  await renderAndEdit();
  fireEvent.click(screen.getByRole("tab", { name: "Additional Info" }));

  const select = (await screen.findByLabelText(
    "Responsible",
  )) as HTMLSelectElement;
  // u1 is the signed-in user in this suite's auth mock, and is shown exactly as
  // everyone else is — the selection is what says it defaults to them.
  expect(Array.from(select.options).map((o) => o.text)).toEqual([
    "— Nobody —",
    "Full Access",
    "Ops Operator",
  ]);
  expect(select).toHaveValue("u1");
});

it("says Nobody, honestly, when the transfer has no Responsible", async () => {
  /* The state a backorder used to land in: created server-side without a
     Responsible. The read view must not imply somebody is on the hook.

     Confirmed rather than draft, because this is about the *read* view — a
     draft opens editable and shows a picker, where an empty value is a prompt
     rather than a claim. */
  (fetchTransfer as jest.Mock).mockResolvedValue(
    delivery({ state: "confirmed", user_id: null, user_name: null }),
  );

  renderDelivery();
  await screen.findByRole("heading", { name: "WH/OUT/00001" });
  fireEvent.click(screen.getByRole("tab", { name: "Additional Info" }));

  expect(screen.getByText("Nobody")).toBeInTheDocument();
});

it("reassigns Responsible from the picker", async () => {
  (updateTransfer as jest.Mock).mockResolvedValue(delivery({ user_id: "u2" }));

  await renderAndEdit();
  fireEvent.click(screen.getByRole("tab", { name: "Additional Info" }));

  const select = await screen.findByLabelText("Responsible");
  expect(select).toHaveValue("u1");

  fireEvent.change(select, { target: { value: "u2" } });

  await waitFor(() =>
    expect(updateTransfer).toHaveBeenCalledWith("deliveries", "p1", {
      user_id: "u2",
    }),
  );
});

// ── Reservations (NAP-189) ───────────────────────────────────────────────────

const held = (over: Record<string, unknown> = {}) => ({
  picking: delivery({ state: "confirmed" }),
  shortfall: [],
  fully_reserved: true,
  ...over,
});

it("offers Confirm on a draft delivery, and holds the stock with it", async () => {
  (confirmDelivery as jest.Mock).mockResolvedValue(held());

  renderDelivery();
  await screen.findByRole("heading", { name: "WH/OUT/00001" });
  fireEvent.click(screen.getByRole("button", { name: /^confirm$/i }));

  await waitFor(() => expect(confirmDelivery).toHaveBeenCalledWith("p1"));
  expect(await screen.findByText(/the stock is held/i)).toBeInTheDocument();
});

it("swaps Confirm for Check availability and Release once confirmed", async () => {
  (fetchTransfer as jest.Mock).mockResolvedValue(
    delivery({ state: "confirmed" }),
  );

  renderDelivery();
  await screen.findByRole("heading", { name: "WH/OUT/00001" });

  expect(
    screen.getByRole("button", { name: /check availability/i }),
  ).toBeInTheDocument();
  expect(screen.getByRole("button", { name: /release/i })).toBeInTheDocument();
  // Offering Confirm again would suggest a second hold is possible.
  expect(
    screen.queryByRole("button", { name: /^confirm$/i }),
  ).not.toBeInTheDocument();
});

it("names what could not be held instead of only saying it failed", async () => {
  (confirmDelivery as jest.Mock).mockResolvedValue(
    held({
      fully_reserved: false,
      shortfall: [
        {
          product_id: "v1",
          product_name: "Varnish",
          wanted: "5.000000",
          reserved: "2.000000",
          short_by: "3.000000",
          location_name: "WH/Stock",
        },
      ],
    }),
  );

  renderDelivery();
  await screen.findByRole("heading", { name: "WH/OUT/00001" });
  fireEvent.click(screen.getByRole("button", { name: /^confirm$/i }));

  expect(
    await screen.findByText(/not everything could be held/i),
  ).toBeInTheDocument();
  // The whole point of the notice is naming the product and the gap — a bare
  // "could not reserve everything" leaves the operator with nothing to chase.
  const notice = screen.getByRole("list");
  expect(notice).toHaveTextContent(/Varnish/);
  expect(notice).toHaveTextContent(/held 2/);
  expect(notice).toHaveTextContent(/short 3/);
  expect(notice).toHaveTextContent(/WH\/Stock/);
});

it("clears a stale shortfall once everything is held", async () => {
  (confirmDelivery as jest.Mock).mockResolvedValue(
    held({
      fully_reserved: false,
      shortfall: [
        {
          product_id: "v1",
          product_name: "Varnish",
          wanted: "5.000000",
          reserved: "2.000000",
          short_by: "3.000000",
          location_name: "WH/Stock",
        },
      ],
    }),
  );
  (checkDeliveryAvailability as jest.Mock).mockResolvedValue(held());

  renderDelivery();
  await screen.findByRole("heading", { name: "WH/OUT/00001" });
  fireEvent.click(screen.getByRole("button", { name: /^confirm$/i }));
  await screen.findByText(/not everything could be held/i);

  fireEvent.click(screen.getByRole("button", { name: /check availability/i }));

  // Leaving it on screen would say the opposite of what just happened.
  await waitFor(() =>
    expect(
      screen.queryByText(/not everything could be held/i),
    ).not.toBeInTheDocument(),
  );
});

it("releases without cancelling", async () => {
  (fetchTransfer as jest.Mock).mockResolvedValue(
    delivery({ state: "confirmed" }),
  );
  (unreserveDelivery as jest.Mock).mockResolvedValue(delivery());

  renderDelivery();
  await screen.findByRole("heading", { name: "WH/OUT/00001" });
  fireEvent.click(screen.getByRole("button", { name: /release/i }));

  await waitFor(() => expect(unreserveDelivery).toHaveBeenCalledWith("p1"));
  expect(await screen.findByText(/back to draft/i)).toBeInTheDocument();
});

it("never offers Confirm on a validated delivery", async () => {
  (fetchTransfer as jest.Mock).mockResolvedValue(delivery({ state: "done" }));

  renderDelivery();
  await screen.findByRole("heading", { name: "WH/OUT/00001" });

  expect(
    screen.queryByRole("button", { name: /^confirm$/i }),
  ).not.toBeInTheDocument();
  expect(
    screen.queryByRole("button", { name: /check availability/i }),
  ).not.toBeInTheDocument();
});


// ── What this delivery is holding (NAP-196) ───────────────────────────────────

it("shows what each line is holding once confirmed", async () => {
  /* `reserved_qty` had been on the response since reservations shipped and was
     never rendered. The screen could show a shortfall — what could *not* be
     held — but never a hold, so a delivery sitting on 100 units showed nothing
     at all and the operator had to leave for Inventory Adjustments to find out. */
  (fetchTransfer as jest.Mock).mockResolvedValue(
    delivery({
      state: "confirmed",
      moves: [
        {
          ...delivery().moves[0],
          move_lines: [
            { ...delivery().moves[0].move_lines[0], reserved_qty: "5.000000" },
          ],
        },
      ],
    }),
  );
  renderDelivery();
  await screen.findByRole("heading", { name: "WH/OUT/00001" });

  const table = screen.getByRole("table");
  expect(within(table).getByText("Reserved")).toBeInTheDocument();
  // The line's own figure, not the document's total — a delivery split across
  // batches holds a different amount on each.
  expect(within(table).getAllByText("5").length).toBeGreaterThan(0);
});

it("marks a confirmed line that is holding nothing", async () => {
  /* Zero and blank are different, and this is the case worth noticing: the
     delivery is confirmed, so it should be holding — a dash with a reason
     beats an empty cell that reads as a column which failed to load. */
  (fetchTransfer as jest.Mock).mockResolvedValue(
    delivery({ state: "confirmed" }),
  );
  renderDelivery();
  await screen.findByRole("heading", { name: "WH/OUT/00001" });

  const table = screen.getByRole("table");
  expect(
    within(table).getByTitle(/nothing held for this line/i),
  ).toBeInTheDocument();
});

it("says a draft holds nothing yet, rather than nothing at all", async () => {
  renderDelivery();
  await screen.findByRole("heading", { name: "WH/OUT/00001" });

  const table = screen.getByRole("table");
  expect(
    within(table).getByTitle(/nothing is held until the delivery is confirmed/i),
  ).toBeInTheDocument();
});

it("carries no Reserved column on a receipt", async () => {
  // Only a delivery reserves. A receipt has nothing to hold yet, and an empty
  // column on every one would be noise.
  (fetchTransfer as jest.Mock).mockResolvedValue(
    delivery({ picking_type_code: "incoming", name: "WH/IN/00001" }),
  );
  render(<TransferDetailContent transferId="p1" kind="receipts" />);
  await screen.findByRole("heading", { name: "WH/IN/00001" });

  expect(
    within(screen.getByRole("table")).queryByText("Reserved"),
  ).not.toBeInTheDocument();
});

// ── What confirming shows, and how it reads (NAP-197) ─────────────────────────

/** A confirm that could only hold 40 of the 60 asked for, with the line already
 *  clamped to what it got — which is what the server sends back. */
const shortHold = () =>
  held({
    picking: delivery({
      state: "confirmed",
      moves: [
        {
          ...delivery().moves[0],
          product_uom_qty: "60.000000",
          move_lines: [
            {
              ...delivery().moves[0].move_lines[0],
              qty_done: "40.000000",
              reserved_qty: "40.000000",
            },
          ],
        },
      ],
    }),
    shortfall: [
      {
        product_id: "v1",
        product_name: "Varnish",
        wanted: "60.000000",
        reserved: "40.000000",
        short_by: "20.000000",
        location_name: "WH/Stock",
      },
    ],
    fully_reserved: false,
  });

it("updates the line to what was actually held, without a remount", async () => {
  /* The bug: these inputs are uncontrolled, so `defaultValue` is read once when
     they mount and React never touches the DOM value again. Confirming clamps
     the line from 60 to the 40 it could hold, and the box went on saying 60
     until something unmounted it — switching tabs and back appeared to "fix"
     it, which is how this was found. */
  (fetchTransfer as jest.Mock).mockResolvedValue(
    delivery({ moves: [{ ...delivery().moves[0], product_uom_qty: "60.000000" }] }),
  );
  (confirmDelivery as jest.Mock).mockResolvedValue(shortHold());

  renderDelivery();
  await screen.findByRole("heading", { name: "WH/OUT/00001" });
  fireEvent.click(screen.getByRole("button", { name: /^confirm$/i }));
  await waitFor(() => expect(confirmDelivery).toHaveBeenCalled());

  // No tab switch, no reload — the figure on screen has to be the one the
  // server just returned.
  await waitFor(() =>
    expect(screen.getByLabelText(/to deliver quantity for varnish/i)).toHaveValue(40),
  );
});

it("counts units, not fractions of one", async () => {
  /* `held 40.000000 of 60.000000, short 20.000000` reads like a rounding error
     rather than a shortage. These are vials. */
  (confirmDelivery as jest.Mock).mockResolvedValue(shortHold());

  renderDelivery();
  await screen.findByRole("heading", { name: "WH/OUT/00001" });
  fireEvent.click(screen.getByRole("button", { name: /^confirm$/i }));

  const banner = await screen.findByText(/held 40 of 60, short 20/i);
  expect(banner).toBeInTheDocument();
  expect(screen.queryByText(/40\.000000/)).not.toBeInTheDocument();
});

// ── The backorder prompt has a way out (NAP-200) ──────────────────────────────

const promptShortfall = () =>
  (validateTransfer as jest.Mock).mockResolvedValue({
    status: "backorder_required",
    picking: null,
    backorder: null,
    shortfall: [
      {
        product_id: "v1",
        product_name: "Varnish",
        demand: "60.000000",
        done: "40.000000",
        missing: "20.000000",
      },
    ],
  });

const openPrompt = async () => {
  (fetchTransfer as jest.Mock).mockResolvedValue(
    delivery({ state: "confirmed" }),
  );
  promptShortfall();
  renderDelivery();
  await screen.findByRole("heading", { name: "WH/OUT/00001" });
  fireEvent.click(screen.getByRole("button", { name: /^validate$/i }));
  await screen.findByRole("button", { name: /deliver 40, backorder 20/i });
};

it("offers a way out that changes nothing", async () => {
  /* Every button here used to commit. Validating is irreversible — only a
     return undoes it — and the sole escape was Escape, which nothing mentioned.
     A prompt whose every visible answer is destructive is a trap. */
  await openPrompt();

  /* Not labelled "Cancel" on purpose — the page behind the prompt has one of
     those, and it cancels the whole transfer. */
  fireEvent.click(screen.getByRole("button", { name: /don't deliver yet/i }));
  expect(screen.queryByRole("button", { name: /^cancel$/i })).toBeInTheDocument();

  await waitFor(() =>
    expect(
      screen.queryByRole("button", { name: /deliver 40, backorder 20/i }),
    ).not.toBeInTheDocument(),
  );
  // Called once, by the press that raised the prompt — and not again.
  expect(validateTransfer).toHaveBeenCalledTimes(1);
});

it("names the consequence rather than the mechanism", async () => {
  /* "No Backorder" read as "no, do not do this" and meant "ship it and write
     the rest off" — so the most likely misclick was the one that silently
     cancelled what was still owed. */
  await openPrompt();

  expect(
    screen.getByRole("button", { name: /deliver 40, cancel 20/i }),
  ).toBeInTheDocument();
  expect(
    screen.queryByRole("button", { name: /^no backorder$/i }),
  ).not.toBeInTheDocument();
});

it("asks the question the operator is actually answering", async () => {
  // The decision is whether to finish with less than was ordered. The backorder
  // is only what happens to the difference.
  await openPrompt();

  expect(screen.getByText(/deliver less than ordered\?/i)).toBeInTheDocument();
});

it("still delivers and keeps the rest when that is chosen", async () => {
  await openPrompt();
  (validateTransfer as jest.Mock).mockResolvedValue({
    status: "done",
    picking: delivery({ state: "done" }),
    backorder: { id: "p9", name: "WH/OUT/00002", state: "draft" },
    shortfall: [],
  });

  fireEvent.click(
    screen.getByRole("button", { name: /deliver 40, backorder 20/i }),
  );

  await waitFor(() =>
    expect(validateTransfer).toHaveBeenLastCalledWith("deliveries", "p1", true),
  );
});

it("still delivers and cancels the rest when that is chosen", async () => {
  await openPrompt();
  (validateTransfer as jest.Mock).mockResolvedValue({
    status: "done",
    picking: delivery({ state: "done" }),
    backorder: null,
    shortfall: [],
  });

  fireEvent.click(
    screen.getByRole("button", { name: /deliver 40, cancel 20/i }),
  );

  await waitFor(() =>
    expect(validateTransfer).toHaveBeenLastCalledWith("deliveries", "p1", false),
  );
});

// ── An issue to a study or a room (NAP-213) ──────────────────────────────────

/** The fixture's line attributed to a study. The header still points at the
 *  shared Customers endpoint, as a real issue's does. */
const issue = (over: Record<string, unknown> = {}) =>
  delivery({
    partner_name: null,
    moves: [{ ...delivery().moves[0], study_id: "s1", study_label: "ATS-2026-014" }],
    ...over,
  });

it("names the study as an issue's destination and asks for no customer", async () => {
  (fetchTransfer as jest.Mock).mockResolvedValue(issue({ state: "confirmed" }));
  renderDelivery();
  await screen.findByRole("heading", { name: "WH/OUT/00001" });

  // The far end is the study, in the field and in the line under the title,
  // not the Customers endpoint the header points at.
  expect(screen.getAllByText(/ATS-2026-014/).length).toBeGreaterThanOrEqual(2);
  expect(screen.queryByText(/Customers/)).not.toBeInTheDocument();
  // Nobody buys what a study uses up, so there is no customer to name.
  expect(screen.queryByText("Customer")).not.toBeInTheDocument();
  // And the study is not named a second time under "Issued for".
  expect(screen.queryByText("Issued for")).not.toBeInTheDocument();
});

it("offers no customer picker on a draft issue either", async () => {
  (fetchTransfer as jest.Mock).mockResolvedValue(issue());
  await renderAndEdit();

  expect(screen.queryByPlaceholderText(/type a customer name/i)).not.toBeInTheDocument();
});
