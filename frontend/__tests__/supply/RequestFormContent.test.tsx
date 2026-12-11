/**
 * The request form's one trick: picking a product fills the vendor, price and
 * code from the cheapest supplier on file. These pin that it does, that a
 * product with no supplier says so and asks for both, and that the form's
 * own guard refuses to submit without a date or a vendor.
 */

import { fireEvent, render, screen, waitFor } from "@/test-utils";
import { RequestFormContent } from "@/app/(dashboard)/supply/components/RequestFormContent";
import * as supply from "@/lib/supply-ordering";

// The pickers are served by this module's own lookups (a requester holds no
// Products or Contacts right), so only this one lib is mocked.
jest.mock("@/lib/supply-ordering", () => ({
  ...jest.requireActual("@/lib/supply-ordering"),
  fetchPrefill: jest.fn(),
  createItemRequest: jest.fn(),
  fetchItemRequest: jest.fn(),
  lookupProducts: jest.fn(),
  lookupVendors: jest.fn(async () => []),
  lookupStudies: jest.fn(async () => []),
}));
// The editor is a contenteditable; a textarea stands in so jsdom can type.
jest.mock("@/components/shared/RichTextEditor", () => ({
  RichTextEditor: ({
    value,
    onChange,
    placeholder,
  }: {
    value: string;
    onChange: (v: string) => void;
    placeholder?: string;
  }) => (
    <textarea
      aria-label="Comments"
      placeholder={placeholder}
      value={value}
      onChange={(e) => onChange(e.target.value)}
    />
  ),
}));

const push = jest.fn();
jest.mock("next/navigation", () => ({
  useRouter: () => ({ push, back: jest.fn() }),
}));

const REQUESTER = [{ app_name: "supply_ordering", permissions: ["read", "create", "update"] }];
let mockGroups = REQUESTER;
afterEach(() => {
  mockGroups = REQUESTER;
});

jest.mock("@/context/auth-context", () => ({
  useAuth: () => ({
    state: {
      status: "authenticated",
      user: {
        id: "user-1",
        is_admin: false,
        groups: mockGroups,
      },
    },
  }),
}));

const fetchPrefill = supply.fetchPrefill as jest.Mock;
const createItemRequest = supply.createItemRequest as jest.Mock;
const searchProducts = supply.lookupProducts as jest.Mock;

const GLOVES = {
  variant_id: "var-1",
  product_tmpl_id: "tmpl-1",
  display_name: "Nitrile gloves, medium",
  default_code: "GLV-M",
  barcode: null,
};

function futureDate(): string {
  const d = new Date();
  d.setDate(d.getDate() + 7);
  return d.toISOString().slice(0, 10);
}

async function pickGloves() {
  fireEvent.change(screen.getByPlaceholderText("Search purchasable products…"), {
    target: { value: "glov" },
  });
  fireEvent.click(await screen.findByRole("button", { name: /Nitrile gloves, medium/ }));
}

beforeEach(() => {
  jest.clearAllMocks();
  searchProducts.mockResolvedValue([GLOVES]);
  createItemRequest.mockResolvedValue({ id: "req-1" });
});

describe("RequestFormContent — prefill from the supplier", () => {
  it("fills vendor, price and code when the product has a supplier, and submits them", async () => {
    fetchPrefill.mockResolvedValue({
      product_id: "var-1",
      product_name: "Nitrile gloves, medium",
      vendor_id: "vendor-1",
      vendor_name: "VWR International",
      unit_price: "12.50",
      product_code: "VWR-GLV-M",
      currency: "USD",
      has_supplier: true,
    });

    render(<RequestFormContent />);
    await pickGloves();

    await waitFor(() => expect(fetchPrefill).toHaveBeenCalledWith({ product_id: "var-1", quantity: "1" }));
    expect(await screen.findByText(/filled from VWR International/)).toBeInTheDocument();
    expect(screen.getByText("VWR International")).toBeInTheDocument();
    expect(screen.getByLabelText(/^Unit price/)).toHaveValue(12.5);
    expect(screen.getByLabelText(/^Product code/)).toHaveValue("VWR-GLV-M");

    // No date yet: the form refuses and says why, and nothing is sent.
    fireEvent.click(screen.getByRole("button", { name: /submit request/i }));
    expect(await screen.findByText("Say when it is needed.")).toBeInTheDocument();
    expect(createItemRequest).not.toHaveBeenCalled();

    const date = futureDate();
    fireEvent.change(screen.getByLabelText(/^Date needed/), { target: { value: date } });
    fireEvent.change(screen.getByLabelText(/^Quantity/), { target: { value: "4" } });
    fireEvent.click(screen.getByRole("button", { name: /submit request/i }));

    await waitFor(() => expect(createItemRequest).toHaveBeenCalledTimes(1));
    expect(createItemRequest).toHaveBeenCalledWith({
      product_id: "var-1",
      quantity: "4",
      date_needed: date,
      vendor_id: "vendor-1",
      unit_price: "12.5",
      product_code: "VWR-GLV-M",
      study_id: null,
      auto_create_po: false,
      comments: null,
    });
    await waitFor(() => expect(push).toHaveBeenCalledWith("/supply/requests/req-1"));
  });

  it("says when there is no supplier and asks for a vendor and a price", async () => {
    fetchPrefill.mockResolvedValue({
      product_id: "var-1",
      product_name: "Nitrile gloves, medium",
      vendor_id: null,
      vendor_name: null,
      unit_price: null,
      product_code: "GLV-M",
      currency: null,
      has_supplier: false,
    });

    render(<RequestFormContent />);
    await pickGloves();

    expect(await screen.findByText(/No supplier is on file/)).toBeInTheDocument();
    expect(screen.getByLabelText(/^Unit price/)).toHaveValue(null);
    // The product's own code still fills; only the vendor's price is missing.
    expect(screen.getByLabelText(/^Product code/)).toHaveValue("GLV-M");

    fireEvent.change(screen.getByLabelText(/^Date needed/), { target: { value: futureDate() } });
    fireEvent.click(screen.getByRole("button", { name: /submit request/i }));
    expect(await screen.findByText("Pick a vendor.")).toBeInTheDocument();
    expect(screen.getByText("Enter a unit price (0 if unknown).")).toBeInTheDocument();
    expect(createItemRequest).not.toHaveBeenCalled();
  });

  it("hides the auto-PO switch from a requester", async () => {
    fetchPrefill.mockResolvedValue({
      product_id: "var-1",
      product_name: "x",
      vendor_id: null,
      vendor_name: null,
      unit_price: null,
      product_code: null,
      currency: null,
      has_supplier: false,
    });
    render(<RequestFormContent />);
    expect(screen.queryByLabelText(/Create the purchase order on approval/)).not.toBeInTheDocument();
  });

  // Odoo drew "Auto Create PO upon Approval" for its Manager group only; an
  // Approver who is not also a Manager never saw it.
  it.each([
    ["an approver", ["read", "create", "update", "approve", "order"], false],
    ["a manager", ["read", "create", "update", "auto_po", "archive", "delete"], true],
  ])("shows the auto-PO switch to %s only if they hold auto_po", (_who, permissions, shown) => {
    mockGroups = [{ app_name: "supply_ordering", permissions }];
    render(<RequestFormContent />);
    const box = screen.queryByLabelText(/Create the purchase order on approval/);
    if (shown) expect(box).toBeVisible();
    else expect(box).not.toBeInTheDocument();
  });
});

describe("RequestFormContent — when the edit page is locked", () => {
  function existing(overrides: Partial<supply.ItemRequest>): supply.ItemRequest {
    return {
      id: "r1",
      name: "IR00005",
      state: "submitted",
      state_label: "Submitted",
      requester_id: "user-2",
      requester_name: "Morgan Manager",
      product_id: "var-1",
      product_name: "Nitrile gloves, medium",
      product_code: "VWR-GLV-M",
      quantity: "4",
      unit_price: "12.50",
      calculated_total: "50.00",
      vendor_id: "vendor-1",
      vendor_name: "VWR International",
      date_needed: futureDate(),
      study_id: null,
      study_number: null,
      study_title: null,
      auto_create_po: false,
      comments: null,
      approved_by_id: null,
      approved_by_name: null,
      approved_at: null,
      rejected_by_id: null,
      rejected_by_name: null,
      rejected_at: null,
      is_active: true,
      created_at: null,
      updated_at: null,
      purchase_order_line_id: null,
      purchase_order_id: null,
      purchase_order_name: null,
      purchase_order_state: null,
      qty_received: null,
      qty_from_stock: "0",
      qty_to_order: "4",
      issue_picking_id: null,
      issue_picking_name: null,
      issue_state: null,
      qty_held: null,
      qty_issued: null,
      qty_in_stock: null,
      lock_reason: null,
      can_order: false,
      can_detach: false,
      stock_only: false,
      can_edit: false,
      can_approve: false,
      can_reject: false,
      can_archive: false,
      can_delete: false,
      ...overrides,
    };
  }

  // Typing the edit address of someone else's submitted request used to read
  // "IR00005 has been approved" (How-to Guide dry run, 2026-10-12).
  it("tells a reader who did not raise the request why it is locked, not that it was approved", async () => {
    (supply.fetchItemRequest as jest.Mock).mockResolvedValue(existing({}));
    render(<RequestFormContent requestId="r1" />);
    expect(await screen.findByText("Only the requester, or an approver, may edit this request.")).toBeVisible();
    expect(screen.queryByText(/has been approved/)).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Save changes" })).toBeDisabled();
  });

  it("tells the requester their approved request is the approver's to change", async () => {
    (supply.fetchItemRequest as jest.Mock).mockResolvedValue(
      existing({ requester_id: "user-1", state: "approved", state_label: "Approved" }),
    );
    render(<RequestFormContent requestId="r1" />);
    expect(
      await screen.findByText("IR00005 has been approved. Ask an approver to change it, or raise a new request."),
    ).toBeVisible();
  });

  // Stock first: the server says where the request is held.
  it("shows the server's reason when the request is held in stock", async () => {
    const reason = "IR00005 has stock held on WH/OUT/00004; reject it to change it.";
    (supply.fetchItemRequest as jest.Mock).mockResolvedValue(
      existing({
        requester_id: "user-1",
        state: "approved",
        state_label: "Approved",
        issue_picking_id: "pk1",
        issue_picking_name: "WH/OUT/00004",
        lock_reason: reason,
      }),
    );
    render(<RequestFormContent requestId="r1" />);
    expect(await screen.findByText(reason)).toBeVisible();
    expect(screen.queryByText(/has been approved/)).not.toBeInTheDocument();
  });
});
