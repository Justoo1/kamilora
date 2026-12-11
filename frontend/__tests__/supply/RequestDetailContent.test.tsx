/**
 * The request page draws only the buttons the server says will succeed, and
 * the purchase link reads as a link to the order with what has been received.
 */

import { fireEvent, render, screen, waitFor, within } from "@/test-utils";
import {
  issueStatus,
  RequestDetailContent,
} from "@/app/(dashboard)/supply/components/RequestDetailContent";
import * as supply from "@/lib/supply-ordering";
import { ApiError } from "@/lib/api-client";

jest.mock("@/lib/supply-ordering", () => ({
  ...jest.requireActual("@/lib/supply-ordering"),
  fetchItemRequest: jest.fn(),
  createRfqFor: jest.fn(),
  fetchOpenOrders: jest.fn(),
  addToOrder: jest.fn(),
  detachFromOrder: jest.fn(),
  deleteItemRequest: jest.fn(),
  approveItemRequest: jest.fn(),
}));
jest.mock("@/components/shared/Chatter/Chatter", () => ({
  // Shows the title it was given, or the shared default, so a page that
  // renames the Audit Trail is caught.
  Chatter: ({ title }: { title?: string }) => <div data-testid="chatter">{title ?? "Audit Trail"}</div>,
}));
jest.mock("@/components/shared/Attachments/Attachments", () => ({
  Attachments: ({ resModel, resId }: { resModel: string; resId: string }) => (
    <div data-testid="attachments">{`${resModel}:${resId}`}</div>
  ),
}));
const push = jest.fn();
jest.mock("next/navigation", () => ({
  useRouter: () => ({ push, back: jest.fn() }),
}));
jest.mock("@/context/settings-context", () => ({
  useSettings: () => ({
    decimalAccuracy: 2,
    defaultCurrency: "USD",
    formatDate: (iso: string) => iso,
    formatDateTime: (iso: string) => iso,
  }),
}));
jest.mock("@/context/auth-context", () => ({
  useAuth: () => ({
    state: { status: "authenticated", user: { id: "u1", is_admin: false, groups: [] } },
  }),
}));

const fetchItemRequest = supply.fetchItemRequest as jest.Mock;
const createRfqFor = supply.createRfqFor as jest.Mock;
const fetchOpenOrders = supply.fetchOpenOrders as jest.Mock;
const addToOrder = supply.addToOrder as jest.Mock;

function request(overrides: Partial<supply.ItemRequest>): supply.ItemRequest {
  return {
    id: "r1",
    name: "IR00001",
    state: "approved",
    state_label: "Approved",
    requester_id: "u2",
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
    approved_by_id: "u3",
    approved_by_name: "Phil Atterson",
    approved_at: "2026-10-07T10:00:00Z",
    rejected_by_id: null,
    rejected_by_name: null,
    rejected_at: null,
    is_active: true,
    created_at: "2026-10-07T09:00:00Z",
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
    stock_only: false,
    can_edit: true,
    can_approve: false,
    can_reject: true,
    can_archive: false,
    can_delete: false,
    can_order: true,
    can_detach: false,
    ...overrides,
  };
}

beforeEach(() => {
  jest.clearAllMocks();
});

describe("RequestDetailContent — the purchase link", () => {
  it("offers Create RFQ to a buyer on an approved request and reports the RFQ raised", async () => {
    fetchItemRequest.mockResolvedValue(request({}));
    createRfqFor.mockResolvedValue({
      orders: [{ id: "po1", name: "PO00042", vendor_name: "VWR International", request_names: ["IR00001"] }],
      skipped: [],
    });
    render(<RequestDetailContent requestId="r1" />);
    expect(await screen.findByText("4 to order")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Remove from RFQ/ })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /^Approve$/ })).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /Create RFQ/ }));
    await waitFor(() => expect(createRfqFor).toHaveBeenCalledWith("r1"));
    const notice = await screen.findByRole("status");
    expect(within(notice).getByText(/RFQ PO00042 to VWR International for IR00001/)).toBeInTheDocument();
  });

  it("holds the request's attached files", async () => {
    fetchItemRequest.mockResolvedValue(request({}));
    render(<RequestDetailContent requestId="r1" />);
    expect(await screen.findByTestId("attachments")).toHaveTextContent("so.item_request:r1");
  });

  it("lists open RFQs to the same vendor and adds the request to the one picked", async () => {
    fetchItemRequest.mockResolvedValue(request({}));
    fetchOpenOrders.mockResolvedValue([
      { id: "po7", name: "PO00007", state: "draft", date_order: "2026-10-06", line_count: 2, amount_total: "80.00" },
    ]);
    const onOrder = request({
      state: "on_po",
      state_label: "On Purchase Order",
      purchase_order_id: "po7",
      purchase_order_name: "PO00007",
      purchase_order_state: "draft",
      qty_received: "0",
      can_order: false,
      can_detach: true,
    });
    addToOrder.mockResolvedValue(onOrder);
    render(<RequestDetailContent requestId="r1" />);
    fireEvent.click(await screen.findByRole("button", { name: /Add to RFQ/ }));
    expect(await screen.findByText("PO00007")).toBeInTheDocument();
    expect(screen.getByText(/2 lines/)).toBeInTheDocument();
    // The page refetches after the change; the server would now return the
    // linked request, so the mock does too.
    fetchItemRequest.mockResolvedValue(onOrder);
    fireEvent.click(screen.getByRole("button", { name: "Add here" }));
    await waitFor(() => expect(addToOrder).toHaveBeenCalledWith("r1", "po7"));
    expect(await screen.findByRole("link", { name: "PO00007" })).toHaveAttribute(
      "href",
      "/purchase/orders/po7",
    );
    expect(screen.getByRole("button", { name: /Remove from RFQ/ })).toBeInTheDocument();
  });

  it("shows the order, its state and what was received once the request is ordered", async () => {
    fetchItemRequest.mockResolvedValue(
      request({
        state: "ordered",
        state_label: "Ordered",
        purchase_order_id: "po9",
        purchase_order_name: "PO00009",
        purchase_order_state: "purchase",
        qty_received: "1",
        can_edit: false,
        can_reject: false,
        can_order: false,
        can_detach: false,
      }),
    );
    render(<RequestDetailContent requestId="r1" />);
    expect(await screen.findByRole("link", { name: "PO00009" })).toBeInTheDocument();
    expect(screen.getByText(/Confirmed · 1 of 4 received/)).toBeInTheDocument();
    for (const name of [/Create RFQ/, /Add to RFQ/, /Remove from RFQ/, /^Edit$/, /^Reject$/]) {
      expect(screen.queryByRole("button", { name })).not.toBeInTheDocument();
    }
  });
});

describe("RequestDetailContent — stock first", () => {
  it("shows what the issue holds and only the rest as to order", async () => {
    fetchItemRequest.mockResolvedValue(
      request({
        qty_from_stock: "3",
        qty_to_order: "1",
        issue_picking_id: "pk1",
        issue_picking_name: "WH/OUT/00004",
        issue_state: "confirmed",
        qty_held: "3",
        qty_issued: "0",
        can_edit: false,
      }),
    );
    render(<RequestDetailContent requestId="r1" />);
    expect(await screen.findByText("WH/OUT/00004")).toBeInTheDocument();
    expect(screen.getByText("3 of 4 held")).toBeInTheDocument();
    expect(screen.getByText("1 to order")).toBeInTheDocument();
    // No Inventory group: the issue is named, not linked.
    expect(screen.queryByRole("link", { name: "WH/OUT/00004" })).not.toBeInTheDocument();
  });

  it("has no purchase order row when the shelf covers all of it", async () => {
    fetchItemRequest.mockResolvedValue(
      request({
        state: "to_issue",
        state_label: "Ready to Issue",
        qty_from_stock: "4",
        qty_to_order: "0",
        issue_picking_id: "pk1",
        issue_picking_name: "WH/OUT/00004",
        issue_state: "confirmed",
        qty_held: "4",
        qty_issued: "0",
        can_order: false,
      }),
    );
    render(<RequestDetailContent requestId="r1" />);
    expect(await screen.findByText("4 of 4 held")).toBeInTheDocument();
    expect(screen.queryByText("Purchase order")).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Create RFQ/ })).not.toBeInTheDocument();
  });

  it("says how much was issued once the warehouse has handed it over", () => {
    expect(
      issueStatus(
        request({ issue_state: "done", qty_issued: "3", qty_held: "0", quantity: "4" }),
      ),
    ).toBe("3 of 4 issued");
    expect(issueStatus(request({ issue_state: "cancel" }))).toBe("Cancelled");
  });

  it("shows what is on the shelf while the request waits for approval", async () => {
    fetchItemRequest.mockResolvedValue(
      request({ state: "submitted", state_label: "Submitted", qty_in_stock: "7" }),
    );
    render(<RequestDetailContent requestId="r1" />);
    expect(await screen.findByText("In stock")).toBeInTheDocument();
    expect(screen.getByText("7")).toBeInTheDocument();
  });
});

describe("RequestDetailContent — the study", () => {
  it("links the study to Projects and to its expenses, which have no sidebar entry", async () => {
    fetchItemRequest.mockResolvedValue(
      request({ study_id: "s1", study_number: "1126-0012", study_title: "28-day oral toxicity" }),
    );
    render(<RequestDetailContent requestId="r1" />);
    expect(await screen.findByRole("link", { name: "1126-0012" })).toHaveAttribute(
      "href",
      "/study-radar/studies/s1",
    );
    expect(screen.getByRole("link", { name: "Expenses" })).toHaveAttribute("href", "/supply/studies/s1");
  });
});

describe("RequestDetailContent — delete", () => {
  it("goes to the board once the request is deleted, without fetching it again", async () => {
    fetchItemRequest.mockResolvedValue(request({ state: "submitted", state_label: "Submitted", can_delete: true }));
    (supply.deleteItemRequest as jest.Mock).mockResolvedValue(undefined);
    render(<RequestDetailContent requestId="r1" />);
    fireEvent.click(await screen.findByRole("button", { name: "Delete" }));
    fireEvent.click(within(await screen.findByRole("dialog")).getByRole("button", { name: "Delete" }));
    await waitFor(() => expect(push).toHaveBeenCalledWith("/supply/requests?view=board"));
    expect(supply.deleteItemRequest).toHaveBeenCalledWith("r1");
    // The request is gone: refetching it would only be a 404.
    await new Promise((r) => setTimeout(r, 50));
    expect(fetchItemRequest).toHaveBeenCalledTimes(1);
  });
});

describe("RequestDetailContent — Audit Trail", () => {
  it("keeps the shared Audit Trail title rather than calling it a thread", async () => {
    fetchItemRequest.mockResolvedValue(request({ can_reject: true }));
    render(<RequestDetailContent requestId="r1" />);
    expect(await screen.findByTestId("chatter")).toHaveTextContent(/^Audit Trail$/);
    fireEvent.click(screen.getByRole("button", { name: /^Reject$/ }));
    expect(await screen.findByText(/sees it on the request's Audit Trail/)).toBeInTheDocument();
  });
});

describe("RequestDetailContent — approving short of stock", () => {
  it("asks, then approves with the approver's choice", async () => {
    const approveItemRequest = supply.approveItemRequest as jest.Mock;
    const submitted = request({ state: "submitted", state_label: "Submitted", can_approve: true, can_order: false });
    fetchItemRequest.mockResolvedValue(submitted);
    approveItemRequest
      .mockRejectedValueOnce(
        new ApiError("Short of stock.", 409, "stock_short", { name: "IR00001", held: "3", quantity: "10", can_order: true }),
      )
      .mockResolvedValueOnce({ ...submitted, state: "on_po", state_label: "On Purchase Order" });
    render(<RequestDetailContent requestId="r1" />);
    fireEvent.click(await screen.findByRole("button", { name: /^Approve$/ }));

    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).getByText("Only 3 of 10 in stock")).toBeInTheDocument();
    fireEvent.click(within(dialog).getByRole("button", { name: "Issue 3, create RFQ for 7" }));
    await waitFor(() => expect(approveItemRequest).toHaveBeenLastCalledWith("r1", "order"));
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  });

  it("reads Not ordered when the approver issued only what was in stock", async () => {
    fetchItemRequest.mockResolvedValue(
      request({
        state: "to_issue",
        state_label: "Ready to Issue",
        stock_only: true,
        qty_from_stock: "3",
        qty_to_order: "0",
        issue_picking_id: "pk1",
        issue_picking_name: "WH/OUT/00004",
        issue_state: "confirmed",
        qty_held: "3",
        qty_issued: "0",
        can_order: false,
      }),
    );
    render(<RequestDetailContent requestId="r1" />);
    expect(await screen.findByText("Not ordered")).toBeInTheDocument();
  });
});
