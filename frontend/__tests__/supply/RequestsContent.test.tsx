/**
 * The requests list: rows from the server, the status filter written to the
 * URL, and the bulk bar that only an approver sees.
 */

import { fireEvent, render, screen, waitFor, within } from "@/test-utils";
import { describeRfqs, RequestsContent } from "@/app/(dashboard)/supply/components/RequestsContent";
import * as supply from "@/lib/supply-ordering";

jest.mock("@/lib/supply-ordering", () => ({
  ...jest.requireActual("@/lib/supply-ordering"),
  fetchItemRequests: jest.fn(),
  fetchItemRequestCounts: jest.fn(),
  bulkItemRequests: jest.fn(),
  createRfqs: jest.fn(),
}));

const replace = jest.fn();
// useUrlFilters writes filters to the URL with history.replaceState — no
// navigation — so that is where a filter change shows up.
const replaceState = jest.spyOn(window.history, "replaceState");
let searchParams = new URLSearchParams();
jest.mock("next/navigation", () => ({
  useRouter: () => ({ push: jest.fn(), replace }),
  usePathname: () => "/supply/requests",
  useSearchParams: () => searchParams,
}));

jest.mock("@/context/settings-context", () => ({
  useSettings: () => ({
    decimalAccuracy: 2,
    defaultCurrency: "USD",
    formatDate: (iso: string) => iso,
    formatDateTime: (iso: string) => iso,
  }),
}));

// Swapped per test: an approver, then a plain requester.
let permissions: string[] = ["read", "create", "update", "approve", "archive"];
jest.mock("@/context/auth-context", () => ({
  useAuth: () => ({
    state: {
      status: "authenticated",
      user: {
        id: "user-1",
        is_admin: false,
        groups: [{ app_name: "supply_ordering", permissions }],
      },
    },
  }),
}));

const fetchItemRequests = supply.fetchItemRequests as jest.Mock;
const fetchItemRequestCounts = supply.fetchItemRequestCounts as jest.Mock;
const bulkItemRequests = supply.bulkItemRequests as jest.Mock;

function row(overrides: Partial<supply.ItemRequest>): supply.ItemRequest {
  return {
    id: "r1",
    name: "IR00001",
    state: "submitted",
    state_label: "Submitted",
    requester_id: "user-1",
    requester_name: "Dwight Anderson",
    product_id: "p1",
    product_name: "Nitrile gloves, medium",
    product_code: "VWR-GLV-M",
    quantity: "4",
    unit_price: "12.50",
    calculated_total: "50.00",
    vendor_id: "v1",
    vendor_name: "VWR International",
    date_needed: "2026-10-20",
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
    qty_from_stock: "0", qty_to_order: "4", issue_picking_id: null, issue_picking_name: null, issue_state: null, qty_held: null, qty_issued: null, qty_in_stock: null, lock_reason: null,
    can_order: false,
    can_detach: false,
    stock_only: false,
    can_edit: true,
    can_approve: true,
    can_reject: true,
    can_archive: true,
    can_delete: false,
    ...overrides,
  };
}

const ROWS = [
  row({}),
  row({ id: "r2", name: "IR00002", product_name: "Cage divider", state: "approved", state_label: "Approved" }),
];

beforeEach(() => {
  window.history.replaceState(null, "", "/");
  jest.clearAllMocks();
  searchParams = new URLSearchParams();
  permissions = ["read", "create", "update", "approve", "archive"];
  fetchItemRequests.mockResolvedValue({ items: ROWS, total: 2, page: 1, size: 25, pages: 1 });
  fetchItemRequestCounts.mockResolvedValue({
    counts: { submitted: 1, approved: 1, on_po: 0, ordered: 0, to_issue: 0, delivered: 0, rejected: 0 },
    total: 2,
  });
});

describe("RequestsContent", () => {
  it("lists the server's rows and asks for live ones by default", async () => {
    render(<RequestsContent />);
    expect(await screen.findByText("IR00001")).toBeInTheDocument();
    expect(screen.getByText("Cage divider")).toBeInTheDocument();
    expect(fetchItemRequests).toHaveBeenCalledWith(
      expect.objectContaining({ active: true, page: 1, size: 25 }),
    );
    expect(fetchItemRequests.mock.calls[0][0].state).toBeUndefined();
  });

  it("writes the status filter to the URL and reads it back into the request", async () => {
    render(<RequestsContent />);
    await screen.findByText("IR00001");
    fireEvent.change(screen.getByLabelText("Status"), { target: { value: "approved" } });
    expect(replaceState).toHaveBeenCalledWith(
      null,
      "",
      expect.stringContaining("state=approved"),
    );

    searchParams = new URLSearchParams("state=approved");
    fetchItemRequests.mockClear();
    render(<RequestsContent />);
    await waitFor(() =>
      expect(fetchItemRequests).toHaveBeenCalledWith(expect.objectContaining({ state: ["approved"] })),
    );
  });

  it("lets an approver select rows and approve them in one go, reporting what was skipped", async () => {
    bulkItemRequests.mockResolvedValue({
      done: 1,
      skipped: [{ id: "r2", name: "IR00002", reason: "IR00002 is approved; only a submitted or rejected request can be approved." }],
    });
    render(<RequestsContent />);
    await screen.findByText("IR00001");

    expect(screen.queryByRole("button", { name: /Approve \(/ })).not.toBeInTheDocument();
    fireEvent.click(screen.getByLabelText("Select IR00001"));
    fireEvent.click(screen.getByLabelText("Select IR00002"));
    fireEvent.click(screen.getByRole("button", { name: "Approve (2)" }));

    await waitFor(() => expect(bulkItemRequests).toHaveBeenCalledWith("approve", ["r1", "r2"], undefined, undefined));
    const notice = await screen.findByRole("status");
    expect(within(notice).getByText(/Approved 1 · skipped 1: IR00002/)).toBeInTheDocument();
  });

  it("shows a plain requester no approve or archive buttons when rows are selected", async () => {
    permissions = ["read", "create", "update"];
    render(<RequestsContent />);
    await screen.findByText("IR00001");
    fireEvent.click(screen.getByLabelText("Select IR00001"));
    expect(screen.queryByRole("button", { name: /Approve \(/ })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Archive \(/ })).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: /New Request/ })).toBeInTheDocument();
  });

  it("offers Create RFQ only to someone with the order verb, and reports what was raised", async () => {
    permissions = ["read", "create", "update", "order"];
    (supply.createRfqs as jest.Mock).mockResolvedValue({
      orders: [{ id: "po1", name: "PO00042", vendor_name: "VWR International", request_names: ["IR00002"] }],
      skipped: [{ id: "r1", name: "IR00001", reason: "IR00001 is submitted; only an approved request goes on an RFQ." }],
    });
    render(<RequestsContent />);
    await screen.findByText("IR00001");
    fireEvent.click(screen.getByLabelText("Select IR00001"));
    fireEvent.click(screen.getByLabelText("Select IR00002"));
    expect(screen.queryByRole("button", { name: /Approve \(/ })).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Create RFQ (2)" }));
    await waitFor(() => expect(supply.createRfqs).toHaveBeenCalledWith(["r1", "r2"]));
    const notice = await screen.findByRole("status");
    expect(within(notice).getByText(/RFQ PO00042 to VWR International for IR00002 · skipped 1: IR00001/)).toBeInTheDocument();
  });

  it("switches to the board, one paginated column per state", async () => {
    searchParams = new URLSearchParams("view=board");
    fetchItemRequests.mockImplementation(async (params: supply.ItemRequestListParams) => {
      const state = params.state?.[0];
      const items = ROWS.filter((r) => r.state === state);
      return { items, total: items.length, page: 1, size: params.size, pages: 1 };
    });
    render(<RequestsContent />);
    // The board carries Odoo's name for it.
    expect(await screen.findByRole("heading", { name: "Supply Ordering" })).toBeInTheDocument();
    const submitted = await screen.findByRole("region", { name: "Submitted" });
    expect(await within(submitted).findByText("IR00001")).toBeInTheDocument();
    expect(within(submitted).queryByText("IR00002")).not.toBeInTheDocument();
    const approved = screen.getByRole("region", { name: "Approved" });
    expect(await within(approved).findByText("IR00002")).toBeInTheDocument();
    expect(fetchItemRequests).toHaveBeenCalledWith(
      expect.objectContaining({ state: ["submitted"], page: 1, size: 20 }),
    );
  });
});

it("clears the filters on the board without leaving it", async () => {
  // The board is what the sidebar opens; Clear used to drop `view` with the
  // filters and land on the list (How-to Guide dry run, 2026-10-12).
  searchParams = new URLSearchParams("view=board&q=gloves");
  fetchItemRequests.mockResolvedValue({ items: [], total: 0, page: 1, size: 20, pages: 1 });
  render(<RequestsContent />);
  fireEvent.click(await screen.findByRole("button", { name: "Clear" }));
  expect(window.location.search).toBe("?view=board");
});

// Stock first: Create RFQ measures the shelf again, and a request it now
// covers in full is issued, not bought.
test("the RFQ notice names the requests the shelf covered", () => {
  expect(
    describeRfqs({
      orders: [{ id: "po1", name: "PO00042", vendor_name: "VWR", request_names: ["IR00002"] }],
      skipped: [],
      from_stock: [{ id: "r3", name: "IR00003" }],
    }),
  ).toBe("RFQ PO00042 to VWR for IR00002 · IR00003 in stock, nothing to order.");
  expect(describeRfqs({ orders: [], skipped: [], from_stock: [{ id: "r3", name: "IR00003" }] })).toBe(
    "IR00003 in stock, nothing to order.",
  );
});

// Nii, 2026-10-20: Approve (n) asks once about every request short of stock.
test("approving several asks once about the short ones and sends the one choice", async () => {
  permissions = ["read", "create", "update", "approve", "order"];
  bulkItemRequests
    .mockResolvedValueOnce({
      done: 0,
      skipped: [
        { id: "r1", name: "IR00001", reason: "Only 3 of 10 in stock.", code: "stock_short", held: "3", quantity: "10", product_name: "Nitrile gloves", vendor_name: "VWR" },
        { id: "r2", name: "IR00002", reason: "None of 4 in stock.", code: "stock_short", held: "0", quantity: "4", product_name: "Ethanol 70%", vendor_name: "Fisher" },
      ],
    })
    .mockResolvedValueOnce({ done: 2, skipped: [] });
  render(<RequestsContent />);
  await screen.findByText("IR00001");
  fireEvent.click(screen.getByLabelText("Select IR00001"));
  fireEvent.click(screen.getByLabelText("Select IR00002"));
  fireEvent.click(screen.getByRole("button", { name: "Approve (2)" }));

  const dialog = await screen.findByRole("dialog");
  expect(within(dialog).getByText("2 requests are short of stock")).toBeInTheDocument();
  // One row per request: what, asked for, on the shelf, short.
  const rows = within(dialog).getAllByRole("row").slice(1);
  expect(rows.map((r) => r.textContent)).toEqual(["IR00001Nitrile gloves1037", "IR00002Ethanol 70%404"]);
  fireEvent.click(within(dialog).getByRole("button", { name: "Issue stock, create RFQs for the rest" }));

  await waitFor(() =>
    expect(bulkItemRequests).toHaveBeenLastCalledWith("approve", ["r1", "r2"], undefined, "order"),
  );
  const notice = await screen.findByRole("status");
  expect(within(notice).getByText("Approved 2.")).toBeInTheDocument();
  expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
});
