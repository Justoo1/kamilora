/**
 * The thread on a request reloads after an action on the page. Found in the
 * walkthrough dry-run (2026-10-09): after Reject the thread read "No activity
 * yet" — the note with the reason was saved, but the thread never reloaded,
 * because live updates skip the person who acted.
 */

import { useEffect } from "react";
import { fireEvent, render, screen, waitFor } from "@/test-utils";
import { RequestDetailContent } from "@/app/(dashboard)/supply/components/RequestDetailContent";
import * as supply from "@/lib/supply-ordering";

const threadLoads = jest.fn();
jest.mock("@/components/shared/Chatter/Chatter", () => ({
  Chatter: () => {
    useEffect(() => {
      threadLoads();
    }, []);
    return <div data-testid="thread" />;
  },
}));
jest.mock("@/components/shared/Attachments/Attachments", () => ({
  Attachments: () => <div data-testid="attachments" />,
}));
jest.mock("@/lib/supply-ordering", () => ({
  ...jest.requireActual("@/lib/supply-ordering"),
  fetchItemRequest: jest.fn(),
  approveItemRequest: jest.fn(),
}));
jest.mock("next/navigation", () => ({ useRouter: () => ({ push: jest.fn(), back: jest.fn() }) }));
jest.mock("@/context/settings-context", () => ({
  useSettings: () => ({
    decimalAccuracy: 2,
    defaultCurrency: "USD",
    formatDate: (iso: string) => iso,
    formatDateTime: (iso: string) => iso,
  }),
}));
jest.mock("@/context/auth-context", () => ({
  useAuth: () => ({ state: { status: "authenticated", user: { id: "u1", is_admin: false, groups: [] } } }),
}));

function request(state: supply.ItemRequestState, updated: string): supply.ItemRequest {
  return {
    id: "r1", name: "IR00012", state, state_label: state === "approved" ? "Approved" : "Submitted",
    requester_id: "u2", requester_name: "requester", product_id: "p1", product_name: "Nitrile exam gloves",
    product_code: "MED-486802", quantity: "6", unit_price: "14.5", calculated_total: "87",
    vendor_id: "v1", vendor_name: "Medline Industries", date_needed: "2099-11-13",
    study_id: null, study_number: null, study_title: null, auto_create_po: false, comments: null,
    approved_by_id: null, approved_by_name: null, approved_at: null, rejected_by_id: null,
    rejected_by_name: null, rejected_at: null, is_active: true, created_at: null, updated_at: updated,
    purchase_order_line_id: null, purchase_order_id: null, purchase_order_name: null,
    purchase_order_state: null, qty_received: null,
    qty_from_stock: "0", qty_to_order: "4", issue_picking_id: null, issue_picking_name: null, issue_state: null, qty_held: null, qty_issued: null, qty_in_stock: null, lock_reason: null, can_edit: false,
    can_approve: state === "submitted", can_reject: false, can_archive: false, can_delete: false,
    can_order: false, can_detach: false, stock_only: false,
  };
}

it("reloads the thread after Approve", async () => {
  (supply.fetchItemRequest as jest.Mock).mockResolvedValue(request("submitted", "2026-10-09T10:00:00Z"));
  // Like the server: once approved, reading the request returns it approved.
  (supply.approveItemRequest as jest.Mock).mockImplementation(async () => {
    (supply.fetchItemRequest as jest.Mock).mockResolvedValue(request("approved", "2026-10-09T10:05:00Z"));
    return request("approved", "2026-10-09T10:05:00Z");
  });
  render(<RequestDetailContent requestId="r1" />);
  await screen.findByTestId("thread");
  expect(threadLoads).toHaveBeenCalledTimes(1);

  fireEvent.click(screen.getByRole("button", { name: /^Approve$/ }));
  await waitFor(() => expect(supply.approveItemRequest).toHaveBeenCalled());
  await waitFor(() => expect(threadLoads).toHaveBeenCalledTimes(2));
});
