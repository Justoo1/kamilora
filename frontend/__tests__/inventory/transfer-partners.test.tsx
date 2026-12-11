import { render, screen, fireEvent, waitFor, within } from "@/test-utils";
import { TransferDetailContent } from "@/app/(dashboard)/inventory/components/TransferDetailContent";
import { TransferListContent } from "@/app/(dashboard)/inventory/components/TransferListContent";

jest.mock("next/navigation", () => ({
  usePathname: jest.fn(() => "/inventory/receipts/p1"),
  useRouter: jest.fn(() => ({ push: jest.fn(), replace: jest.fn() })),
  // The board reads picking_type_id from the URL (NAP-157). Empty here — these
  // tests are about the partner filter.
  useSearchParams: jest.fn(() => new URLSearchParams()),
}));

const mockUseAuth = jest.fn();
jest.mock("@/context/auth-context", () => ({
  useAuth: () => mockUseAuth(),
}));

jest.mock("@/lib/inventory", () => {
  const actual = jest.requireActual("@/lib/inventory");
  return {
    ...actual,
    fetchTransfer: jest.fn(),
    fetchTransferPage: jest.fn(),
    fetchStockLocations: jest.fn(),
    updateMoveLine: jest.fn(),
    updateTransfer: jest.fn(),
    validateTransfer: jest.fn(),
  };
});

jest.mock("@/lib/partners", () => ({
  getPartners: jest.fn(),
}));

import {
  fetchStockLocations,
  fetchTransfer,
  fetchTransferPage,
  updateTransfer,
} from "@/lib/inventory";
import { getPartners } from "@/lib/partners";

const asAdmin = () => ({
  state: {
    status: "authenticated",
    user: { id: "u1", is_admin: true, groups: [] },
    accessToken: "t",
  },
});

const LOCATIONS = [
  { id: "l1", name: "Stock", complete_name: "WH/Stock", usage: "internal" },
];

const VENDOR = {
  id: "pa1",
  name: "Stratton Labware",
  partner_type: "company",
  ref: "V-1",
  is_vendor: true,
  is_customer: false,
};

const receipt = (over: Record<string, unknown> = {}) => ({
  id: "p1",
  name: "WH/IN/00001",
  origin: "PO-9",
  partner_id: null,
  partner_name: null,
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
  move_count: 0,
  moves: [],
  ...over,
});

beforeEach(() => {
  jest.clearAllMocks();
  mockUseAuth.mockReturnValue(asAdmin());
  (fetchTransfer as jest.Mock).mockResolvedValue(receipt());
  (fetchTransferPage as jest.Mock).mockResolvedValue({
    items: [],
    total: 0,
    page: 1,
    size: 50,
    pages: 1,
  });
  (fetchStockLocations as jest.Mock).mockResolvedValue(LOCATIONS);
  (getPartners as jest.Mock).mockResolvedValue({ items: [VENDOR] });
});

// ── The picker on the transfer form ─────────────────────────────────────────

it("labels the party by direction — Vendor in, Customer out", async () => {
  const { unmount } = render(
    <TransferDetailContent transferId="p1" kind="receipts" />,
  );
  await screen.findByRole("heading", { name: "WH/IN/00001" });
  expect(screen.getByText("Vendor")).toBeInTheDocument();
  unmount();

  (fetchTransfer as jest.Mock).mockResolvedValue(
    receipt({ picking_type_code: "outgoing", name: "WH/OUT/00001" }),
  );
  render(<TransferDetailContent transferId="p1" kind="deliveries" />);
  await screen.findByRole("heading", { name: "WH/OUT/00001" });
  expect(screen.getByText("Customer")).toBeInTheDocument();
});

it("leads back to its board and to Inventory from the breadcrumb", async () => {
  render(<TransferDetailContent transferId="p1" kind="receipts" />);
  await screen.findByRole("heading", { name: "WH/IN/00001" });

  const trail = within(screen.getByRole("navigation", { name: "Breadcrumb" }));
  expect(trail.getByRole("link", { name: "Receipts" })).toHaveAttribute("href", "/inventory/receipts");
  expect(trail.getByRole("link", { name: "Inventory" })).toHaveAttribute("href", "/inventory");
});

it("only offers vendors on a receipt", async () => {
  render(<TransferDetailContent transferId="p1" kind="receipts" />);
  await screen.findByRole("heading", { name: "WH/IN/00001" });
  // A draft opens editable, so there is no Edit button to press — clicking one
  // "just in case" toggles the mode straight back off (NAP-195).
  await screen.findByRole("button", { name: /done editing/i });

  fireEvent.change(screen.getByPlaceholderText(/search or select a vendor/i), {
    target: { value: "strat" },
  });

  await waitFor(() =>
    expect(getPartners).toHaveBeenCalledWith(
      expect.objectContaining({ is_vendor: true }),
    ),
  );
});

it("only offers customers on a delivery", async () => {
  (fetchTransfer as jest.Mock).mockResolvedValue(
    receipt({ picking_type_code: "outgoing", name: "WH/OUT/00001" }),
  );
  render(<TransferDetailContent transferId="p1" kind="deliveries" />);
  await screen.findByRole("heading", { name: "WH/OUT/00001" });
  // A draft opens editable, so there is no Edit button to press — clicking one
  // "just in case" toggles the mode straight back off (NAP-195).
  await screen.findByRole("button", { name: /done editing/i });

  fireEvent.change(screen.getByPlaceholderText(/search or select a customer/i), {
    target: { value: "strat" },
  });

  await waitFor(() =>
    expect(getPartners).toHaveBeenCalledWith(
      expect.objectContaining({ is_customer: true }),
    ),
  );
});

it("saves the chosen partner", async () => {
  (updateTransfer as jest.Mock).mockResolvedValue(
    receipt({ partner_id: VENDOR.id, partner_name: VENDOR.name }),
  );

  render(<TransferDetailContent transferId="p1" kind="receipts" />);
  await screen.findByRole("heading", { name: "WH/IN/00001" });
  // A draft opens editable, so there is no Edit button to press — clicking one
  // "just in case" toggles the mode straight back off (NAP-195).
  await screen.findByRole("button", { name: /done editing/i });

  fireEvent.change(screen.getByPlaceholderText(/search or select a vendor/i), {
    target: { value: "strat" },
  });
  const option = await screen.findByText(VENDOR.name);
  fireEvent.mouseDown(option);

  await waitFor(() =>
    expect(updateTransfer).toHaveBeenCalledWith("receipts", "p1", {
      partner_id: VENDOR.id,
    }),
  );
});

it("surfaces the server's rejection rather than swallowing it", async () => {
  (updateTransfer as jest.Mock).mockRejectedValue(
    new Error("'Acme' is not marked as a vendor, so they cannot be set on a receipt."),
  );

  render(<TransferDetailContent transferId="p1" kind="receipts" />);
  await screen.findByRole("heading", { name: "WH/IN/00001" });
  // A draft opens editable, so there is no Edit button to press — clicking one
  // "just in case" toggles the mode straight back off (NAP-195).
  await screen.findByRole("button", { name: /done editing/i });

  fireEvent.change(screen.getByPlaceholderText(/search or select a vendor/i), {
    target: { value: "strat" },
  });
  fireEvent.mouseDown(await screen.findByText(VENDOR.name));

  expect(await screen.findByText(/is not marked as a vendor/i)).toBeInTheDocument();
});

it("shows the partner as plain text once validated", async () => {
  (fetchTransfer as jest.Mock).mockResolvedValue(
    receipt({ state: "done", partner_id: VENDOR.id, partner_name: VENDOR.name }),
  );

  render(<TransferDetailContent transferId="p1" kind="receipts" />);
  await screen.findByRole("heading", { name: "WH/IN/00001" });

  expect(screen.getByText(VENDOR.name)).toBeInTheDocument();
  expect(screen.queryByPlaceholderText(/search or select a vendor/i)).not.toBeInTheDocument();
});

it("says so plainly when no partner is set", async () => {
  (fetchTransfer as jest.Mock).mockResolvedValue(receipt({ state: "done" }));

  render(<TransferDetailContent transferId="p1" kind="receipts" />);
  await screen.findByRole("heading", { name: "WH/IN/00001" });

  expect(screen.getByText("No vendor")).toBeInTheDocument();
});

// ── The board filter ────────────────────────────────────────────────────────

it("names the study or room on an issue's row, where a customer would be", async () => {
  (fetchTransferPage as jest.Mock).mockResolvedValue({
    items: [
      {
        id: "p2",
        name: "WH/OUT/00007",
        origin: null,
        partner_id: null,
        partner_name: null,
        issued_for: "ATS-2026-014",
        picking_type_code: "outgoing",
        state: "draft",
        scheduled_date: null,
        location_name: "WH/Stock",
        backorder_id: null,
        move_count: 1,
      },
    ],
    total: 1,
    page: 1,
    size: 50,
    pages: 1,
  });

  render(<TransferListContent kind="deliveries" />);
  const row = (await screen.findByText("WH/OUT/00007")).closest("tr") as HTMLElement;

  expect(within(row).getByText("ATS-2026-014")).toBeInTheDocument();
});

it("searches the board by partner through the one search box", async () => {
  /* The board used to carry a PartnerCombobox beside the text filter — two
     search boxes side by side, and the second asked what the first already
     answers (NAP-216). The one box's text now goes to the server, which
     matches it against the partner along with the reference and the source
     document — over every transfer, not just the page already loaded. */
  (fetchTransferPage as jest.Mock).mockResolvedValue({
    items: [
      {
        id: "p1",
        name: "WH/IN/00001",
        origin: null,
        partner_id: VENDOR.id,
        partner_name: VENDOR.name,
        picking_type_code: "incoming",
        state: "draft",
        scheduled_date: null,
        location_name: "Vendors",
        backorder_id: null,
        move_count: 1,
      },
    ],
    total: 1,
    page: 1,
    size: 50,
    pages: 1,
  });

  render(<TransferListContent kind="receipts" />);
  await screen.findByText("WH/IN/00001");

  fireEvent.change(screen.getByLabelText(/search transfers/i), {
    target: { value: "stratton" },
  });

  await waitFor(() =>
    expect(fetchTransferPage).toHaveBeenLastCalledWith(
      "receipts",
      expect.objectContaining({ q: "stratton", page: 1 }),
    ),
  );

  // And the second search box is gone.
  expect(
    screen.queryByPlaceholderText(/search or select a vendor/i),
  ).not.toBeInTheDocument();
});
