/**
 * Odoo parity on the Supply Ordering board (Nii, 2026-10-10):
 * - an approver approves or rejects straight from a card, as Odoo's approvers
 *   did, and the card says who approved or rejected it;
 * - the page opens on "Mine" for people who can neither approve nor order, as
 *   Odoo opened on "My Item Requests"; approvers and buyers open on everything.
 */

import { fireEvent, render, screen, waitFor, within } from "@/test-utils";
import { RequestsContent } from "@/app/(dashboard)/supply/components/RequestsContent";
import * as supply from "@/lib/supply-ordering";
import { ApiError } from "@/lib/api-client";

jest.mock("@/lib/supply-ordering", () => ({
  ...jest.requireActual("@/lib/supply-ordering"),
  fetchItemRequests: jest.fn(),
  fetchItemRequestCounts: jest.fn(),
  approveItemRequest: jest.fn(),
  rejectItemRequest: jest.fn(),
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

let permissions: string[] = [];
jest.mock("@/context/auth-context", () => ({
  useAuth: () => ({
    state: {
      status: "authenticated",
      user: { id: "user-1", is_admin: false, groups: [{ app_name: "supply_ordering", permissions }] },
    },
  }),
}));

const fetchItemRequests = supply.fetchItemRequests as jest.Mock;
const fetchItemRequestCounts = supply.fetchItemRequestCounts as jest.Mock;
const approveItemRequest = supply.approveItemRequest as jest.Mock;
const rejectItemRequest = supply.rejectItemRequest as jest.Mock;

function row(overrides: Partial<supply.ItemRequest>): supply.ItemRequest {
  return {
    id: "r1",
    name: "IR00001",
    state: "submitted",
    state_label: "Submitted",
    requester_id: "user-2",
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

// The server: one submitted request (r1), one approved by Phil (r2), one
// rejected by Jill (r3). Approve and reject move r1 as the real routes would.
let rows: supply.ItemRequest[] = [];
function serveBoard() {
  fetchItemRequests.mockImplementation(async (params: supply.ItemRequestListParams) => {
    const state = params.state?.[0];
    const items = rows.filter((r) => !state || r.state === state);
    return { items, total: items.length, page: 1, size: params.size ?? 20, pages: 1 };
  });
  fetchItemRequestCounts.mockImplementation(async () => {
    const counts = { submitted: 0, approved: 0, on_po: 0, ordered: 0, to_issue: 0, delivered: 0, rejected: 0 };
    for (const r of rows) counts[r.state] += 1;
    return { counts, total: rows.length };
  });
}

beforeEach(() => {
  window.history.replaceState(null, "", "/");
  jest.clearAllMocks();
  searchParams = new URLSearchParams("view=board");
  permissions = ["read", "create", "update", "approve"];
  rows = [
    row({}),
    row({
      id: "r2",
      name: "IR00002",
      state: "approved",
      state_label: "Approved",
      approved_by_name: "Phil Atterson",
      can_approve: false,
    }),
    row({
      id: "r3",
      name: "IR00003",
      state: "rejected",
      state_label: "Rejected / Closed",
      rejected_by_name: "Jill Hopkins",
      can_reject: false,
    }),
  ];
  serveBoard();
});

describe("Approve and Reject on the board's cards", () => {
  it("approves a card in one click and moves it to Approved", async () => {
    approveItemRequest.mockImplementation(async (id: string) => {
      rows = rows.map((r) =>
        r.id === id
          ? { ...r, state: "approved", state_label: "Approved", approved_by_name: "You", can_approve: false }
          : r,
      );
      return rows.find((r) => r.id === id);
    });
    render(<RequestsContent />);
    const submitted = await screen.findByRole("region", { name: "Submitted" });
    fireEvent.click(await within(submitted).findByRole("button", { name: "Approve IR00001" }));

    await waitFor(() => expect(approveItemRequest).toHaveBeenCalledWith("r1", undefined));
    expect(await screen.findByText("Approved IR00001.")).toBeInTheDocument();
    const approved = screen.getByRole("region", { name: "Approved" });
    expect(await within(approved).findByText("IR00001")).toBeInTheDocument();
    expect(within(approved).getByText("Approved by You")).toBeInTheDocument();
  });

  it("rejects a card through a dialog that takes the reason", async () => {
    rejectItemRequest.mockImplementation(async (id: string) => {
      rows = rows.map((r) =>
        r.id === id ? { ...r, state: "rejected", state_label: "Rejected / Closed", rejected_by_name: "You" } : r,
      );
      return rows.find((r) => r.id === id);
    });
    render(<RequestsContent />);
    const submitted = await screen.findByRole("region", { name: "Submitted" });
    fireEvent.click(await within(submitted).findByRole("button", { name: "Reject IR00001" }));

    const dialog = await screen.findByRole("dialog");
    fireEvent.change(within(dialog).getByLabelText("Reason"), {
      target: { value: "We stock large." },
    });
    fireEvent.click(within(dialog).getByRole("button", { name: "Reject request" }));

    await waitFor(() => expect(rejectItemRequest).toHaveBeenCalledWith("r1", "We stock large."));
    expect(await screen.findByText("Rejected IR00001.")).toBeInTheDocument();
  });

  it("says who decided, and offers only the moves the server allows", async () => {
    render(<RequestsContent />);
    const approved = await screen.findByRole("region", { name: "Approved" });
    expect(await within(approved).findByText("Approved by Phil Atterson")).toBeInTheDocument();
    expect(within(approved).queryByRole("button", { name: "Approve IR00002" })).not.toBeInTheDocument();
    expect(within(approved).getByRole("button", { name: "Reject IR00002" })).toBeInTheDocument();

    const rejected = screen.getByRole("region", { name: "Rejected / Closed" });
    expect(await within(rejected).findByText("Rejected by Jill Hopkins")).toBeInTheDocument();
    expect(within(rejected).getByRole("button", { name: "Approve IR00003" })).toBeInTheDocument();
    expect(within(rejected).queryByRole("button", { name: "Reject IR00003" })).not.toBeInTheDocument();
  });

  it("shows a requester no buttons: the server's can_approve / can_reject say no", async () => {
    permissions = ["read", "create", "update"];
    rows = rows.map((r) => ({ ...r, can_approve: false, can_reject: false }));
    render(<RequestsContent />);
    const submitted = await screen.findByRole("region", { name: "Submitted" });
    await within(submitted).findByText("IR00001");
    expect(screen.queryByRole("button", { name: /^Approve IR/ })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /^Reject IR/ })).not.toBeInTheDocument();
  });
});

describe("Mine by default for people who can neither approve nor order", () => {
  it("opens a plain requester's board on their own requests", async () => {
    permissions = ["read", "create", "update"];
    render(<RequestsContent />);
    await screen.findByRole("region", { name: "Submitted" });
    await waitFor(() =>
      expect(fetchItemRequests).toHaveBeenCalledWith(expect.objectContaining({ mine: true })),
    );
    expect(screen.getByLabelText("Mine")).toBeChecked();
  });

  it.each([
    ["an approver", ["read", "create", "update", "approve"]],
    ["a buyer", ["read", "create", "update", "order"]],
  ])("opens %s's board on everyone's requests", async (_who, verbs) => {
    permissions = verbs;
    render(<RequestsContent />);
    await screen.findByRole("region", { name: "Submitted" });
    await waitFor(() => expect(fetchItemRequests).toHaveBeenCalled());
    for (const [params] of fetchItemRequests.mock.calls) expect(params.mine).toBeUndefined();
    expect(screen.getByLabelText("Mine")).not.toBeChecked();
  });

  it("lets a requester turn Mine off, and keeps that choice in the link", async () => {
    permissions = ["read", "create", "update"];
    render(<RequestsContent />);
    await screen.findByRole("region", { name: "Submitted" });
    fireEvent.click(screen.getByLabelText("Mine"));
    expect(replaceState).toHaveBeenCalledWith(null, "", expect.stringContaining("mine=false"));

    searchParams = new URLSearchParams("view=board&mine=false");
    fetchItemRequests.mockClear();
    render(<RequestsContent />);
    await waitFor(() => expect(fetchItemRequests).toHaveBeenCalled());
    for (const [params] of fetchItemRequests.mock.calls) expect(params.mine).toBeUndefined();
  });
});

// Nii, 2026-10-11: "if the cards on the boards were clickable, it would be much
// easier, instead of having to click on the IR number". jsdom has no layout, so
// this guards the structure; the dry-run clicks a card's body in a browser.
describe("Clicking a card", () => {
  it("opens the request from anywhere on the card, and leaves its checkbox and buttons their own", async () => {
    render(<RequestsContent />);
    const submitted = await screen.findByRole("region", { name: "Submitted" });
    const link = await within(submitted).findByRole("link", { name: "IR00001" });
    expect(link).toHaveAttribute("href", "/supply/requests/r1");
    expect(link).toHaveClass("after:absolute", "after:inset-0");
    const card = link.closest("article");
    expect(card).toHaveClass("relative");
    const controls = [
      within(card as HTMLElement).getByLabelText("Select IR00001"),
      within(card as HTMLElement).getByRole("button", { name: "Approve IR00001" }),
      within(card as HTMLElement).getByRole("button", { name: "Reject IR00001" }),
    ];
    for (const control of controls) expect(control.closest(".z-10")).not.toBeNull();
  });
});

// Nii, 2026-10-20: short of stock, the approval asks before anything happens.
describe("Approving a card the shelf cannot cover", () => {
  function shortOf(held: string, quantity: string) {
    return new ApiError("Short of stock.", 409, "stock_short", {
      name: "IR00001",
      held,
      quantity,
      can_order: true,
      product_name: "Nitrile gloves",
      vendor_name: "VWR",
    });
  }

  it("asks, then approves with the choice made", async () => {
    permissions = ["read", "create", "update", "approve", "order"];
    approveItemRequest.mockImplementation(async (id: string, rest?: string) => {
      if (!rest) throw shortOf("3", "10");
      rows = rows.map((r) =>
        r.id === id ? { ...r, state: "to_issue", state_label: "Ready to Issue", can_approve: false } : r,
      );
      return rows.find((r) => r.id === id);
    });
    render(<RequestsContent />);
    const submitted = await screen.findByRole("region", { name: "Submitted" });
    fireEvent.click(await within(submitted).findByRole("button", { name: "Approve IR00001" }));

    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).getByText("Only 3 of 10 in stock")).toBeInTheDocument();
    expect(within(dialog).getByRole("button", { name: "Issue 3, create RFQ for 7" })).toBeInTheDocument();
    fireEvent.click(within(dialog).getByRole("button", { name: "Issue 3 only" }));

    await waitFor(() => expect(approveItemRequest).toHaveBeenLastCalledWith("r1", "stock_only"));
    expect(await screen.findByText("Approved IR00001.")).toBeInTheDocument();
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  it("with nothing on the shelf, offers only ordering it", async () => {
    permissions = ["read", "create", "update", "approve", "order"];
    approveItemRequest.mockRejectedValue(shortOf("0", "4"));
    render(<RequestsContent />);
    const submitted = await screen.findByRole("region", { name: "Submitted" });
    fireEvent.click(await within(submitted).findByRole("button", { name: "Approve IR00001" }));

    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).getByText("None of 4 in stock")).toBeInTheDocument();
    expect(within(dialog).getByRole("button", { name: "Create RFQ for 4" })).toBeInTheDocument();
    expect(within(dialog).queryByRole("button", { name: /only/ })).not.toBeInTheDocument();
    // Nothing is said in red: the dialog is the answer.
    expect(screen.queryByText("Short of stock.")).not.toBeInTheDocument();
    // No Cancel: the X backs out (Nii, 2026-10-21).
    expect(within(dialog).queryByRole("button", { name: "Cancel" })).not.toBeInTheDocument();
    fireEvent.click(within(dialog).getByRole("button", { name: "Close" }));
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(approveItemRequest).toHaveBeenCalledTimes(1);
  });
});
