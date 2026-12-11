/**
 * Which partners the shared picker searches. A sale or a delivery wants
 * customers, a bill or a receipt vendors; an opportunity wants anyone — a
 * partner set up as a vendor could not be found as an opportunity's customer
 * (Nii, 2026-10-23), and Odoo's `crm.lead.partner_id` has no role filter.
 */

import { fireEvent, render, screen, waitFor } from "@/test-utils";
import { PartnerCombobox } from "@/components/shared/PartnerCombobox";

jest.mock("@/lib/partners", () => ({
  ...jest.requireActual("@/lib/partners"),
  getPartners: jest.fn(),
}));

import { getPartners } from "@/lib/partners";

const HILLTON = { id: "p1", name: "Hillton Ltd", partner_type: "company", is_customer: false, is_vendor: true };

beforeEach(() => {
  jest.clearAllMocks();
  (getPartners as jest.Mock).mockResolvedValue({ items: [HILLTON], total: 1, page: 1, size: 20, pages: 1 });
});

async function search(placeholder: RegExp) {
  fireEvent.change(screen.getByPlaceholderText(placeholder), { target: { value: "Hill" } });
  await waitFor(() => expect(getPartners).toHaveBeenCalledWith(expect.objectContaining({ q: "Hill" })));
  return (getPartners as jest.Mock).mock.calls.at(-1)[0];
}

it("finds any partner, vendor or not, when asked for every partner", async () => {
  const onChange = jest.fn();
  render(<PartnerCombobox value={null} onChange={onChange} anyPartner />);

  const params = await search(/search or select a partner/i);

  expect(params).not.toHaveProperty("is_customer");
  expect(params).not.toHaveProperty("is_vendor");
  fireEvent.mouseDown(await screen.findByText("Hillton Ltd"));
  expect(onChange).toHaveBeenCalledWith(expect.objectContaining({ id: "p1", name: "Hillton Ltd" }));
});

it("still asks for customers by default, and vendors when told", async () => {
  const { unmount } = render(<PartnerCombobox value={null} onChange={jest.fn()} />);
  expect(await search(/search or select a customer/i)).toMatchObject({ is_customer: true });
  unmount();
  (getPartners as jest.Mock).mockClear();

  render(<PartnerCombobox value={null} onChange={jest.fn()} isVendor />);
  expect(await search(/search or select a vendor/i)).toMatchObject({ is_vendor: true });
});
