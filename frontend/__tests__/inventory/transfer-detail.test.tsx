import { render, screen, fireEvent, waitFor, within } from "@/test-utils";
import { TransferDetailContent } from "@/app/(dashboard)/inventory/components/TransferDetailContent";
import { API_BASE } from "@/lib/api-client";

const mockPush = jest.fn();
jest.mock("next/navigation", () => ({
  // The transfer form reads `picking_type_id` off the URL (NAP-214).
  // Empty here, so it falls back to the direction's first type.
  useSearchParams: jest.fn(() => new URLSearchParams()),
  usePathname: jest.fn(() => "/inventory/receipts/p1"),
  useRouter: jest.fn(() => ({ push: mockPush, replace: jest.fn() })),
}));

const mockUseAuth = jest.fn();
jest.mock("@/context/auth-context", () => ({
  useAuth: () => mockUseAuth(),
}));

jest.mock("@/lib/inventory", () => {
  const actual = jest.requireActual("@/lib/inventory");
  return {
    ...actual,
    fetchTransfer: jest.fn(),
    fetchStockLocations: jest.fn(),
    updateMoveLine: jest.fn(),
    addTransferLine: jest.fn(),
    deleteTransferLine: jest.fn(),
    validateTransfer: jest.fn(),
    announceStockAlerts: jest.fn(),
    cancelTransfer: jest.fn(),
    returnTransfer: jest.fn(),
    sendTransfer: jest.fn(),
    receiveTransfer: jest.fn(),
    undoSendTransfer: jest.fn(),
    attachOriginDocument: jest.fn(),
    removeOriginDocument: jest.fn(),
    undoReceiveTransfer: jest.fn(),
  };
});

import {
  addTransferLine,
  deleteTransferLine,
  cancelTransfer,
  receiveTransfer,
  sendTransfer,
  undoReceiveTransfer,
  undoSendTransfer,
  attachOriginDocument,
  removeOriginDocument,
  fetchStockLocations,
  fetchTransfer,
  returnTransfer,
  updateMoveLine,
  validateTransfer,
  announceStockAlerts,
} from "@/lib/inventory";


const asAdmin = () => ({
  state: {
    status: "authenticated",
    user: { id: "u1", is_admin: true, groups: [] },
    accessToken: "t",
  },
});

const asReadOnly = () => ({
  state: {
    status: "authenticated",
    user: {
      id: "u1",
      is_admin: false,
      groups: [{ app_name: "inventory", permissions: ["read"] }],
    },
    accessToken: "t",
  },
});

const LOCATIONS = [
  { id: "l1", name: "Stock", complete_name: "WH/Stock", usage: "internal" },
  { id: "l2", name: "Shelf 3", complete_name: "WH/Stock/Shelf 3", usage: "internal" },
];

const draftReceipt = (over: Record<string, unknown> = {}) => ({
  id: "p1",
  name: "WH/IN/00001",
  origin: "PO-9",
  partner_id: null,
  partner_name: "Acme",
  picking_type_code: "incoming",
  state: "draft",
  scheduled_date: null,
  date_done: null,
  location_id: "v1",
  location_name: "Vendors",
  location_dest_id: "l1",
  location_dest_name: "WH/Stock",
  picking_type_id: "pt1",
  backorder_id: null,
  backorder_name: null,
  return_of_id: null,
  return_of_name: null,
  returned_by: [],
  returnable: false,
  pending_return_id: null,
  pending_return_name: null,
  two_step: false,
  qty_sent: "0",
  qty_received: "0",
  qty_in_transit: "0",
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
      location_id: "v1",
      location_dest_id: "l1",
      state: "draft",
      is_tracked: true,
      move_lines: [
        {
          id: "ml1",
          move_id: "m1",
          product_id: "v1",
          product_name: "Varnish",
          qty_done: "5.000000",
          location_id: "v1",
          location_dest_id: "l1",
          location_name: "Vendors",
          location_dest_name: "WH/Stock",
          lot_id: null,
        },
      ],
    },
  ],
  ...over,
});

beforeEach(() => {
  jest.clearAllMocks();
  mockUseAuth.mockReturnValue(asAdmin());
  (fetchTransfer as jest.Mock).mockResolvedValue(draftReceipt());
  (fetchStockLocations as jest.Mock).mockResolvedValue(LOCATIONS);
});

/** Render a receipt and wait until its fields are live.
 *
 *  A **draft** opens editable — it is an unfinished form, and the fields exist
 *  to be filled. Anything already confirmed opens read-only and has to be asked
 *  for, because editing it moves reservations. This helper covers both so a
 *  fixture's state can change without every test that drives an input caring. */
const renderAndEdit = async () => {
  render(<TransferDetailContent transferId="p1" kind="receipts" />);
  await screen.findByRole("heading", { name: "WH/IN/00001" });
  /* No click: the fixture is a draft, and a draft opens editable.
   *
   *  Checking for an Edit button and clicking it "just in case" is worse than
   *  useless here — edit mode arrives in an effect, so a synchronous check can
   *  catch the button still reading Edit and toggle the mode straight back off,
   *  leaving the form read-only and every assertion after it confused about
   *  why. Waiting for the state the component actually reaches is the whole
   *  job. A non-draft fixture asks for edit mode itself. */
  await screen.findByRole("button", { name: /done editing/i });
};

it("opens a draft ready to fill in", async () => {
  /* A draft is an unfinished form: nothing has been promised, nothing has
     moved, and the next thing anyone does with it is fill it in. Making them
     press Edit first meant the batch and quantity looked like inputs and
     refused input, which reads as the fields being broken. */
  render(<TransferDetailContent transferId="p1" kind="receipts" />);
  await screen.findByRole("heading", { name: "WH/IN/00001" });

  expect(screen.getByText("Varnish")).toBeInTheDocument();
  expect(
    await screen.findByLabelText(/to receive quantity for varnish/i),
  ).toHaveValue(5);
  // Already in edit mode, so the button offers the way out rather than the way
  // in.
  expect(
    screen.getByRole("button", { name: /done editing/i }),
  ).toBeInTheDocument();
});

it("opens a confirmed transfer read-only", async () => {
  /* The other half of the rule, and the reason the mode exists: editing a
     confirmed delivery moves reservations, so it stays a deliberate act. */
  (fetchTransfer as jest.Mock).mockResolvedValue(
    draftReceipt({ state: "confirmed" }),
  );
  render(<TransferDetailContent transferId="p1" kind="receipts" />);
  await screen.findByRole("heading", { name: "WH/IN/00001" });

  expect(screen.getAllByText("5")).toHaveLength(2);
  expect(
    screen.queryByLabelText(/to receive quantity for varnish/i),
  ).not.toBeInTheDocument();

  fireEvent.click(screen.getByRole("button", { name: /^edit$/i }));
  expect(
    await screen.findByLabelText(/to receive quantity for varnish/i),
  ).toHaveValue(5);
});

it("saves an edited received quantity on blur", async () => {
  (updateMoveLine as jest.Mock).mockResolvedValue(draftReceipt());

  await renderAndEdit();

  const input = screen.getByLabelText(/to receive quantity for varnish/i);
  fireEvent.change(input, { target: { value: "4" } });
  fireEvent.blur(input);

  await waitFor(() =>
    expect(updateMoveLine).toHaveBeenCalledWith("receipts", "p1", "ml1", {
      qty_done: "4",
    }),
  );
});

/* An internal transfer moves between two of our own shelves, so both ends are
 * the operator's to set — and the From/To toggle above the scanner picks which
 * of them a scanned shelf fills. With only the destination on screen that
 * toggle changed a value nothing rendered, so it read as a dead control. */
const internalMove = (over: Record<string, unknown> = {}) => {
  const move = draftReceipt().moves[0];
  return {
    ...move,
    location_id: "l1",
    location_dest_id: "l2",
    move_lines: [
      {
        ...move.move_lines[0],
        location_id: "l1",
        location_dest_id: "l2",
        location_name: "WH/Stock",
        location_dest_name: "WH/Stock/Shelf 3",
      },
    ],
    ...over,
  };
};

const draftInternal = (over: Record<string, unknown> = {}) =>
  draftReceipt({
    picking_type_code: "internal",
    location_id: "l1",
    location_name: "WH/Stock",
    location_dest_id: "l2",
    location_dest_name: "WH/Stock/Shelf 3",
    moves: [internalMove()],
    ...over,
  });

const renderInternal = async (over: Record<string, unknown> = {}) => {
  (fetchTransfer as jest.Mock).mockResolvedValue(draftInternal(over));
  render(<TransferDetailContent transferId="p1" kind="internal-transfers" />);
  await screen.findByRole("heading", { name: "WH/IN/00001" });
  await screen.findByRole("button", { name: /done editing/i });
};

it("gives an internal transfer line both of its ends", async () => {
  await renderInternal();

  /* Both, and each holding the line's own value — not the header's. A single
     shared column would make the toggle above the scanner meaningless. */
  expect(screen.getByLabelText(/^from shelf for varnish$/i)).toHaveValue(
    "l1",
  );
  expect(screen.getByLabelText(/^to shelf for varnish$/i)).toHaveValue("l2");
});

it("saves the end the operator actually edited on an internal transfer", async () => {
  (updateMoveLine as jest.Mock).mockResolvedValue(draftInternal());
  await renderInternal();

  fireEvent.change(screen.getByLabelText(/^from shelf for varnish$/i), {
    target: { value: "l2" },
  });

  /* `location_id`, not `location_dest_id`. Every other board edits one fixed
     end, so a From column that quietly patched the destination would move the
     goods off the wrong shelf and still look correct on screen. */
  await waitFor(() =>
    expect(updateMoveLine).toHaveBeenCalledWith(
      "internal-transfers",
      "p1",
      "ml1",
      { location_id: "l2" },
    ),
  );
});

it("names no shelf at all on a receipt line", async () => {
  /* The header already asks where the goods are going, and the server falls
     back to it for any line that does not override. Asking again on every row
     was the same question twice, and it was taking the width the batch number
     and its date actually need.

     A receipt's other end is the Vendors placeholder, which was never
     offered either — nobody picks it. */
  await renderAndEdit();

  expect(
    screen.queryByLabelText(/destination shelf for varnish/i),
  ).not.toBeInTheDocument();
  expect(
    screen.queryByLabelText(/^from shelf for varnish$/i),
  ).not.toBeInTheDocument();
});

it("still names both shelves on an internal transfer", async () => {
  /* The redundancy argument does not reach here: both ends are our own, the
     header names where things come off, and the per-line decision is where
     each one lands. */
  await renderInternal({ moves: [internalMove()] });

  expect(
    await screen.findByLabelText(/from shelf for varnish/i),
  ).toBeInTheDocument();
  expect(
    screen.getByLabelText(/to shelf for varnish/i),
  ).toBeInTheDocument();
});

it("asks for no contact on an internal transfer", async () => {
  await renderInternal();

  /* The form already dropped it; the detail page kept it, which is where it
     was actually being seen. Both ends are our own shelves. */
  expect(screen.queryByLabelText(/^contact$/i)).not.toBeInTheDocument();
  expect(screen.queryByText(/no contact/i)).not.toBeInTheDocument();
});

it("still asks a receipt who it is from", async () => {
  await renderAndEdit();

  expect(screen.getByLabelText(/^vendor$/i)).toBeInTheDocument();
});

it("calls an unassigned batch Auto where one gets chosen for you", async () => {
  await renderInternal({ moves: [internalMove({ tracking: "lot" })] });

  /* An internal transfer takes goods off our own shelves, so the batch is
     picked by expiry at send. An empty box in a red outline said the operator
     had something to fix, and there was nothing they could do about it. */
  const lot = screen.getByLabelText(/batch or serial for varnish/i);
  expect(lot).toHaveAttribute("placeholder", "Auto");
  /* The bare token, not any `destructive` — the base Input always carries
     `aria-invalid:border-destructive` and `dark:aria-invalid:border-destructive/50`,
     so a loose match passes no matter what this component does. */
  expect(lot.className).not.toMatch(/(^|\s)border-destructive\/50(\s|$)/);
});

it("still flags a missing batch on a receipt", async () => {
  (fetchTransfer as jest.Mock).mockResolvedValue(
    draftReceipt({ moves: [{ ...draftReceipt().moves[0], tracking: "lot" }] }),
  );
  await renderAndEdit();

  /* A receipt cannot pick one — the goods are not here yet — so the operator
     really does have to type it, and the warning is honest. */
  const lot = screen.getByLabelText(/batch or serial for varnish/i);
  expect(lot).toHaveAttribute("placeholder", "Batch number");
  expect(lot.className).toMatch(/(^|\s)border-destructive\/50(\s|$)/);
});

it("saves an edited destination on an internal transfer", async () => {
  /* Receipts no longer offer this per line — the header answers for them.
     Internal transfers still do, because put-away is a real per-line
     decision. */
  (updateMoveLine as jest.Mock).mockResolvedValue(draftReceipt());

  await renderInternal({ moves: [internalMove()] });

  fireEvent.change(
    await screen.findByLabelText(/to shelf for varnish/i),
    { target: { value: "l2" } },
  );

  await waitFor(() =>
    expect(updateMoveLine).toHaveBeenCalledWith(
      "internal-transfers",
      "p1",
      "ml1",
      { location_dest_id: "l2" },
    ),
  );
});

it("validates without a prompt when nothing is short", async () => {
  (validateTransfer as jest.Mock).mockResolvedValue({
    status: "done",
    picking: draftReceipt({ state: "done", date_done: "2026-08-07T10:00:00Z" }),
    backorder: null,
    shortfall: [],
  });

  render(<TransferDetailContent transferId="p1" kind="receipts" />);
  await screen.findByRole("heading", { name: "WH/IN/00001" });

  fireEvent.click(screen.getByRole("button", { name: /validate/i }));

  await waitFor(() => expect(validateTransfer).toHaveBeenCalledWith("receipts", "p1", undefined));
  expect(await screen.findByText(/stock is now on hand/i)).toBeInTheDocument();
  // A receipt only adds stock; nothing can have run low because of it.
  expect(announceStockAlerts).not.toHaveBeenCalled();
});

it("raises the backorder prompt when something is short", async () => {
  (validateTransfer as jest.Mock).mockResolvedValue({
    status: "backorder_required",
    picking: draftReceipt(),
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

  render(<TransferDetailContent transferId="p1" kind="receipts" />);
  await screen.findByRole("heading", { name: "WH/IN/00001" });
  fireEvent.click(screen.getByRole("button", { name: /validate/i }));

  expect(await screen.findByText("Receive less than ordered?")).toBeInTheDocument();
  expect(screen.getByText("1")).toBeInTheDocument(); // missing
});

it("re-sends with create_backorder=true when the user accepts", async () => {
  (validateTransfer as jest.Mock)
    .mockResolvedValueOnce({
      status: "backorder_required",
      picking: draftReceipt(),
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
    })
    .mockResolvedValueOnce({
      status: "done",
      picking: draftReceipt({ state: "done" }),
      backorder: { id: "p2", name: "WH/IN/00002", state: "draft" },
      shortfall: [],
    });

  render(<TransferDetailContent transferId="p1" kind="receipts" />);
  await screen.findByRole("heading", { name: "WH/IN/00001" });
  fireEvent.click(screen.getByRole("button", { name: /validate/i }));
  await screen.findByText("Receive less than ordered?");

  fireEvent.click(
    screen.getByRole("button", { name: /receive 4, backorder 1/i }),
  );

  await waitFor(() => expect(validateTransfer).toHaveBeenCalledWith("receipts", "p1", true));
  expect(await screen.findByText(/WH\/IN\/00002 created/i)).toBeInTheDocument();
});

it("re-sends with create_backorder=false when the user declines", async () => {
  (validateTransfer as jest.Mock)
    .mockResolvedValueOnce({
      status: "backorder_required",
      picking: draftReceipt(),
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
    })
    .mockResolvedValueOnce({
      status: "done",
      picking: draftReceipt({ state: "done" }),
      backorder: null,
      shortfall: [],
    });

  render(<TransferDetailContent transferId="p1" kind="receipts" />);
  await screen.findByRole("heading", { name: "WH/IN/00001" });
  fireEvent.click(screen.getByRole("button", { name: /validate/i }));
  await screen.findByText("Receive less than ordered?");

  fireEvent.click(
    screen.getByRole("button", { name: /receive 4, cancel 1/i }),
  );

  await waitFor(() => expect(validateTransfer).toHaveBeenCalledWith("receipts", "p1", false));
});

it("locks a validated receipt down", async () => {
  (fetchTransfer as jest.Mock).mockResolvedValue(
    draftReceipt({ state: "done", date_done: "2026-08-07T10:00:00Z" }),
  );

  render(<TransferDetailContent transferId="p1" kind="receipts" />);
  await screen.findByRole("heading", { name: "WH/IN/00001" });

  expect(
    screen.queryByRole("button", { name: /validate/i }),
  ).not.toBeInTheDocument();
  expect(
    screen.queryByLabelText(/to receive quantity for varnish/i),
  ).not.toBeInTheDocument();
  expect(screen.getByText("Done")).toBeInTheDocument();
});

it("gives a read-only user no Validate button", async () => {
  mockUseAuth.mockReturnValue(asReadOnly());

  render(<TransferDetailContent transferId="p1" kind="receipts" />);
  await screen.findByRole("heading", { name: "WH/IN/00001" });

  expect(
    screen.queryByRole("button", { name: /validate/i }),
  ).not.toBeInTheDocument();
});

it("flags a product that is stocked but never counted", async () => {
  const receipt = draftReceipt();
  (receipt.moves as Record<string, unknown>[])[0].is_tracked = false;
  (fetchTransfer as jest.Mock).mockResolvedValue(receipt);

  render(<TransferDetailContent transferId="p1" kind="receipts" />);
  await screen.findByRole("heading", { name: "WH/IN/00001" });

  expect(screen.getByText("Not counted")).toBeInTheDocument();
});

it("surfaces a validate failure", async () => {
  (validateTransfer as jest.Mock).mockRejectedValue(
    new Error("This receipt has already been validated."),
  );

  render(<TransferDetailContent transferId="p1" kind="receipts" />);
  await screen.findByRole("heading", { name: "WH/IN/00001" });
  fireEvent.click(screen.getByRole("button", { name: /validate/i }));

  expect(
    await screen.findByText(/already been validated/i),
  ).toBeInTheDocument();
});

// ── Unit cost (NAP-140) ──────────────────────────────────────────────────────

it("offers a unit cost on a receipt, prefilled from the product", async () => {
  (fetchTransfer as jest.Mock).mockResolvedValue(
    draftReceipt({
      moves: [
        {
          ...draftReceipt().moves[0],
          unit_cost: "10.000000",
        },
      ],
    }),
  );

  await renderAndEdit();

  expect(screen.getByLabelText(/unit cost for varnish/i)).toHaveValue(10);
});

it("saves an edited unit cost on blur", async () => {
  (fetchTransfer as jest.Mock).mockResolvedValue(
    draftReceipt({
      moves: [{ ...draftReceipt().moves[0], unit_cost: "10.000000" }],
    }),
  );
  (updateMoveLine as jest.Mock).mockResolvedValue(draftReceipt());

  await renderAndEdit();

  const input = screen.getByLabelText(/unit cost for varnish/i);
  fireEvent.change(input, { target: { value: "12.5" } });
  fireEvent.blur(input);

  await waitFor(() =>
    expect(updateMoveLine).toHaveBeenCalledWith("receipts", "p1", "ml1", {
      unit_cost: "12.5",
    }),
  );
});

it("links the journal entry a validated transfer posted", async () => {
  (fetchTransfer as jest.Mock).mockResolvedValue(
    draftReceipt({ state: "done", account_move_id: "am1", account_move_name: "MISC/2026/00007" }),
  );

  render(<TransferDetailContent transferId="p1" kind="receipts" />);
  await screen.findByRole("heading", { name: "WH/IN/00001" });

  expect(screen.getByText(/posted as/i)).toBeInTheDocument();
  expect(screen.getByRole("link", { name: "MISC/2026/00007" })).toHaveAttribute(
    "href",
    "/accounting/journal-entries?entry=am1",
  );
});

it("names the entry without linking it for someone who cannot open Accounting", async () => {
  mockUseAuth.mockReturnValue(asReadOnly());
  (fetchTransfer as jest.Mock).mockResolvedValue(
    draftReceipt({ state: "done", account_move_id: "am1", account_move_name: "MISC/2026/00007" }),
  );

  render(<TransferDetailContent transferId="p1" kind="receipts" />);
  await screen.findByRole("heading", { name: "WH/IN/00001" });

  expect(screen.getByText(/MISC\/2026\/00007/)).toBeInTheDocument();
  expect(screen.queryByRole("link", { name: "MISC/2026/00007" })).not.toBeInTheDocument();
});


// ── Cancel and Return (NAP-183 / NAP-184) ────────────────────────────────────
//
// They are never both offered: the state that makes one right makes the other
// wrong. Cancel is for a transfer where nothing has happened; Return is for one
// where everything has.

/** Open the ⋯ menu on a validated transfer. */
async function openMoreActions() {
  fireEvent.keyDown(await screen.findByRole("button", { name: "More actions" }), {
    key: "Enter",
  });
  return screen.findByRole("menu");
}

it("offers Cancel on a draft, and no return menu", async () => {
  (fetchTransfer as jest.Mock).mockResolvedValue(draftReceipt());
  render(<TransferDetailContent transferId="p1" kind="receipts" />);
  await screen.findByRole("heading", { name: "WH/IN/00001" });

  expect(screen.getByRole("button", { name: /^cancel$/i })).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "More actions" })).not.toBeInTheDocument();
});

it("puts the return behind More actions on a validated transfer, not a Return button", async () => {
  /* "Return" on its own read as "go back to the previous page". */
  (fetchTransfer as jest.Mock).mockResolvedValue(
    draftReceipt({ state: "done", returnable: true }),
  );
  render(<TransferDetailContent transferId="p1" kind="receipts" />);
  await screen.findByRole("heading", { name: "WH/IN/00001" });

  expect(screen.queryByRole("button", { name: /^return$/i })).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: /^cancel$/i })).not.toBeInTheDocument();

  const menu = within(await openMoreActions());
  const item = menu.getByRole("menuitem", { name: /send back to acme/i });
  expect(item).not.toHaveAttribute("aria-disabled", "true");
  expect(item).toHaveTextContent("Nothing moves until you validate it.");
});

it.each([
  [
    "a delivery to a study or room",
    "deliveries",
    { picking_type_code: "outgoing", partner_name: null, location_name: "WH/Stock", location_dest_name: "Consumption" },
    /bring back to WH\/Stock/i,
  ],
  [
    "a delivery to a customer",
    "deliveries",
    { picking_type_code: "outgoing", partner_name: "Beta Labs", location_name: "WH/Stock", location_dest_name: "Customers" },
    /take back from Beta Labs/i,
  ],
  [
    "an internal transfer",
    "internal-transfers",
    { picking_type_code: "internal", partner_name: null, location_name: "WH/Stock/Shelf A", location_dest_name: "WH/Stock/Shelf B" },
    /move back to WH\/Stock\/Shelf A/i,
  ],
])("says where the goods go on %s", async (_label, kind, over, wording) => {
  (fetchTransfer as jest.Mock).mockResolvedValue(
    draftReceipt({ state: "done", returnable: true, ...over }),
  );
  render(<TransferDetailContent transferId="p1" kind={kind as "deliveries" | "internal-transfers"} />);
  await screen.findByRole("heading", { name: "WH/IN/00001" });

  const menu = within(await openMoreActions());
  expect(menu.getByRole("menuitem", { name: wording })).toBeInTheDocument();
});

it("greys the return out when an open draft already holds everything, and opens that draft", async () => {
  (fetchTransfer as jest.Mock).mockResolvedValue(
    draftReceipt({
      state: "done",
      returnable: false,
      pending_return_id: "p9",
      pending_return_name: "WH/OUT/00004",
    }),
  );
  render(<TransferDetailContent transferId="p1" kind="receipts" />);
  await screen.findByRole("heading", { name: "WH/IN/00001" });

  const menu = within(await openMoreActions());
  const item = menu.getByRole("menuitem", { name: /send back to acme/i });
  expect(item).toHaveAttribute("aria-disabled", "true");
  expect(item).toHaveTextContent("Everything here is already on return WH/OUT/00004, still a draft.");

  fireEvent.click(menu.getByRole("menuitem", { name: "Open WH/OUT/00004" }));
  await waitFor(() => expect(mockPush).toHaveBeenCalledWith("/inventory/deliveries/p9"));
  expect(returnTransfer).not.toHaveBeenCalled();
});

it("greys the return out once everything has gone back", async () => {
  (fetchTransfer as jest.Mock).mockResolvedValue(
    draftReceipt({ state: "done", returnable: false, returned_by: ["WH/OUT/00004"] }),
  );
  render(<TransferDetailContent transferId="p1" kind="receipts" />);
  await screen.findByRole("heading", { name: "WH/IN/00001" });

  const menu = within(await openMoreActions());
  const item = menu.getByRole("menuitem", { name: /send back to acme/i });
  expect(item).toHaveAttribute("aria-disabled", "true");
  expect(item).toHaveTextContent("Everything here has already been returned.");
  expect(menu.queryByRole("menuitem", { name: /^open/i })).not.toBeInTheDocument();
});

it("says on a return draft what it sends back, linking the original", async () => {
  (fetchTransfer as jest.Mock).mockResolvedValue(
    draftReceipt({
      name: "WH/OUT/00004",
      picking_type_code: "outgoing",
      location_name: "WH/Stock",
      location_dest_name: "Vendors",
      return_of_id: "p1",
      return_of_name: "WH/IN/00001",
    }),
  );
  render(<TransferDetailContent transferId="p9" kind="deliveries" />);
  await screen.findByRole("heading", { name: "WH/OUT/00004" });

  expect(screen.getByText(/back to Acme\. Change the quantities if only part is going back, then Validate\./)).toBeInTheDocument();
  expect(screen.getByRole("link", { name: "WH/IN/00001" })).toHaveAttribute("href", "/inventory/receipts/p1");
});

it("drops the return banner once the return is validated", async () => {
  (fetchTransfer as jest.Mock).mockResolvedValue(
    draftReceipt({
      name: "WH/OUT/00004",
      state: "done",
      picking_type_code: "outgoing",
      return_of_id: "p1",
      return_of_name: "WH/IN/00001",
    }),
  );
  render(<TransferDetailContent transferId="p9" kind="deliveries" />);
  await screen.findByRole("heading", { name: "WH/OUT/00004" });

  expect(screen.queryByText(/Change the quantities if only part is going back/)).not.toBeInTheDocument();
});

it("cancels and says nothing moved", async () => {
  (fetchTransfer as jest.Mock).mockResolvedValue(draftReceipt());
  (cancelTransfer as jest.Mock).mockResolvedValue(
    draftReceipt({ state: "cancel" }),
  );
  render(<TransferDetailContent transferId="p1" kind="receipts" />);
  await screen.findByRole("heading", { name: "WH/IN/00001" });

  fireEvent.click(screen.getByRole("button", { name: /^cancel$/i }));

  await waitFor(() => expect(cancelTransfer).toHaveBeenCalledWith("receipts", "p1"));

  // Two different things now say so, and both should: the banner reports what
  // just happened, the header pill reports what the record IS.
  expect(await screen.findByText(/nothing was moved/i)).toBeInTheDocument();
  expect(screen.getAllByText("Cancelled")).toHaveLength(2);
});

it("neither button shows once cancelled", async () => {
  (fetchTransfer as jest.Mock).mockResolvedValue(
    draftReceipt({ state: "cancel" }),
  );
  render(<TransferDetailContent transferId="p1" kind="receipts" />);
  await screen.findByRole("heading", { name: "WH/IN/00001" });

  expect(
    screen.queryByRole("button", { name: /^cancel$/i }),
  ).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "More actions" })).not.toBeInTheDocument();
  expect(
    screen.queryByRole("button", { name: /validate/i }),
  ).not.toBeInTheDocument();
});

it("navigates to the return's own board, not the one we came from", async () => {
  // Returning a receipt produces a DELIVERY. Following the kind we asked with
  // would open the wrong board and 404.
  (fetchTransfer as jest.Mock).mockResolvedValue(
    draftReceipt({ state: "done", returnable: true }),
  );
  (returnTransfer as jest.Mock).mockResolvedValue({
    id: "p9",
    picking_type_code: "outgoing",
  });
  render(<TransferDetailContent transferId="p1" kind="receipts" />);
  await screen.findByRole("heading", { name: "WH/IN/00001" });

  const menu = within(await openMoreActions());
  fireEvent.click(menu.getByRole("menuitem", { name: /send back to acme/i }));

  await waitFor(() => expect(returnTransfer).toHaveBeenCalledWith("receipts", "p1"));
  await waitFor(() =>
    expect(mockPush).toHaveBeenCalledWith("/inventory/deliveries/p9"),
  );
});

it("surfaces why a return was refused", async () => {
  (fetchTransfer as jest.Mock).mockResolvedValue(
    draftReceipt({ state: "done", returnable: true }),
  );
  (returnTransfer as jest.Mock).mockRejectedValue(
    new Error("Everything on this receipt has already been returned."),
  );
  render(<TransferDetailContent transferId="p1" kind="receipts" />);
  await screen.findByRole("heading", { name: "WH/IN/00001" });

  // Possible still: someone else may have raised a return in the meantime.
  const menu = within(await openMoreActions());
  fireEvent.click(menu.getByRole("menuitem", { name: /send back to acme/i }));

  expect(
    await screen.findByText(/already been returned/i),
  ).toBeInTheDocument();
});

it("a read-only user gets neither action", async () => {
  mockUseAuth.mockReturnValue(asReadOnly());
  (fetchTransfer as jest.Mock).mockResolvedValue(draftReceipt());
  render(<TransferDetailContent transferId="p1" kind="receipts" />);
  await screen.findByRole("heading", { name: "WH/IN/00001" });

  expect(
    screen.queryByRole("button", { name: /^cancel$/i }),
  ).not.toBeInTheDocument();
});

it("a read-only user gets no return menu on a validated transfer", async () => {
  mockUseAuth.mockReturnValue(asReadOnly());
  (fetchTransfer as jest.Mock).mockResolvedValue(
    draftReceipt({ state: "done", returnable: true }),
  );
  render(<TransferDetailContent transferId="p1" kind="receipts" />);
  await screen.findByRole("heading", { name: "WH/IN/00001" });

  expect(screen.queryByRole("button", { name: "More actions" })).not.toBeInTheDocument();
});


// ── Goods in transit (NAP-188) ───────────────────────────────────────────────
//
// A two-step transfer travels in legs, so Validate is replaced by Send and
// Receive. Offering both would imply a choice that does not exist.

const twoStep = (over: Record<string, unknown> = {}) =>
  draftReceipt({ two_step: true, ...over });

/* A two-step transfer holds a send move AND a receive move per product, both
 * carrying the full demand. Rendering them both listed the product twice —
 * "WH/Stock → In transit" and "In transit → Bay 2" — with nothing saying which
 * row was the one to act on. */
const twoStepLegs = (over: Record<string, unknown> = {}) => {
  const move = draftReceipt().moves[0];
  return twoStep({
    location_id: "l1",
    location_name: "WH/Stock",
    location_dest_id: "l2",
    location_dest_name: "WH/Stock/Bay 2",
    moves: [
      {
        ...move,
        id: "m-send",
        transit_leg: "send",
        location_id: "l1",
        location_dest_id: "tr",
        move_lines: [
          {
            ...move.move_lines[0],
            id: "ml-send",
            move_id: "m-send",
            location_name: "WH/Stock",
            location_dest_name: "In transit",
          },
        ],
      },
      {
        ...move,
        id: "m-recv",
        transit_leg: "receive",
        location_id: "tr",
        location_dest_id: "l2",
        move_lines: [
          {
            ...move.move_lines[0],
            id: "ml-recv",
            move_id: "m-recv",
            location_name: "In transit",
            location_dest_name: "WH/Stock/Bay 2",
          },
        ],
      },
    ],
    ...over,
  });
};

const legRows = () =>
  screen.getAllByRole("row").filter((r) => within(r).queryByText("Varnish"));

it("shows one row per product on a two-step transfer, not one per leg", async () => {
  (fetchTransfer as jest.Mock).mockResolvedValue(twoStepLegs());
  render(<TransferDetailContent transferId="p1" kind="internal-transfers" />);
  await screen.findByRole("heading", { name: "WH/IN/00001" });

  expect(legRows()).toHaveLength(1);
});

it("shows the leg the next button will act on", async () => {
  (fetchTransfer as jest.Mock).mockResolvedValue(twoStepLegs());
  render(<TransferDetailContent transferId="p1" kind="internal-transfers" />);
  await screen.findByRole("heading", { name: "WH/IN/00001" });
  await screen.findByRole("button", { name: /done editing/i });

  /* Draft, so Send is next, so the row is the send leg: off our shelf and
     into transit. The receive leg is not work anyone can do yet. */
  expect(screen.getByLabelText(/^from shelf for varnish$/i)).toHaveValue(
    "l1",
  );
  expect(screen.getByText(/step 1 of 2/i)).toBeInTheDocument();
});

it("switches to the receive leg once the goods are in transit", async () => {
  (fetchTransfer as jest.Mock).mockResolvedValue(
    twoStepLegs({ state: "in_transit", qty_sent: "5", qty_in_transit: "5" }),
  );
  render(<TransferDetailContent transferId="p1" kind="internal-transfers" />);
  await screen.findByRole("heading", { name: "WH/IN/00001" });

  expect(legRows()).toHaveLength(1);
  /* The row is now In transit → Bay 2, and the strip says why. */
  expect(screen.getByText(/step 2 of 2/i)).toBeInTheDocument();
  /* All-variant: the transit stop shows in the strip and again in the row's
     own From cell, which is exactly right — it is where the goods are. */
  expect(screen.getAllByText("In transit").length).toBeGreaterThan(0);
});

it("draws the whole journey even though only one leg is listed", async () => {
  (fetchTransfer as jest.Mock).mockResolvedValue(twoStepLegs());
  render(<TransferDetailContent transferId="p1" kind="internal-transfers" />);
  await screen.findByRole("heading", { name: "WH/IN/00001" });

  /* Dropping a leg from the table must not hide where the goods go. All
     three stops stay on screen, in the strip above it. */
  expect(screen.getAllByText("In transit").length).toBeGreaterThan(0);
  expect(screen.getAllByText("WH/Stock").length).toBeGreaterThan(0);
  expect(screen.getAllByText("WH/Stock/Bay 2").length).toBeGreaterThan(0);
});

it("offers Send on a two-step transfer, not Validate", async () => {
  (fetchTransfer as jest.Mock).mockResolvedValue(twoStep());
  render(<TransferDetailContent transferId="p1" kind="internal-transfers" />);
  await screen.findByRole("heading", { name: "WH/IN/00001" });

  expect(screen.getByRole("button", { name: /^send$/i })).toBeInTheDocument();
  expect(
    screen.queryByRole("button", { name: /validate/i }),
  ).not.toBeInTheDocument();
});

it("sends, and says the stock is on the van", async () => {
  (fetchTransfer as jest.Mock).mockResolvedValue(twoStep());
  (sendTransfer as jest.Mock).mockResolvedValue(
    twoStep({ state: "in_transit", qty_sent: "4", qty_in_transit: "4" }),
  );
  render(<TransferDetailContent transferId="p1" kind="internal-transfers" />);
  await screen.findByRole("heading", { name: "WH/IN/00001" });

  fireEvent.click(screen.getByRole("button", { name: /^send$/i }));

  await waitFor(() => expect(sendTransfer).toHaveBeenCalledWith("p1"));
  expect(await screen.findByText(/stock is in transit/i)).toBeInTheDocument();
  expect(screen.getByText("4 in transit")).toBeInTheDocument();
});

it("drops the last success line when the next action fails", async () => {
  (fetchTransfer as jest.Mock).mockResolvedValue(twoStep());
  (sendTransfer as jest.Mock).mockResolvedValue(
    twoStep({ state: "in_transit", qty_sent: "4", qty_in_transit: "4" }),
  );
  (undoSendTransfer as jest.Mock).mockRejectedValue(
    new Error("Only 0 on hand at In transit"),
  );
  render(<TransferDetailContent transferId="p1" kind="internal-transfers" />);
  await screen.findByRole("heading", { name: "WH/IN/00001" });

  fireEvent.click(screen.getByRole("button", { name: /^send$/i }));
  expect(await screen.findByText(/stock is in transit/i)).toBeInTheDocument();

  fireEvent.click(screen.getByRole("button", { name: /undo send/i }));

  /* The error shows AND the stale success goes. Leaving it up read as the
     undo having sent the goods a second time. */
  expect(await screen.findByText(/only 0 on hand/i)).toBeInTheDocument();
  expect(screen.queryByText(/stock is in transit/i)).not.toBeInTheDocument();
});

it("offers Receive and Undo send while in transit, but not Send", async () => {
  (fetchTransfer as jest.Mock).mockResolvedValue(
    twoStep({ state: "in_transit", qty_sent: "4", qty_in_transit: "4" }),
  );
  render(<TransferDetailContent transferId="p1" kind="internal-transfers" />);
  await screen.findByRole("heading", { name: "WH/IN/00001" });

  expect(screen.getByRole("button", { name: /^receive$/i })).toBeInTheDocument();
  expect(screen.getByRole("button", { name: /undo send/i })).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: /^send$/i })).not.toBeInTheDocument();
});

it("receives, completing the journey", async () => {
  (fetchTransfer as jest.Mock).mockResolvedValue(
    twoStep({ state: "in_transit", qty_sent: "4", qty_in_transit: "4" }),
  );
  (receiveTransfer as jest.Mock).mockResolvedValue(
    twoStep({ state: "done", qty_sent: "4", qty_received: "4", qty_in_transit: "0" }),
  );
  render(<TransferDetailContent transferId="p1" kind="internal-transfers" />);
  await screen.findByRole("heading", { name: "WH/IN/00001" });

  fireEvent.click(screen.getByRole("button", { name: /^receive$/i }));

  await waitFor(() => expect(receiveTransfer).toHaveBeenCalledWith("p1"));
  expect(
    await screen.findByText(/on the destination shelf/i),
  ).toBeInTheDocument();
  // Once it has landed, the only way back is undoing the receipt.
  expect(
    screen.queryByRole("button", { name: /undo send/i }),
  ).not.toBeInTheDocument();
});

it("undoes a send", async () => {
  (fetchTransfer as jest.Mock).mockResolvedValue(
    twoStep({ state: "in_transit", qty_in_transit: "4" }),
  );
  (undoSendTransfer as jest.Mock).mockResolvedValue(twoStep());
  render(<TransferDetailContent transferId="p1" kind="internal-transfers" />);
  await screen.findByRole("heading", { name: "WH/IN/00001" });

  fireEvent.click(screen.getByRole("button", { name: /undo send/i }));

  await waitFor(() => expect(undoSendTransfer).toHaveBeenCalledWith("p1"));
  expect(
    await screen.findByText(/back where it started/i),
  ).toBeInTheDocument();
});

it("offers Undo receive on a completed two-step transfer", async () => {
  // The case this exists for happens after the document has closed —
  // "we booked it in and it was the wrong pallet".
  (fetchTransfer as jest.Mock).mockResolvedValue(
    twoStep({ state: "done", qty_sent: "4", qty_received: "4" }),
  );
  (undoReceiveTransfer as jest.Mock).mockResolvedValue(
    twoStep({ state: "in_transit", qty_in_transit: "4" }),
  );
  render(<TransferDetailContent transferId="p1" kind="internal-transfers" />);
  await screen.findByRole("heading", { name: "WH/IN/00001" });

  fireEvent.click(screen.getByRole("button", { name: /undo receive/i }));

  await waitFor(() => expect(undoReceiveTransfer).toHaveBeenCalledWith("p1"));
  expect(await screen.findByText(/back in transit/i)).toBeInTheDocument();
});

it("surfaces a refusal from the server", async () => {
  (fetchTransfer as jest.Mock).mockResolvedValue(
    twoStep({ state: "in_transit" }),
  );
  (undoSendTransfer as jest.Mock).mockRejectedValue(
    new Error("Some of this transfer has already been received."),
  );
  render(<TransferDetailContent transferId="p1" kind="internal-transfers" />);
  await screen.findByRole("heading", { name: "WH/IN/00001" });

  fireEvent.click(screen.getByRole("button", { name: /undo send/i }));

  expect(
    await screen.findByText(/already been received/i),
  ).toBeInTheDocument();
});

it("a one-step transfer is completely unaffected", async () => {
  (fetchTransfer as jest.Mock).mockResolvedValue(draftReceipt());
  render(<TransferDetailContent transferId="p1" kind="internal-transfers" />);
  await screen.findByRole("heading", { name: "WH/IN/00001" });

  expect(screen.getByRole("button", { name: /validate/i })).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: /^send$/i })).not.toBeInTheDocument();
});

// ── Edits land before an action reads them (NAP-202) ──────────────────────────

/** The lot column only renders when something on the transfer is batch-tracked,
 *  so these two say so explicitly rather than relying on the shared fixture. */
const trackedReceipt = (over: Record<string, unknown> = {}) => {
  const base = draftReceipt(over) as {
    moves: Record<string, unknown>[];
  } & Record<string, unknown>;
  return {
    ...base,
    moves: [{ ...base.moves[0], tracking: "lot" }],
  };
};


it("waits for a batch typed a moment ago before validating", async () => {
  /* Line edits save on blur, and blur is what clicking a button causes. So
     typing a batch number and pressing Validate started the save and ran the
     validation immediately after — the server still held the old line and
     refused with "every line needs a lot", about a lot that had just been
     typed in front of the operator. */
  let releaseSave: (v: unknown) => void = () => {};
  (updateMoveLine as jest.Mock).mockImplementation(
    () => new Promise((resolve) => {
      releaseSave = () => resolve(trackedReceipt());
    }),
  );
  (fetchTransfer as jest.Mock).mockResolvedValue(trackedReceipt());
  (validateTransfer as jest.Mock).mockResolvedValue({
    status: "done",
    picking: trackedReceipt({ state: "done" }),
    backorder: null,
    shortfall: [],
  });

  await renderAndEdit();
  const lot = screen.getByLabelText(/batch or serial for varnish/i);
  fireEvent.change(lot, { target: { value: "RGB-2411" } });
  fireEvent.blur(lot);

  fireEvent.click(screen.getByRole("button", { name: /^validate$/i }));

  // The save is still in flight, so nothing has been validated yet.
  await waitFor(() => expect(updateMoveLine).toHaveBeenCalled());
  expect(validateTransfer).not.toHaveBeenCalled();

  releaseSave(null);
  await waitFor(() => expect(validateTransfer).toHaveBeenCalled());
});

it("does not hang when the edit that was in flight failed", async () => {
  // A rejected save has to clear the queue too, or every later action waits
  // for something that will never finish.
  (updateMoveLine as jest.Mock).mockRejectedValue(new Error("nope"));
  (fetchTransfer as jest.Mock).mockResolvedValue(trackedReceipt());
  (validateTransfer as jest.Mock).mockResolvedValue({
    status: "done",
    picking: trackedReceipt({ state: "done" }),
    backorder: null,
    shortfall: [],
  });

  await renderAndEdit();
  const lot = screen.getByLabelText(/batch or serial for varnish/i);
  fireEvent.change(lot, { target: { value: "RGB-2411" } });
  fireEvent.blur(lot);
  await waitFor(() => expect(updateMoveLine).toHaveBeenCalled());

  fireEvent.click(screen.getByRole("button", { name: /^validate$/i }));

  await waitFor(() => expect(validateTransfer).toHaveBeenCalled());
});

/* ── The source document on a saved transfer ─────────────────────────────────
 *
 * The same pair the create form offers. A file attached at creation has to be
 * replaceable afterwards, and a transfer created without one has to be able to
 * gain one — the PDF often arrives after the goods do.
 */

const withDoc = (over: Record<string, unknown> = {}) =>
  draftReceipt({
    origin: "PO-1188",
    origin_document: "/uploads/stock_origin_docs/abc.pdf",
    origin_document_name: "PO-1188.pdf",
    ...over,
  });

it("offers the attached document by the name it was uploaded under", async () => {
  (fetchTransfer as jest.Mock).mockResolvedValue(withDoc());
  render(<TransferDetailContent transferId="p1" kind="receipts" />);
  await screen.findByRole("heading", { name: "WH/IN/00001" });

  const link = await screen.findByRole("link", { name: /PO-1188\.pdf/ });
  /* Resolved against the API. The stored path is relative to it, so dropped
     straight into href the browser asks the frontend and gets a 404. */
  expect(link).toHaveAttribute(
    "href",
    `${API_BASE}/uploads/stock_origin_docs/abc.pdf`,
  );
});

it("keeps the reference and the file side by side", async () => {
  (fetchTransfer as jest.Mock).mockResolvedValue(withDoc({ state: "done" }));
  render(<TransferDetailContent transferId="p1" kind="receipts" />);
  await screen.findByRole("heading", { name: "WH/IN/00001" });

  /* Read-only, because it is validated — but the paperwork behind a settled
     transfer is exactly what someone comes back for. */
  expect(screen.getByText("PO-1188")).toBeInTheDocument();
  expect(screen.getByRole("link", { name: /PO-1188\.pdf/ })).toBeInTheDocument();
});

it("attaches one to a transfer that has none", async () => {
  (fetchTransfer as jest.Mock).mockResolvedValue(draftReceipt());
  (attachOriginDocument as jest.Mock).mockResolvedValue(withDoc());
  render(<TransferDetailContent transferId="p1" kind="receipts" />);
  await screen.findByRole("button", { name: /done editing/i });

  const input = document.querySelector('input[type="file"]') as HTMLInputElement;
  const file = new File(["%PDF-1.4"], "PO-1188.pdf", { type: "application/pdf" });
  Object.defineProperty(input, "files", { value: [file], configurable: true });
  fireEvent.change(input);

  await waitFor(() =>
    expect(attachOriginDocument).toHaveBeenCalledWith("receipts", "p1", file),
  );
  expect(await screen.findByRole("link", { name: /PO-1188\.pdf/ })).toBeInTheDocument();
});

it("takes it off again", async () => {
  (fetchTransfer as jest.Mock).mockResolvedValue(withDoc());
  (removeOriginDocument as jest.Mock).mockResolvedValue(
    draftReceipt({ origin: "PO-1188" }),
  );
  render(<TransferDetailContent transferId="p1" kind="receipts" />);
  await screen.findByRole("button", { name: /done editing/i });

  fireEvent.click(
    screen.getByRole("button", { name: /remove the source document/i }),
  );

  await waitFor(() => expect(removeOriginDocument).toHaveBeenCalledWith("receipts", "p1"));
  /* The typed reference survives — they are two separate answers. */
  expect(await screen.findByDisplayValue("PO-1188")).toBeInTheDocument();
});

it("names the purchase order a receipt came from as a link nobody can type over", async () => {
  (fetchTransfer as jest.Mock).mockResolvedValue(
    draftReceipt({
      origin: "PO00012",
      purchase_order_id: "po12",
      purchase_order_name: "PO00012",
      partner_id: "vw1",
      partner_name: "VWR International",
    }),
  );
  render(<TransferDetailContent transferId="p1" kind="receipts" />);
  await screen.findByRole("button", { name: /done editing/i });

  expect(screen.getByRole("link", { name: "PO00012" })).toHaveAttribute(
    "href",
    "/purchase/orders/po12",
  );
  // In edit mode all the same: no box to retype the number, no vendor picker.
  expect(screen.queryByDisplayValue("PO00012")).not.toBeInTheDocument();
  expect(document.getElementById("transfer-partner")).toBeNull();
  expect(screen.getByText("VWR International")).toBeInTheDocument();
});

it("reads an issue for nobody in particular as one, for internal use", async () => {
  (fetchTransfer as jest.Mock).mockResolvedValue(
    draftReceipt({
      name: "WH/OUT/00004",
      origin: "IR00012",
      picking_type_code: "outgoing",
      partner_name: null,
      location_name: "WH/Stock",
      location_dest_name: "Virtual Locations/Consumption",
      issued_for: "Internal use",
    }),
  );
  render(<TransferDetailContent transferId="p1" kind="deliveries" />);
  await screen.findByRole("heading", { name: "WH/OUT/00004" });

  expect(screen.getAllByText("Internal use").length).toBeGreaterThan(0);
  // Nobody buys what the lab uses up: no customer picker.
  expect(document.getElementById("transfer-partner")).toBeNull();
});

it("says so when a file is refused, and keeps what was there", async () => {
  (fetchTransfer as jest.Mock).mockResolvedValue(draftReceipt({ origin: "PO-1188" }));
  (attachOriginDocument as jest.Mock).mockRejectedValue(
    new Error("Unsupported file type"),
  );
  render(<TransferDetailContent transferId="p1" kind="receipts" />);
  await screen.findByRole("button", { name: /done editing/i });

  const input = document.querySelector('input[type="file"]') as HTMLInputElement;
  Object.defineProperty(input, "files", {
    value: [new File(["MZ"], "virus.exe", { type: "application/pdf" })],
    configurable: true,
  });
  fireEvent.change(input);

  expect(await screen.findByText(/unsupported file type/i)).toBeInTheDocument();
  /* The typed reference is untouched — a rejected upload changes nothing. */
  expect(screen.getByDisplayValue("PO-1188")).toBeInTheDocument();
});

// ── The expiry date is typed where the batch is (NAP-209) ────────────────────
//
// The legacy-system complaint this closes, in the reporter's words: ordering more of the
// same product "will 95% of the time come with a different expiration date…
// currently the only way around this is to create another product of the exact
// same thing". Holding expiry per batch is what fixes that — but only if the
// date can be entered on the receipt rather than on a second screen afterwards,
// because a date nobody walks over to fill in stays blank, and a blank date
// warns nobody about anything.

/** The same tracked receipt, with the batch line's own fields overridden. The
 *  helper above covers the move; this one reaches the line under it. */
const trackedLine = (line: Record<string, unknown> = {}) => {
  const base = draftReceipt() as {
    moves: Record<string, unknown>[];
  } & Record<string, unknown>;
  const move = base.moves[0] as Record<string, unknown> & {
    move_lines: Record<string, unknown>[];
  };
  return {
    ...base,
    moves: [
      {
        ...move,
        tracking: "lot",
        move_lines: [{ ...move.move_lines[0], ...line }],
      },
    ],
  };
};

it("offers the expiry beside the batch number on a receipt, and says so", async () => {
  /* A bare date box under a batch box is a date for *something* — the
     scheduled date, the bill date, anything. A `type="date"` input cannot
     carry a placeholder to say otherwise, because the browser fills it with
     dd/mm/yyyy, so the word next to it is the only thing that answers it. */
  (fetchTransfer as jest.Mock).mockResolvedValue(trackedLine());
  await renderAndEdit();

  const field = screen.getByLabelText(/expiry date for varnish/i);
  expect(field).toBeInTheDocument();
  expect(field.closest("label")).toHaveTextContent("Expires");
});

it("sends the date on its own, without clearing the batch", async () => {
  /* The number goes on at the loading bay and the date is read off the carton
     a minute later — two edits to one row. Sending the batch along with the
     date is the version that wipes an auto-assigned one. */
  (fetchTransfer as jest.Mock).mockResolvedValue(
    trackedLine({ lot_name: "RGB-2503" }),
  );
  (updateMoveLine as jest.Mock).mockResolvedValue(
    trackedLine({ lot_name: "RGB-2503", lot_expiration_date: "2027-03-01" }),
  );
  await renderAndEdit();

  const field = screen.getByLabelText(/expiry date for varnish/i);
  fireEvent.change(field, { target: { value: "2027-03-01" } });
  fireEvent.blur(field);

  await waitFor(() =>
    expect(updateMoveLine).toHaveBeenCalledWith("receipts", "p1", "ml1", {
      lot_expiration_date: "2027-03-01",
    }),
  );
});

it("does not offer it on an internal transfer", async () => {
  /* Goods coming off our own shelves pick a batch that already has a date, so
     an editable box there would only invite overwriting it. */
  await renderInternal({ moves: [internalMove({ tracking: "lot" })] });

  expect(
    screen.queryByLabelText(/expiry date for varnish/i),
  ).not.toBeInTheDocument();
});

it("shows the date beside the batch once the receipt is done", async () => {
  /* A validated receipt that names a batch and makes you open the register to
     learn its date is the trip this field exists to remove. */
  const done = trackedLine({
    lot_name: "RGB-2503",
    lot_expiration_date: "2027-03-01",
  });
  (fetchTransfer as jest.Mock).mockResolvedValue({ ...done, state: "done" });

  render(<TransferDetailContent transferId="p1" kind="receipts" />);
  await screen.findByRole("heading", { name: "WH/IN/00001" });

  expect(await screen.findByText(/exp 2027-03-01/)).toBeInTheDocument();
});

// ── One delivery, several batches ────────────────────────────────────────────
// The same product arriving in one box as two batches with two dates. The line
// starts out holding everything ordered, so the new batch is carved out of it
// on the server rather than added on top.

it("adds a second batch under the product, out of the first line", async () => {
  (fetchTransfer as jest.Mock).mockResolvedValue(
    trackedLine({ lot_name: "RGB-2503" }),
  );
  (addTransferLine as jest.Mock).mockResolvedValue(
    trackedLine({ lot_name: "RGB-2503" }),
  );
  await renderAndEdit();

  fireEvent.click(screen.getByRole("button", { name: /add another batch/i }));
  // All 5 are already on the line, so how many belong to the new batch is the
  // operator's to say.
  const qty = screen.getByLabelText(/quantity in the new batch of varnish/i);
  expect(qty).toHaveValue(null);
  const add = screen.getByRole("button", { name: /^add batch$/i });
  expect(add).toBeDisabled();

  fireEvent.change(qty, { target: { value: "2" } });
  fireEvent.change(
    screen.getByLabelText(/number of the new batch of varnish/i),
    { target: { value: "RGB-2504" } },
  );
  fireEvent.change(
    screen.getByLabelText(/expiry date of the new batch of varnish/i),
    { target: { value: "2027-09-30" } },
  );
  fireEvent.click(add);

  await waitFor(() =>
    expect(addTransferLine).toHaveBeenCalledWith("receipts", "p1", "m1", {
      qtyDone: "2",
      lotName: "RGB-2504",
      lotExpirationDate: "2027-09-30",
      splitFromLineId: "ml1",
    }),
  );
  await waitFor(() =>
    expect(
      screen.queryByLabelText(/number of the new batch/i),
    ).not.toBeInTheDocument(),
  );
});

it("offers what is still missing when the line holds less than ordered", async () => {
  (fetchTransfer as jest.Mock).mockResolvedValue(
    trackedLine({ lot_name: "RGB-2503", qty_done: "3.000000" }),
  );
  await renderAndEdit();

  fireEvent.click(screen.getByRole("button", { name: /add another batch/i }));

  expect(
    screen.getByLabelText(/quantity in the new batch of varnish/i),
  ).toHaveValue(2);
});

it("takes one batch back off without removing the product", async () => {
  const base = trackedLine({ lot_name: "RGB-2503", qty_done: "3.000000" });
  const move = base.moves[0] as Record<string, unknown> & {
    move_lines: Record<string, unknown>[];
  };
  (fetchTransfer as jest.Mock).mockResolvedValue({
    ...base,
    moves: [
      {
        ...move,
        move_lines: [
          ...move.move_lines,
          {
            ...move.move_lines[0],
            id: "ml2",
            qty_done: "2.000000",
            lot_name: "RGB-2504",
          },
        ],
      },
    ],
  });
  (deleteTransferLine as jest.Mock).mockResolvedValue(base);
  await renderAndEdit();

  fireEvent.click(
    screen.getByRole("button", { name: /remove batch rgb-2504 of varnish/i }),
  );

  await waitFor(() =>
    expect(deleteTransferLine).toHaveBeenCalledWith("receipts", "p1", "ml2"),
  );
});

it("does not offer another batch where batches are picked by expiry", async () => {
  await renderInternal({ moves: [internalMove({ tracking: "lot" })] });

  expect(
    screen.queryByRole("button", { name: /add another batch/i }),
  ).not.toBeInTheDocument();
});

// ── Returns name the partner the right way round ─────────────────────────────
// A receipt that returns a delivery comes back from a customer. Labelling that
// partner "Vendor" misread the document.

it("labels the partner on a customer return as the customer", async () => {
  (fetchTransfer as jest.Mock).mockResolvedValue(
    draftReceipt({ return_of_id: "o1", return_of_name: "WH/OUT/00001" }),
  );
  render(<TransferDetailContent transferId="p1" kind="receipts" />);
  await screen.findByRole("heading", { name: "WH/IN/00001" });

  // By its exact text: whether the field is editable or read-only, and
  // whether a partner is already chosen, decides what element carries it.
  expect(screen.getByText("Customer", { exact: true })).toBeInTheDocument();
  expect(screen.queryByText("Vendor", { exact: true })).not.toBeInTheDocument();
});

it("keeps Vendor on an ordinary receipt", async () => {
  render(<TransferDetailContent transferId="p1" kind="receipts" />);
  await screen.findByRole("heading", { name: "WH/IN/00001" });

  expect(screen.getByText("Vendor", { exact: true })).toBeInTheDocument();
});

it("names the study as where a returned issue comes back from", async () => {
  /* Bringing back what a study was issued is the issue the other way round:
     nobody sold it, so there is no customer, and it comes back from the study
     rather than from the Customers endpoint the header points at (NAP-213). */
  const base = draftReceipt();
  (fetchTransfer as jest.Mock).mockResolvedValue(
    draftReceipt({
      state: "confirmed",
      partner_name: null,
      return_of_id: "o1",
      return_of_name: "WH/OUT/00001",
      location_name: "Customers",
      moves: [{ ...base.moves[0], study_id: "s1", study_label: "ATS-2026-014" }],
    }),
  );
  render(<TransferDetailContent transferId="p1" kind="receipts" />);
  await screen.findByRole("heading", { name: "WH/IN/00001" });

  expect(screen.getAllByText(/ATS-2026-014/).length).toBeGreaterThanOrEqual(2);
  expect(screen.queryByText(/Customers/)).not.toBeInTheDocument();
  expect(screen.queryByText("Customer")).not.toBeInTheDocument();
});

it("puts the it inside a two-word verb", async () => {
  const { verbIt } = await import("@/app/(dashboard)/inventory/components/TransferDetailContent");
  expect(verbIt("Receive")).toBe("Receive it");
  // Was "Send back it and cancel the rest" on a vendor return (2026-10-20).
  expect(verbIt("Send back")).toBe("Send it back");
});
