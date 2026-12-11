/**
 * A receipt names its source document before it is validated (Nii,
 * 2026-10-22): "we should let the Source document be a required field so that
 * even when user creates a receipt manually … they would have to attach or
 * enter the source document", asked at Validate "since user might want to
 * create even when the Source document is not in hand yet but on the way".
 * Receipts only.
 */

import { act, fireEvent, render, screen, waitFor } from "@/test-utils";
import { TransferDetailContent } from "@/app/(dashboard)/inventory/components/TransferDetailContent";

jest.mock("next/navigation", () => ({
  useSearchParams: jest.fn(() => new URLSearchParams()),
  usePathname: jest.fn(() => "/inventory/receipts/p1"),
  useRouter: jest.fn(() => ({ push: jest.fn(), replace: jest.fn() })),
}));

jest.mock("@/context/auth-context", () => ({
  useAuth: () => ({
    state: { status: "authenticated", user: { id: "u1", is_admin: true, groups: [] }, accessToken: "t" },
  }),
}));

jest.mock("@/lib/inventory", () => {
  const actual = jest.requireActual("@/lib/inventory");
  return {
    ...actual,
    fetchTransfer: jest.fn(),
    fetchStockLocations: jest.fn(),
    updateTransfer: jest.fn(),
    validateTransfer: jest.fn(),
    announceStockAlerts: jest.fn(),
  };
});

import { fetchStockLocations, fetchTransfer, updateTransfer, validateTransfer } from "@/lib/inventory";

// The tooltip measures its trigger; jsdom has no ResizeObserver.
beforeAll(() => {
  globalThis.ResizeObserver ??= class {
    observe() {}
    unobserve() {}
    disconnect() {}
  } as unknown as typeof ResizeObserver;
});

const REASON = "Add the source document first: its reference or the file.";

const transfer = (over: Record<string, unknown> = {}) => ({
  id: "p1",
  name: "WH/IN/00001",
  origin: null,
  origin_document: null,
  origin_document_name: null,
  partner_id: "pa1",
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
      is_tracked: false,
      move_lines: [],
    },
  ],
  ...over,
});

beforeEach(() => {
  jest.clearAllMocks();
  (fetchStockLocations as jest.Mock).mockResolvedValue([
    { id: "l1", name: "Stock", complete_name: "WH/Stock", usage: "internal" },
  ]);
  (validateTransfer as jest.Mock).mockResolvedValue({ status: "done", picking: transfer({ state: "done" }) });
});

async function open(over: Record<string, unknown> = {}, kind: "receipts" | "deliveries" = "receipts") {
  const picking = transfer(over);
  (fetchTransfer as jest.Mock).mockResolvedValue(picking);
  render(<TransferDetailContent transferId="p1" kind={kind} />);
  await screen.findByRole("heading", { name: picking.name as string });
  return screen.getByRole("button", { name: "Validate" });
}

it("holds Validate on a hand-made receipt with no source, and says why", async () => {
  const validate = await open();

  expect(validate).toBeDisabled();
  fireEvent.click(validate);
  expect(validateTransfer).not.toHaveBeenCalled();

  act(() => screen.getByLabelText(REASON).focus());
  expect((await screen.findByRole("tooltip")).textContent).toBe(REASON);
});

it("lets it through as soon as a reference is typed, and saves the reference first", async () => {
  // The save takes a moment; Validate must wait for it, not just follow it.
  let saved = false;
  let savedWhenValidated: boolean | null = null;
  (updateTransfer as jest.Mock).mockImplementation(
    () =>
      new Promise((resolve) =>
        setTimeout(() => {
          saved = true;
          resolve(transfer({ origin: "DN-2231" }));
        }, 20),
      ),
  );
  (validateTransfer as jest.Mock).mockImplementation(async () => {
    savedWhenValidated = saved;
    return { status: "done", picking: transfer({ origin: "DN-2231", state: "done" }) };
  });
  await open();
  const box = screen.getByLabelText("Source Document");

  fireEvent.change(box, { target: { value: "DN-2231" } });
  // Read again: the button loses its tooltip wrapper once it is enabled.
  const validate = screen.getByRole("button", { name: "Validate" });
  expect(validate).toBeEnabled();
  expect(screen.queryByLabelText(REASON)).not.toBeInTheDocument();
  // Pressing Validate takes the focus off the box, which saves it.
  fireEvent.blur(box);
  fireEvent.click(validate);

  await waitFor(() => expect(validateTransfer).toHaveBeenCalled());
  expect(updateTransfer).toHaveBeenCalledWith("receipts", "p1", { origin: "DN-2231" });
  expect(savedWhenValidated).toBe(true);
});

it("takes the file alone", async () => {
  const validate = await open({ origin_document: "/uploads/dn.pdf", origin_document_name: "DN-2231.pdf" });
  expect(validate).toBeEnabled();
});

it("is not held for a receipt that names its source", async () => {
  const validate = await open({ origin: "PO00012", purchase_order_id: "po1", purchase_order_name: "PO00012" });
  expect(validate).toBeEnabled();
});

it("treats spaces as no source", async () => {
  const validate = await open({ origin: "   " });
  expect(validate).toBeDisabled();
});

it("leaves deliveries alone", async () => {
  const validate = await open(
    {
      name: "WH/OUT/00001",
      picking_type_code: "outgoing",
      location_id: "l1",
      location_name: "WH/Stock",
      location_dest_id: "c1",
      location_dest_name: "Customers",
    },
    "deliveries",
  );
  expect(validate).toBeEnabled();
  expect(screen.queryByLabelText(REASON)).not.toBeInTheDocument();
});
