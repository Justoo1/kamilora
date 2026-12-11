import { render, screen, fireEvent, waitFor } from "@/test-utils";
import { TransferFormContent } from "@/app/(dashboard)/inventory/components/TransferFormContent";

/**
 * Issuing stock to a study or a facility room (NAP-213).
 *
 * A customer buys the goods; a study or a room consumes them. Only the first
 * is a sale, which is why the form asks before it asks who — and why choosing
 * a study drops the counterparty rather than carrying one onto a document that
 * has none.
 *
 * The attribution is sent on every MOVE, not on the header, because that is
 * where the server keeps it: a backorder copies the move and the reason has to
 * ride along with it.
 */

const mockPush = jest.fn();
jest.mock("next/navigation", () => ({
  // The transfer form reads `picking_type_id` off the URL (NAP-214).
  // Empty here, so it falls back to the direction's first type.
  useSearchParams: jest.fn(() => new URLSearchParams()),
  usePathname: jest.fn(() => "/inventory/deliveries/new"),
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
    fetchStockLocations: jest.fn(),
    fetchPickingTypes: jest.fn(),
    createTransfer: jest.fn(),
    attachOriginDocument: jest.fn(),
    fetchLots: jest.fn(),
    fetchIssuableStudies: jest.fn(),
    fetchBatchSizes: jest.fn(),
    fetchIssuableRooms: jest.fn(),
  };
});

jest.mock("@/lib/partners", () => ({ getPartners: jest.fn() }));

jest.mock("@/lib/products", () => ({
  ...jest.requireActual("@/lib/products"),
  searchProducts: jest.fn(),
}));

jest.mock("@/lib/sop-tracker", () => ({
  ...jest.requireActual("@/lib/sop-tracker"),
  listAllUsers: jest.fn(),
}));

import {
  createTransfer,
  fetchBatchSizes,
  fetchIssuableRooms,
  fetchIssuableStudies,
  fetchLots,
  fetchPickingTypes,
  fetchStockLocations,
} from "@/lib/inventory";
import { getPartners } from "@/lib/partners";
import { searchProducts } from "@/lib/products";
import { listAllUsers } from "@/lib/sop-tracker";

const LOCATIONS = [
  { id: "l1", name: "Stock", complete_name: "WH/Stock", usage: "internal" },
  { id: "l2", name: "Shelf 3", complete_name: "WH/Stock/Shelf 3", usage: "internal" },
];

const PICKING_TYPES = [
  {
    id: "pt-out",
    name: "Delivery Orders",
    code: "outgoing",
    sequence: 2,
    sequence_code: "OUT",
    sequence_number: 0,
    warehouse_id: "w1",
    warehouse_name: "ATTS Warehouse",
    default_location_src_id: "l1",
    default_location_dest_id: null,
  },
  {
    id: "pt-in",
    name: "Receipts",
    code: "incoming",
    sequence: 1,
    sequence_code: "IN",
    sequence_number: 0,
    warehouse_id: "w1",
    warehouse_name: "ATTS Warehouse",
    default_location_src_id: null,
    default_location_dest_id: "l1",
  },
];

/* Two studies, and the one that matters is NOT first. A jsdom <select> whose
   value matches no option renders the first one, so asserting against a
   first-listed id would pass against a control that never took the change. */
const STUDIES = [
  { id: "s-first", study_number: "NAP-0001", title: "Unrelated", state: "won" },
  {
    id: "s-tox",
    study_number: "NAP-8841",
    title: "Toxicology, 28 day",
    state: "experimental",
  },
  // No number yet — a study has none until it is won.
  { id: "s-pilot", study_number: null, title: "Unwon pilot", state: "new" },
];

const ROOMS = [
  { id: "r-first", name: "Room 101", is_active: true },
  { id: "r-204", name: "Room 204", is_active: true },
];

const CUSTOMER = {
  id: "pa1",
  name: "Stratton Labware",
  partner_type: "company",
  ref: "C-1",
  is_vendor: false,
  is_customer: true,
};

const VARNISH = {
  variant_id: "v1",
  product_tmpl_id: "t1",
  display_name: "Varnish",
  default_code: "VRN",
  barcode: null,
};

const withPerms = (permissions: string[]) => ({
  state: {
    status: "authenticated",
    user: {
      id: "u1",
      is_admin: false,
      groups: [{ app_name: "inventory", permissions }],
    },
    accessToken: "t",
  },
});

/** A receipt names its vendor and a sale its customer — both are required. */
async function pickPartner(kind: "vendor" | "customer") {
  fireEvent.change(screen.getByPlaceholderText(new RegExp(`search or select a ${kind}`, "i")), {
    target: { value: "strat" },
  });
  fireEvent.mouseDown(await screen.findByText(CUSTOMER.name));
}

async function addVarnish() {
  fireEvent.change(screen.getByPlaceholderText(/add a product/i), {
    target: { value: "varn" },
  });
  fireEvent.click(await screen.findByRole("button", { name: "Varnish" }));
}

beforeEach(() => {
  jest.clearAllMocks();
  mockUseAuth.mockReturnValue(withPerms(["read", "create", "update"]));
  (fetchStockLocations as jest.Mock).mockResolvedValue(LOCATIONS);
  (fetchPickingTypes as jest.Mock).mockResolvedValue(PICKING_TYPES);
  (getPartners as jest.Mock).mockResolvedValue({ items: [CUSTOMER] });
  (searchProducts as jest.Mock).mockResolvedValue([VARNISH]);
  (createTransfer as jest.Mock).mockResolvedValue({ id: "p9" });
  (listAllUsers as jest.Mock).mockResolvedValue([]);
  (fetchLots as jest.Mock).mockResolvedValue({ items: [] });
  (fetchIssuableStudies as jest.Mock).mockResolvedValue(STUDIES);
  (fetchIssuableRooms as jest.Mock).mockResolvedValue(ROOMS);
  (fetchBatchSizes as jest.Mock).mockResolvedValue({});
});

// ── Where the question is asked ──────────────────────────────────────────────

it("asks a delivery where it is going", async () => {
  render(<TransferFormContent kind="deliveries" />);
  await screen.findByText("New Delivery");

  expect(screen.getByLabelText(/deliver to/i)).toBeVisible();
});

it("does not ask a receipt", async () => {
  /* The control for the test above. A receipt has nothing to consume yet, so
     the question answers nothing there — and without this, "the field exists"
     would be a claim about every board. */
  render(<TransferFormContent kind="receipts" />);
  await screen.findByText("New Receipt");

  expect(screen.queryByLabelText(/deliver to/i)).not.toBeInTheDocument();
  expect(fetchIssuableStudies).not.toHaveBeenCalled();
});

// ── Swapping the counterparty for a reason ───────────────────────────────────

it("starts on a study, with study and room listed before customer", async () => {
  /* Received stock is rarely sold on: it goes to a study or a facility room.
     So those come first, and the form opens on the common answer. */
  render(<TransferFormContent kind="deliveries" />);
  await screen.findByText("New Delivery");

  const deliverTo = screen.getByLabelText(/deliver to/i) as HTMLSelectElement;
  expect([...deliverTo.options].map((o) => o.text)).toEqual([
    "A study",
    "A facility room",
    "A customer",
  ]);
  expect(deliverTo).toHaveValue("study");
  expect(screen.getByLabelText(/^study\*?$/i)).toBeVisible();
});

it("swaps the study picker for a customer picker", async () => {
  render(<TransferFormContent kind="deliveries" />);
  await screen.findByText("New Delivery");

  // An issue: nobody is receiving it, so there is no address to put on it.
  expect(screen.queryByPlaceholderText(/search or select a customer/i)).not.toBeInTheDocument();

  fireEvent.change(screen.getByLabelText(/deliver to/i), {
    target: { value: "customer" },
  });

  expect(screen.getByPlaceholderText(/search or select a customer/i)).toBeVisible();
  expect(screen.queryByLabelText(/^study\*?$/i)).not.toBeInTheDocument();
});

it("asks for a study or a room, never both", async () => {
  /* One destination, not two (NAP-214). Recording a room alongside a study was
     a second question nobody was asking, and an optional field that is almost
     always blank is a field that is almost always noise. */
  render(<TransferFormContent kind="deliveries" />);
  await screen.findByText("New Delivery");

  fireEvent.change(screen.getByLabelText(/deliver to/i), {
    target: { value: "study" },
  });
  expect(screen.getByLabelText(/^study\*?$/i)).toBeVisible();
  expect(screen.queryByLabelText(/room/i)).not.toBeInTheDocument();

  fireEvent.change(screen.getByLabelText(/deliver to/i), {
    target: { value: "room" },
  });
  expect(screen.getByLabelText(/facility room/i)).toBeVisible();
  expect(screen.queryByLabelText(/^study\*?$/i)).not.toBeInTheDocument();
});

// ── What gets sent ───────────────────────────────────────────────────────────

it("stamps the study on every line, not on the header", async () => {
  /* The server keeps the attribution on the move so a backorder copies it.
     Reverting the `study_id` spread in the moves map makes this fail. */
  render(<TransferFormContent kind="deliveries" />);
  await screen.findByText("New Delivery");

  fireEvent.change(screen.getByLabelText(/deliver to/i), {
    target: { value: "study" },
  });
  fireEvent.change(screen.getByLabelText(/^study\*?$/i), {
    target: { value: "s-tox" },
  });
  await addVarnish();

  fireEvent.click(screen.getByRole("button", { name: /create delivery/i }));

  await waitFor(() => expect(createTransfer).toHaveBeenCalled());
  const [, payload] = (createTransfer as jest.Mock).mock.calls[0];

  expect(payload.moves[0].study_id).toBe("s-tox");
  // One or the other: a study issue carries no room.
  expect(payload.moves[0].room_id).toBeUndefined();
  // An issue has no counterparty — nobody received it and no invoice is coming.
  expect(payload.partner_id).toBeNull();
});

it("sends no attribution on an ordinary customer delivery", async () => {
  /* The control. Without it, the assertions above would also hold for a form
     that stamped a study on everything. */
  render(<TransferFormContent kind="deliveries" />);
  await screen.findByText("New Delivery");
  fireEvent.change(screen.getByLabelText(/deliver to/i), {
    target: { value: "customer" },
  });
  await pickPartner("customer");

  await addVarnish();
  fireEvent.click(screen.getByRole("button", { name: /create delivery/i }));

  await waitFor(() => expect(createTransfer).toHaveBeenCalled());
  const [, payload] = (createTransfer as jest.Mock).mock.calls[0];

  expect(payload.moves[0].study_id).toBeUndefined();
  expect(payload.moves[0].room_id).toBeUndefined();
});

it("drops a study that was picked and then switched away from", async () => {
  /* Switching back to a customer must not leave the study on the payload —
     it would tag a sale as consumption and take it out of settlement, which
     is the one thing this feature must never do by accident. */
  render(<TransferFormContent kind="deliveries" />);
  await screen.findByText("New Delivery");

  fireEvent.change(screen.getByLabelText(/deliver to/i), {
    target: { value: "study" },
  });
  fireEvent.change(screen.getByLabelText(/^study\*?$/i), {
    target: { value: "s-tox" },
  });
  fireEvent.change(screen.getByLabelText(/deliver to/i), {
    target: { value: "customer" },
  });
  await pickPartner("customer");

  await addVarnish();
  fireEvent.click(screen.getByRole("button", { name: /create delivery/i }));

  await waitFor(() => expect(createTransfer).toHaveBeenCalled());
  const [, payload] = (createTransfer as jest.Mock).mock.calls[0];

  expect(payload.moves[0].study_id).toBeUndefined();
});

// ── A half-answered issue ────────────────────────────────────────────────────

it("refuses an issue with no study named", async () => {
  /* The goods would leave the shelf with nothing recording why. Caught on the
     screen the operator is already looking at rather than by the server. */
  render(<TransferFormContent kind="deliveries" />);
  await screen.findByText("New Delivery");

  fireEvent.change(screen.getByLabelText(/deliver to/i), {
    target: { value: "study" },
  });
  await addVarnish();

  fireEvent.click(screen.getByRole("button", { name: /create delivery/i }));

  expect(await screen.findByText(/pick the study this stock is for/i)).toBeVisible();
  expect(createTransfer).not.toHaveBeenCalled();
});

it("names an unwon study by its title", async () => {
  /* A study has no number until it is won, and stock can go out before then.
     A blank option would make it unpickable. */
  render(<TransferFormContent kind="deliveries" />);
  await screen.findByText("New Delivery");

  fireEvent.change(screen.getByLabelText(/deliver to/i), {
    target: { value: "study" },
  });

  expect(
    screen.getByRole("option", { name: "Unwon pilot" }),
  ).toBeInTheDocument();
  expect(
    screen.getByRole("option", { name: "NAP-8841 — Toxicology, 28 day" }),
  ).toBeInTheDocument();
});

// ── Receiving in batches (NAP-211) ───────────────────────────────────────────

it("offers a batch unit only for a product that has a batch size", async () => {
  /* A Units/Batches toggle on a product with no batch size is a choice that
     does not exist. The form asks the server which products have one before
     it offers anything.

     Reverting the `batchSizes[line.productId] &&` guard makes this fail:
     the toggle appears on a product the server would 422. */
  (fetchBatchSizes as jest.Mock).mockResolvedValue({});

  render(<TransferFormContent kind="receipts" />);
  await screen.findByText("New Receipt");
  await addVarnish();

  expect(
    screen.queryByLabelText(/quantity unit for varnish/i),
  ).not.toBeInTheDocument();
});

it("sends batches as batches and lets the server do the arithmetic", async () => {
  /* The conversion happens once, on the server. This side never multiplies —
     if it did, the figure would be converted twice the day someone changed
     the batch size between render and submit. */
  (fetchBatchSizes as jest.Mock).mockResolvedValue({ v1: "500" });

  render(<TransferFormContent kind="receipts" />);
  await screen.findByText("New Receipt");
  await pickPartner("vendor");
  await addVarnish();

  const unit = await screen.findByLabelText(/quantity unit for varnish/i);
  fireEvent.change(unit, { target: { value: "batches" } });
  fireEvent.change(screen.getByLabelText(/demand quantity for varnish/i), {
    target: { value: "5" },
  });

  // The operator sees what will be stored before they commit to it.
  expect(await screen.findByText(/2500 units/)).toBeInTheDocument();

  fireEvent.click(screen.getByRole("button", { name: /create receipt/i }));

  await waitFor(() => expect(createTransfer).toHaveBeenCalled());
  const [, payload] = (createTransfer as jest.Mock).mock.calls[0];

  expect(payload.moves[0].product_uom_qty).toBe("5");
  expect(payload.moves[0].qty_unit).toBe("batches");
});

it("omits qty_unit when the quantity is in units", async () => {
  /* The control, and not only tidiness: "units" is the server's default, so
     sending it on every line would be noise — and this pins that the batch
     path is not silently on. */
  (fetchBatchSizes as jest.Mock).mockResolvedValue({ v1: "500" });

  render(<TransferFormContent kind="receipts" />);
  await screen.findByText("New Receipt");
  await pickPartner("vendor");
  await addVarnish();
  await screen.findByLabelText(/quantity unit for varnish/i);

  fireEvent.click(screen.getByRole("button", { name: /create receipt/i }));

  await waitFor(() => expect(createTransfer).toHaveBeenCalled());
  const [, payload] = (createTransfer as jest.Mock).mock.calls[0];

  expect(payload.moves[0].qty_unit).toBeUndefined();
});
