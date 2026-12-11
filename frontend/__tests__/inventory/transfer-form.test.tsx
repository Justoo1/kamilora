import { render, screen, fireEvent, waitFor } from "@/test-utils";
import { TransferFormContent } from "@/app/(dashboard)/inventory/components/TransferFormContent";

const mockPush = jest.fn();
jest.mock("next/navigation", () => ({
  // The transfer form reads `picking_type_id` off the URL (NAP-214).
  // Empty here, so it falls back to the direction's first type.
  useSearchParams: jest.fn(() => new URLSearchParams()),
  usePathname: jest.fn(() => "/inventory/receipts/new"),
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
    // Deliveries load these for the "This delivery is for" picker (NAP-213).
    // Mocked here so the form's own fetch does not reach the api client.
    fetchIssuableStudies: jest.fn().mockResolvedValue([]),
    fetchIssuableRooms: jest.fn().mockResolvedValue([]),
    attachOriginDocument: jest.fn(),
  };
});

jest.mock("@/lib/partners", () => ({
  getPartners: jest.fn(),
}));

jest.mock("@/lib/products", () => ({
  ...jest.requireActual("@/lib/products"),
  searchProducts: jest.fn(),
}));

// The Responsible picker on Additional Info. Listing people needs the `users`
// app, a separate grant, so the component treats failure as ordinary.
jest.mock("@/lib/sop-tracker", () => ({
  ...jest.requireActual("@/lib/sop-tracker"),
  listAllUsers: jest.fn(),
}));

import {
  attachOriginDocument,
  createTransfer,
  fetchStockLocations,
  fetchPickingTypes,
} from "@/lib/inventory";
import { getPartners } from "@/lib/partners";
import { searchProducts } from "@/lib/products";
import { listAllUsers } from "@/lib/sop-tracker";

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

const LOCATIONS = [
  { id: "l1", name: "Stock", complete_name: "WH/Stock", usage: "internal" },
  { id: "l2", name: "Shelf 3", complete_name: "WH/Stock/Shelf 3", usage: "internal" },
];

const VENDOR = {
  id: "pa1",
  name: "Stratton Labware",
  partner_type: "company",
  ref: "V-1",
  is_vendor: true,
  is_customer: false,
};

const VARNISH = {
  variant_id: "v1",
  product_tmpl_id: "t1",
  display_name: "Varnish",
  default_code: "VRN",
  barcode: null,
};

/** A receipt names its vendor and a sale its customer — both are required. */
async function pickPartner(kind: "vendor" | "customer") {
  fireEvent.change(screen.getByPlaceholderText(new RegExp(`search or select a ${kind}`, "i")), {
    target: { value: "strat" },
  });
  fireEvent.mouseDown(await screen.findByText(VENDOR.name));
}

async function addVarnish() {
  // The picker sits UNDER the grid now — it is the reference's "Add row", not
  // a search box floating above a list.
  fireEvent.change(screen.getByPlaceholderText(/add a product/i), {
    target: { value: "varn" },
  });
  // By role, not by text — once a line exists, "Varnish" is also in the table.
  fireEvent.click(await screen.findByRole("button", { name: "Varnish" }));
}

const PICKING_TYPES = [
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
    id: "pt-int",
    name: "Internal",
    code: "internal",
    sequence: 3,
    sequence_code: "INT",
    sequence_number: 0,
    warehouse_id: "w1",
    warehouse_name: "ATTS Warehouse",
    default_location_src_id: "l1",
    default_location_dest_id: "l2",
  },
];

beforeEach(() => {
  jest.clearAllMocks();
  mockUseAuth.mockReturnValue(withPerms(["read", "create", "update"]));
  (fetchStockLocations as jest.Mock).mockResolvedValue(LOCATIONS);
  (fetchPickingTypes as jest.Mock).mockResolvedValue(PICKING_TYPES);
  (getPartners as jest.Mock).mockResolvedValue({ items: [VENDOR] });
  (searchProducts as jest.Mock).mockResolvedValue([VARNISH]);
  (createTransfer as jest.Mock).mockResolvedValue({ id: "p9" });
  (listAllUsers as jest.Mock).mockResolvedValue([]);
});

it("creates a receipt with a vendor, a source document and a line", async () => {
  render(<TransferFormContent kind="receipts" />);
  await screen.findByText("New Receipt");

  fireEvent.change(screen.getByPlaceholderText(/search or select a vendor/i), {
    target: { value: "strat" },
  });
  fireEvent.mouseDown(await screen.findByText(VENDOR.name));

  fireEvent.change(screen.getByLabelText(/source document/i), {
    target: { value: "PO-1234" },
  });
  fireEvent.change(screen.getByLabelText(/scheduled date/i), {
    target: { value: "2026-08-20" },
  });
  await addVarnish();

  fireEvent.click(screen.getByRole("button", { name: /create receipt/i }));

  await waitFor(() =>
    expect(createTransfer).toHaveBeenCalledWith("receipts", {
      origin: "PO-1234",
      partner_id: VENDOR.id,
      // Responsible defaults to the signed-in user, as Odoo's does.
      user_id: "u1",
      scheduled_date: "2026-08-20",
      picking_type_id: "pt-in",
      // A receipt's editable end is where goods land.
      location_dest_id: "l1",
      moves: [{ product_id: "v1", product_uom_qty: "1" }],
    }),
  );
  await waitFor(() => expect(mockPush).toHaveBeenCalledWith("/inventory/receipts/p9"));
});

it("sends the source end on a delivery instead", async () => {
  render(<TransferFormContent kind="deliveries" />);
  await screen.findByText("New Delivery");
  // A sale: a delivery starts on a study, which would ask for one.
  fireEvent.change(screen.getByLabelText(/deliver to/i), {
    target: { value: "customer" },
  });
  await pickPartner("customer");
  await addVarnish();

  fireEvent.click(screen.getByRole("button", { name: /create delivery/i }));

  await waitFor(() =>
    expect(createTransfer).toHaveBeenCalledWith(
      "deliveries",
      expect.objectContaining({ location_id: "l1" }),
    ),
  );
});

it("calls the partner field Partner on every board", async () => {
  /* Odoo switches this label per direction — "Receive From" inbound, "Delivery
     Address" outbound. We do not (NAP-214): it is the same field holding the
     same kind of record, and three names for it meant three things to learn. */
  const { unmount } = render(<TransferFormContent kind="receipts" />);
  expect(await screen.findByText("Partner")).toBeInTheDocument();
  expect(screen.queryByText("Receive From")).not.toBeInTheDocument();
  unmount();

  const second = render(<TransferFormContent kind="deliveries" />);
  await screen.findByText("New Delivery");
  // Only a sale has a partner; a delivery starts on a study.
  fireEvent.change(screen.getByLabelText(/deliver to/i), {
    target: { value: "customer" },
  });
  expect(screen.getByText("Partner")).toBeInTheDocument();
  expect(screen.queryByText("Delivery Address")).not.toBeInTheDocument();
  second.unmount();

  render(<TransferFormContent kind="internal-transfers" />);
  await screen.findByText("New Internal Transfer");
  /* Nobody is on the other end of the goods — which was the reason this field
     carried the vague label "Contact", and is the reason it should not be here
     at all. Both ends are our own shelves, so a vendor-or-customer picker
     answers a question the transfer never asks. Odoo leaves it off the internal
     form for the same reason (NAP-205). */
  expect(screen.queryByText("Contact")).not.toBeInTheDocument();
  expect(screen.queryByLabelText(/receive from|delivery address/i)).not.toBeInTheDocument();
});

it("shows the operation type rather than asking for it", async () => {
  /* Read-only since NAP-214: the operator reached this form from a board that
     is already one operation type, so offering the choice again invited them
     to contradict the thing they just clicked. Still displayed, because the
     type decides the reference series and the default shelves.

     Reverting it to a <select> makes the queryByRole below fail. */
  render(<TransferFormContent kind="receipts" />);
  await screen.findByText("New Receipt");

  expect(screen.getByText("Operation Type")).toBeInTheDocument();
  expect(screen.getByText("ATTS Warehouse: Receipts")).toBeInTheDocument();
  // No control — and in particular not one offering the other direction.
  expect(
    screen.queryByRole("combobox", { name: /operation type/i }),
  ).not.toBeInTheDocument();
  expect(screen.queryByText("Delivery Orders")).not.toBeInTheDocument();
});

// ── The notebook (Operations / Additional Info) ────────────────────────────────

it("opens on Operations, with Responsible behind Additional Info", async () => {
  render(<TransferFormContent kind="receipts" />);
  await screen.findByText("New Receipt");

  // The work is what you land on; the paperwork is one click away.
  expect(screen.getByPlaceholderText(/add a product/i)).toBeInTheDocument();
  expect(screen.queryByLabelText(/responsible/i)).not.toBeInTheDocument();

  fireEvent.click(screen.getByRole("tab", { name: /additional info/i }));

  expect(screen.getByLabelText(/responsible/i)).toBeInTheDocument();
  expect(
    screen.queryByPlaceholderText(/add a product/i),
  ).not.toBeInTheDocument();
});

it("prepopulates Responsible with the signed-in user", async () => {
  (listAllUsers as jest.Mock).mockResolvedValue([
    { id: "u1", email: "nat@example.com", full_name: "Nat Artey" },
    { id: "u2", email: "other@example.com", full_name: "Someone Else" },
  ]);

  render(<TransferFormContent kind="receipts" />);
  await screen.findByText("New Receipt");
  fireEvent.click(screen.getByRole("tab", { name: /additional info/i }));

  await waitFor(() =>
    expect(screen.getByLabelText(/responsible/i)).toHaveValue("u1"),
  );

  // Everyone is shown under their own name, the signed-in user included — the
  // selection is what carries the default, so the label must not decorate it.
  const select = screen.getByLabelText(/responsible/i) as HTMLSelectElement;
  expect(select.selectedOptions[0].text).toBe("Nat Artey");
  expect(Array.from(select.options).map((o) => o.text)).toEqual([
    "— Nobody —",
    "Nat Artey",
    "Someone Else",
  ]);
});

it("lists people by name, in a stable order", async () => {
  (listAllUsers as jest.Mock).mockResolvedValue([
    { id: "u2", email: "zoe@example.com", full_name: "Zoe Last" },
    { id: "u0", email: "aaron@example.com", full_name: "Aaron First" },
    { id: "u1", email: "nat@example.com", full_name: "Nat Artey" },
  ]);

  render(<TransferFormContent kind="receipts" />);
  await screen.findByText("New Receipt");
  fireEvent.click(screen.getByRole("tab", { name: /additional info/i }));

  const select = (await screen.findByLabelText(
    /responsible/i,
  )) as HTMLSelectElement;
  // Still defaulted to the signed-in user, who is not first in the list.
  await waitFor(() => expect(select).toHaveValue("u1"));
  expect(Array.from(select.options).map((o) => o.text)).toEqual([
    "— Nobody —",
    "Aaron First",
    "Nat Artey",
    "Zoe Last",
  ]);
});

it("falls back to the email when someone has no name", async () => {
  (listAllUsers as jest.Mock).mockResolvedValue([
    { id: "u1", email: "nat@example.com", full_name: "Nat Artey" },
    // The tenant's admin account really is like this.
    { id: "u9", email: "admin@kamilorademo.com", full_name: null },
  ]);

  render(<TransferFormContent kind="receipts" />);
  await screen.findByText("New Receipt");
  fireEvent.click(screen.getByRole("tab", { name: /additional info/i }));

  const select = (await screen.findByLabelText(
    /responsible/i,
  )) as HTMLSelectElement;
  await waitFor(() => expect(select).toHaveValue("u1"));
  expect(Array.from(select.options).map((o) => o.text)).toContain(
    "admin@kamilorademo.com",
  );
});

it("still shows Responsible when the user list is forbidden", async () => {
  // Listing people needs the `users` app. Not having it must not leave an empty
  // control that reads as "there is nobody".
  const { ApiError } = jest.requireActual("@/lib/api-client");
  (listAllUsers as jest.Mock).mockRejectedValue(new ApiError(403, "Forbidden"));
  mockUseAuth.mockReturnValue({
    state: {
      status: "authenticated",
      user: {
        id: "u1",
        email: "nat@example.com",
        full_name: "Nat Artey",
        is_admin: false,
        groups: [{ app_name: "inventory", permissions: ["read", "create", "update"] }],
      },
      accessToken: "t",
    },
  });

  render(<TransferFormContent kind="receipts" />);
  await screen.findByText("New Receipt");
  fireEvent.click(screen.getByRole("tab", { name: /additional info/i }));

  expect(await screen.findByDisplayValue("Nat Artey")).toBeInTheDocument();
  expect(screen.getByText(/defaulted to you/i)).toBeInTheDocument();
});

// ── Internal transfers ────────────────────────────────────────────────────────

it("sends both ends on an internal transfer", async () => {
  render(<TransferFormContent kind="internal-transfers" />);
  await screen.findByText("New Internal Transfer");

  fireEvent.change(screen.getByLabelText(/destination shelf/i), {
    target: { value: "l2" },
  });
  await addVarnish();

  fireEvent.click(screen.getByRole("button", { name: /create transfer/i }));

  await waitFor(() =>
    expect(createTransfer).toHaveBeenCalledWith(
      "internal-transfers",
      expect.objectContaining({
        picking_type_id: "pt-int",
        location_id: "l1",
        location_dest_id: "l2",
      }),
    ),
  );
});

it("opens with two different ends, from the operation type", async () => {
  // Prefilled from pt-int (l1 → l2) rather than both landing on the first
  // location, which would greet the operator with a warning about their own
  // untouched form.
  render(<TransferFormContent kind="internal-transfers" />);
  await screen.findByText("New Internal Transfer");

  await waitFor(() =>
    expect(screen.getByLabelText(/source shelf/i)).toHaveValue("l1"),
  );
  expect(screen.getByLabelText(/destination shelf/i)).toHaveValue("l2");
  expect(screen.queryByText(/source and destination are the same/i)).not.toBeInTheDocument();
});

it("refuses an internal transfer that would not move anything", async () => {
  render(<TransferFormContent kind="internal-transfers" />);
  await screen.findByText("New Internal Transfer");

  // Point the destination back at the source.
  await waitFor(() =>
    expect(screen.getByLabelText(/source shelf/i)).toHaveValue("l1"),
  );
  fireEvent.change(screen.getByLabelText(/destination shelf/i), {
    target: { value: "l1" },
  });
  await addVarnish();
  fireEvent.click(screen.getByRole("button", { name: /create transfer/i }));

  expect(
    await screen.findByText(/pick two different shelves/i),
  ).toBeInTheDocument();
  expect(createTransfer).not.toHaveBeenCalled();
});

it("offers customers on a delivery, vendors on a receipt", async () => {
  const { unmount } = render(<TransferFormContent kind="receipts" />);
  await screen.findByText("New Receipt");
  expect(screen.getByPlaceholderText(/search or select a vendor/i)).toBeInTheDocument();
  unmount();

  render(<TransferFormContent kind="deliveries" />);
  await screen.findByText("New Delivery");
  fireEvent.change(screen.getByLabelText(/deliver to/i), {
    target: { value: "customer" },
  });
  expect(screen.getByPlaceholderText(/search or select a customer/i)).toBeInTheDocument();
});

it("asks for the vendor before creating a receipt", async () => {
  /* A receipt from nobody showed as a dash on every board, with nothing to
     fill it in from later. */
  render(<TransferFormContent kind="receipts" />);
  await screen.findByText("New Receipt");
  await addVarnish();

  fireEvent.click(screen.getByRole("button", { name: /create receipt/i }));

  expect(await screen.findByText(/pick the vendor this receipt is from/i)).toBeInTheDocument();
  expect(createTransfer).not.toHaveBeenCalled();
});

it("asks for the customer before creating a sale", async () => {
  render(<TransferFormContent kind="deliveries" />);
  await screen.findByText("New Delivery");
  fireEvent.change(screen.getByLabelText(/deliver to/i), {
    target: { value: "customer" },
  });
  await addVarnish();

  fireEvent.click(screen.getByRole("button", { name: /create delivery/i }));

  expect(
    await screen.findByText(/pick the customer this delivery is for/i),
  ).toBeInTheDocument();
  expect(createTransfer).not.toHaveBeenCalled();
});

it("leaves the source document optional", async () => {
  render(<TransferFormContent kind="receipts" />);
  await screen.findByText("New Receipt");
  await pickPartner("vendor");
  await addVarnish();

  fireEvent.click(screen.getByRole("button", { name: /create receipt/i }));

  await waitFor(() =>
    expect(createTransfer).toHaveBeenCalledWith(
      "receipts",
      expect.objectContaining({ partner_id: VENDOR.id, origin: null }),
    ),
  );
});

it("refuses to create an empty transfer", async () => {
  render(<TransferFormContent kind="receipts" />);
  await screen.findByText("New Receipt");

  fireEvent.click(screen.getByRole("button", { name: /create receipt/i }));

  expect(await screen.findByText(/add at least one product/i)).toBeInTheDocument();
  expect(createTransfer).not.toHaveBeenCalled();
});

it("bumps the quantity instead of duplicating a product", async () => {
  render(<TransferFormContent kind="receipts" />);
  await screen.findByText("New Receipt");
  await addVarnish();
  await addVarnish();

  expect(screen.getAllByText("Varnish")).toHaveLength(1);
  expect(screen.getByLabelText(/demand quantity for varnish/i)).toHaveValue(2);
});

it("lets a line be removed", async () => {
  render(<TransferFormContent kind="receipts" />);
  await screen.findByText("New Receipt");
  await addVarnish();

  fireEvent.click(screen.getByLabelText(/remove varnish/i));

  expect(await screen.findByText(/no products yet/i)).toBeInTheDocument();
});

it("surfaces the server's rejection", async () => {
  (createTransfer as jest.Mock).mockRejectedValue(
    new Error("'Acme' is not marked as a vendor, so they cannot be set on a receipt."),
  );

  render(<TransferFormContent kind="receipts" />);
  await screen.findByText("New Receipt");
  await pickPartner("vendor");
  await addVarnish();

  fireEvent.click(screen.getByRole("button", { name: /create receipt/i }));

  expect(await screen.findByText(/is not marked as a vendor/i)).toBeInTheDocument();
});

it("does not offer the form without create rights", async () => {
  mockUseAuth.mockReturnValue(withPerms(["read"]));

  render(<TransferFormContent kind="receipts" />);

  expect(
    await screen.findByText(/don't have permission to create transfers/i),
  ).toBeInTheDocument();
});

/* ── The source document, as a file ──────────────────────────────────────────
 *
 * `origin` is a reference someone types, which works when the vendor quotes a
 * number and not at all when they email a PDF. That left the operator typing
 * something approximate into the field and filing the real thing somewhere
 * else, where the two drift apart.
 */

/** A receipt with one line, ready to submit. */
const renderForm = async () => {
  render(<TransferFormContent kind="receipts" />);
  await screen.findByText("New Receipt");
  await pickPartner("vendor");
  await addVarnish();
};

const submitForm = async () => {
  fireEvent.click(screen.getByRole("button", { name: /create receipt/i }));
  await waitFor(() => expect(createTransfer).toHaveBeenCalled());
};

const pickFile = (name = "PO-1188.pdf", type = "application/pdf") => {
  const input = document.querySelector(
    'input[type="file"]',
  ) as HTMLInputElement;
  const file = new File(["%PDF-1.4"], name, { type });
  Object.defineProperty(input, "files", { value: [file], configurable: true });
  fireEvent.change(input);
  return file;
};

it("takes a file as well as a typed reference", async () => {
  await renderForm();

  fireEvent.click(screen.getByText(/attach a file/i));
  pickFile();

  /* Named on screen before anything is saved, so it is obvious the right file
     was chosen. */
  expect(await screen.findByText("PO-1188.pdf")).toBeInTheDocument();
});

it("lets a wrongly chosen file be taken off again", async () => {
  await renderForm();
  pickFile();
  await screen.findByText("PO-1188.pdf");

  fireEvent.click(
    screen.getByRole("button", { name: /remove the attached document/i }),
  );

  expect(screen.queryByText("PO-1188.pdf")).not.toBeInTheDocument();
  expect(screen.getByText(/attach a file/i)).toBeInTheDocument();
});

it("uploads the file once the transfer has an id to hang it on", async () => {
  (createTransfer as jest.Mock).mockResolvedValue({ id: "p9", name: "WH/IN/00009" });
  (attachOriginDocument as jest.Mock).mockResolvedValue({ id: "p9" });
  await renderForm();

  const file = pickFile();
  await screen.findByText("PO-1188.pdf");
  await submitForm();

  /* Two calls, in that order: there is nothing to attach a file to until the
     server has given the document an id. */
  await waitFor(() => expect(attachOriginDocument).toHaveBeenCalled());
  expect(attachOriginDocument).toHaveBeenCalledWith("receipts", "p9", file);
});

it("says the transfer was saved when only the file was refused", async () => {
  (createTransfer as jest.Mock).mockResolvedValue({ id: "p9", name: "WH/IN/00009" });
  (attachOriginDocument as jest.Mock).mockRejectedValue(
    new Error("Unsupported file type"),
  );
  await renderForm();

  pickFile();
  await screen.findByText("PO-1188.pdf");
  await submitForm();

  /* The transfer is already saved by then. Reporting this as "failed to create
     the transfer" would send someone off to make a second one. */
  const message = await screen.findByText(/WH\/IN\/00009 was created/i);
  expect(message).toHaveTextContent(/not attached/i);
  expect(mockPush).not.toHaveBeenCalled();
});

it("creates without one when nothing is attached", async () => {
  (createTransfer as jest.Mock).mockResolvedValue({ id: "p9", name: "WH/IN/00009" });
  await renderForm();

  await submitForm();

  await waitFor(() => expect(createTransfer).toHaveBeenCalled());
  expect(attachOriginDocument).not.toHaveBeenCalled();
});
