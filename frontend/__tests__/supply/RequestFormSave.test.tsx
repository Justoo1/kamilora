/**
 * Saving an edit must refresh what the request page reads. Found in the
 * walkthrough dry-run (2026-10-09): after "Save changes" the page still showed
 * the old quantity, because the form left the cached request untouched.
 */

import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { RequestFormContent } from "@/app/(dashboard)/supply/components/RequestFormContent";
import { queryKeys } from "@/lib/query-keys";
import * as supply from "@/lib/supply-ordering";

jest.mock("@/lib/supply-ordering", () => ({
  ...jest.requireActual("@/lib/supply-ordering"),
  fetchItemRequest: jest.fn(),
  updateItemRequest: jest.fn(),
}));
jest.mock("@/components/shared/RichTextEditor", () => ({
  RichTextEditor: () => <div />,
}));
const push = jest.fn();
jest.mock("next/navigation", () => ({ useRouter: () => ({ push, back: jest.fn() }) }));
jest.mock("@/context/auth-context", () => ({
  useAuth: () => ({
    state: {
      status: "authenticated",
      user: { id: "u1", is_admin: false, groups: [{ app_name: "supply_ordering", permissions: ["read", "create", "update"] }] },
    },
  }),
}));

function request(quantity: string): supply.ItemRequest {
  return {
    id: "r1", name: "IR00012", state: "submitted", state_label: "Submitted",
    requester_id: "u1", requester_name: "me", product_id: "p1", product_name: "Nitrile exam gloves",
    product_code: "MED-486802", quantity, unit_price: "14.500000",
    calculated_total: String(Number(quantity) * 14.5), vendor_id: "v1", vendor_name: "Medline Industries",
    date_needed: "2099-11-13", study_id: null, study_number: null, study_title: null,
    auto_create_po: false, comments: null, approved_by_id: null, approved_by_name: null, approved_at: null,
    rejected_by_id: null, rejected_by_name: null, rejected_at: null, is_active: true, created_at: null, updated_at: null,
    purchase_order_line_id: null, purchase_order_id: null, purchase_order_name: null, purchase_order_state: null,
    qty_received: null,
    qty_from_stock: "0", qty_to_order: "4", issue_picking_id: null, issue_picking_name: null, issue_state: null, qty_held: null, qty_issued: null, qty_in_stock: null, lock_reason: null, can_edit: true, can_approve: false, can_reject: false, can_archive: false, can_delete: false,
    can_order: false, can_detach: false, stock_only: false,
  };
}

it("puts the saved request in the cache the request page reads", async () => {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false, staleTime: 30_000 } } });
  client.setQueryData(queryKeys.supplyOrdering.detail("r1"), request("4.000000"));
  // The server answers with the old quantity until the save, the new one after.
  (supply.fetchItemRequest as jest.Mock).mockResolvedValue(request("4.000000"));
  (supply.updateItemRequest as jest.Mock).mockImplementation(async () => {
    (supply.fetchItemRequest as jest.Mock).mockResolvedValue(request("5.000000"));
    return request("5.000000");
  });

  render(
    <QueryClientProvider client={client}>
      <RequestFormContent requestId="r1" />
    </QueryClientProvider>,
  );
  const quantity = await screen.findByLabelText(/^Quantity/);
  await waitFor(() => expect(quantity).toHaveValue(4));
  fireEvent.change(quantity, { target: { value: "5" } });
  fireEvent.click(screen.getByRole("button", { name: "Save changes" }));

  await waitFor(() => expect(push).toHaveBeenCalledWith("/supply/requests/r1"));
  const cached = client.getQueryData<supply.ItemRequest>(queryKeys.supplyOrdering.detail("r1"));
  expect(cached?.quantity).toBe("5.000000");
});
